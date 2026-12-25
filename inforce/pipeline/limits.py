"""Which lines limit a quoted one: the provisos, notes, explanations and exceptions of its rule, and
rules elsewhere on the page that name it by its number. And which lines only may change it.

A line limits others by its words. It begins as a proviso, note, explanation or exception does, or
it says that something does not apply, is not required or applies only to some. An item that begins
with "Unless" or "Except" speaks of itself only. So does one that says in brackets what does not
apply, or in a later sentence, unless the sentence points back ("the above provisions").

**Whose exception it is** shows in what comes after it, not in the line itself:

- In front of the next item of a list it belongs to the item before that one, with all that stands
  under it. In front of a heading inside the rule it belongs to the part under the last heading.
- Where the rule ends, it belongs to all of the rule: behind a whole list, to every item.
- But a proviso behind an item may speak of that item alone. So it belongs to the item and the lines
  that open its list, and it is a guess (see below) for the other items.
- An exception that is an item itself belongs to the items beside it and the line that opens them.
- A note in a table belongs to the table and the item that holds it.

A line that opens a list, and the first line of a rule, also have what limits the lines under them.

**By number.** "Paragraphs 5 to 9 shall not apply ...", "... shall apply only to ...", "Nothing in
paragraph 5 shall apply ...", "Notwithstanding paragraph 5, ...", "These Directions except paragraph
5 shall apply ...", "The period in paragraph 5 stands changed ...", "What is held under paragraph 5
may be written back ...", "One that does not meet paragraph 5 ..." and "... is exempt from paragraph
5" limit rules that may stand far away. What limits an exception by number comes along with it. A rule
that begins with "However" or "Notwithstanding the conditions above" limits the one right before it
in the same way. So does a heading that says whom its part does not concern, "(not applicable to
...)", "(other than ...)" or "(... only)": it limits every line up to the next heading, and one with
a number only the lines of its own rule.

**A guess** is a limit whose words do not say whose it is. A later rule may speak like one: "The above
shall not apply ...", "In exceptional cases ...", "Exceptions". It may change every rule before it, up
to the last heading, or it speaks of something else. A number that two rules of the page have is a
guess for each of them, and a proviso behind an item is one for the other items. A guess is marked
(``maybe``), and so is all that is found by way of one, and it is shown apart.

**What is not judged.** Other words can change a rule too. So the reader gets the ids of the rules
that only name its number (``Limits.named_in``) and of those that stand under the same heading
(``Limits.same_heading``), and nobody has judged what they say.

An exception in another document is not found, nor one that names a number which no rule of the page
has, nor a later rule that speaks like a limit only in its second sentence.

**On a date** only what is in force is shown. Where the page has other words than those of the date,
an exception may have stood there too, so its paragraphs are named (``limits_not_held``).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field, replace
from datetime import date
from functools import cached_property
from itertools import groupby
from typing import TYPE_CHECKING

from inforce.graph.outline import Marker, _bare, _holds, _markers, _next, _read
from inforce.models import Paragraph
from inforce.pipeline.in_force import UNSURE, Note, lines_in_force
from inforce.pipeline.whole_rule import Number, Reach, Rules, parse_number

if TYPE_CHECKING:
    from inforce.graph.status import Graph

# before the words of a line: a footnote mark, brackets, up to two markers
_MARK = (r"[\W_]*(?:\d+\[)?[\W_]*(?:(?:\(\s*(?:\d{1,3}|[A-Za-z]{1,4})\s*\)"
         r"|(?:\d{1,3}|[ivxl]{1,5}|[A-Za-z])[.)])[\W_]*){0,2}")
_NOTE = (r"(?:(?:foot)?notes?\b\s*(?:[-\u2013\u2014:.,(]|\d|$|that\b)|n\.\s?b\."
         r"|explanat(?:ions?|ory)\b)")
_BEGINS = re.compile(
    rf"{_MARK}(?:{_NOTE}|(?P<proviso>(?:further\s*,?\s+)?provided\b(?!\s+(?:by|with|to|under)\b)"
    r"|proviso\b)|(?:clarifications?|it\s+is\s+(?:\w+\s+)?clarified"
    r"|for\s+(?:the\s+)?removal\s+of\s+(?:any\s+)?doubts?"
    r"|however|exceptions?|exempt(?:ions?|ed)?|notwithstanding"
    r"|nothing\s+(?:contained\s+|stated\s+)?in|(?P<self>except|unless(?!\s+the\s+context)))\b)",
    re.IGNORECASE)
_NOT = (r"\bnot\s+(?:be\s+)?"
        r"(?:appl(?:y|icable|ied)|required|mandatory|necessary|compulsory|insisted)\b")
_SAYS = re.compile(
    rf"{_NOT}|\bneed\s+not\b|\bno\s+(?:\w+\s+){{0,3}}need\b"
    r"|\bappl(?:y|ies|icable)\s+only\b|\bonly\s+(?:be\s+)?appl(?:y|icable)\b"
    r"|\b(?:is|are|be|been|remains?|stands?|shall)\s+(?:\w+\s+){0,2}exempt(?:ed)?\b"
    r"|\bexceptions?\s+to\s+(?:the\s+)?(?:above|aforesaid|said|this|these)\b", re.IGNORECASE)
_BACK = re.compile(r"\b(?:above|aforesaid"
                   r"|these\s+(?:provisions|instructions|requirements|norms))\b", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.;])\s+(?=[A-Z(\"'\u201c\u2018])")
# a line that is nothing but its marker word: "Provided that,", "Notes:"
_ALONE = re.compile(_MARK + r"(?:provided(?:\s+further)?(?:\s+that)?|\w+)\W*$", re.IGNORECASE)
_BREAKS_OFF = re.compile(r"[\w,]\s*$")
# a line that begins a list of its own: "Note: (1) ..."
_LISTS = re.compile(r"[^.;]*?[:,\u2013\u2014-]\s*\(?(?:1|a|i)\)", re.IGNORECASE)
_NOTES = re.compile(r"[\W_]*(?:notes\b|note\W*$)", re.IGNORECASE)
# a note to a table, in the row or the line behind it
_STAR = re.compile(r"[\s|]*[*@#$\u2020\u2021]+\s*[A-Za-z]")
_ROW = re.compile(rf"[\W_]*{_NOTE}", re.IGNORECASE)

_PARA = r"(?:para(?:graph)?s?)"
_PROVISO = r"(?:the\s+proviso\s+to\s+)"
# "5(2) and (3), 7 to 9 & 11"
_AND = r"(?:\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or|to|through)\s+|\s*[&\u2013-]\s*)"
_ONE = rf"\d+[A-Z]*(?:\.\d+)*(?:\s?\(\w{{1,5}}\))*(?:{_AND}\(\w{{1,5}}\))*"
_LIST = rf"{_ONE}(?:{_AND}{_PROVISO}?(?:{_PARA}\s*)?{_ONE})*"
_HERE = r"of\s+(?:these|this)\s+(?:master\s+)?(?:directions?|md)"
_PLACE = rf"(?:\s+(?:above|below|{_HERE}))*\s*,?\s*"
_ONLY = (r"(?:(?:shall|will|would|is|are)\s+)?(?:only\s+(?:be\s+)?(?:appl(?:y|ies|icable)|available)\b"
         r"|(?:be\s+)?(?:appl(?:y|ies|icable)|available)\b(?:\s+(?:only|exclusively|solely)\b"
         r"|[^.;]*\sonly\s*(?:[.:;]|$|(?:if|when|where)\b)))")
_STARTS = (r"(?:(?:come\s+into|take)\s+(?:force|effect)"
           r"|be\s+(?:effective|with\s+(?:immediate\s+)?effect))")
_NAMES = [re.compile(p, re.IGNORECASE) for p in (
    # what "shall not apply", "shall apply only to" and "it would suffice" speak of,
    (rf"\b(?:{_PARA}\s*(?P<a>{_LIST})|section\s+(?P<b>{_LIST})(?=\s+{_HERE})){_PLACE}"
     rf"(?:(?:shall|will|would|is|are|do|does)\b(?:,?\s*however,?)?\s*{_NOT}|{_ONLY}"
     r"|(?:(?:shall|will|do|does|is|are)\s+not\s+(?:extend\s+to|bind(?:ing)?)|ha(?:s|ve)\s+no\s+application"
     r"|it\s+(?:shall|will|would)\s+(?:suffice|be\s+sufficient))\b)"),
    # or "nothing in ... shall apply" or "shall prevent",
    (rf"\bnothing\s+(?:\w+\s+)?in\s+(?:the\s+)?{_PARA}\s*(?P<a>{_LIST}){_PLACE}"
     r"(?:shall|will|would)\s+(?:(?:be\s+)?appl(?:y|icable)|prevent|preclude|restrict|prohibit)\b"),
    # what stands behind "notwithstanding" or "may exceed",
    (r"\b(?:notwithstanding|despite|as\s+an\s+exception\s+to|in\s+(?:relaxation|lieu|place)\s+of"
     r"|instead\s+of|in\s+(?:partial\s+)?modification\s+(?:of|to))(?:\s+\w+){0,8}?\s+"
     rf"{_PARA}\s*(?P<a>{_LIST})(?!\s*\w*\s*of\s+(?!(?:these|this)\b))"),
    (r"(?:^|[.;]\s)(?:(?!\b(?:no|none|neither)\b)[^.;])*?\bmay\s+exceed\b(?:,?\s+[\w/]+){0,10}?\s+"
     rf"{_PARA}\s*(?P<a>{_LIST})"),
    # and what is left out of "these Directions except ... shall apply to"
    (rf"(?<!\d\d\d\d )\bexcept\b(?:\s+(?!shall\b)\w+){{0,5}}?\s+(?:{_PARA}\s*)?(?P<a>{_LIST})"
     rf"\s*,?\s*(?:which\s+)?shall\s+(?:(?:be\s+)?appl(?:y|icable)|{_STARTS})\b"),
    # a figure in it that is changed ("Paragraph 5 stands changed" is an amendment of another page),
    (rf"\b(?:in|under|of|at|per)\s+{_PARA}\s*(?P<a>{_LIST}){_PLACE}"
     r"stands?\s+(?:changed|modified|relaxed|reduced|extended)\b"),
    # what becomes of a duty under it, from when and how long it holds,
    (rf"\b{_PARA}\s*(?P<a>{_LIST}){_PLACE}(?:[^,.;]*,\s*)?"
     r"(?:(?:is|are|(?:may|can|shall|will)\s+be)\s+(?:relaxed|waived|extended|reversed|written\s+back"
     r"|reduced|raised|increased|deferred|suspended|dispensed\s+with|exceeded)"
     r"|(?:(?:shall|will)\s+)?(?:lapses?|ceases?)"
     r"|(?:shall|will)\s+(?:be|remain)\s+(?:valid|in\s+force)\b[^.;]*?\s(?:un)?till?"
     rf"|(?:which\s+)?(?:shall|will)\s+{_STARTS})\b"),
    # what it is subject to ("a lender under paragraph 5 is subject to ..." speaks of the lender),
    (rf"(?<!\bunder )\b{_PARA}\s*(?P<a>{_LIST}){_PLACE}(?:is|are|(?:shall|will)\s+be)\s+subject\s+to\b"),
    # what does not fall under it, who does not meet it, and who need not
    (rf"\bnot\s+(?:be\s+)?(?:attract|included|fall)\b(?:\s+\w+){{0,5}}?\s+{_PARA}\s*"
     rf"(?P<a>{_LIST})"),
    (r"\b(?:(?:do(?:es)?|did)\s+not\s+(?:meet|satisfy|fulfil|comply\s+with)"
     r"|(?:is|are)\s+(?:not\s+able|unable)\s+to)\b(?:,?\s+\w+){0,8}?\s+"
     rf"{_PARA}\s*(?P<a>{_LIST})"),
    (r"(?<!\bnot )\b(?:exempt(?:ed|ion)?\s+from|relieved\s+(?:of|from)"
     r"|may\s+(?:disregard|deviate\s+from)|need\s+not\s+(?:comply\s+with|follow|meet)"
     r"|not\s+(?:be\s+)?(?:subject\s+to|required\s+to\s+(?:comply\s+with|follow|meet)))\b"
     rf"(?:\s+(?!except|excluding)\w+){{0,6}}?\s+{_PARA}\s*(?P<a>{_LIST})"))]
_MAY_NAME = re.compile(r"para|section|except", re.IGNORECASE)  # one of these is in each of them
# "These Directions except ... shall not apply": what stands behind it is what does apply
_EXCEPT = re.compile(r"\bexcept\b(?:\s+(?!shall\b)\w+){0,5}\s*$", re.IGNORECASE)
_MARKED = re.compile(r"\b\d*\[(\d+[A-Z]*)\]")  # a number put in later: "5 to 3[9A]"
_ELSEWHERE = re.compile(rf"\b{_PARA}\s*({_LIST})\s+of\s+(?!(?:these|this)\b)", re.IGNORECASE)

# For the reader's list: where a line names a rule at all, if only to refer to it.
_REFERS = re.compile(rf"\b{_PARA}[\s-]*(?:nos?\b\.?\s*)?(?P<a>{_LIST})"
                     rf"|\b(?:section|clause)s?\s+(?P<b>{_LIST})(?=\s+{_HERE})", re.IGNORECASE)
# A number of another document: "paragraph 5 of the Loan Directions", "the Loan Directions, 2025 except
# paragraph 5". One "of Chapter II" or "of the Master Directions" is a number of this page.
_OF_OTHERS = re.compile(
    rf"\b{_PARA}[\s-]*(?:nos?\b\.?\s*)?(?P<a>{_LIST})(?:\s+except\s+{_LIST})?\s+of\s+"
    r"(?!(?:these|this|chapter)\b|the\s+(?:md|(?:master\s+)?directions?)\s*(?:[^\w\s]|$))"
    rf"|\bdirections?\W+\d{{4}}\W+(?:except|excluding|under)\b(?:\s+\w+){{0,5}}?\s+{_PARA}\s*"
    rf"(?P<b>{_LIST})", re.IGNORECASE)
# A line that gives all the numbers under it to another document. The second is an amendment's.
_GIVES = re.compile(
    r"\bfollowing\s+(?:provisions|paragraphs|instructions)\s+of\s+(?!(?:these|this)\b)"
    r"|\bdirections\s+(?:shall\s+)?(?:modif(?:y|ies)|are\s+amended)\b[^:]*:\s*$", re.IGNORECASE)
_JOINED = re.compile(r"(?<=[\d)])\s*(?:and\s*/\s*)?(to|and|or)\s*(?=[\d(])")  # "5 to7", "5 and / or 7"

_NUMBER = re.compile(r"[\W_]*(?:\d+\[)?[\W_]*\d+[A-Z]*(?:\s?\.\s?\d+[A-Z]*)*[\W_]*")
# A numbered rule that begins so turns on the one right before it.
_NEXT = re.compile(r"(?:however|notwithstanding\s+the\s+\w+\s+above)\b", re.IGNORECASE)
# One whose first sentence says this, or begins as an exception does, may change those before it.
_SPEAKS = re.compile(
    rf"{_SAYS.pattern}|^[^;]*\bhowever\b|\bstands?\s+changed\b|\bexempted\s+from\b"
    r"|\b(?:in|under)\s+exceptional\s+(?:cases|circumstances)\b"
    r"|\bexcluded\s+from\s+(?:this|these|the\s+(?:purview|scope))\b"
    r"|\bthis\s+\w+\s+(?:shall|will|is)\s+(?:be\s+)?(?:limited|restricted)\b", re.IGNORECASE)

# in a heading: whom its part does not concern, or whom alone it does
_WHOM = re.compile(
    r"\bnot\s+applicable\s+to\b|[(\[]\s*applicable\s+(?:only\s+)?(?:to|for)\b"
    r"|[(\[][^)\]]*\b(?:other\s+than|excluding|except)\b|[(\[][^)\]]*\sonly\s*[)\]]", re.IGNORECASE)

# What stands under every quote, whether anything was found or not.
LOOKED_FOR = ("A program searched this document for provisos, notes, explanations and exceptions of "
              "this rule, for rules that limit it by its number, for later rules that may change it, "
              "and for a heading that says whom it does not concern. Rules that only name it by its "
              "number are listed apart, unjudged. There may be other exceptions, here or in other "
              "documents.")

# the depth of a line in the lists of its rule, and the lines that open them
_Read = list[tuple[int | None, list[int]]]


@dataclass(frozen=True)
class Limit:
    """The lines ``first`` to ``last`` of a page, which limit another one. ``far``: they stand
    outside its rule. ``maybe``: they speak like a limit but do not say whose it is, so they only may
    change it."""

    first: int
    last: int
    far: bool = False
    maybe: bool = False


def _limits(p: Paragraph, item: bool) -> bool:
    """True if the words of ``p`` limit other lines. ``item``: it is an item among others."""
    text = _bare(p)
    begins = _BEGINS.match(text)
    if p.kind == "table_row":
        return (_STAR.match(text) or _ROW.match(text)) is not None
    if p.kind == "heading" or (begins and not (item and begins["self"])):
        return begins is not None
    if _STAR.match(text):
        return True
    while item and (rest := re.sub(r"\([^()]*\)", "", text)) != text:
        text = rest  # what an item says in brackets is about itself
    first, *later = _SENTENCE.split(text)
    return _SAYS.search(first) is not None or any(
        _SAYS.search(s) and (not item or _BACK.search(s)) for s in later)


def _naming(text: str) -> list[re.Match[str]]:
    """Where ``text`` names the rules that it limits."""
    return [m for names in _NAMES for m in names.finditer(text)
            if not _EXCEPT.search(text, 0, m.start())]


def _numbers_in(listed: str) -> Iterator[tuple[Number, Number]]:
    """The numbers of "5, 7 to 9", each as from which rule to which: from 5 to 5, and from 7 to 9."""
    before: Number | None = None
    listed = re.sub(_PROVISO, "", listed, flags=re.IGNORECASE)
    to = rf"(?:\b(?:to|through)\s+|[\u2013-]\s*)(?:{_PARA}\s*)?"
    for m in re.finditer(rf"({to})?({_ONE})", listed, re.IGNORECASE):
        number = parse_number(re.match(r"\d+[A-Z]*(?:\.\d+)*", m[2])[0])
        if m[1] and before and before < number:
            yield before, number
            before = None
            continue
        if before:
            yield before, before
        before = number
    if before:
        yield before, before


def _referred(names: re.Pattern[str], text: str) -> list[tuple[int, Number, Number]]:
    """The numbers that ``names`` finds in ``text``, each with the place where its list begins."""
    return [(m.start(), *x) for m in names.finditer(text) for x in _numbers_in(m["a"] or m["b"])]


class Limits:
    """The lines of a page that limit others. ``paragraphs`` are all its lines, in order."""

    def __init__(self, paragraphs: list[Paragraph]) -> None:
        self.paragraphs = paragraphs
        self.rules = Rules(paragraphs)
        self._over: list[set[Limit]] = [set() for _ in paragraphs]
        self._ends = list(range(len(paragraphs)))
        self._done: set[Reach] = set()  # the rules looked into so far
        self._headings()
        self._by_number()
        self._later_rules()

    def of(self, at: int) -> list[Limit]:
        """What limits the line ``at``: first the lines of its own rule, in the page's order, then
        those elsewhere, with what limits them from elsewhere; and last, in the same order, what
        only may change it. What is found by way of a guess is one."""
        self._within(self.rules.reach(at))
        found = new = self._over[at]
        while new:
            new = {y if y.maybe or not x.maybe else replace(y, maybe=True)
                   for x in new for i in range(x.first, x.last + 1) for y in self._over[i]
                   if y.far and not y.first <= at <= y.last} - found
            found = found | new
        return _outermost(found)

    def goes_on(self, at: int, shown: Collection[int],
                why_not: Callable[[int], str | None]) -> tuple[int | None, int | None]:
        """Where the rule of the line ``at`` goes on behind it, past the lines ``shown``: the next of
        its lines that is in force, and the first that may be one, because other words may have stood
        there on the date (``UNSURE``) or it may not be a line of this rule (``Reach.doubt``).
        ``why_not`` tells why a line is not in force, or None."""
        reach = self.rules.reach(at)
        rest = maybe = None
        for i in range(at + 1, reach.last + 1):
            if i in shown:
                continue
            why = why_not(i)
            if why is None and rest is None:
                rest = i
            if why in UNSURE and maybe is None:
                maybe = i
            if rest is not None and maybe is not None:
                break
        if maybe is None and reach.doubt is not None and reach.doubt not in shown:
            why = why_not(reach.doubt)
            maybe = reach.doubt if why is None or why in UNSURE else None
        return rest, maybe

    def _whole(self, at: int) -> int:
        """The last line of what the line ``at`` begins."""
        self._within(self.rules.reach(at))
        return self._ends[at]

    def _within(self, reach: Reach) -> None:
        """Notes for each line of a rule what limits it there. Only the rules asked for are looked
        into: a prompt has a few rules of a long page."""
        if reach in self._done:
            return
        self._done.add(reach)
        places = [i for i in range(reach.first, reach.last + 1) if self.rules.reach(i) == reach]
        # a heading that is an item opens a list as any other item does
        lines = [replace(p, kind="text") if p.kind == "heading" and self.rules.is_item(i) else p
                 for i in places for p in [self.paragraphs[i]]]
        read = list(_read(lines))
        limits = [_limits(p, read[k][0] is not None) for k, p in enumerate(lines)]
        ends = [self._end(k, places, lines, read) for k in range(len(lines))]
        for k in reversed(range(len(lines))):  # it takes along what limits it
            while (n := ends[k] + 1) < len(lines) and limits[n] and (
                    _region(n, ends[n], lines, read)[0] >= k):
                ends[k] = ends[n]
        numbered = self.rules.number(reach.first) is not None
        for k, end in enumerate(ends):
            self._ends[places[k]] = reach.last if numbered and k == 0 else places[end]
            if not limits[k] or (k == 0 and read[k][0] is None):
                continue
            low, high = _region(k, end, lines, read)
            over = {*range(low, high + 1), *(n for _, own in read[low : high + 1] for n in own)}
            others = _others(k, low, high, lines, read)
            if numbered:
                over.add(0)
                if read[0][0] is None:
                    others.discard(0)
            for n in over - {*range(k, end + 1)}:
                self._over[places[n]].add(Limit(places[k], places[end], maybe=n in others))

    def _end(self, k: int, places: list[int], lines: list[Paragraph], read: _Read) -> int:
        """The last line of what the line ``k`` begins: the list it opens, the notes under it, or
        the line that finishes it."""
        p, end = lines[k], k
        alone = _ALONE.match(_bare(p)) is not None
        lists = p.kind == "text" and _LISTS.match(_bare(p)) is not None
        last: Marker | None = None  # of the items behind it that go on with that list
        for n in range(k + 1, len(lines)):
            depth, own = read[n]
            if lines[n].kind == "heading":
                break
            if p.kind == "table_row":
                within = lines[n].kind == "table_row" and _NOTES.match(_bare(p)) is not None
            elif p.kind == "heading":
                within = depth is None or not self.rules.resumes(places[0], places[k], places[n])
            elif depth is None and lines[n].kind == "text" and (
                    alone or (end == k and _BREAKS_OFF.search(_bare(p)))) and (
                    end == k or not _limits(lines[n], False)):
                within = True
            elif depth is None and _limits(lines[n], False):  # one of its own, or in between
                after = next((i for i in range(n + 1, len(lines)) if read[i][0] is not None), None)
                within = after is not None and any(k <= i <= end for i in read[after][1])
            else:
                within = any(k <= i <= end for i in own)
                if not within and lists and depth is not None:
                    marker = _markers(lines[n])[0]
                    within = _next(marker, last) if last else _holds(p, marker)
                    last = marker
            if not within:
                break
            end = n
        return end

    def _headings(self) -> None:
        """Notes the headings that say whom their part does not concern, for every line of it: up to
        the next heading, and one with a number of its own not beyond the end of its rule."""
        limit, last = None, 0
        for at, p in enumerate(self.paragraphs):
            if p.kind == "heading":
                limit = Limit(at, at, far=True) if _WHOM.search(p.text) else None
                own = self.rules.reach(at)
                ends = self.rules.number(at) is not None and own.doubt is None
                last = own.last if ends else len(self.paragraphs)
            elif limit and at <= last:
                self._over[at].add(limit)

    def _by_number(self) -> None:
        """Notes the lines that limit a rule by its number, wherever they stand. It is a guess if
        the page has the number more than once, or not both ends of "5 to 9"."""
        starts: dict[Number, list[int]] = {}
        for i in range(len(self.paragraphs)):
            if (number := self.rules.number(i)) is not None:
                starts.setdefault(number, []).append(i)
        for at, p in enumerate(self.paragraphs):
            if p.kind == "table_row" or not _MAY_NAME.search(p.text):
                continue
            text = _MARKED.sub(r"\1", _bare(p))
            named = [(m.end(), *x) for m in _naming(text) for x in _numbers_in(m["a"] or m["b"])]
            if not named:
                continue
            # the numbers that the rule takes from another document, and where in this line
            foreign = [(m.start(), *x) for m in _ELSEWHERE.finditer(text) for x in _numbers_in(m[1])]
            foreign += [(-1, *x) for q in self.paragraphs[self.rules.reach(at).first : at]
                        for m in _ELSEWHERE.finditer(_bare(q)) for x in _numbers_in(m[1])]
            for end, low, high in named:
                if any(there < end and a <= high and low <= b for there, a, b in foreign):
                    continue
                for number, places in starts.items():
                    if not low <= number <= high:
                        continue
                    sure = len(places) == 1 and low in starts and high in starts
                    for first in places:
                        last = self.rules.reach(first).last
                        limit = Limit(at, self._whole(at), far=not first <= at <= last, maybe=not sure)
                        for i in range(first, last + 1):
                            if not limit.first <= i <= limit.last:
                                self._over[i].add(limit)

    @cached_property
    def _named(self) -> dict[int, list[int]]:
        """The lines that name each numbered rule by its number, by the rule's first line. Only the
        reader's part asks for it, so no prompt waits for it."""
        texts = [_JOINED.sub(r" \1 ", re.sub(r"\d*\[(\d+[A-Z]*)\]", r"\1", _bare(p)))
                 for p in self.paragraphs]
        named = {i: [] for i in range(len(texts)) if self.rules.number(i) is not None}
        for at, text in enumerate(texts):
            if not (found := _referred(_REFERS, text)):
                continue
            rule = self.rules.reach(at)
            others = _referred(_OF_OTHERS, text) + [  # those that the rule named before count too
                (-1, *x) for t in texts[rule.first : at] for _, *x in _referred(_OF_OTHERS, t)]
            # an amendment names the rules that it quotes, and otherwise those of another page
            quotes = any(map(_GIVES.search, texts[rule.first : at + 1]))
            for place, low, high in found:
                if not any(there <= place and a <= high and low <= b for there, a, b in others):
                    for first, lines in named.items():
                        if low <= self.rules.number(first) <= high and (
                                not quotes or rule.first < first <= max(rule.last, at + 1)):
                            lines.append(at)
        return named

    def named_in(self, at: int) -> list[int]:
        """The lines that name the rule of the line ``at`` by its number and stand outside it, in the
        page's order, whatever they say of it."""
        rules = [(first, self.rules.reach(first).last) for first in self._named if first <= at]
        return sorted({i for first, last in rules if at <= last for i in self._named[first]
                       if not first <= i <= last})

    @cached_property
    def _under(self) -> dict[int, int]:
        """The smallest heading over each rule that has one, by the rule's first line. A heading that
        belongs to a rule, or is its first line, stands over nothing behind the end of that rule."""
        under, heads = {}, []
        for i, p in enumerate(self.paragraphs[: self.rules.foot]):
            while heads and self.rules.reach(heads[-1]).first <= heads[-1] and (
                    self.rules.reach(heads[-1]).last < i):
                heads.pop()
            begins = p.kind != "heading" or self.rules.number(i) is not None
            if heads and begins and self.rules.reach(i).first == i:
                under[i] = heads[-1]
            if p.kind == "heading":
                heads.append(i)
        return under

    def same_heading(self, at: int) -> list[int]:
        """The first lines of the other rules that stand under the same smallest heading as the rule
        of the line ``at``, in the page's order. A rule inside another goes with that one. A rule that
        begins with a heading of its own has none beside it."""
        rule, found = self.rules.reach(at), []
        if self.paragraphs[rule.first].kind == "heading":
            return []
        for i, heading in self._under.items():
            if heading != self._under.get(rule.first) or rule.first <= i <= rule.last:
                continue
            outer = self.rules.reach(found[-1]) if found else None
            if outer and i <= outer.last and not outer.first <= rule.first <= outer.last:
                continue
            found.append(i)
        return found

    def _later_rules(self) -> None:
        """Notes the numbered rules that say by the word they begin with that they limit the one
        before them, and those that speak like a limit but do not say of what: they may change every
        rule before them, up to the last heading."""
        starts = [i for i in range(len(self.paragraphs))
                  if self.rules.number(i) is not None and self.rules.reach(i).first == i]
        heads = [i for i, p in enumerate(self.paragraphs) if p.kind == "heading"]
        for n, at in enumerate(starts):
            p, number = self.paragraphs[at], self.rules.number(at)
            if p.kind != "text":
                continue
            words = _bare(p)[_NUMBER.match(_bare(p)).end():]
            first = _SENTENCE.split(words)[0]
            if turns := _NEXT.match(words) is not None:
                rules = [i for i in starts[:n] if len(self.rules.number(i)) <= len(number)][-1:]
                rules = [i for i in rules if self.rules.number(i) < number]
            elif (_BEGINS.match(words) or _SPEAKS.search(first)) and not _naming(first):
                part = max((i for i in heads if i < at), default=-1)
                rules = [i for i in starts[:n] if i > part]
            else:
                continue
            limit = Limit(at, self._whole(at), far=True, maybe=not turns)
            for before in rules:
                for i in range(before, min(self.rules.reach(before).last + 1, at)):
                    self._over[i].add(limit)


def _outermost(found: Iterable[Limit]) -> list[Limit]:
    """``found`` without those that stand inside another: first those of the rule itself, in the
    page's order, then those elsewhere, and last the guesses. No guess takes the place of one that
    is sure."""
    out: list[Limit] = []
    for x in sorted(found, key=lambda x: (x.maybe, x.first - x.last, x.far)):  # the longest first
        if not any(y.first <= x.first and x.last <= y.last for y in out):
            out.append(x)
    return sorted(out, key=lambda x: (x.maybe, x.far, x.first))


def _region(k: int, end: int, lines: list[Paragraph], read: _Read) -> tuple[int, int]:
    """The first and the last of the lines that the limiting lines ``k`` to ``end`` speak of."""
    depth, own = read[k]
    last = len(lines) - 1
    items = [n for n, (d, _) in enumerate(read) if d is not None]

    def beside(n: int, other: int) -> bool:
        return read[n] == read[other]

    if lines[k].kind == "table_row":
        low = high = k
        while low > 0 and lines[low].kind == "table_row":
            low -= 1
        while high < last and lines[high + 1].kind == "table_row":
            high += 1
        return max((n for n in items if n <= low), default=0), high
    if depth is not None:  # an item: the list it stands in
        def out(n: int) -> bool:
            return read[n][0] < depth or (read[n][0] == depth and not beside(n, k))

        low = k
        for n in reversed([n for n in items if n < k]):
            if out(n):
                break
            low = n
        return own[-1] if own else low, next((n for n in items if n > end and out(n)), last + 1) - 1
    item = next((n for n in items if n > end), None)
    heads = [n for n, p in enumerate(lines) if p.kind == "heading"]
    above = [n for n in heads if 0 < n < k]
    below = next((n for n in heads if n > end), None)
    if above and below is not None and (item is None or below < item):
        return above[-1], below - 1
    if item is None:
        return 0, last
    before = [n for n in items if n < k and beside(n, item)]
    if before:
        return before[-1], item - 1
    outer = [n for n in items if n < k and read[n][0] < read[item][0]]
    if not outer:
        return 0, last
    behind = (n for n in items if n > k and read[n][0] <= read[outer[-1]][0])
    return outer[-1], next(behind, last + 1) - 1


def _others(k: int, low: int, high: int, lines: list[Paragraph], read: _Read) -> set[int]:
    """If a proviso ``k`` stands behind an item, those of the lines ``low`` to ``high`` of which
    nothing tells whether it speaks of them too: the ones before that item, without those that open
    its list, and if the proviso is an item itself also the ones behind it."""
    begins = _BEGINS.match(_bare(lines[k]))
    item = next((n for n in reversed(range(low, k)) if read[n][0] is not None), None)
    if item is None or begins is None or not begins["proviso"]:
        return set()
    behind = range(k, high + 1) if read[k][0] is not None else ()
    return {*range(low, item), *behind} - {*read[item][1]}


@dataclass(frozen=True)
class RuleLimit:
    """What limits a quoted paragraph on a date: the paragraphs of one exception that are in force
    then, and their text. ``far``: it stands outside the rule. ``notes`` are about its own
    paragraphs; those about the document are the quote's. ``openers`` are the lines that open the list
    it stands in, each with its id: "(b) rural branches" alone can mean the opposite. ``read``: the
    answering model was given all of it; None where nobody asked a model. ``maybe``: it only may
    change the paragraph."""

    para_ids: list[str]
    text: str
    far: bool
    notes: list[Note]
    openers: list[tuple[str, str]] = field(default_factory=list)
    read: bool | None = None
    maybe: bool = False


@dataclass(frozen=True)
class NotHeld:
    """Lines of an exception that the page has in other words than those of the date, or whose
    status nothing tells: ``reason`` is one of ``UNSURE``. Something may have limited the rule there,
    so they are named, but their text is not shown. ``maybe`` as in ``RuleLimit``."""

    para_ids: list[str]
    reason: str
    maybe: bool = False


@dataclass(frozen=True)
class QuotedRule:
    """What a reader has to see with a quoted paragraph: what limits it, what may have limited it in
    words that are not held, and where its rule goes on in the source behind what is shown, or may
    go on, each by the id of the first paragraph there. ``may_change`` and ``may_change_not_held``
    are the same for lines that speak like a limit but do not say whose it is: a guess, to be shown as
    one and apart from what is sure. ``named_in`` holds an id for each other rule that names this one
    by its number and is in force: its first line that does and is not shown here already.
    ``same_heading`` holds the first line of each other rule that stands under the same smallest
    heading, is in force and is not shown or in ``named_in``. Nobody has judged what the rules in these
    two lists say, so they stand apart from the limits and the guesses, and the model never gets
    them."""

    para_id: str
    limits: list[RuleLimit]
    goes_on: str | None
    may_go_on: str | None
    not_held: list[NotHeld] = field(default_factory=list)
    may_change: list[RuleLimit] = field(default_factory=list)
    may_change_not_held: list[NotHeld] = field(default_factory=list)
    named_in: list[str] = field(default_factory=list)
    same_heading: list[str] = field(default_factory=list)


def _wanted(limits: Limits, quoted: Collection[int],
            shown: Collection[int]) -> Iterator[tuple[Limit, set[int]]]:
    """What limits the lines ``quoted``, in the order of ``Limits.of``, each once and with the lines
    that it need not repeat: those quoted or ``shown`` in another way and, for a guess, those that
    limit them for sure."""
    found = _outermost(x for at in {*quoted} - {*shown} for x in limits.of(at))
    known = {*quoted, *shown}
    sure = {i for x in found if not x.maybe for i in range(x.first, x.last + 1)}
    for x in found:
        yield x, known | sure if x.maybe else known


def limits_in_force(limits: Limits, quoted: Collection[int], graph: Graph, doc_id: str, as_of: date,
                    entity: str | None, shown: Collection[int] = ()) -> list[RuleLimit]:
    """What limits the lines ``quoted`` of the document on ``as_of`` for ``entity``, and behind it
    what only may change them. A line that is quoted itself, or ``shown`` in another way, is not
    repeated. An exception goes with its first line, and any line with those that open its list."""
    out = []
    for x, known in _wanted(limits, quoted, shown):
        places = [i for i in range(x.first, x.last + 1) if i not in known]
        held = {i: lines_in_force(graph, doc_id, [i], as_of, entity) for i in {x.first, *places}}
        lines = [limits.paragraphs[i] for i in places if held[i].reason is None]
        if held[x.first].reason is not None or not lines:
            continue
        ids = [p.para_id for p in lines]
        notes = dict.fromkeys(n for i in places for n in held[i].notes if n.node_id in ids)
        said = {*ids, *(limits.paragraphs[i].para_id for i in known)}
        openers = [(p.para_id, p.text) for p in held[lines[0].ordinal - 1].openers
                   if p.para_id not in said]
        out.append(RuleLimit(ids, "\n".join(p.text for p in lines), x.far, list(notes), openers,
                             maybe=x.maybe))
    return out


def limits_not_held(limits: Limits, quoted: Collection[int], graph: Graph, doc_id: str, as_of: date,
                    entity: str | None, shown: Collection[int] = ()) -> list[NotHeld]:
    """What ``limits_in_force`` leaves out though it may have limited the lines ``quoted`` on
    ``as_of``, each run of lines once. An exception goes with its first line here too."""
    out = []
    for x, known in _wanted(limits, quoted, shown):
        why = {i: lines_in_force(graph, doc_id, [i], as_of, entity).reason
               for i in range(x.first, x.last + 1)}
        if why[x.first] is not None:
            why = dict.fromkeys(why, why[x.first])
        lines = [(i, reason) for i, reason in why.items() if reason in UNSURE and i not in known]
        for (reason, _), run in groupby(enumerate(lines), lambda at: (at[1][1], at[1][0] - at[0])):
            out.append(NotHeld([limits.paragraphs[i].para_id for _, (i, _) in run], reason, x.maybe))
    return out


def rules_quoted(limits: Limits, quoted: list[int], graph: Graph, doc_id: str, as_of: date,
                 entity: str | None, given: Collection[int] | None = None) -> list[QuotedRule]:
    """What a reader has to see with each of the lines ``quoted``. ``given`` are the lines the
    answering model was given, if it is known."""
    lines = limits.paragraphs
    place = {p.para_id: i for i, p in enumerate(lines)}

    def why_not(i: int) -> str | None:
        return lines_in_force(graph, doc_id, [i], as_of, entity).reason

    found = []
    for at in quoted:
        others = [i for i in quoted if i != at]
        exceptions = limits_in_force(limits, [at], graph, doc_id, as_of, entity, others)
        if given is not None:
            exceptions = [replace(x, read=all(place[i] in given for i in x.para_ids))
                          for x in exceptions]
        found.append((at, exceptions, limits_not_held(limits, [at], graph, doc_id, as_of, entity, others)))
    known = [{*quoted, *(place[i] for i in (
        *(i for x in exceptions for i in (*x.para_ids, *(opener for opener, _ in x.openers))),
        *(i for x in not_held for i in x.para_ids)))} for _, exceptions, not_held in found]
    shown = {i for own in known for i in own}
    out = []
    for (at, exceptions, not_held), own in zip(found, known, strict=True):
        behind, maybe = limits.goes_on(at, shown, why_not)
        named: dict[int, str] = {}  # of each rule the first line that names this one
        for i in limits.named_in(at):
            if i not in own and why_not(i) is None:
                named.setdefault(limits.rules.reach(i).first, lines[i].para_id)
        beside = [lines[i].para_id for i in limits.same_heading(at)
                  if i not in own and i not in named and why_not(i) is None]
        out.append(QuotedRule(
            lines[at].para_id, [x for x in exceptions if not x.maybe],
            None if behind is None else lines[behind].para_id,
            None if maybe is None else lines[maybe].para_id, [x for x in not_held if not x.maybe],
            [x for x in exceptions if x.maybe], [x for x in not_held if x.maybe], [*named.values()],
            beside))
    return out
