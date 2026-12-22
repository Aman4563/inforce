"""What one clause of an amendment does, read from its own words.

``read_clause(sentence)`` gives a ``Reading``, or None if the sentence amends nothing:

- ``paragraphs``: it names the paragraphs it changes. ``effect`` is ``deleted`` or ``replaced``
  only if the clause takes the whole of each ("Paragraphs 26, 27 and 89 to 97 shall be
  deleted", "For paragraph 32, the following shall be substituted"). Anything else that touches
  a paragraph is ``amended``: a sub-paragraph deleted, a proviso added, a word replaced;
- ``addition``: only new text is added ("Paragraph 27A shall be inserted", "a new chapter shall
  be inserted"), so nothing that is held stops holding;
- ``heading``: only a heading is reworded;
- ``unclear``: it changes something, and which paragraph is not said in a way known here
  ("Part D of the Chapter VI shall be deleted"). It is never guessed.

A paragraph named only as a place ("after paragraph 60") is not changed by what follows it. A
number list may hold ranges; which paragraphs a range covers is for the reader of the amended
document to say, by the numbers it holds.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from inforce.models import Paragraph

Effect = Literal["replaced", "deleted", "amended"]
Kind = Literal["paragraphs", "addition", "heading", "unclear"]


@dataclass(frozen=True)
class Part:
    """One entry of a number list: "26", "89 to 97" (``last``), or "7(8)" (``sub``)."""

    first: str
    last: str | None = None
    sub: bool = False

    def covers(self, number: str) -> bool:
        n, a = number_key(number), number_key(self.first)
        if self.last is None:
            return n is not None and n == a
        b = number_key(self.last)
        return None not in (n, a, b) and a <= n <= b  # type: ignore[operator]


@dataclass(frozen=True)
class Reading:
    kind: Kind
    parts: tuple[Part, ...] = ()
    effect: Effect = "amended"
    notes_stay: bool = False  # "(except Notes)": the notes after the paragraphs still hold

    def effect_on(self, number: str) -> Effect | None:
        """What it does to the paragraph ``number``, or None if it does not name it."""
        found = [p for p in self.parts if p.covers(number)]
        if not found:
            return None
        return self.effect if any(not p.sub for p in found) else "amended"


def number_key(number: str) -> tuple | None:
    """A paragraph number as something that sorts: 9 < 9A < 9B < 10, 101Z < 101ZA."""
    m = re.fullmatch(r"(\d{1,3}(?:\.\d{1,3})*)([A-Z]{0,2})", number.upper())
    if m is None:
        return None
    return tuple(int(x) for x in m[1].split(".")), len(m[2]), m[2]


_ITEM = r"\d{1,3}(?:\.\d{1,3})*[A-Z]{0,2}(?![\w])(?:\s?\([0-9A-Za-z]{1,6}\))*"
_SEP = r"\s*(?:,\s*and\b|,|\band\b|&|\bor\b|\bto\b|\bthrough\b|-|\u2013)\s*"
_PARAS = re.compile(
    rf"\b(?P<under>sub-?\s?)?para(?:graph)?s?\s+(?P<list>{_ITEM}(?:{_SEP}{_ITEM})*)", re.IGNORECASE)
_ENTRY = re.compile(rf"(?P<sep>{_SEP})?(?P<item>{_ITEM})", re.IGNORECASE)

_VERBS = ("deleted|omitted|substituted|replaced|inserted|added|included|amended|modified|"
          "renumbered|renamed")
_VERB = re.compile(
    rf"\b(?:shall|is|are|stands?)\s+(?:(?:be|being|stand|also|hereby|been)\s+)*(?:{_VERBS})\b"
    rf"(?:\s+and\s+(?:{_VERBS})\b)?"
    r"|\bshall\s+(?:modify|amend)\s+(?=(?:the\s+)?(?:sub-?\s?)?para)", re.IGNORECASE)
# "These Amendment Directions shall modify the paragraph 23(5) as below": statement and clause
ACTIVE = re.compile(
    r"\bshall\s+(?:modify|amend)\s+(?:the\s+)?(?:sub-?\s?)?para", re.IGNORECASE)
# What can be amended: without one of these words the sentence is about something else.
_THING = re.compile(
    r"\bpara|\bsub-?\s?(?:para|section|clause)|\bsections?\b|\bchapters?\b|\bannex|\bpart\b"
    r"|\bexplanations?\b|\bprovisos?\b|\bwords?\b|\bfollowing\b|\bheading\b|\bclauses?\b"
    r"|\bdefinitions?\b|\btable\b|\bnotes?\b|\bsentence\b|\bpoint\b|\bterm\b|\bsub-?heading\b",
    re.IGNORECASE)
_PIECE = re.compile(  # what is less than a paragraph
    r"\bsub-?\s?para|\bsub-?\s?clause|\bclauses?\b|\bexplanations?\b|\bprovisos?\b|\bwords?\b"
    r"|\bdefinitions?\b|\bnotes?\b|\bsentence\b|\bpoint\b|\bterm\b|\bitems?\b|\brows?\b"
    r"|\bsr\.?\s*no|\btable\b", re.IGNORECASE)
_PLACE = re.compile(r"\b(?:after|before|below|above)\s+(?:the\s+)?(?:existing\s+|said\s+)*$",
                    re.IGNORECASE)
_WITHIN = re.compile(r"\b(?:in|to|of|under|at)\s+(?:the\s+)?(?:existing\s+|said\s+)*$",
                     re.IGNORECASE)
_MARKER = re.compile(r"\s*(?:\(\w{1,5}\)|\d{1,2}\(\d{1,2}\)\.?|\w{1,5}[.)])\s*")
_QUOTED = re.compile(r"(?<!\w)(['\"])(?:(?!\1).)*\1(?!\w)")
_HEADING = re.compile(
    r"^(?:in\s+chapter[^,]*,\s*)?(?:the\s+)?(?:heading\s+of\b.*"
    r"|(?:sub-?\s?)?section\s+[A-Z0-9.]+\s*)$", re.IGNORECASE)
_EXCEPT_NOTES = re.compile(r"\(\s*except\s+(?:the\s+)?notes?\s*\)", re.IGNORECASE)
_LIMIT = re.compile(
    r"\b(?:except|only|extent|other\s+than|unless|if|where|when|respect|applicable|insofar)\b"
    r"|\bfor\s+(?:(?:an?|the|all|any|other|such)\s+)*(?:NBFC|HFC|CIC|IDF|IFC|MFI|SPD|AA|P2P"
    r"|(?:primary\s+)?dealer|(?:non-?)?banking|bank|compan|entit|firm|deposit|housing"
    r"|(?:base|middle|upper|top)\s+layer)", re.IGNORECASE)

# The subject of a clause that takes whole paragraphs, each number list written as "#".
_SECTIONS = (r"(?:(?:the\s+)?(?:existing\s+)?(?:sub-?\s?)?sections?\s|[A-Z]\.\d+(?:\.\d+)*[A-Z]?\s)"
             r"[^#]*?")
_PIECES = rf"(?:{_SECTIONS})?\(?#\)?"
_WHOLE = re.compile(
    rf"(?:further,?\s+)?(?:in\s+(?:the\s+)?chapter[^#]*?,\s*)?(?:for\s+)?(?:the\s+)?(?:existing\s+)?"
    rf"{_PIECES}(?:\s*,?\s*(?:and|including|,)\s*(?:the\s+)?{_PIECES})*"
    r"\s*(?:thereunder)?\s*(?:of\s+(?:the|these)\s+(?:said\s+)?(?:master\s+)?directions?)?"
    r"\s*(?:\bin\b(?:\s+(?:the\s+)?chapter\s*-?\s*[IVX\d]*[A-Z]?)?)?\s*,?\s*"
    r"(?:the\s+following(?:\s+paragraphs?)?\s*)?", re.IGNORECASE)
_CONTEXT = re.compile(
    rf"(?:in\s+(?:the\s+)?para(?:graph)?\s+(?P<a>{_ITEM})(?:\s+of\s+the\b[^,.:]*)?\s*[,:-]?"
    rf"|amendments?\s+(?:of|to|in)\s+para(?:graph)?\s+(?P<b>{_ITEM})\s*[-:\u2013]?)\s*",
    re.IGNORECASE)


def parts_of(numbers: str) -> tuple[Part, ...]:
    """The entries of a number list, "26, 27 and 89 to 97"."""
    out: list[Part] = []
    for m in _ENTRY.finditer(numbers):
        whole = re.match(r"[\d.]+[A-Za-z]{0,2}", m["item"])[0].upper()  # type: ignore[index]
        sub = "(" in m["item"]
        joins = (m["sep"] or "").strip().lower() in ("to", "through", "-", "\u2013")
        if joins and out and out[-1].last is None:
            out[-1] = Part(out[-1].first, whole, out[-1].sub or sub)
        else:
            out.append(Part(whole, None, sub))
    return tuple(out)


def named_parts(text: str) -> tuple[Part, ...]:
    """Every paragraph ``text`` names, ranges included."""
    return tuple(p for m in _PARAS.finditer(text) for p in parts_of(m["list"]))


def context_of(text: str) -> str | None:
    """The paragraph a line such as "(i) In paragraph 4 of the Master Direction," sets for the
    clauses under it."""
    body = text[_MARKER.match(text).end():] if _MARKER.match(text) else text  # type: ignore[union-attr]
    m = _CONTEXT.fullmatch(body)
    return parts_of(m["a"] or m["b"])[0].first if m else None


# All that may follow the verb if the whole paragraph goes. Any other words may set a limit:
# "deleted for NBFC-UL", "deleted other than its proviso", "deleted from April 1, 2028".
_WHOLE_AFTER = re.compile(
    r"(?:\s*,?\s*(?:and\s+)?(?:(?:shall\s+)?(?:be\s+)?(?:deleted|omitted|substituted|replaced)"
    r"|(?:by|with)?\s*the\s+following(?:\s+(?:new\s+)?paragraphs?)?"
    r"|(?:by|with)\s+(?:a\s+)?new\s+(?:sub-?\s?)?sections?(?:\s+and\s+paragraphs?"
    r"(?:\s+\d+\s*(?:to|-)\s*\d+)?)?"
    r"|as\s+(?:under|below|follows)|namely|given\s+below))*[\s:;,.\-]*", re.IGNORECASE)


def read_clause(sentence: str, context: str | None = None) -> Reading | None:
    """See the module docstring. ``context`` is the paragraph an earlier line has set."""
    m = _MARKER.match(sentence)
    text = _QUOTED.sub(" ", sentence[m.end():] if m else sentence)
    verb = _VERB.search(text)
    if verb is None or not _THING.search(text):
        return None
    notes_stay = _EXCEPT_NOTES.search(text) is not None
    text = _EXCEPT_NOTES.sub("", text)
    verb = _VERB.search(text)
    assert verb is not None
    subject, what = text[: verb.start()], verb[0].lower()
    placed: list[Part] = []
    within: list[Part] = []
    named: list[Part] = []
    for n in _PARAS.finditer(text):
        parts = [Part(p.first, p.last, p.sub or bool(n["under"])) for p in parts_of(n["list"])]
        before = text[: n.start()]
        (placed if _PLACE.search(before) else within if _WITHIN.search(before) else named
         ).extend(parts)

    if re.search(r"insert|added|includ", what) and not re.search(r"delet|omit|substit|replac", what):
        if within:
            return Reading("paragraphs", tuple(within))
        if any(p.sub for p in named):
            return Reading("paragraphs", tuple(p for p in named if p.sub))
        if named:
            return Reading("addition")
        piece = _PIECE.search(text) is not None
        if placed:
            if piece or any(p.sub for p in placed):
                return Reading("paragraphs", tuple(Part(p.first, p.last, True) for p in placed))
            return Reading("addition")
        if piece:
            return _in_context(context)
        return Reading("addition")

    if _HEADING.match(subject.strip()) and not re.search(r"delet|omit", what):
        return Reading("heading")
    touched = tuple(within + named)
    if not touched:
        return _in_context(context) if _PIECE.search(text) else Reading("unclear")
    bare = _PARAS.sub("#", subject)
    after = text[verb.end() :]
    cut = re.search(r"delet|omit", what) and not after.strip()  # no full stop: more may be lost
    whole = (_WHOLE.fullmatch(bare.strip()) and _WHOLE_AFTER.fullmatch(after) and not cut
             and not _PIECE.search(bare)
             and not _LIMIT.search(text) and re.search(r"delet|omit|substit|replac", what))
    if not whole:
        return Reading("paragraphs", tuple(Part(p.first, p.last, True) for p in touched))
    effect: Effect = "replaced" if re.search(r"substit|replac", what) else "deleted"
    return Reading("paragraphs", touched, effect, notes_stay)


def _in_context(context: str | None) -> Reading:
    if context is None:
        return Reading("unclear")
    return Reading("paragraphs", (Part(context, None, True),))


def only_adds(quote: str) -> bool:
    """True if the clause ``quote`` only adds text or rewords a heading, so that every paragraph
    held still holds."""
    reading = read_clause(quote)
    return reading is not None and reading.kind in ("addition", "heading")


def leading_number(p: Paragraph) -> str | None:
    """The paragraph's own number, also of new text an amendment quotes: '"98. The NBFC'."""
    m = re.match(r"[\"'\s]*(\d{1,3}(?:\.\d{1,3})*[A-Z]{0,2})\.(?!\d)", p.text)
    return p.number or (m[1] if m else None)
