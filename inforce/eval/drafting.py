"""Draft gold questions from a list of chosen passages.

Passages drawn at random gave questions nobody would ask, so ``config/gold_sources.json`` lists
passages chosen by reading: each entry names a passage by its paragraph id and says, in our own
words, what to ask about it. The model words the question and reads the answer off the passage.
The list holds ids and topics only, never text from the pages.

- ``load`` turns the list into ``Source`` records and checks every entry against the snapshot
  first: the passage is held, can be quoted, and has the status its type needs on the date asked
  about. No model is called while an entry is wrong. One whose rule has an open question on that
  date, or of which it is not known if it applied (``inforce.eval.certain``), is refused and named:
  its question would have no certain answer. The rest of the list goes on without it.
- ``tasks`` writes out the prompts, for a model that is not called from here, and ``answered`` takes
  its answers. That model sees the passages and the prompt and nothing else of this project, so its
  questions cannot be shaped to suit our own search.
- ``draft`` asks a model on this machine instead, one source at a time, and hands over each answer as
  soon as it arrives. Answers are cached by ``inforce.llm``, so a run that was stopped goes on.
- ``problems`` is the check in code that every draft has to pass, whoever wrote it: the question
  stands alone and does not hold its own answer, and every figure in the answer can be read off the
  passages. ``inforce.eval.gold`` checks that both are in the model's own words.
- An answer may take the place of an earlier draft (``instead_of`` and ``why``), or turn it down
  (``skip``). It goes through the same checks, and ``provenance.changes`` says who changed what, why,
  and what it was before.

A model is given the whole rule around a passage (``inforce.eval.passages``), and an exception that
stands elsewhere where the list names it. An answer has to state one listed under ``also``, and the
item cites it. The question is worded so that one listed under ``beside`` cannot apply: it is shown
with the draft to whoever judges it, and not cited.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from inforce import llm
from inforce.eval import gold, handover
from inforce.eval.candidates import (
    CANDIDATES_PATH,
    Candidate,
    _entity_of,
    _generator,
    _provenance,
    _status,
    add_candidates,
    cand_id,
    code_precheck,
    draft_of,
    refuse_hosted,
)
from inforce.eval.certain import Doubts
from inforce.eval.files import Record, read_records, update
from inforce.eval.gold import Citation, make_id
from inforce.eval.passages import surroundings, table_header

if TYPE_CHECKING:
    from inforce.graph.status import Graph
    from inforce.models import Doc, Paragraph
    from inforce.store import Snapshot

_ROOT = Path(__file__).resolve().parents[2]
SOURCES_PATH = _ROOT / "config" / "gold_sources.json"
LOG_PATH = Path("data/gold/drafts.jsonl")  # every draft, with what is wrong with it
PROMPT = _ROOT / "prompts" / "gold_draft.md"
# d2: in one's own words; d3: a passage may be skipped; d4: the whole rule, and what limits it elsewhere
TASK, VERSION = "gold_draft", "d4"
# A third more than the set holds, so that the owner can turn some down.
DRAFTS = {t: n + n // 3 for t, n in gold.QUOTAS.items()}
SKIPPED = "skipped"

# In the order in which a passage wanted by two types is given out: the types with the fewest
# passages to choose from come first.
TYPES = ("trap", "in_force_temporal", "unanswerable", "table_lookup", "multi_hop", "single_fact")



def _form(*keys: str) -> dict[str, Any]:
    return {"type": "object", "properties": {k: {"type": "string"} for k in keys},
            "required": list(keys)}


SCHEMA = {"anyOf": [_form("question", "answer"), _form("skip")]}
QUESTION_ONLY = {"anyOf": [_form("question"), _form("skip")]}


class BadSources(ValueError):
    """The list of passages does not fit the snapshot; the message names every entry that is wrong."""


@dataclass(frozen=True)
class Source:
    """One question to draft: what the model is given, and what the finished item will cite."""

    ref: str  # stable, made from the entry itself
    type: str
    about: str
    who: tuple[str, ...]  # names for the company or person the rule binds; the question needs one
    as_of: date
    entity: str | None
    citations: tuple[Citation, ...]
    trap_source: Citation | None
    given: dict[str, Any]
    shown: str  # what an answer's figures may be read off: the passages, not the rest of the rule
    law: str | None = None
    cell: str | None = None  # table_lookup: the value asked for
    row: tuple[float, ...] = ()  # table_lookup: the figures that say which row and column it is
    needs: tuple[str, ...] = ()  # what the answer must hold, where its figures alone cannot tell
    beside: tuple[str, ...] = ()  # exceptions that the question leaves out, by paragraph id

    @property
    def id(self) -> str:
        """What a model is given to tell the items apart. It names no document, since a model may
        copy it into its question. It is made from all that the model is given, so that an answer to
        an older prompt, or to a passage as it was before, is not taken for an answer to this."""
        given = llm.canonical_json([VERSION, self.ref, self.given])
        return hashlib.sha1(given.encode()).hexdigest()[:8]


# ------------------------------------------------------------------ the list


_REF = re.compile(r"^(?P<para>[^\[\]]+/\d+)(?:\[(?P<start>\d+):(?P<end>\d+)\])?$")


def _flat(text: str) -> str:
    return " ".join(text.split())


def _long_date(d: date) -> str:
    return f"{d.day} {d:%B} {d.year}"


def _find(ref: Any, docs: dict[str, Doc]) -> tuple[Doc, Paragraph, str]:
    """The document, paragraph and quote that ``md:12957/0289[0:114]`` names. LookupError if not."""
    m = _REF.match(ref) if isinstance(ref, str) else None
    if m is None:
        raise LookupError(f"{ref!r} is not a paragraph id")
    pid = f"rbi:{m['para']}"
    doc = docs.get(pid.rsplit("/", 1)[0])
    p = next((p for p in doc.paragraphs if p.para_id == pid), None) if doc is not None else None
    if doc is None or p is None:
        raise LookupError(f"{pid} is not held")
    return doc, p, p.text[int(m["start"]) : int(m["end"])] if m["start"] else p.text


def _texts(value: Any) -> Iterator[str]:
    """Every piece of text in a passage as it is shown, names of columns included."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            if k not in ("document", "section"):
                yield from _texts(k) if k not in _FIELDS else ()
                yield from _texts(v)
    elif isinstance(value, list):
        for v in value:
            yield from _texts(v)


_FIELDS = {"before", "passage", "row"}


def _source(type: str, e: dict[str, Any], as_of: date, docs: dict[str, Doc], snap: Snapshot,
            graph: Graph, doubts: Doubts, wrong: Callable[[str], None],
            refuse: Callable[[str], None]) -> Source:
    day = date.fromisoformat(e["on"]) if "on" in e else as_of
    who = tuple(x.strip() for x in e["who"].split("/")) if e.get("who") else ()
    given: dict[str, Any] = {"topic": e["about"]}
    if who:
        given["who"] = who[0] + (f" ({who[1]})" if len(who) > 1 else "")
    if type == "unanswerable":
        doc, p, quote = _find(e["near"], docs)
        if e["law"].split(",")[0].lower() not in _flat(p.text).lower():
            wrong(f"{e['near']} does not name the {e['law']}")
        if gold.copied(outside(e["law"]), snap):
            wrong(f"the {e['law']} cannot be named: its name alone has {gold.COPIED_WORDS} words")
        given |= {"law": e["law"], "near": _flat(quote)}
        return Source(f"{type} {e['near']}", type, e["about"], who, day, _entity_of(snap, doc.doc_id),
                      (), None, given, "", law=e["law"])

    rule, also, beside = e["rule"], e.get("also", []), e.get("beside", [])
    cited, limits, seen = ([_find(r, docs) for r in refs] for refs in (rule, also, beside))
    for (doc, p, quote), ref in zip([*cited, *limits, *seen], [*rule, *also, *beside], strict=True):
        if ref not in beside and not gold.quote_ok(quote, doc):
            wrong(f"{ref} cannot be quoted: it is too long, or its text stands in two places")
        audience = _entity_of(snap, doc.doc_id)
        if ref not in beside and (why := doubts.about(p.para_id, day, audience)):
            refuse(f"{ref} on {day}: {why}")
        elif _status(graph, p.para_id, day, audience) != "in_force":
            wrong(f"{ref} was not in force on {day}")
    parts = [surroundings(*c) for c in cited]
    citations = tuple(Citation(doc.doc_id, quote) for doc, _, quote in [*cited, *limits])
    ref = f"{type} {' + '.join(rule)}"
    if limits or seen:
        given["limits"] = [_flat(quote) for _, _, quote in [*limits, *seen]]
    trap = cell = None
    row: set[float] = set()
    if type == "multi_hop":
        if len(cited) != 2:
            wrong("two passages are needed")
        given["passages"] = parts
    else:
        if len(cited) != 1:
            wrong("one passage is needed")
        given |= parts[0]
    doc, p, quote = cited[0]
    if type == "in_force_temporal":
        given["date"] = _long_date(day)
        ref += f" @{day}"
    if type == "table_lookup":
        header = table_header(doc, p)
        if header is None:
            wrong("the row has no header row that names its columns")
        else:
            names, n = list(given["row"]), e["column"]
            cell, given["asked"] = _flat(p.cells[n]), names[n]
            # The first cell that is not a serial number names the row. Headings that differ in
            # their figures alone ("By March 31, 2025") have to be told apart as well.
            label = next((c for i, c in enumerate(p.cells) if i != n and re.search(r"[A-Za-z]{2}", c)), "")
            twins = [values(x) for i, x in enumerate(names) if i != n and _words(x) == _words(names[n])]
            row = values(label) | (values(names[n]) - set.intersection(*twins) if twins else set())
            ref += f" #{n}"
    if type == "trap":
        odoc, op, oquote = _find(e["old"], docs)
        trap = Citation(odoc.doc_id, oquote)
        given["old_passage"] = _flat(oquote)
        ref = f"{type} {e['old']} > {e['rule'][0]}"
        if not gold.quote_ok(oquote, odoc):
            wrong(f"{e['old']} cannot be quoted: it is too long, or its text stands in two places")
        audience = _entity_of(snap, doc.doc_id)
        if why := doubts.about(op.para_id, day, audience):
            refuse(f"{e['old']} on {day}: {why}")
        elif _status(graph, op.para_id, day, audience) == "in_force":
            wrong(f"{e['old']} was still in force on {day}")
        if not (_changed(quote, oquote) or e.get("needs")):
            wrong("the new rule has no figure that the old one lacks")
    for how, refs in (("also", also), ("beside", beside)):
        if refs:
            ref += f" {how} {' + '.join(refs)}"
    shown = [surroundings(*c, whole=False) for c in cited] + [q for _, _, q in limits]
    return Source(ref, type, e["about"], who, day, _entity_of(snap, doc.doc_id), citations, trap,
                  given, " ".join(_texts(shown)), cell=cell, row=tuple(sorted(row)),
                  needs=tuple(e.get("needs", ())), beside=tuple(p.para_id for _, p, _ in seen))


def load(snap: Snapshot, graph: Graph, path: str | Path = SOURCES_PATH,
         on_refused: Callable[[str], None] | None = None) -> list[Source]:
    """The sources in ``path``, each checked against the snapshot. ``BadSources`` names every entry
    that is wrong. ``on_refused`` gets the place in the list, such as "in_force_temporal 6", of each
    that is left out because something about its rule is open on its day, and what that is. Without
    ``on_refused`` it is wrong like the others, so that nobody gets a shorter list unawares."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    docs, doubts = {d.doc_id: d for d in snap.docs}, Doubts(snap, graph)
    as_of = date.fromisoformat(data["as_of"])
    found: list[Source] = []
    bad: list[str] = []
    for type in TYPES:
        for n, e in enumerate(data.get(type, ()), 1):
            def wrong(what: str, at: str = f"{type} {n}") -> None:
                bad.append(f"{at}: {what}")

            open_: list[str] = []
            try:
                source = _source(type, e, as_of, docs, snap, graph, doubts, wrong, open_.append)
            except (LookupError, ValueError) as exc:
                wrong(f"{exc}")
                continue
            if not open_:
                found.append(source)
            elif on_refused is None:
                wrong("; ".join(open_))
            else:
                on_refused(f"{type} {n}: {'; '.join(open_)}")
    refs = [s.ref for s in found]
    bad += [f"{r} is listed twice" for r in sorted({r for r in refs if refs.count(r) > 1})]
    if bad:
        raise BadSources(f"{path}: " + "; ".join(bad))
    return found


def first(sources: Iterable[Source], n: int | None = None) -> list[Source]:
    """The passages to draft from: of each type the ``n`` that the list names first, or as many as
    ``DRAFTS`` says. The rest of the list is there for when too many are turned down."""
    sources = list(sources)
    return [s for t in TYPES
            for s in [s for s in sources if s.type == t][: DRAFTS[t] if n is None else n]]


# ------------------------------------------------------------------ figures


_ONES = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_WORDS = {w: n for n, w in enumerate(_ONES, 1)}
_WORDS |= {w: 10 * n for n, w in enumerate(
    ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"], 2)}
_SCALES = {"thousand": 1e3, "lakh": 1e5, "million": 1e6, "crore": 1e7, "billion": 1e9}
# "One" is a figure in "one month" and not in "one of them".
_COUNTED = {"month", "year", "week", "day", "hour", "quarter", "per", "percent", "time",
            "hundred", *_SCALES}
_TOKEN = re.compile(r"\d[\d,]*(?:\.\d+)?|[a-z]+")


def _below_hundred(tokens: list[str], i: int) -> tuple[float, int]:
    n = _WORDS[tokens[i]]
    if n >= 20 and i + 1 < len(tokens) and tokens[i + 1] in _ONES[:9]:  # "twenty-five"
        return n + _WORDS[tokens[i + 1]], i + 2
    return n, i + 1


def _half(tokens: list[str]) -> int:
    """How many tokens an "and a half" at the start of ``tokens`` takes, or 0."""
    return next((len(h) for h in (["and", "half"], ["and", "a", "half"]) if tokens[: len(h)] == h), 0)


def _number(tokens: list[str], i: int) -> tuple[float | None, int]:
    """The number that starts at token ``i``, in digits or in words, and where it ends."""
    if tokens[i][0].isdigit():
        return float(tokens[i].replace(",", "")), i + 1
    after = tokens[i + 1 : i + 4]
    if tokens[i] == "one" and after and after[0].rstrip("s") not in _COUNTED and not _half(after):
        return None, i
    n = 1.0
    if tokens[i] in _WORDS:
        n, i = _below_hundred(tokens, i)
    elif tokens[i] != "hundred":
        return None, i
    if tokens[i : i + 1] == ["hundred"]:
        n, i = n * 100, i + 1
        if tokens[i : i + 1] == ["and"] and i + 1 < len(tokens) and tokens[i + 1] in _WORDS:
            rest, i = _below_hundred(tokens, i + 1)
            n += rest
    return n, i


def figures(text: str) -> list[tuple[float, float]]:
    """Every figure in ``text`` as (the number written, the number meant): "₹2 lakh" is (2, 200000)
    and "Rs. 2,00,000" is (200000, 200000)."""
    text = re.sub(r"(?<=\d)(?=[a-z])", " ", text.lower())  # "2tenure" is a footnote mark, "5km" a figure
    tokens = _TOKEN.findall(text)
    out = []
    i = 0
    while i < len(tokens):
        n, end = _number(tokens, i)
        if n is None:
            i += 1
            continue
        if half := _half(tokens[end : end + 3]):
            n, end = n + 0.5, end + half
        scale = _SCALES.get(tokens[end].rstrip("s")) if end < len(tokens) else None
        out.append((n, n * scale if scale else n))
        i = end + 1 if scale else end
    return out


def values(text: str) -> set[float]:
    """The figures of ``text`` by what they mean."""
    return {meant for _, meant in figures(text)}


_NUMBERED = re.compile(r"^\W*(?:\d+\[)?\W*(?:\d{1,3}[A-Z]?|[ivxl]+|[a-zA-Z])[.)]+\s+")


def _rule_values(quote: str) -> set[float]:
    """The figures of a rule, without the number it stands under."""
    return values(_NUMBERED.sub("", quote))


def _changed(new: str, old: str) -> set[float]:
    return _rule_values(new) - _rule_values(old)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z]+", text.lower())


def _unread(answer: str, shown: str) -> list[str]:
    """The figures of ``answer`` that ``shown`` does not hold. A bare number matches one written
    with a scale and the other way round, since a table may give "₹ crore" once, in its header."""
    meant = values(shown)
    bare = {n for n, m in figures(shown) if n == m}
    written = {n for n, _ in figures(shown)}
    return [f"{n:g}" for n, m in figures(answer)
            if m not in meant and not (n in bare) and not (n == m and n in written)]


# ------------------------------------------------------------------ the check in code


_ASKS = re.compile(r"\b(?:what|which|who|whom|whose|when|where|how|why)\b", re.IGNORECASE)
_LEANS = re.compile(
    r"\b(?:this|that|these|those|the\s+(?:above|given|following|said|cited|quoted|new|old))\s+"
    r"(?:paragraph|passage|text|section|table|row|clause|document|direction|rule|excerpt|item|"
    r"circular|notification)s?\b"
    r"|\bthe\s+(?:passage|excerpt|row|table|text|paragraph)s?\b"
    r"|\b(?:above|below)[- ]mentioned\b"
    r"|\bas\s+(?:mentioned|stated|given|specified)\s+(?:above|below)\b", re.IGNORECASE)
_FINDS = re.compile(  # "the Master Directions, 2025", "paragraph 42", "RBI/2025-26/339"
    r"\b(?:directions?|circulars?|notifications?),?\s+(?:of\s+|dated\s+)?(?:\w+\s+\d+,\s+)?(?:19|20)\d\d\b"
    r"|\bpara(?:graph)?s?\.?\s*\d|\bRBI/", re.IGNORECASE)
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]


def _names(who: Iterable[str], question: str) -> bool:
    """Whether the question names one of ``who``, in the singular or the plural."""
    text = re.sub(r"[-\s]+", " ", question)
    for name in who:
        stem = re.escape(re.sub(r"[-\s]+", " ", name))
        stem = stem[:-1] + "(?:y|ies)" if stem.endswith("y") else stem
        if re.search(rf"\b{stem}(?:s|es|'s|’s)?\b", text, re.IGNORECASE):
            return True
    return False


def _names_date(d: date, question: str) -> bool:
    day, month = rf"0?{d.day}(?:st|nd|rd|th)?", _MONTHS[d.month - 1]
    forms = (rf"\b{day}\s+(?:of\s+)?{month},?\s+{d.year}\b", rf"\b{month}\s+{day},?\s+{d.year}\b",
             rf"\b{d.isoformat()}\b")
    return any(re.search(f, question, re.IGNORECASE) for f in forms)


def _same_words(answer: str, shown: str) -> float:
    """The share of the answer's longer words that stand in ``shown``."""
    words = re.findall(r"[a-z]{4,}", answer.lower())
    held = set(re.findall(r"[a-z]{4,}", shown.lower()))
    return sum(w in held for w in words) / len(words) if words else 1.0


def problems(s: Source, question: Any, answer: Any) -> list[str]:
    """What is wrong with a draft, as far as code can tell. Empty when the owner should see it."""
    if not isinstance(question, str) or not question.strip():
        return ["no question"]
    if not isinstance(answer, str) or not answer.strip():
        return ["no answer"]
    out = []
    n = len(question.split())
    if not question.strip().endswith("?") or question.count("?") != 1:
        out.append("not one question")
    if not 6 <= n <= 45:
        out.append(f"the question has {n} words")
    if not _ASKS.search(question):
        out.append("it can be answered with yes or no")
    if _LEANS.search(question):
        out.append(f"the question leans on the passage: {_LEANS.search(question)[0]!r}")
    if _FINDS.search(question):
        out.append(f"the question says where the rule stands: {_FINDS.search(question)[0]!r}")
    if s.who and not _names(s.who, question):
        out.append(f"the question does not name the {s.who[0]}")
    asked = values(question)
    if s.type == "in_force_temporal":
        if not _names_date(s.as_of, question):
            out.append(f"the question does not name {_long_date(s.as_of)}")
        asked -= {float(s.as_of.day), float(s.as_of.year)}
    if s.type == "unanswerable":
        return out

    if len(answer.split()) > 45:
        out.append(f"the answer has {len(answer.split())} words")
    if _LEANS.search(answer):
        out.append(f"the answer leans on the passage: {_LEANS.search(answer)[0]!r}")
    if unread := _unread(answer, f"{s.shown} {question}"):
        out.append(f"the answer has a figure that is not shown: {', '.join(unread)}")
    if _same_words(answer, f"{s.shown} {question}") < 0.6:
        out.append("most of the answer's words are not in the passage")
    given = values(answer)
    quotes = [_rule_values(c.quote) for c in s.citations]
    key = set.union(*quotes)
    for need in s.needs:
        if not (values(need) <= given if values(need) else need.lower() in answer.lower()):
            out.append(f"the answer lacks {need!r}")
    if s.type == "table_lookup":
        key = values(s.cell or "")
        if key - given if key else (s.cell or "").lower() not in answer.lower():
            out.append(f"the answer does not give {s.cell!r}")
        if set(s.row) - asked:
            out.append("the question does not say which row it is about: it lacks "
                       + ", ".join(f"{v:g}" for v in sorted(set(s.row) - asked)))
        key -= set(s.row)
    elif s.type == "trap":
        old = _rule_values(s.trap_source.quote) if s.trap_source else set()
        key = set().union(*(values(n) for n in s.needs)) or quotes[0] - old
        if not key & given:
            out.append("the answer lacks the figure that changed")
        if (old - quotes[0]) & given:
            out.append("the answer gives the old figure")
        if (old - quotes[0]) & asked:
            out.append("the question holds the old figure")
    elif s.type == "multi_hop" and not s.needs:
        if not (quotes[0] - quotes[1]) & given or not (quotes[1] - quotes[0]) & given:
            out.append("the answer does not use both passages")
    elif s.type == "in_force_temporal" and not key & given:
        out.append("the answer gives no figure of the rule")
    told = key & given & asked
    if told and (s.type in ("table_lookup", "trap") or told == key & given):
        out.append("the question holds its own answer")
    return out


# ------------------------------------------------------------------ drafting


@dataclass(frozen=True)
class Draft:
    """One model's answer for one source: the candidate it makes, and what is wrong with it."""

    source: Source
    backend: str
    model: str | None
    candidate: Candidate | None
    problems: tuple[str, ...]
    changes: tuple[Record, ...] = ()  # each earlier version, and who changed what and why

    @property
    def skipped(self) -> bool:
        return self.problems[:1] != () and self.problems[0].startswith(SKIPPED)

    def to_dict(self) -> dict[str, Any]:
        c = self.candidate
        out = {"ref": self.source.ref, "type": self.source.type, "backend": self.backend,
               "model": self.model, "version": VERSION, "cand_id": c.cand_id if c else None,
               "question": c.question if c else None, "answer": c.answer if c else None,
               "citations": [x.to_dict() for x in c.citations] if c else [],
               "generator": c.provenance["generator"] if c else None,
               "problems": list(self.problems)}
        return {**out, "changes": list(self.changes)} if self.changes else out


def item(s: Source) -> dict[str, Any]:
    """What a model is given of ``s``: nothing that says where the passage stands or how the
    question will be used."""
    return {"id": s.id, "type": s.type, **s.given}


def render(items: list[dict[str, Any]]) -> str:
    return handover.render(PROMPT, items)


def tasks(sources: Iterable[Source], files: int | None = None) -> list[str]:
    """The prompts for ``sources``, for a model that is not called from here (see ``answered``)."""
    return handover.prompts([item(s) for s in sources], render, files)


def outside(law: str) -> str:
    """The answer to a question that only a law we do not hold could settle."""
    return ("The documents held do not answer this. They point to a text that is not among them: "
            f"{law}.")


def _finish(s: Source, backend: str, r: llm.LLMResult, snap: Snapshot, graph: Graph,
            note: str | None = None) -> Draft:
    if r.output is None:
        return Draft(s, backend, r.model, None, (r.error or "no answer",))
    if isinstance(why := r.output.get("skip"), str) and why.strip():
        return Draft(s, backend, r.model, None, (f"{SKIPPED}: {_flat(why)}",))
    q, a = r.output.get("question"), r.output.get("answer")
    if s.type == "unanswerable":
        a = outside(s.law or "")
    if not (isinstance(q, str) and q.strip() and isinstance(a, str) and a.strip()):
        return Draft(s, backend, r.model, None, tuple(problems(s, q, a)))
    q, a = _flat(q), _flat(a)
    prov = _provenance("llm", f"{s.ref} | topic given to the model: {s.about}",
                       {**_generator(backend, r), **({"note": note} if note else {})})
    if s.beside:
        prov["beside"] = list(s.beside)
    c = Candidate(
        cand_id=cand_id(s.type, q, s.as_of), id=make_id(q), question=q, type=s.type, as_of=s.as_of,
        entity=s.entity, answer=a, citations=list(s.citations), trap_source=s.trap_source,
        provenance=prov)
    wrong = problems(s, q, a) + [f"code check: {e}" for e in code_precheck(c, snap, graph)]
    return Draft(s, backend, r.model, c, tuple(wrong))


def draft(sources: Iterable[Source], backend: str, snap: Snapshot, graph: Graph, *,
          on_draft: Callable[[Draft], None] | None = None, allow_hosted: str | None = None,
          runner: llm.Runner | None = None, config: dict | None = None,
          cache_dir: str | Path = Path("data/cache/llm"),
          run_date: str | None = None) -> list[Draft]:
    """One draft per source from one model, in order. ``on_draft`` gets each as it arrives."""
    refuse_hosted([backend], allow_hosted, runner)
    out: list[Draft] = []
    for s in sources:
        def arrived(r: llm.LLMResult, s: Source = s) -> None:
            d = _finish(s, backend, r, snap, graph)
            out.append(d)
            if on_draft is not None:
                on_draft(d)

        llm.run_batch(TASK, VERSION, [item(s)], render,
                      backend,  # type: ignore[arg-type]
                      cache_dir=Path(cache_dir), runner=runner, config=config, run_date=run_date,
                      schema=QUESTION_ONLY if s.type == "unanswerable" else SCHEMA,
                      on_result=arrived)
    return out


def earlier(path: str | Path) -> dict[str, Record]:
    """The drafts in ``path``, the file of candidates or the log, by their ``cand_id``."""
    return {r["cand_id"]: r for r in read_records(path) if r.get("cand_id")}


def _corrected(d: Draft, a: Record, old: Record, r: llm.LLMResult, note: str | None) -> Draft:
    """``d``, the answer ``a``, with the history of the draft it takes the place of."""
    c, prov = d.candidate, old.get("provenance") or {}
    changed = ["turned down"] if d.skipped else []
    if c is not None:
        now = {"question": c.question, "answer": c.answer,
               "citations": [x.to_dict() for x in c.citations]}
        changed = [k for k, v in now.items() if k in old and v != old[k]]
    was = {k: old.get(k) for k in ("cand_id", "question", "answer", "citations")}
    changes = (*(prov.get("changes") or old.get("changes") or []), {
        "by": r.model, **({"note": note} if note else {}), "date": r.date,
        "why": _flat(a.get("skip") or a["why"]), "changed": changed,
        "was": {**was, "generator": prov.get("generator") or old.get("generator")}})
    if c is not None:
        # what the readers said is gone with the old text; the search was for the question alone
        found = (prov.get("prechecks") or {}).get("found") if c.question == old["question"] else None
        c = dataclasses.replace(c, provenance={
            **c.provenance, "prechecks": {"found": found} if found else {}, "changes": list(changes)})
    return dataclasses.replace(d, candidate=c, changes=changes)


def answered(sources: Iterable[Source], answers: Iterable[Any], model: str, snap: Snapshot,
             graph: Graph, *, on_draft: Callable[[Draft], None] | None = None,
             note: str | None = None, run_date: str | None = None,
             earlier: Mapping[str, Record] | None = None) -> list[Draft]:
    """One draft for each of ``answers``, which ``model`` gave to exported ``tasks``. They go through
    the same checks as the answers of a backend. ``note`` is kept with each and says what else there
    is to say of how it was made. An answer with ``instead_of``, the ``cand_id`` of one of the
    ``earlier`` drafts, corrects that one and has to say ``why``; with ``skip`` it turns it down.
    ``ValueError`` when an answer fits no task, two fit the same one, or a correction names no
    draft, a draft from another passage or no reason: nothing is then taken from the file."""
    by_id, held = {s.id: s for s in sources}, earlier or {}
    said = handover.by_task(answers, by_id.keys())
    for id, a in said.items():
        old, why = a.get("instead_of"), a.get("skip") or a.get("why")
        if old is not None and old not in held:
            raise ValueError(f"the answer to {id} is to replace {old}, which is no draft")
        if old is not None and not (isinstance(why, str) and why.strip()):
            raise ValueError(f"the answer to {id} is to replace {old} and does not say why")
        if old is not None:
            was = _first_cited(held[old].get("ref") or _passage(held[old]))
            if was and was != _first_cited(by_id[id].ref):
                raise ValueError(
                    f"the answer to {id} is to replace {old}, which is a draft from another passage. "
                    "A new question has no instead_of; the old draft is turned down by an answer to "
                    "its own task, or with n in `inforce gold review`")
    out = []
    for id, a in said.items():
        r = llm.given_answer(id, a, model, run_date)
        d = _finish(by_id[id], handover.BACKEND, r, snap, graph, note)
        if "instead_of" in a:
            d = _corrected(d, a, held[a["instead_of"]], r, note)
        out.append(d)
        if on_draft is not None:
            on_draft(d)
    return out


def _passage(record: Record) -> str:
    """The ``Source.ref`` that a draft was made from."""
    return str((record.get("provenance") or {}).get("source_ref")).split(" | topic given", 1)[0]


def _first_cited(ref: Any) -> str | None:
    """The paragraph that a ``Source.ref`` cites first: of a trap, that of the rule in force."""
    words = str(ref).split(" > ")[-1].split()
    return next((m["para"] for w in words if (m := _REF.match(w))), None)


def taken(sources: Iterable[Source], answers: Iterable[Any], drafts: Iterable[Record],
          accepted: Iterable[Record], rejected: Iterable[Record]) -> list[str]:
    """Why some of ``answers`` may not be imported, each with how to go on. What the owner has
    answered or edited stays as it is; no passage gets a second question unless that is said; and a
    correction is made once. An answer that fits no task is left to ``answered``."""
    by_id, out = {s.id: s for s in sources}, []
    waiting, accepted = {draft_of(r): r for r in drafts}, list(accepted)
    owned = {draft_of(r): (how, r["id"]) for how, records in (("rejected", rejected),
                                                              ("accepted", accepted)) for r in records}
    became = {c["was"]["cand_id"]: i for i, r in waiting.items()
              for c in (r.get("provenance") or {}).get("changes") or []}
    for a in answers:
        s = by_id.get(str(a.get("id"))) if isinstance(a, dict) else None
        if s is None:
            continue
        old, first = a.get("instead_of"), None
        if old is None:  # a new question; one from this passage may be there already
            first = next((r for r in [*accepted, *waiting.values()] if _passage(r) == s.ref), None)
        how, id = owned.get(draft_of(first) if first else old, ("", ""))
        now = waiting.get(old) or {}
        if how:
            out.append(f"{id} was {how} by the owner: `inforce gold reopen {id}` takes that answer "
                       "back, and then it can be changed")
        elif first is not None:
            out.append(f"a draft from this passage is waiting already: {first['id']}. An answer that "
                       f"is to take its place has instead_of, {draft_of(first)}, and why")
        elif (now.get("provenance") or {}).get("edited"):
            out.append(f"{now['id']} was edited by the owner, and no file takes its place: in "
                       "`inforce gold review` e edits it again, and n turns it down")
        elif old is not None and not now and old in became:
            out.append(f"{old} was corrected already, and is {became[old]} now")
        elif now and "skip" not in a and (
                a.get("question"), outside(s.law or "") if s.law else a.get("answer"),
                [c.to_dict() for c in s.citations]) == (
                now["question"], now["answer"], now["citations"]):
            out.append(f"{now['id']} says the same already")
    return out


def keep(d: Draft, candidates: str | Path = CANDIDATES_PATH, log: str | Path = LOG_PATH) -> None:
    """Save one draft: every one in ``log``, in place of an older one from the same model, and among
    the ``candidates`` for the owner when nothing is wrong with it. There it takes the place of the
    draft it corrects; one that is turned down is taken out."""
    new = d.to_dict()

    def replace(held: list[Record]) -> list[Record]:
        same = ("ref", "backend", "model")
        return [r for r in held if any(r.get(k) != new[k] for k in same)] + [new]

    update(log, replace)
    old = d.changes[-1]["was"]["cand_id"] if d.changes else None
    if d.candidate is not None and not d.problems and old is None:
        add_candidates([d.candidate], candidates)
    elif old is not None and (d.skipped or not d.problems):
        now = [] if d.candidate is None else [d.candidate.to_dict()]

        def correct(held: list[Record]) -> list[Record]:
            at = next((i for i, r in enumerate(held) if r.get("cand_id") == old), len(held))
            return [*held[:at], *now, *held[at + 1 :]]

        update(candidates, correct)


def settled(log: str | Path = LOG_PATH) -> set[str]:
    """The passages, by ``Source.ref``, that need no more drafting: they have a draft with nothing
    wrong with it, or a model said that they give no good question."""
    return {r["ref"] for r in read_records(log)
            if not r.get("problems") or r["problems"][0].startswith(SKIPPED)}
