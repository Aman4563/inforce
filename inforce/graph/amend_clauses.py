"""What one clause of an amendment does, read from its own words.

``read_clause(sentence)`` gives a ``Reading``, or None if the sentence amends nothing:

- ``paragraphs``: it names the paragraphs it changes. ``effect`` is ``deleted`` or ``replaced``
  only if the clause takes the whole of each ("Paragraphs 26, 27 and 89 to 97 shall be
  deleted", "For paragraph 32, the following shall be substituted"). Anything else that touches
  a paragraph is ``amended``: a sub-paragraph deleted, a proviso added, a word replaced;
- ``addition`` (``paragraphs`` are the new ones, if it gives their numbers): only new text is added ("Paragraph 27A shall be inserted", "a new chapter shall
  be inserted"), so nothing that is held stops holding;
- ``heading``: only a heading is reworded;
- ``unclear``: it changes something, and which paragraph is not said in a way known here
  ("Part D of the Chapter VI shall be deleted"). It is never guessed.

A sentence may hold two clauses, "a proviso shall be inserted in paragraph 5 and paragraph 6 shall
be deleted": ``clauses_of`` splits it, so that each keeps its own effect.

A deletion is certain only if every other clause of its page has one of the forms in ``CLAUSES``, and
none changes the same paragraph (``known_clause``, ``conflict``; inforce.graph.amendments).

A paragraph named only as a place ("after paragraph 60") is not changed by what follows it. A
number list may hold ranges; which paragraphs a range covers is for the reader of the amended
document to say, by the numbers it holds.
"""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13255&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13370&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13493&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13501&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13539&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13540&Mode=0

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise
from typing import Literal

from inforce.graph.amend_lines import compiled, entries, titled, words
from inforce.models import Paragraph

Effect = Literal["replaced", "deleted", "amended"]
Kind = Literal["paragraphs", "addition", "heading", "unclear"]


@dataclass(frozen=True)
class Part:
    """One entry of a number list: "26", "89 to 97" (``last``), or "7(8)" (``sub``: less than the
    paragraph; ``path``: which part, ("8",), if the clause names it by its number)."""

    first: str
    last: str | None = None
    sub: bool = False
    path: tuple[str, ...] = ()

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
    left_over: bool = False  # it has words that no known form of such a clause has
    known: bool = False  # the whole of it, to the last word, is a form of a held page

    def effect_on(self, number: str) -> Effect | None:
        """What it does to the paragraph ``number``, or None if it does not name it."""
        found = [p for p in self.parts if p.covers(number)]
        if not found:
            return None
        return self.effect if any(not p.sub for p in found) else "amended"

    def items_of(self, number: str) -> list[tuple[str, ...]]:
        """The sub-paragraphs of ``number`` that go as a whole: ("7",) for "7(7) shall be
        deleted". Empty if the clause changes them in part, or takes all of the paragraph."""
        if self.effect == "amended":
            return []
        return [p.path for p in self.parts if p.path and p.last is None and p.covers(number)]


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

_VERBS = ("deleted|omitted|withdrawn|substituted|replaced|revised|inserted|added|included|amended|"
          "modified|renumbered|renamed")
_VERB = re.compile(
    rf"\b(?:shall|will|may|is|are|stands?|be)\s+(?:(?:be|being|stand|also|hereby|been)\s+)*"
    rf"(?:(?:{_VERBS})\b(?:\s+and\s+(?:{_VERBS})\b)?|read(?=\s+as\b))"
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
# a clause's own number: "(1)", "4(2).", "iii)", "(a)". A word there ("(HFCs)") may set a limit.
_LABEL = r"(?:\d{1,3}[A-Za-z]?|[A-Za-z]|[ivxl]{1,5}|[IVXL]{1,5})"
_MARKER = re.compile(rf"\s*(?:\({_LABEL}\)|\d{{1,2}}\(\d{{1,2}}\)\.?|{_LABEL}[.)])\s*")
_QUOTED = re.compile(r"(?<!\w)(['\"])(?:(?!\1).)*\1(?!\w)")
# In the patterns below, no repeated group may match one text in two ways: after a mismatch each
# way is tried, and their number doubles with each repeat.

# "the heading of sub-section A.8.1 of Chapter II", and no other thing
_HEADED = (r"(?:sub-?\s?)?(?:section|chapter|part|annex(?:ure)?)\s*-?\s*[A-Z]{0,4}(?:\.?\d+(?:\.\d+)*)?[A-Z]?"
           r"(?:\s*\([a-z0-9]{1,4}\))?")
_HEADING = re.compile(
    rf"(?:in\s+chapter[^,]*,\s*)?(?:the\s+)?heading\s+of\s+(?:the\s+)?{_HEADED}"
    rf"(?:\s+of\s+(?:the\s+)?{_HEADED})?\s*(?:on\s*)?,?", re.IGNORECASE)
_LONGEST_HEADING = 200  # characters; a real one with its number is far shorter. A longer one is not read, and warns
_AFTER_HEADING = re.compile(  # its new wording, quoted (and so blank here) or to follow
    r"(?:\s|[,;:.\-]|\b(?:as|by|with|to|read|the|following|under|below|follows|namely|and)\b)*",
    re.IGNORECASE)
# 13493: "In Chapter III on '...', the Section I shall stand modified as 'Responsibilities of ...'":
# its title, and all of it. In other words, or if what is quoted is not a title, it may be the rule.
_RETITLED = re.compile(
    r"\W*(?:\w{1,5}[.)]\s*)?in\s+chapter\s+\w+\s+on\s+'[^']*',\s*the\s+section\s+[A-Z0-9.]+\s+shall"
    r"\s+stand\s+modified\s+as\s+'(?-i:[A-Z]\w*(?:\s(?:[A-Z]\w*|of|the|and|on|in|for|to))*)'[\s.;,]*(?:and)?\s*",
    re.IGNORECASE)
# How a clause that only adds text begins, and how it ends after "inserted"; each number list is
# written as "#". Anything else ("in place of Section A") may take something away.
_ADDS = re.compile(
    r"\W*(?:(?:further,|insertion\s+of)\s+)?(?:(?:after|before|in)\s+(?:the\s+)?(?:existing\s+|said\s+)*(?:#|\(\w+\)"
    r"|(?:sub-?\s?)?section|chapter|annex|part\b|under\s|directions|reserve\s+bank)|an?\s|new\s|(?:the\s+)?following\b|#)",
    re.IGNORECASE)
_ADDED = re.compile(
    r"[\s,]*+(?:(?:after|before|to|in)\s+(?:the\s+)?(?:#(?:\s+of\s+the\s+directions)?"
    r"|(?:(?:sub-?\s?)?section|chapter|annex|part)\s+[A-Z0-9.-]+(?:\s+-\s+Prudential Norms applicable to all NBFCs)?))?"
    r"(?:[\s,:;.\-]|\bas\s+(?:under|below|given\s+below|follows|#)|\bnamely\b)*(?:\band\s*)?", re.IGNORECASE)
_EXCEPT_NOTES = re.compile(r"\(\s*except\s+(?:the\s+)?notes?\s*\)", re.IGNORECASE)

# The subject of a clause that takes whole paragraphs, each number list written as "#".
# Only words known here may stand before a list: a chapter by its number, and sections by
# letter ("B", "A.10 Advertising, Marketing and Sales"), joined to the paragraphs by "and",
# "including" or brackets. "Sub-section (3) of paragraph 156" is a part of the paragraph.
_CHAPTER = r"chapter\s*-?\s*(?:[IVXLC]+|\d+)[A-Z]?"
_SUB = r"(?:sub-?\s?)?sections?\s+(?-i:[A-Z]A?(?:\.?\d+(?:\.\d+)*[A-Z]?)?)"
_DOTTED = r"(?-i:[A-Z]\.?\d+(?:\.\d+)*[A-Z]?)"
# The titles of the sections and chapters that a held page names beside a paragraph list. A title
# may say anything ("Upper Layer Companies Only"), so any other one leaves words over.
TITLES = (  # 13494, 13493, 13673, 13672, 13255, 13540
    "Advertising, Marketing and Sales", "Code of Conduct for DSAs/DMAs", "Fair Practices Code",
    "Guidelines for engaging Recovery Agents", "Institutional Framework", "Preliminary", "Responsible Lending Conduct",
    "Responsibilities of Recovery Agents of the NBFC",
    "Chapter III - Guidelines Applicable to NBFC - Middle Layer")
_TITLE = "(?:" + "|".join(re.escape(x).replace(r"\ ", r"\s+") for x in TITLES) + ")"
_SECTION = rf"(?:(?:the\s+)?(?:existing\s+)?{_SUB}|{_DOTTED})(?![\w.])(?:\s+{_TITLE}(?!\w)|\s+on\b)?"
_SECTIONS = rf"{_SECTION}(?:\s*(?:,\s*(?:and\s+)?|and\s+){_SECTION})*"
# one or more sections, then the list: "(paragraphs 150 to 154)", "and paragraph 170"
_PIECES = (rf"(?:{_SECTIONS}\s*(?:\(\s*(?:the\s+)?|(?:,\s*(?:and|including)?|and|including)\s*(?:the\s+)?)"
           r"#\s*\)?|\(?#\)?)")
_MORE_PIECES = rf"(?:the\s+)?{_PIECES}"
_WHOLE = re.compile(
    rf"(?:further,?\s+)?(?:in\s+(?:the\s+)?{_CHAPTER}\s*(?:on)?\s*,?\s*)?(?:for\s+)?(?:the\s+)?"
    rf"(?:existing\s+)?"
    rf"{_PIECES}(?:\s*(?:,\s*)?(?:and|including|,)\s*{_MORE_PIECES})*"
    r"\s*(?:thereunder)?\s*(?:of\s+(?:the|these)\s+(?:said\s+)?(?:master\s+)?directions?)?"
    r"\s*(?:\bin\b(?:\s+(?:the\s+)?chapter\s*-?\s*[IVX\d]*[A-Z]?)?)?\s*,?\s*"
    r"(?:the\s+following(?:\s+para(?:graph)?s?)?\s*)?", re.IGNORECASE)
# 10422, 13255 and 13493, where less than a paragraph of the Directions goes
_OTHER_SUBJECTS = re.compile(
    r"#\s+of\s+(?:annex\s+\w+\s+to|chapter\s+\w+\s+of)\s+the\s+directions|in\s+#,\s*the\s+#", re.IGNORECASE)
_CONTEXT = re.compile(
    rf"(?:in\s+(?:the\s+)?para(?:graph)?\s+(?P<a>{_ITEM})(?:\s+of\s+the\s+(?:Master\s+)?Directions?)?\s*[,:-]?"
    rf"|amendments?\s+(?:of|to|in)\s+para(?:graph)?\s+(?P<b>{_ITEM})\s*[-:\u2013]?)\s*",
    re.IGNORECASE)


# The clauses beside a deletion on the held pages, each a whole clause after its page number, in the
# notation of inforce.graph.amend_lines; <list> is a list of paragraphs or sub-paragraphs with its
# noun. On a page that takes a whole paragraph away, any other clause may say for whom it goes.
CLAUSES = """
13493  In <list>, the <list> shall be deleted
13493  A new paragraph shall be inserted after <list>, namely
13493  In <list>, the following (definition|definitions) shall be inserted after <list>, namely
13493  In Chapter II on 'Institutional Framework', the <list> shall stand modified as 'Code of Conduct
       for Recovery Agents'
13493  In Chapter III on 'Responsible Lending Conduct', the Section I shall stand modified as
       'Responsibilities of Recovery Agents of the NBFC'
13493  After Chapter III on 'Responsible Lending Conduct', a new chapter shall be inserted as under
13493  In Annexures, the following Annexure shall be inserted after Annex II, namely
13672  [Further,] the following section and paragraphs shall be inserted after <list>, namely
13755  <list> shall be inserted as below
13501  Sub-para <item> shall be substituted by the following, namely
13501  the existing sub-para <item> in the Master Direction, which defines Debtor Company, shall be
       renumbered as (1A)
13501  after sub-para <item>, the following (sub-para|sub-paras) shall be inserted, namely
13424  <list> shall be inserted as under
1173   A new paragraph shall be inserted after <list>, as under
883    After <list>, a new <list> shall be inserted as follows, namely
13407  After <list>, new <list> shall be inserted as under
13312  The following paragraphs shall be inserted after <list>
13541  After <list>, the following proviso shall be inserted, namely
13561  In <list>, an Explanation shall be added as under
10286  After <list> of the said Directions the following para shall be inserted
13187  A new <list> shall be inserted after <list> of the said Directions as follows, namely
13539  In <list>, sub-paragraph <item> shall be deleted
13539  Heading of sub-section (A.8.1|A.8.2.3) of Chapter II shall be substituted as under, namely
13539  In <list>, the word "parametric" shall be substituted by the word "prescribed"
13539  After <list>, a new sub-section shall be inserted as under, namely
13236  In <list>, the following "Explanation" is being inserted after sub-paragraph <item>
13245  The following shall be inserted as a proviso to <list> of the Directions
13407  In <list>, the following explanation shall be added after the definition
13540  After sub-paragraph <item> of <list> in 'Chapter I - Preliminary' of the Directions, the following
       proviso shall be inserted
13540  After <list> in 'Chapter IV - Guidelines Applicable to NBFC - Upper Layer', the following note
       shall be inserted
13540  In <list> in 'Chapter IV - Guidelines Applicable to NBFC - Upper Layer', the first proviso shall
       be amended as under
13540  In the table under <list> in 'Chapter IV - Guidelines Applicable to NBFC - Upper Layer', the
       limits for group of connected counterparties for NBFC (IFC) shall stand amended to 45 per cent
13255  <list> of Chapter I 'Preliminary' of the Directions shall be deleted
13255  A proviso shall be inserted in <list>, as under
13255  In <list>, the following sub-sub paras shall be inserted as definitions
13255  The Sub-paragraph <item> shall be modified by adding 'and rules framed therein' at the end
13255  The sub paragraph <item> shall stand deleted
13255  Heading of Section A shall be renamed as 'Lending to Related Parties'
13255  The following new sub-sections and new <list> shall be inserted after <list>, as given below
13370  Heading of subsection A1, shall be renamed as "Opening of branch in India"
13370  In <list>, the words "(except CIC & HFC)" shall be inserted after the words "However, the NBFC"
13370  In <list>, the words "(including CICs and HFCs)" shall stand deleted
13370  In <list>, the words "RBI may advise the CIC to wind up the establishment" shall be substituted
       with the words "the approvals given for the purpose shall be reviewed / recalled"
# an item of a list of Directions, under "in the following Directions shall be replaced by"
13407  <title>, under [second proviso to] <list> [and the proviso to <list>] [and]
"""
_KNOWN = re.compile("|".join(compiled(x) for _, _, x in entries(CLAUSES)))


def parts_of(numbers: str) -> tuple[Part, ...]:
    """The entries of a number list, "26, 27 and 89 to 97"."""
    out: list[Part] = []
    for m in _ENTRY.finditer(numbers):
        whole = re.match(r"[\d.]+[A-Za-z]{0,2}", m["item"])[0].upper()  # type: ignore[index]
        path = tuple(re.findall(r"\(([0-9A-Za-z]{1,6})\)", m["item"]))
        joins = (m["sep"] or "").strip().lower() in ("to", "through", "-", "\u2013")
        if joins and out and out[-1].last is None:
            out[-1] = Part(out[-1].first, whole, out[-1].sub or bool(path))
        else:
            out.append(Part(whole, None, bool(path), path))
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
# "deleted for NBFC-UL", "deleted other than its proviso", "deleted from April 1, 2028". A last
# "and" is where ``clauses_of`` cut the sentence.
_WHOLE_AFTER = re.compile(
    r"(?:\s*(?:,\s*)?(?:and\s+)?(?:(?:shall\s+)?(?:be\s+)?(?:deleted|omitted|substituted|replaced)"
    r"|(?:(?:by|with)\s*)?the\s+following(?:\s+(?:new\s+)?paragraphs?)?"
    r"|(?:by|with)\s+(?:a\s+)?new\s+(?:sub-?\s?)?sections?(?:\s+and\s+paragraphs?"
    r"(?:\s+\d+\s*(?:to|-)\s*\d+)?)?"
    r"|as\s+(?:under|below|follows)|namely|given\s+below))*[\s:;,.\-]*(?:\band\s*)?", re.IGNORECASE)
_READ_ANEW = re.compile(r"\brevised$", re.IGNORECASE)  # new text only if "as under" follows
_NEXT = re.compile(r"(?:[,;]\s*)?\b(?:and|while|whereas)\b|;")


def _hidden(text: str) -> str:
    """``text`` with what it quotes blanked out, every other character in its place."""
    return _QUOTED.sub(lambda m: " " * len(m[0]), text)


def clauses_of(sentence: str) -> list[tuple[int, int]]:
    """``[start, end)`` of each clause of ``sentence``: a new one begins at an "and" after a verb if
    a paragraph and a verb of its own follow. If words are left over in one, none is certain."""
    text = _hidden(sentence)
    verbs = list(_VERB.finditer(text))
    if len(verbs) < 2:
        return [(0, len(sentence))]
    cuts = [0]
    for one, two in pairwise(verbs):
        cut = _NEXT.search(text, one.end(), two.start())
        if cut is not None and _PARAS.search(text, cut.end(), two.start()) and _PARAS.search(
                text, cuts[-1], cut.start()):
            cuts.append(cut.end())
    return list(zip(cuts, [*cuts[1:], len(sentence)], strict=True))


# Every clause of a page is compared with every other, so what each says is kept. A Reading is frozen.
@lru_cache(maxsize=4096)
def read_clause(sentence: str, context: str | None = None) -> Reading | None:
    """See the module docstring. ``context`` is the paragraph an earlier line has set."""
    sentence = " ".join(sentence.split())  # a long run of spaces is slow to match
    reading = _read(sentence, context)
    if reading is None or reading.known:
        return reading
    return dataclasses.replace(reading, known=known_clause(sentence))


def _read(sentence: str, context: str | None) -> Reading | None:
    m = _MARKER.match(sentence)
    body = sentence[m.end():] if m else sentence
    text = _QUOTED.sub(" ", body)
    verb = _VERB.search(text)
    if verb is None or not _THING.search(text):
        return None
    notes_stay = _EXCEPT_NOTES.search(text) is not None
    text = _EXCEPT_NOTES.sub("", text)
    verb = _VERB.search(text)
    assert verb is not None
    subject, what = text[: verb.start()], verb[0].lower()
    removes = re.search(r"delet|omit|withdraw", what) is not None
    renews = re.search(r"substit|replac|\bread\b", what) is not None or (
        _READ_ANEW.search(what) is not None
        and re.match(r"\s*(?:,\s*)?(?:as\s+(?:under|below|follows)|to\s+read)", text[verb.end():])
        is not None)
    placed: list[Part] = []
    within: list[Part] = []
    named: list[Part] = []
    for n in _PARAS.finditer(text):
        parts = [dataclasses.replace(p, sub=p.sub or bool(n["under"])) for p in parts_of(n["list"])]
        before = text[: n.start()]
        (placed if _PLACE.search(before) else within if _WITHIN.search(before) else named
         ).extend(parts)

    if re.search(r"insert|added|includ", what) and not (removes or renews):
        adds = _ADDS.match(_PARAS.sub("#", subject)) and _ADDED.fullmatch(
            _PARAS.sub("#", text[verb.end():]))
        left_over = not adds and not known_clause(sentence)
        new = Reading("addition", tuple(named)) if adds else Reading("unclear", left_over=True)
        if within:
            return Reading("paragraphs", tuple(within), left_over=left_over)
        if any(p.sub for p in named):
            return Reading("paragraphs", tuple(p for p in named if p.sub), left_over=left_over)
        if named:
            return new
        piece = _PIECE.search(text) is not None
        if placed:
            if piece or any(p.sub for p in placed):
                return Reading("paragraphs", tuple(Part(p.first, p.last, True) for p in placed),
                               left_over=left_over)
            return new
        if piece:
            return dataclasses.replace(_in_context(context), left_over=left_over)
        return new

    if not removes and (_RETITLED.fullmatch(sentence) or (
            len(subject) <= _LONGEST_HEADING and _HEADING.fullmatch(subject.strip()) and _AFTER_HEADING.fullmatch(text[verb.end():]))):
        return Reading("heading")
    touched = tuple(within + named)
    if not touched:
        return _in_context(context) if _PIECE.search(text) else Reading("unclear")
    bare = _PARAS.sub("#", subject)
    after = text[verb.end() :]
    cut = removes and not after.strip()  # no full stop: more may be lost
    strange = _strange_quote(body, renews)
    whole = (_WHOLE.fullmatch(bare.strip()) and _WHOLE_AFTER.fullmatch(after) and not cut
             and not _PIECE.search(bare)
             and (removes or renews) and not strange)
    if not whole:
        known = _PIECE.search(bare) or "read" in what or not (removes or renews) or (
            not strange and (_WHOLE.fullmatch(bare.strip()) or _OTHER_SUBJECTS.fullmatch(bare.strip()))
            and (_WHOLE_AFTER.fullmatch(after) or re.fullmatch(r"\s*by\s*:\s*", after)))
        return Reading("paragraphs", tuple(Part(p.first, p.last, True) for p in touched),
                       left_over=not known)
    effect: Effect = "replaced" if renews else "deleted"
    return Reading("paragraphs", touched, effect, notes_stay, known=True)


def _strange_quote(body: str, renews: bool) -> bool:
    """True if a clause that takes a whole paragraph quotes anything but a title of ``TITLES``
    before its verb, or new text after "as follows:"."""
    verb = _VERB.search(_hidden(body))
    for m in _QUOTED.finditer(body):
        if verb is not None and m.start() > verb.start():
            if not (renews and re.search(r"[:\-]\s*$", body[: m.start()])):
                return True
        elif re.fullmatch(_TITLE, m[0][1:-1].strip(), re.IGNORECASE) is None:
            return True
    return False


@lru_cache(maxsize=4096)
def known_clause(sentence: str) -> bool:
    """True if the whole of ``sentence`` is one of ``CLAUSES``, but for its own number."""
    sentence = " ".join(sentence.split())
    m = _MARKER.match(sentence)
    text = re.sub(r"\s*,?\s+and\s*$", "", sentence[m.end():] if m else sentence)
    return _KNOWN.fullmatch(words(titled(_PARAS.sub(" <list> ", text)))) is not None


def conflict(one: str, two: str) -> bool:
    """True if the clause ``one`` takes a paragraph, or an item of one, away and ``two`` says
    anything else of it. The place where a clause of a known form adds text is not such a word."""
    a, b = read_clause(one), read_clause(two)
    if a is None or a.effect == "amended" or (b is not None and b.effect == a.effect):
        return False
    text = _hidden(two)
    for m in _PARAS.finditer(text):
        if b is not None and b.known and b.kind == "addition" and _PLACE.search(text[: m.start()]):
            continue
        if any(_overlap(x, y) for x in a.parts for y in parts_of(m["list"])):
            return True
    return False


def _overlap(one: Part, two: Part) -> bool:
    ends = [number_key(x) for p in (one, two) for x in (p.first, p.last or p.first)]
    if None in ends:
        return True  # a number of no known shape
    if ends[1] < ends[2] or ends[3] < ends[0]:  # type: ignore[operator]
        return False
    n = min(len(one.path), len(two.path))
    return one.path[:n] == two.path[:n]


def _in_context(context: str | None) -> Reading:
    if context is None:
        return Reading("unclear")
    return Reading("paragraphs", (Part(context, None, True),))


def only_adds(quote: str) -> bool:
    """True if the clause ``quote`` only adds text or rewords a heading, so that every paragraph
    held still holds."""
    reading = read_clause(quote)
    return reading is not None and reading.kind in ("addition", "heading")


def paragraphs_named(quote: str) -> str | None:
    """"paragraph 23(5)", or "paragraphs 5 and 7 to 9": what the clause ``quote`` names."""
    names = list(dict.fromkeys(m["list"] for m in _PARAS.finditer(_hidden(quote))))
    if not names:
        return None
    many = len(names) > 1 or len(parts_of(names[0])) > 1 or parts_of(names[0])[0].last is not None
    return ("paragraphs " if many else "paragraph ") + ", ".join(names)


def annex_named(quote: str) -> str | None:
    """The annex that the clause ``quote`` changes: "Following shall be added to Annex I:"."""
    if read_clause(quote) is None:
        return None
    m = re.search(r"(?<!after )(?<!before )\bannex(?:ure)?\s*-?\s*((?-i:[IVXLC]+|\d+|[A-Z]))\b",
                  _hidden(quote), re.IGNORECASE)
    return f"Annex {m[1]}" if m else None


def leading_number(p: Paragraph) -> str | None:
    """The paragraph's own number, also of new text an amendment quotes: '"98. The NBFC'."""
    m = re.match(r"[\"'\s]*(\d{1,3}(?:\.\d{1,3})*[A-Z]{0,2})\.(?!\d)", p.text)
    return p.number or (m[1] if m else None)
