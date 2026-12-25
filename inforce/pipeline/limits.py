"""Which lines limit a quoted one: the provisos, notes, explanations and exceptions of its rule, and
exceptions elsewhere on the page that name the rule by its number.

A line limits others by its words. It begins as a proviso, note, explanation or exception does, or
it says that something does not apply, is not required or applies only to some. An item that begins
with "Unless" or "Except" speaks of itself only. So does one that says in a later sentence what does
not apply, unless the sentence points back ("the above provisions").

**Whose exception it is** shows in what comes after it, not in the line itself:

- In front of the next item of a list it belongs to the item before that one, with all that stands
  under it. In front of a heading inside the rule it belongs to the part under the last heading.
- Where the rule ends, it belongs to all of the rule: behind a whole list, to every item.
- An exception that is an item itself belongs to the items beside it and the line that opens them.
- A note in a table belongs to the table and the item that holds it.

A line that opens a list, and the first line of a rule, also have what limits the lines under them.
The next rule is no exception, whatever it says, unless it begins with "However" or "Notwithstanding
the conditions above": then it limits the whole rule before it, as if it named that by number.

**By number.** "Paragraphs 5 to 9 shall not apply ...", "Nothing in paragraph 5 shall apply ...",
"Notwithstanding paragraph 5, ..." and "These Directions except paragraph 5 shall apply ..." limit
rules that may stand far away. The number has to lead to exactly one rule of the page; those that do
not are kept in ``unclear``. What limits an exception in this way comes along with it. An exception
in another document, or one that names no number, is not found.

**On a date** only what is in force is shown. Where the page has other words than those of the date,
an exception may have stood there too, so its paragraphs are named (``limits_not_held``).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field, replace
from datetime import date
from itertools import groupby
from typing import TYPE_CHECKING

from inforce.graph.outline import _bare, _read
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
    rf"{_MARK}(?:{_NOTE}|(?:further\s*,?\s+)?provided\b(?!\s+(?:by|with|to|under)\b)|(?:proviso"
    r"|clarifications?|it\s+is\s+(?:\w+\s+)?clarified"
    r"|for\s+(?:the\s+)?removal\s+of\s+(?:any\s+)?doubts?"
    r"|however|exceptions?|exempt(?:ions?|ed)?|notwithstanding"
    r"|nothing\s+(?:contained\s+|stated\s+)?in|(?P<self>except|unless(?!\s+the\s+context)))\b)",
    re.IGNORECASE)
_NOT = (r"\bnot\s+(?:be\s+)?"
        r"(?:appl(?:y|icable|ied)|required|mandatory|necessary|compulsory|insisted)\b")
_SAYS = re.compile(
    rf"{_NOT}|\bneed\s+not\b|\bno\s+need\b"
    r"|\bappl(?:y|ies|icable)\s+only\b|\bonly\s+(?:be\s+)?appl(?:y|icable)\b"
    r"|\b(?:is|are|be|been|remains?|stands?|shall)\s+(?:\w+\s+){0,2}exempt(?:ed)?\b"
    r"|\bexceptions?\s+to\s+(?:the\s+)?(?:above|aforesaid|said|this|these)\b", re.IGNORECASE)
_BACK = re.compile(r"\b(?:above|aforesaid"
                   r"|these\s+(?:provisions|instructions|requirements|norms))\b", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.;])\s+(?=[A-Z(\"'\u201c\u2018])")
# a line that is nothing but its marker word: "Provided that,", "Notes:"
_ALONE = re.compile(_MARK + r"(?:provided(?:\s+further)?(?:\s+that)?|\w+)\W*$", re.IGNORECASE)
_BREAKS_OFF = re.compile(r"[\w,]\s*$")
_NOTES = re.compile(r"[\W_]*(?:notes\b|note\W*$)", re.IGNORECASE)
# a note to a table, in the row or the line behind it
_STAR = re.compile(r"[\s|]*[*@#$\u2020\u2021]+\s*[A-Za-z]")
_ROW = re.compile(rf"[\W_]*{_NOTE}", re.IGNORECASE)

_ONE = r"\d+[A-Z]*(?:\.\d+)*(?:\s?\(\w{1,5}\))*"
_PARA = r"(?:para(?:graph)?s?)"
_PROVISO = r"(?:the\s+proviso\s+to\s+)"
_LIST = (rf"{_ONE}(?:(?:\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or|to)\s+){_PROVISO}?"
         rf"(?:{_PARA}\s*)?{_ONE})*")
_HERE = r"of\s+(?:these|this)\s+(?:master\s+)?(?:directions?|md)"
_NAMES = [re.compile(p, re.IGNORECASE) for p in (
    # what "shall not apply" speaks of,
    (rf"\b(?:{_PARA}\s*(?P<a>{_LIST})(?:\s+(?:above|below|{_HERE}))*"
     rf"|section\s+(?P<b>{_LIST})\s+{_HERE})\s*,?\s*"
     rf"(?:shall|will|would|is|are|do|does)\b(?:,?\s*however,?)?\s*{_NOT}"),
    # or "nothing in ... shall apply",
    (rf"\bnothing\s+(?:\w+\s+)?in\s+(?:the\s+)?{_PARA}\s*(?P<a>{_LIST})"
     rf"(?:\s+(?:above|below|{_HERE}))*\s*,?\s*(?:shall|will|would)\s+(?:be\s+)?appl(?:y|icable)\b"),
    # what stands behind "notwithstanding",
    (rf"\b(?:notwithstanding|as\s+an\s+exception\s+to)(?:\s+\w+){{0,6}}?\s+{_PARA}\s*"
     rf"(?P<a>{_LIST})(?!\s*\w*\s*of\s+(?!(?:these|this)\b))"),
    # and what is left out of "these Directions except ... shall apply to"
    (rf"(?<!\d\d\d\d )\bexcept\b(?:\s+(?!shall\b)\w+){{0,5}}?\s+(?:{_PARA}\s*)?(?P<a>{_LIST})"
     r"\s*,?\s*shall\s+(?:be\s+)?appl(?:y|icable)\b"))]
_MARKED = re.compile(r"\b\d*\[(\d+[A-Z]*)\]")  # a number put in later: "5 to 3[9A]"
_ELSEWHERE = re.compile(rf"\b{_PARA}\s*({_LIST})\s+of\s+(?!(?:these|this)\b)", re.IGNORECASE)

# A numbered rule that begins so limits the one before it. Read on every rule of the collection that
# begins with a word of exception: the others, such as "Notwithstanding the above", often do not.
_NEXT = re.compile(r"[\W_]*(?:\d+\[)?[\W_]*\d+[A-Z]*(?:\s?\.\s?\d+[A-Z]*)*[\W_]*"
                   r"(?:however|notwithstanding\s+the\s+\w+\s+above)\b", re.IGNORECASE)

# the depth of a line in the lists of its rule, and the lines that open them
_Read = list[tuple[int | None, list[int]]]


@dataclass(frozen=True)
class Limit:
    """The lines ``first`` to ``last`` of a page, which limit another one. ``far``: they stand
    outside its rule and name it by number."""

    first: int
    last: int
    far: bool = False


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
    first, *later = _SENTENCE.split(text)
    return _SAYS.search(first) is not None or any(
        _SAYS.search(s) and (not item or _BACK.search(s)) for s in later)


def _numbers_in(listed: str) -> Iterator[tuple[str, Number, Number]]:
    """The numbers of "5, 7 to 9", each as written, and from which rule to which: from 5 to 5, and
    from 7 to 9."""
    before: tuple[str, Number] | None = None
    listed = re.sub(_PROVISO, "", listed, flags=re.IGNORECASE)
    for m in re.finditer(rf"(\bto\s+(?:{_PARA}\s*)?)?({_ONE})", listed, re.IGNORECASE):
        said = re.match(r"\d+[A-Z]*(?:\.\d+)*", m[2])[0]
        number = parse_number(said)
        if m[1] and before and before[1] < number:
            yield f"{before[0]} to {said}", before[1], number
            before = None
            continue
        if before:
            yield before[0], before[1], before[1]
        before = said, number
    if before:
        yield before[0], before[1], before[1]


def _written(number: Number) -> str:
    return ".".join(f"{n}{late}" for n, late in number)


class Limits:
    """The lines of a page that limit others. ``paragraphs`` are all its lines, in order.
    ``unclear`` are the numbers that do not lead to exactly one rule: the place of the line that
    names one, the number as written, and how many rules have it."""

    def __init__(self, paragraphs: list[Paragraph]) -> None:
        self.paragraphs = paragraphs
        self.rules = Rules(paragraphs)
        self.unclear: list[tuple[int, str, int]] = []
        self._over: list[set[Limit]] = [set() for _ in paragraphs]
        self._whole = list(range(len(paragraphs)))  # the last line of what each line begins
        for reach in dict.fromkeys(self.rules.reach(i) for i in range(len(paragraphs))):
            self._within(reach)
        self._by_number()
        self._next_rules()

    def of(self, at: int) -> list[Limit]:
        """What limits the line ``at``: first the lines of its own rule, in the page's order, then
        those elsewhere, with what limits them from elsewhere."""
        found = new = self._over[at]
        while new:
            new = {y for x in new for i in range(x.first, x.last + 1) for y in self._over[i]
                   if y.far and not y.first <= at <= y.last} - found
            found = found | new
        return _outermost(found)

    def goes_on(self, at: int, shown: Collection[int],
                why_not: Callable[[int], str | None]) -> tuple[int | None, int | None]:
        """Where the rule of the line ``at`` goes on behind it, past the lines ``shown``: the next of
        its lines that is in force, and the first line up to there that may be one, because other
        words may have stood there on the date (``UNSURE``) or it may not be a line of this rule
        (``Reach.doubt``). ``why_not`` tells why a line is not in force, or None."""
        reach = self.rules.reach(at)
        rest = maybe = None
        for i in range(at + 1, reach.last + 1):
            if i in shown:
                continue
            why = why_not(i)
            if why is None:
                rest = i
                break
            if maybe is None and why in UNSURE:
                maybe = i
        if maybe is None and reach.doubt is not None and reach.doubt not in shown:
            why = why_not(reach.doubt)
            maybe = reach.doubt if why is None or why in UNSURE else None
        return rest, maybe

    def _within(self, reach: Reach) -> None:
        """Notes for each line of a rule what limits it there."""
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
            self._whole[places[k]] = reach.last if numbered and k == 0 else places[end]
            if not limits[k] or (k == 0 and read[k][0] is None):
                continue
            low, high = _region(k, end, lines, read)
            over = {*range(low, high + 1), *(n for _, own in read[low : high + 1] for n in own)}
            if numbered:
                over.add(0)
            for n in over - {*range(k, end + 1)}:
                self._over[places[n]].add(Limit(places[k], places[end]))

    def _end(self, k: int, places: list[int], lines: list[Paragraph], read: _Read) -> int:
        """The last line of what the line ``k`` begins: the list it opens, the notes under it, or
        the line that finishes it."""
        p, end = lines[k], k
        alone = _ALONE.match(_bare(p)) is not None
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
                item = next((i for i in range(n + 1, len(lines)) if read[i][0] is not None), None)
                within = item is not None and any(k <= i <= end for i in read[item][1])
            else:
                within = any(k <= i <= end for i in own)
            if not within:
                break
            end = n
        return end

    def _by_number(self) -> None:
        """Notes the lines that limit a rule by its number, wherever they stand."""
        starts: dict[Number, list[int]] = {}
        for i in range(len(self.paragraphs)):
            if (number := self.rules.number(i)) is not None:
                starts.setdefault(number, []).append(i)
        for at, p in enumerate(self.paragraphs):
            if p.kind == "table_row":
                continue
            text = _MARKED.sub(r"\1", _bare(p))
            named = [x for names in _NAMES for m in names.finditer(text)
                     for x in _numbers_in(m["a"] or m["b"])]
            if not named:
                continue
            own = self.rules.reach(at)
            foreign = [(low, high) for q in self.paragraphs[own.first : own.last + 1]
                       for m in _ELSEWHERE.finditer(_bare(q)) for _, low, high in _numbers_in(m[1])]
            for said, low, high in named:
                if any(a <= high and low <= b for a, b in foreign):
                    continue
                rules = {n: starts.get(n, []) for n in (low, high)}
                if any(len(places) != 1 for places in rules.values()):
                    self.unclear.append((at, said, max(len(x) for x in rules.values())))
                    continue
                rules |= {n: places for n, places in starts.items() if low < n < high}
                self.unclear += [(at, _written(n), len(places)) for n, places in rules.items()
                                 if len(places) > 1]
                for first in (places[0] for places in rules.values() if len(places) == 1):
                    last = self.rules.reach(first).last
                    limit = Limit(at, self._whole[at], far=not first <= at <= last)
                    for i in range(first, last + 1):
                        if not limit.first <= i <= limit.last:
                            self._over[i].add(limit)


    def _next_rules(self) -> None:
        """Notes the rules that limit the one before them, by the words they begin with."""
        starts = [i for i in range(len(self.paragraphs))
                  if self.rules.number(i) is not None and self.rules.reach(i).first == i]
        for n, at in enumerate(starts):
            p, number = self.paragraphs[at], self.rules.number(at)
            if p.kind != "text" or not _NEXT.match(_bare(p)):
                continue
            before = next((i for i in reversed(starts[:n])
                           if len(self.rules.number(i)) <= len(number)), None)
            if before is not None and self.rules.number(before) < number:
                limit = Limit(at, self._whole[at], far=True)
                for i in range(before, min(self.rules.reach(before).last + 1, at)):
                    self._over[i].add(limit)


def _outermost(found: Iterable[Limit]) -> list[Limit]:
    """``found`` without those that stand inside another: first those of the rule itself, in the
    page's order, then those elsewhere."""
    out: list[Limit] = []
    for x in sorted(found, key=lambda x: (x.first - x.last, x.far)):  # the longest first
        if not any(y.first <= x.first and x.last <= y.last for y in out):
            out.append(x)
    return sorted(out, key=lambda x: (x.far, x.first))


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


@dataclass(frozen=True)
class RuleLimit:
    """What limits a quoted paragraph on a date: the paragraphs of one exception that are in force
    then, and their text. ``far``: it stands outside the rule and names it by number, or begins as
    a next rule does that limits the one before it. ``notes`` are about its own paragraphs; those
    about the document are the quote's. ``openers`` are the lines that open the list it stands in,
    each with its id: "(b) rural branches" alone can mean the opposite. ``read``: the answering
    model was given all of it; None where nobody asked a model."""

    para_ids: list[str]
    text: str
    far: bool
    notes: list[Note]
    openers: list[tuple[str, str]] = field(default_factory=list)
    read: bool | None = None


@dataclass(frozen=True)
class NotHeld:
    """Lines of an exception that the page has in other words than those of the date, or whose
    status nothing tells: ``reason`` is one of ``UNSURE``. Something may have limited the rule there,
    so they are named, but their text is not shown."""

    para_ids: list[str]
    reason: str


@dataclass(frozen=True)
class QuotedRule:
    """What a reader has to see with a quoted paragraph: what limits it, what may have limited it in
    words that are not held, and where its rule goes on in the source behind what is shown, or may
    go on, each by the id of the first paragraph there."""

    para_id: str
    limits: list[RuleLimit]
    goes_on: str | None
    may_go_on: str | None
    not_held: list[NotHeld] = field(default_factory=list)


def limits_in_force(limits: Limits, quoted: Collection[int], graph: Graph, doc_id: str, as_of: date,
                    entity: str | None, shown: Collection[int] = ()) -> list[RuleLimit]:
    """What limits the lines ``quoted`` of the document on ``as_of`` for ``entity``, in the order of
    ``Limits.of``, each once. A line that is quoted itself, or ``shown`` in another way, is not
    repeated. An exception goes with its first line, and any line with those that open its list."""
    out = []
    quoted = {*quoted, *shown}
    for x in _outermost(x for at in quoted - {*shown} for x in limits.of(at)):
        places = [i for i in range(x.first, x.last + 1) if i not in quoted]
        held = {i: lines_in_force(graph, doc_id, [i], as_of, entity) for i in {x.first, *places}}
        lines = [limits.paragraphs[i] for i in places if held[i].reason is None]
        if held[x.first].reason is not None or not lines:
            continue
        ids = [p.para_id for p in lines]
        notes = dict.fromkeys(n for i in places for n in held[i].notes if n.node_id in ids)
        shown = {*ids, *(limits.paragraphs[i].para_id for i in quoted)}
        openers = [(p.para_id, p.text) for p in held[lines[0].ordinal - 1].openers
                   if p.para_id not in shown]
        out.append(RuleLimit(ids, "\n".join(p.text for p in lines), x.far, list(notes), openers))
    return out


def limits_not_held(limits: Limits, quoted: Collection[int], graph: Graph, doc_id: str, as_of: date,
                    entity: str | None, shown: Collection[int] = ()) -> list[NotHeld]:
    """What ``limits_in_force`` leaves out though it may have limited the lines ``quoted`` on
    ``as_of``, each run of lines once. An exception goes with its first line here too."""
    out = []
    quoted = {*quoted, *shown}
    for x in _outermost(x for at in quoted - {*shown} for x in limits.of(at)):
        why = {i: lines_in_force(graph, doc_id, [i], as_of, entity).reason
               for i in range(x.first, x.last + 1)}
        if why[x.first] is not None:
            why = dict.fromkeys(why, why[x.first])
        lines = [(i, reason) for i, reason in why.items() if reason in UNSURE and i not in quoted]
        for (reason, _), run in groupby(enumerate(lines), lambda at: (at[1][1], at[1][0] - at[0])):
            out.append(NotHeld([limits.paragraphs[i].para_id for _, (i, _) in run], reason))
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
    shown = {*quoted, *(place[i] for _, exceptions, not_held in found for i in (
        *(i for x in exceptions for i in (*x.para_ids, *(opener for opener, _ in x.openers))),
        *(i for x in not_held for i in x.para_ids)))}
    out = []
    for at, exceptions, not_held in found:
        behind, maybe = limits.goes_on(at, shown, why_not)
        out.append(QuotedRule(
            lines[at].para_id, exceptions, None if behind is None else lines[behind].para_id,
            None if maybe is None else lines[maybe].para_id, not_held))
    return out
