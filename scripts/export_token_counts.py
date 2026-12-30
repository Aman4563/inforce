"""Makes ``inforce/pipeline/prompt_tokens.txt``: how many tokens the browser's answer model counts for
the words and signs of the collection, so that a prompt can be measured without its tokenizer.

    uv run python scripts/export_token_counts.py path/to/tokenizer.json

The tokenizer is that of the role ``llm_main`` in models.lock.json; it is not installed with the
project. Needs the local collection. Its words are listed one by one in the order of the alphabet,
with the commonest words of the tokenizer's own vocabulary, for questions. A word that is only ever
written with a capital letter could be a name, so it is left out, unless it is an abbreviation or
one of ``CAPITALISED``, which a language model picked and nobody has confirmed.

The script stops if the bound is ever below the true count: over every paragraph of the collection,
the shared cases and random strings. It also fills in the counts of tests/shared/token_cases.json,
and says how far the bound is off.
"""

from __future__ import annotations

import json
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from tokenizers import Tokenizer

from inforce import llm
from inforce.pipeline import prompt_tokens as pt
from inforce.store import SNAPSHOT_DIR, read_snapshot

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "tests" / "shared" / "token_cases.json"
CAPITALISED = """
Aadhaar Acuite Adjudicating Agartala Ahmedabad Aizawl Andaman Andhra Appendix April Asian Assam
August Bangalore Belapur Bench Bengaluru Bharat Bhopal Bhubaneswar Bihar Bombay Brickwork Chandigarh
Chennai Chhattisgarh Chief Circle Council Dear December Dehradun Delhi DigiLocker English February
Friday Gangtok Goa Governments Gujarat Guwahati Haryana Himachal Hindi Hindu Hyderabad Imphal India
Indian Indians Interpretations Jaipur Jammu January Jharkhand July June Kanpur Karnataka Kashmir
Kerala Kochi Kolkata Ladakh Lakshadweep Ltd Lucknow Madam Maharashtra Manipur March Marg Meghalaya
Metals Minerals Mizoram Monday Mumbai Nadu Nagaland Nagpur Nationalisation Navi Negotiable Nicobar
North Northern November October Odisha Ombudsman Orissa Panaji Parade Patna Pradesh Programming
Puducherry Punjab Pvt Raipur Rajasthan Ranchi Repos Rs SARFAESI Saturday September Shillong Shimla
Sikkim Southern Srinagar Subtotal Sunday Supreme Swiss Tamil Teller Telangana Territory
Thiruvananthapuram Thursday TReDS Tribunal Tripura Tuesday Union Uttar Uttarakhand Vista Voice
Wednesday Western
"""
# the words of the prompt that prompts/answer.md does not hold
OF_THE_PROMPT = ("rbi md nt sc id status notes rest maybe under without opens in force "
                 "not yet effective added or changed later Question Date asked about Kind of firm "
                 "stated JSON ITEMS END")
COMMON = 20_000  # the vocabulary is in the order in which it was learned, commonest first
FEWEST_SEEN = 3  # of a piece that is listed besides the words


def _escaped(value: object) -> str:
    body = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return body.replace("<", "\\u003c").replace(">", "\\u003e")


def _words(texts: dict[str, list[str]], vocabulary: dict[str, int]) -> set[str]:
    seen: defaultdict[str, set[str]] = defaultdict(set)
    for doc_id, lines in texts.items():
        for line in lines:
            for word in re.findall(r"[A-Za-z]{2,}", re.sub(r"\S*(?:@|://|www\.)\S*", " ", line)):
                seen[word].add(doc_id)
    lower = {w for w in seen if w.islower()}
    kept = {w for w, docs in seen.items() if w.lower() in lower or (
        re.fullmatch(r"[A-Z]{2,5}s?", w) and len(docs) > 1)}
    prompt = (ROOT / "prompts" / "answer.md").read_text(encoding="utf-8") + llm.UNTRUSTED_NOTICE
    return kept | (set(CAPITALISED.split()) & seen.keys()) | set(
        re.findall(r"[A-Za-z]{2,}", f"{prompt} {OF_THE_PROMPT}")) | {
        t[1:] for t, i in vocabulary.items() if i < COMMON and re.fullmatch("\u0120[a-z]{2,}", t)}


def _sample_prompt() -> str:
    """Invented passages in the form of the prompt, for its own signs."""
    item = {"id": "rbi:md:1#0001", "notes": ["The wording is \"new\"."], "status": "in force",
            "opens": "5. A lender shall not:\n(1) keep:",
            "text": "5. A lender keeps a book:\n(1) one;\n(a) two.\n(b) three", "rest": "rbi:md:1/0002",
            "rest_maybe": "rbi:md:1/0003", "without": ["rbi:md:1/0004", "rbi:md:1/0005"],
            "under_maybe": [{"id": "rbi:md:1/0010", "text": "6. (1) It is not needed."}, "rbi:md:1/0011",
                            {"id": "rbi:md:1#0002", "begins": "(2) A lender:"}],
            "without_maybe": ["rbi:md:1/0012"],
            "under": [
                {"id": "rbi:md:1/0006", "opens": "Except:", "text": "(a) one, and\n(b) two."},
                {"id": "rbi:md:1/0007", "notes": ["n."], "text": "Provided (that)."},
                "rbi:md:1/0008", {"id": "rbi:md:1#0003", "begins": "Note - The fee is"},
                {"id": "rbi:md:1#0003", "begins": "Provided that:"}]}
    plain = {"id": "rbi:md:1#0002", "status": "in force", "text": "6. (A) fee."}
    last = {**plain, "under": [{"id": "rbi:md:1/0009", "text": "Note;"}]}
    asked = (ROOT / "prompts" / "answer.md").read_text(encoding="utf-8").strip() + (
        '\n\nQuestion: "When?"\nDate asked about: 2026-12-25\nKind of firm: nbfc')
    return "\n\n".join(f"{asked}\n\n{llm.untrusted_block(items)}"
                       for items in ([item, plain], [plain, item], [plain, last], [plain]))


def main() -> None:
    path = Path(sys.argv[1])
    tok = Tokenizer.from_file(str(path))
    data = json.loads(path.read_text(encoding="utf-8"))
    split = data["pre_tokenizer"]["pretokenizers"][0]["pattern"]["Regex"]
    if split != pt.PATTERN or data["normalizer"] != {"type": "NFC"}:
        sys.exit("this tokenizer splits a text in another way than prompt_tokens.py")

    def true(text: str) -> int:
        return len(tok.encode(text, add_special_tokens=False).ids)

    texts = {d.doc_id: [p.text for p in d.paragraphs] for d in read_snapshot(SNAPSHOT_DIR).docs}
    words = {}
    for w in sorted(_words(texts, tok.get_vocab())):
        behind_sign = max(true(w), true("n" + w) - 1, true("\\n" + w) - 2,
                          *(true(c + w) - len(c.encode("utf-8")) for c in pt.SIGNS))
        words[w] = true(" " + w), true(w), max(behind_sign, 0)
    lines = [f"{w} {''.join(_digit(n) for n in counts)}" for w, counts in words.items()]
    pt.TABLE.write_text("\n".join((HEAD, *lines)) + "\n", encoding="utf-8")
    pt._table.cache_clear()
    pt._at_most.cache_clear()

    shown = [_escaped({"id": f"{doc_id}#0001", "text": "\n".join(block)})
             for doc_id, paras in texts.items()
             for block in (paras[i : i + 4] for i in range(0, len(paras), 4))]
    seen = Counter(p for t in [*shown, *[_sample_prompt()] * FEWEST_SEEN]
                   for p, _ in pt._split(pt._normalize(t)))
    letters = "abcdefghijklmnopqrstuvwxyz"
    ascii_signs = [c for c in map(chr, range(33, 127)) if not c.isalnum()]
    extra = {f"{s}{c}" for c in letters + letters.upper() for s in ("n", "\\n", *ascii_signs)}
    extra |= {f"{last}{closed}{end}" for last in ("", *".;:,)]*'", '\\"', '.\\"') for end in ("", "\n")
              for closed in ('"}', '"},', '"}]', '"}],', '"}]}', '"}]},', '"}]}]', '",', '"],', '"]}', '"]},')}
    extra |= {f"{space}{a}{b}{end}" for a in ascii_signs for b in ("", *ascii_signs)
              for space in ("", " ") for end in ("", "\n", *(["\n\n"] if not b else []))}
    pieces = {}
    for p in sorted({p for p, n in seen.items() if n >= FEWEST_SEEN} | extra):
        word = "".join(c for c in p if c.isalpha())
        if (len(word) < 3 or word in words or word[0] == "n" and word[1:] in words) and (
                pt._at_most(p) > true(p)):
            pieces[p] = true(p)
    lines += [f"{json.dumps(p, ensure_ascii=False)} {n}" for p, n in pieces.items()]
    pt.TABLE.write_text("\n".join((HEAD, *lines)) + "\n", encoding="utf-8")
    pt._table.cache_clear()
    pt._at_most.cache_clear()

    cases = json.loads(CASES.read_text(encoding="utf-8"))
    for case in [*cases["ordinary"], *cases["unusual"]]:
        case["tokens"] = true(case["text"])
    CASES.write_text(json.dumps(cases, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    rnd = random.Random(20261225)
    signs = "".join(pt.SIGNS)
    alphabets = (letters, letters + letters.upper(), signs, letters + signs + " \n",
                 letters + "0123456789 .,\n", "".join(chr(rnd.randrange(32, 0x3000)) for _ in range(400)),
                 "ऋणक\u093c\u0301é½²ⅣⅦ 🙂 \t\r\n'sStTdD\"\\n", " \x7f\x80\u02fea.")
    made = ["".join(rnd.choice(a) for _ in range(rnd.randrange(1, 60))) for a in alphabets
            for _ in range(20_000)]
    known = [w for w in words]
    made += ["".join(rnd.choice(("", " ", "-", "\\n", "n", "(", '"', "'", "\u2019")) + rnd.choice(known)
                     for _ in range(rnd.randrange(1, 12))) for _ in range(100_000)]
    checked = [*shown, _sample_prompt(), *made, *(c["text"] for k in ("ordinary", "unusual") for c in cases[k])]
    for text in checked:
        if pt.tokens_at_most(text) < true(text):
            sys.exit(f"counted too few: {text!r}")
    ratio = sorted(pt.tokens_at_most(t) / true(t) for t in shown)
    n = len(ratio)
    print(f"{len(words)} words, {len(pieces)} other pieces, {pt.TABLE.stat().st_size / 1000:.0f} KB; "
          f"never too few over {len(checked)} texts; over the paragraphs of the collection, four at a "
          f"time: {100 * (ratio[n // 2] - 1):.1f}% too many (median), 95% within "
          f"{100 * (ratio[int(0.95 * n)] - 1):.1f}%, most {100 * (ratio[-1] - 1):.1f}%")


def _digit(n: int) -> str:
    return "0123456789abcdefghijklmnopqrstuvwxyz"[n]


HEAD = ("# How many tokens the browser's answer model counts: for a word behind a space, alone, and at\n"
        "# most behind a sign, less the sign's own bytes; then for other pieces, as JSON.\n"
        "# Made by scripts/export_token_counts.py.")


if __name__ == "__main__":
    main()
