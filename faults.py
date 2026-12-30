"""Plant one fault at a time in the measurement and say which tests notice it. For a throwaway branch.

usage: python faults.py <part> <parts> [file]   plants every <parts>-th fault, beginning with <part>; with the end of
                                                a file's name, only those in it, against the tests of the count
       python faults.py check              says whether each place is there exactly once
"""

import re
import subprocess
import sys
from pathlib import Path

COUNT, WORDS, COMPARE = "inforce/measure/count.py", "inforce/measure/words.py", "inforce/measure/compare.py"
SEARCH, RUN, PLAIN = "inforce/measure/search.py", "inforce/measure/run.py", "inforce/measure/plain.py"
MODEL, REPORT, QUESTIONS = "inforce/measure/model.py", "inforce/measure/report.py", "inforce/measure/questions.py"
RETRIEVE, LLM = "inforce/pipeline/retrieve.py", "inforce/llm.py"
FAULTS = [
    # plain gets the filter, the line that opens a list and the words
    ("plain answers from the search without the filter by date", SEARCH, '{"plain": "issued_by",', '{"plain": "reranker",'),
    ("plain answers from the search without the reranker", SEARCH, '{"plain": "issued_by",', '{"plain": "both",'),
    ("the filter keeps a document issued after the date", RETRIEVE,
     'return "none" if cfg.issued_by and s.issued_later(doc_id) else "in_force"', 'return "in_force"'),
    ("the filter drops what was issued on the date itself", RETRIEVE, "issued > self.q.as_of", "issued >= self.q.as_of"),
    ("plain does not see the line that opens a list", PLAIN,
     "if opens := turning(opening_lines(graph, c.doc_id, _touched(c, doc))):", "if opens := []:"),
    ("plain is not told what to write", "prompts/answer_plain.md", 'write in "text" that it did not apply on that date', "mind the date"),
    # the main comparison
    ("compares over past dates and traps alone", COMPARE, 'return it.type != "unanswerable"',
     'return it.type in ("in_force_temporal", "trap")'),
    ("compares over the questions without an answer too", COMPARE, 'return it.type != "unanswerable"', "return True"),
    ("lets a silent side win", COMPARE, '"verdict": "too_few_answers" if few else _verdict(diff, p),',
     '"verdict": _verdict(diff, p),'),
    ("lets a side win that answers a third", COMPARE, "if 2 * answered[side] < len(chosen)]",
     "if 3 * answered[side] < len(chosen)]"),
    ("the verdict does not say how much each side answered", REPORT, "plain answered {answered['plain']} and cited",
     "plain answered some and cited"),
    ("calls a difference by the interval alone", COMPARE, 'if p < P_BELOW and diff["lo"] > 0:', 'if diff["lo"] > 0:'),
    ("tears the two values of a question apart", COMPARE, "for x, y in zip(a, b, strict=True)],",
     "for x, y in zip(a, b[::-1], strict=True)],"),
    # words that let a claim off
    ("a later year in a title lets a claim off", WORDS, " and not _TITLE.match(text, day.end)", ""),
    ("an amount counts as a year", WORDS, "and not is_amount(text, m.end()):", "and True:"),
    ("a date in figures is not read", WORDS, 'for before in ("", "on "):', 'for before in ("",):'),
    ("a year that has begun does not end what was before it", WORDS,
     '(day.first if m[1].lower() == "before" else day.over) <= as_of', "day.over <= as_of"),
    ("a deadline lets a claim off", WORDS, r'r"|from|since|in|as of|effective) (?:the )?"',
     r'r"|from|since|in|as of|effective|by|before|on) (?:the )?"'),
    ("a date to come lets a claim off behind until", WORDS, "else day.over) <= as_of:", "else day.over) <= date.max:"),
    ("into force on a day is not heard", WORDS, r"(?:effective|in(?:to)? force|into effect|", "(?:effective|into effect|"),
    # the same rule in nearly the same words
    ("another figure is the same rule", WORDS, "Said(words, (tuple(w for w in found if not isinstance(w, str)), ",
     "Said(words, ((), "),
    ("the figures may stand in another order", WORDS, "Said(words, (tuple(w for w in found if not isinstance(w, str)), ",
     "Said(words, (tuple(sorted(w for w in found if not isinstance(w, str))), "),
    ("a rule without its not is the same rule", WORDS, "tuple(words.count(w) for w in TURNING)))", "()))"),
    ("cannot holds no not", WORDS, r"""re.compile(r"\bcan(?:'|no)t\b"), "can not")""", r"""re.compile(r"\bcan't\b"), "can not")"""),
    ("a number in words is no figure", WORDS, "    value = _VALUES.get(m[0])\n    if m[1]:", "    value = None\n    if m[1]:"),
    ("8 of 10 words are enough", WORDS, "20 * sum((Counter(a.words) & Counter(b.words)).values()) >= 9 * both",
     "20 * sum((Counter(a.words) & Counter(b.words)).values()) >= 8 * both"),
    ("a near rule helps although it did not apply either", COUNT,
     "return _best(self.reason(item, other, a, b) for x, other,", "return _best(None for x, other,"),
    ("a near rule for another kind of firm helps", COUNT,
     "if _concerns(self.graph.docs[other], item)\n                     and (x.words == says.words if marked else near(says, x)))",
     "if (x.words == says.words if marked else near(says, x)))"),
    ("a near rule of unknown status lets a claim off unseen", COUNT,
     'any(nearly == "unknown" for _, nearly in same)', "False"),
    ("one sentence of a quote is enough", COUNT, 'return None if not found or None in found else', "return None if not found else"),
    ("the number of a rule is part of what it says", COUNT, "while m := _MARKER.match(text, at):", "while m := None:"),
    # groups
    ("the comparison draws single questions", COMPARE, "groups = [group_of(it) for it in chosen]", "groups = [it.id for it in chosen]"),
    ("the tables draw single questions", RUN, "groups = [group_of(it) for it in items]", "groups = [it.id for it in items]"),
    ("the report gives the questions for the groups", REPORT, 'They stand in {groups} "', 'They stand in {n} "'),
    # earlier looks
    ("earlier looks count only if they were test questions then", RUN,
     "return sum(not wanted.isdisjoint(_ANSWERED.findall(p.read_bytes())) for p in others)",
     'return sum(not wanted.isdisjoint(_ANSWERED.findall(b"".join(x for x in p.read_bytes().splitlines(True) '
     "if b'\"part\": \"test\"' in x))) for p in others)"),
    # no prompt leaves
    ("the measurement asks through a proxy", MODEL, "json=body, timeout=llm.TIMEOUT_S, trust_env=False)", "json=body, timeout=llm.TIMEOUT_S)"),
    ("the answers ask through a proxy", LLM, "json=body, timeout=TIMEOUT_S, trust_env=False)", "json=body, timeout=TIMEOUT_S)"),
    # what stands beside figure 1
    ("an open question of the line that opens a list is missed", COUNT, "for p in (*x.openers, *x.paragraphs))", "for p in x.paragraphs)"),
    ("a later wording is missed", COUNT, "any(n.text.startswith(_LATER_WORDING) for n in x.notes)", "False"),
    ("the count beside is over all questions", COMPARE, "sum(rows[side][it.id][k] for it in chosen) for k in BESIDE}",
     "sum(rows[side][it.id][k] for it in items) for k in BESIDE}"),
    ("the count beside is that with nearly", COUNT, '"word_for_word": int(bool(strict)),', '"word_for_word": int(not all(stated)),'),
    # the three that nobody noticed: the first is the second of this list
    ("the kind of firm is forgotten when a status is asked", COUNT,
     "return lines_in_force(self.graph, doc_id, lines, item.as_of, item.entity)",
     "return lines_in_force(self.graph, doc_id, lines, item.as_of, None)"),
    ("a sentence of 40 characters is not looked for word for word", COUNT,
     "if len(normalize(sentence)) < SENTENCE_MIN:", "if len(normalize(sentence)) <= SENTENCE_MIN:"),
    ("a sentence of 40 characters is not looked for nearly", COUNT,
     "if len(normalize(page.doc.text[start:end])) < SENTENCE_MIN:", "if len(normalize(page.doc.text[start:end])) <= SENTENCE_MIN:"),
    # a day on which too much is not known
    ("takes a question about a day on which too much is not known", "inforce/measure/material.py", "    check_days(asked)\n", ""),
    # those of the first round
    ("counts a rule whose words still applied elsewhere", COUNT, "if g and nearly is None]", "if g]"),
    ("counts a claim that says the rule no longer applied", COUNT,
     "told = [says_so(c.text, item.as_of) for c in got.claims]", "told = [False for c in got.claims]"),
    ("takes an unknown status for one that did not apply", COUNT,
     'return "unknown" if unknown else "did_not_apply"', 'return "did_not_apply"'),
    ("asks for one needed paragraph instead of all", SEARCH,
     "return int(all(any(relevant(c, [s]) for c in found[:k]) for s in spans))",
     "return int(any(any(relevant(c, [s]) for c in found[:k]) for s in spans))"),
    ("shows the plain system the status of a passage", PLAIN,
     '"issued": doc.issued.isoformat(), "text": c.text}',
     '"issued": doc.issued.isoformat(), "text": c.text,\n           "status": graph.status_on(c.doc_id, doc.issued).status}'),
    ("takes a public question that the owner did not accept", QUESTIONS,
     "for i, r in asked.items() if held.get(i) != r])", "for i, r in asked.items() if False])"),
    ("takes an answer that was changed after it was accepted", QUESTIONS,
     "*(e for errors in public.unsound(own, snap, graph).values() for e in errors)])", "])"),
    ("takes any backend", MODEL, "    if s.backend not in llm.LOCAL:", "    if False:"),
    ("takes records of another state", RUN, "if key != self.key:", "if False:"),
    ("takes changes that are in no commit", RUN, 'if git("status", "--porcelain"):', 'if git("status", "--porcelain") is None:'),
    ("lets any words into a result", RUN, "if value not in _WORDS and not form.fullmatch(value):", "if False:"),
    ("lets the model and the program take what they want", MODEL,
     "if self.memory + (own := own_bytes()) > BYTES_MAX:", "if (own := own_bytes()) < 0:"),
    ("goes on when the machine is short of memory", MODEL, "if short and self._short:", "if False:"),
    ("asks the questions of both parts", RUN, "items = [it for it in m.items if it.split == part]", "items = list(m.items)"),
    # those of the second look
    ("28 November 2025 itself is taken", QUESTIONS, "if first <= it.as_of <= last])", "if first < it.as_of <= last])"),
    ("21 December 2026 itself is taken", QUESTIONS, "if first <= it.as_of <= last])", "if first <= it.as_of < last])"),
    ("exactly half of the questions is too few", COMPARE, "if 2 * answered[side] < len(chosen)]",
     "if 2 * answered[side] <= len(chosen)]"),
    ("the exact interval goes by questions, not groups", COMPARE, "b = 1 - 0.025 ** (1 / len(sizes))",
     "b = 1 - 0.025 ** (1 / n)"),
    ("word for word in a rule for another kind of firm helps", COUNT,
     "                     if _concerns(d, item) for spot in places(sentence, d))",
     "                     for spot in places(sentence, d))"),
    ("the count beside takes one of unknown status for wrong", COUNT, "if o and word is None]",
     'if o and word != "applied"]'),
    ("one place with an open question is enough", COUNT,
     "        return (all(any(self._doubts.about(p.para_id, item.as_of, item.entity) for p in",
     "        return (any(any(self._doubts.about(p.para_id, item.as_of, item.entity) for p in"),
    ("the sentence gives plain's citations for ours", REPORT, "cited one on {cited['ours']}.",
     "cited one on {cited['plain']}."),
    ("what the server holds is asked through a proxy", MODEL,
     'return httpx.get(f"{self.url}/api/{what}", timeout=30, trust_env=False).json()',
     'return httpx.get(f"{self.url}/api/{what}", timeout=30).json()'),
    ("taking the model out of memory goes through a proxy", MODEL, "timeout=60, trust_env=False,", "timeout=60,"),
    ("a line of unknown status in a quote is passed over", COUNT,
     'if p.kind == "heading" or why is None:', 'if p.kind == "heading" or why in (None, "status_unknown"):'),
    # those of the last changes
    ("a joined not is not heard", WORDS, "_SAYS_NOT.search(_apart(text))", "_SAYS_NOT.search(text.lower())"),
    ("wasn't replaced is heard as replaced", WORDS, "or _SAYS_SO.search(text):", "or _SAYS_SO.search(_apart(text)):"),
    ("31-Dec-2023 is not read", WORDS, r"-({_MONTH})-(?=\d{{4}})", r"-({_MONTH})-(?=\d{{9}})"),
    ("31st day of December 2023 is not read", WORDS, "day of (?={_MONTH})", "days of (?={_MONTH})"),
    ("2023/12/31 is not read", WORDS, r"\b(\d{4})/(\d\d?)/(\d\d?)(?!\d)", r"\b(\d{4})/(\d\d?)//(\d\d?)(?!\d)"),
    ("2023/12/31 is read with its day for the month", WORDS, "{int(m[2]):02}-{int(m[3]):02}", "{int(m[3]):02}-{int(m[2]):02}"),
    ("nearly lets the marked trap off", COUNT, "marked=p.para_id == trap)))", "marked=False)))"),
    ("nearly lets nothing off if the question has a trap", COUNT, "marked=p.para_id == trap)))", "marked=trap is not None)))"),
    ("word for word does not let the marked trap off in a longer quote", COUNT,
     "word.append(_better(self.elsewhere(item, page.doc.text[a:b]), itself))",
     "word.append(_better(None if p.para_id == trap else self.elsewhere(item, page.doc.text[a:b]), itself))"),
    ("the count of marked traps takes in claims that are right", COUNT, "if item.trap_source and o and nearly is None",
     "if item.trap_source and nearly is None"),
    ("the count of marked traps takes in all that are wrong", COUNT, "by.says_the_same(unmarked, c)[1] is not None]", "True]"),
    ("the counts of the two sides are exchanged", REPORT, 'plain, ours, n = main["plain"], main["ours"], main["n"]',
     'ours, plain, n = main["plain"], main["ours"], main["n"]'),
    ("says that ours cannot although it did", REPORT, "{ours or 'none, and by construction it cannot'}.",
     "{'none, and by construction it cannot'}."),
    ("the silent answers count as answers", COMPARE, '"answered": len(silent) - sum(silent)}', '"answered": len(silent)}'),
    ("silence is counted on questions that both got wrong too", COMPARE, "if one and not two]", "if one]"),
    ("silence is counted of the side that did so", COMPARE, "refused[other], strict=True)", "refused[side], strict=True)"),
    ("nothing is said if the other side answered none", REPORT, 'if (got := main["alone"][side])["n"]]',
     'if (got := main["alone"][side])["answered"]]'),
    ("silence is said for one side only", REPORT, 'for side, other in (("plain", "ours"), ("ours", "plain"))',
     'for side, other in (("plain", "ours"),)'),
    ("the message leaves out that the last export is replaced", QUESTIONS, "`inforce gold export --replace`", "`inforce gold export`"),
    ("no difference reads like one", REPORT, '("No difference is shown. With', '("A difference is shown. With'),
    # those of the third look: 1, the marked trap
    ("only the letters let the marked trap off", COUNT, "(x.words == says.words if marked else near(says, x))",
     "(not marked and near(says, x))"),
    ("the same words in any order let the marked trap off", COUNT, "(x.words == says.words if marked else near(says, x))",
     "(sorted(map(str, x.words)) == sorted(map(str, says.words)) if marked else near(says, x))"),
    ("a near rule of unknown status sets the marked trap apart", COUNT,
     "nearly.append(_better(word[-1], self.nearly(item, c.doc_id, a, b, marked=p.para_id == trap)))",
     "nearly.append(_better(word[-1], self.nearly(item, c.doc_id, a, b, marked=p.para_id == trap)\n"
     '                                          or {"unknown": "unknown"}.get(self.nearly(item, c.doc_id, a, b))))'),
    ("a footnote mark in the old rule is a word of it", COUNT, "says = said(page.bare(start, end))",
     "says = said(page.doc.text[start:end])"),
    ("a footnote mark in the rule in force is a word of it", COUNT, "says = said(_bare(p)[start - p.start : end - p.start])",
     "says = said(doc.text[start:end])"),
    # 2, of which questions a side answered fewer than half
    ("fewer than half of them again", REPORT, "answered fewer than half of all these questions.", "answered fewer than half of them."),
    # 3, the product's own lists: the reviewer's five and two more, and the rule that names them
    ("the product learns a unit", "inforce/pipeline/answer.py", "|rupees|paise|", "|rupees|paise|crowns?|villages?|"),
    ("the product reads a month less", "inforce/pipeline/router.py", "|sept?(?:ember)?|", "|sep(?:tember)?|"),
    ("the product ends no sentence at a semicolon", "inforce/pipeline/limits.py", '_SENTENCE = re.compile(r"(?<=[.;])',
     '_SENTENCE = re.compile(r"(?<=[.])'),
    ("the product takes b: for the number of a rule too", "inforce/graph/outline.py", "[ivxl]+|[a-z]|[IVXL]+|[A-Z])[.)](?=",
     "[ivxl]+|[a-z]|[IVXL]+|[A-Z])[.):](?="),
    ("the product takes 4.1 for the number of a rule only with a full stop", "inforce/graph/outline.py",
     r'(?=\s*\.))\s*\.?(?=\s|\(|$)")', r'(?=\s*\.))\s*\.(?=\s|\(|$)")'),
    ("the end of the product's long pattern for dates changes", "inforce/pipeline/router.py", '(?P=sep)(?P<y5>{_YEAR})",',
     '(?P=sep)(?P<y5>{_YEAR})?",'),
    ("only a flag of the product's pattern for dates changes", "inforce/pipeline/router.py",
     '(?P=sep)(?P<y5>{_YEAR})",\n    re.IGNORECASE)', '(?P=sep)(?P<y5>{_YEAR})",\n    re.ASCII)'),
    ("the rule does not say where the ends of sentences come from", "docs/evaluation.md",
     "the ends of sentences in\n  `inforce/pipeline/limits.py`", "the ends of sentences in\n  another file"),
    # 4, two lines of a quote
    ("of two lines of a quote the first that did not apply or is not known decides", COUNT,
     "return next((r for r in each if r in DID_NOT_APPLY), next(filter(None, each), None))",
     "return next(filter(None, each), None)"),
    ("of two lines of a quote the one of unknown status decides", COUNT,
     "return next((r for r in each if r in DID_NOT_APPLY), next(filter(None, each), None))",
     "return next((r for r in each if r not in (None, *DID_NOT_APPLY)), next(filter(None, each), None))"),
    ("a short line of unknown status counts as one that is gone", COUNT,
     'itself = "unknown" if why == "status_unknown" else None', "itself = None"),
    ("a line that is gone counts as one of unknown status", COUNT,
     'itself = "unknown" if why == "status_unknown" else None', 'itself = "unknown"'),
]


def check() -> int:
    bad = [(what, n) for what, path, old, _ in FAULTS if (n := Path(path).read_text(encoding="utf-8").count(old)) != 1]
    print(len(FAULTS), "faults", *bad, sep="\n")
    return len(bad)


def main() -> int:
    if sys.argv[1] == "check":
        return check()
    part, parts, only = int(sys.argv[1]), int(sys.argv[2]), "".join(sys.argv[3:])
    tests = [f"tests/measure/test_{x}.py" for x in ("words", "count", "rule")] if only else ["tests/measure"]
    missed = 0
    for n, (what, path, old, new) in enumerate(f for f in FAULTS if f[1].endswith(only)):
        if n % parts != part:
            continue
        file = Path(path)
        text = file.read_text(encoding="utf-8")
        assert text.count(old) == 1, f"{what}: {text.count(old)} places in {path}"
        file.write_text(text.replace(old, new), encoding="utf-8")
        try:
            got = subprocess.run(["uv", "run", "pytest", "-q", "--maxfail=3", "-p", "no:cacheprovider", *tests],
                                 capture_output=True, text=True, check=False, timeout=1200)
        finally:
            file.write_text(text, encoding="utf-8")
        failed = re.findall(r"^(?:FAILED|ERROR) (\S+)", got.stdout, re.MULTILINE)
        names = sorted({re.sub(r"\[.*", "", f.split("/")[-1]) for f in failed})
        missed += not failed
        print(f"## {n + 1}. {what}: {len(failed)} fail", *names[:6], sep="\n   ", flush=True)
    return min(missed, 1)


if __name__ == "__main__":
    raise SystemExit(main())
