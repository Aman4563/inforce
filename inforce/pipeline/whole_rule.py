"""How far a rule reaches, so that the exceptions to it can be told from those to its neighbours.

A page numbers its rules, but does not say where one ends. ``Rules`` goes by the numbers:

- A rule reaches to the next number of its level: "5." to "6." or "5A.", and "6.1" to "6.2" or "7.".
  Provisos, notes, explanations and tables in between are its own. "6.1" is a part of "6.".
- A number that does not go on from the rule's stands inside it, if a later one does go on: the
  "1." and "2." of a list in rule 5, or the "13A." that rule 3 of an amendment quotes. A quoted rule
  is also a rule for itself, up to the next one or to the next item of the amendment.
- A heading alone ends no rule. These do: a chapter, an annex or another part of the page, and a
  heading that comes next after one that stands above the rule ("B." after "A."). What an amendment
  quotes ends none of its own rules.
- The notes at the foot of a page belong to no rule.
- Text under no number reaches from one heading to the next, or on if its list goes on there.

Where the page does not tell, the end is left open: ``doubt`` is the first line that may still
belong to the rule. That is so behind the last number of a page or of a chapter, where a heading or
a new count follows and nothing shows whose text it is.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from itertools import pairwise

from inforce.graph.endnotes import _is_note
from inforce.graph.outline import (
    _NO_STOP,
    Marker,
    _bare,
    _introduces,
    _markers,
    _next,
    rule_number,
)
from inforce.models import Paragraph

# "13A" is ((13, "A"),) and "6.2" is ((6, ""), (2, ""))
Number = tuple[tuple[int, str], ...]

_QUOTE = tuple("\"'\u201c\u2018")
# "A new chapter as under shall be inserted:"
_PUTS_IN = re.compile(r"\b(?:inserted|substituted|added|replaced)\b", re.IGNORECASE)
# headings that begin another part of the page
_PART = re.compile(
    r"\W*(?:chapter|annex(?:ure)?|appendix)\b"
    r"|\W*(?:section|part|form)\W+(?:[ivxl]+|[a-z])\b|\W*part\W+\d+\b|\W*form of\b"
    r"|\W*(?:first|second|third|fourth|fifth)\s+schedule\b"
    r"|\W*schedule\W*(?:to\b|[ivxl]+\b|[a-z]\b|\d|$)"
    r"|\W*master (?:direction|circular)\b|\W*reserve bank of .*\bdirections\b",
    re.IGNORECASE)
# the letter of a heading: "A.", "C.10", "D.1.1", "C1." put in behind "C.", and "B Securitisation"
_LETTER = re.compile(r"\W*([A-Z]{1,2}|[IVXL]+)(\d*)((?:\s?\.\s?\d+[A-Z]?)*)(?:\s?[.:)\u2013-]|\s(?=[A-Z])|\s*$)")


@dataclass(frozen=True)
class Reach:
    """A rule by the places of its lines on the page: the first, the last one that is certainly in
    it, and the first one behind it that may be too (None if the page tells where it ends)."""

    first: int
    last: int
    doubt: int | None = None


def parse_number(text: str) -> Number:
    return tuple((int(n), late) for n, late in re.findall(r"(\d+)([A-Z]*)", text))


def _numbers(paragraphs: list[Paragraph]) -> list[Number | None]:
    """The number of the rule that begins with each line. A page that writes "37 The lender" has
    numbers without a full stop only if it has none with one, and they run on from 1."""
    found = [rule_number(p) for p in paragraphs]
    if not any(found):
        bare = [_NO_STOP.match(_bare(p)) if p.kind == "text" else None for p in paragraphs]
        without = [m and m[0].strip() for m in bare]
        run = [n for n in without if n]
        if len(run) > 2 and run == [str(k) for k in range(1, len(run) + 1)]:
            found = without
    return [parse_number(n) if n else None for n in found]


def _late(n: Number) -> bool:
    """True if ``n`` was put in between two others, as "13A" was."""
    return any(late for _, late in n)


def _follows(n: Number, m: Number) -> bool:
    """True if ``m`` comes next after ``n``: "14" or "13B" after "13A", "9.2" or "10" after "9.1"."""
    k = len(m) - 1
    if len(m) > len(n) or n[:k] != m[:k]:
        return False
    (a, x), (b, y) = n[k], m[k]
    return (b == a + 1 and not y) or (b == a and (len(y), y) > (len(x), x))


def _part_of(m: Number, n: Number) -> bool:
    return len(m) > len(n) and m[: len(n)] == n


def _place(letters: str, late: str) -> Marker:
    """Where the letter of a heading stands: "C" third, "C1" right behind it, "AA" after "Z"; "V" is
    also the fifth numeral."""
    after = int(late) / 100 if late else 0
    at = 0
    for c in letters:
        at = at * 26 + ord(c) - 64
    out: Marker = {"A": at + after}
    if set(letters) <= set("IVXL"):
        values = [{"I": 1, "V": 5, "X": 10, "L": 50}[c] for c in letters]
        out["I"] = after + sum(-a if a < b else a for a, b in zip(values, [*values[1:], 0]))
    return out


def _item(p: Paragraph) -> Marker | None:
    """The marker of the item that begins with ``p``. A heading may be one: "a. Files", not "A.
    Files"."""
    if p.kind == "table_row":
        return None
    if p.kind != "heading":
        return next(iter(_markers(p)), None)
    marker = next(iter(_markers(replace(p, kind="text"))), None)
    return None if marker and marker.keys() <= {"A", "I"} else marker


def _label(p: Paragraph) -> list[Marker]:
    """The label of a heading, by levels: two for "C.10", none for "Credits"."""
    if item := _item(p):
        return [item]
    m = _LETTER.match(_bare(p))
    if m is None:
        return []
    return [_place(m[1], m[2]), *({"1": int(n) + (ord(late) - 64) / 100 if late else int(n)}
                                  for n, late in re.findall(r"(\d+)([A-Z]?)", m[3]))]


class Rules:
    """The rules of a page. ``paragraphs`` are all its lines, in order. ``foot`` is the first of the
    notes at its foot, or behind its last line."""

    def __init__(self, paragraphs: list[Paragraph]) -> None:
        self.paragraphs = paragraphs
        self._numbers = _numbers(paragraphs)
        self._items = [_item(p) for p in paragraphs]
        self._heading = [p.kind == "heading" and n is None
                         for p, n in zip(paragraphs, self._numbers)]
        self._labels = [_label(p) if h else [] for p, h in zip(paragraphs, self._heading)]
        body = max((i for i, (h, n) in enumerate(zip(self._heading, self._numbers)) if h or n),
                   default=-1)
        self.foot = foot = next((i for i, p in enumerate(paragraphs) if i > body
                                 and p.kind == "text" and _is_note(p)), len(paragraphs))
        self._reach = [Reach(i, i) for i in range(len(paragraphs))]
        at = 0
        while at < foot:
            at = at + 1 if self._heading[at] else self._fill(at, foot) + 1
        for i in range(foot - 2, -1, -1):  # a heading above a rule leads into it
            if self._heading[i] and self._reach[i] == Reach(i, i):
                self._reach[i] = self._reach[i + 1]

    def reach(self, at: int) -> Reach:
        """The rule that the line ``at`` stands in."""
        return self._reach[at]

    def number(self, at: int) -> Number | None:
        """The number of the rule that begins with the line ``at``."""
        return self._numbers[at]

    def is_item(self, at: int) -> bool:
        return self._items[at] is not None

    def _fill(self, first: int, stop: int) -> int:
        """Notes the reach of the rule that begins at ``first``, and of the rules inside it."""
        reach = self._end(first, stop)
        self._reach[first : reach.last + 1] = [reach] * (reach.last + 1 - first)
        at, item = first + 1, 1
        while at <= reach.last:
            number = self._numbers[at]
            if number in (((item, ""),), ((1, ""),)):  # a list that counts "1.", "2."
                item = number[0][0] + 1
            elif number is not None:
                stop = reach.last + 1
                if not _part_of(number, self._numbers[first] or ()):  # an amendment quotes it
                    stop = next((i for i in range(at, stop) if self.resumes(first, at, i)), stop)
                at = self._fill(at, stop)
                inner = self._reach[at]
                if at == reach.last and inner.doubt is None and reach.doubt is not None:
                    self._reach[inner.first : at + 1] = [
                        Reach(r.first, r.last, reach.doubt) if r == inner else r
                        for r in self._reach[inner.first : at + 1]]
            at += 1
        return reach.last

    def _end(self, first: int, stop: int) -> Reach:
        """The reach of the rule, or of the text under no number, that begins at ``first``."""
        end, doubt, goes_on = self._next_rule(first, self._next_part(first, stop))
        if not goes_on and (heading := self._other_text(first, end)) is not None:
            end = heading
            doubt = next(i for i in range(heading, stop) if not self._heading[i])
        while end - 1 > first and self._heading[end - 1] and not self.resumes(
                first, end - 1, end - 1):
            end -= 1
        return Reach(first, end - 1, doubt)

    def _next_part(self, first: int, stop: int) -> int:
        """The first heading below ``first`` that ends a rule, or ``stop``."""
        above: list[list[Marker]] = []  # the labels in whose order a heading may come next
        for i in range(first - 1, -1, -1):
            if self._heading[i]:
                if _PART.match(_bare(self.paragraphs[i])):
                    break
                above.insert(0, self._labels[i])
        inside: list[list[Marker]] = []
        for i in range(first + 1, stop):
            if not self._heading[i] or self._quoted(i):
                continue
            p = self.paragraphs[i]
            if _PART.match(_bare(p)):
                return i
            label = self._labels[i]
            if not label:
                continue
            if not self._after(label, inside) and self._after(label, above):
                return i
            inside.append(label)
        return stop

    def _quoted(self, at: int) -> bool:
        """True if the heading ``at`` is one that an amendment puts in."""
        above = next((p for p in reversed(self.paragraphs[:at]) if p.kind != "heading"), None)
        return self.paragraphs[at].text.lstrip(" [").startswith(_QUOTE) or (
            above is not None and _introduces(above) and _PUTS_IN.search(above.text) is not None)

    @staticmethod
    def _after(label: list[Marker], others: list[list[Marker]]) -> bool:
        """True if ``label`` comes next after the nearest of the ``others`` on its level."""
        level = len(label)
        same = next((o for o in reversed(others)
                     if len(o) >= level and o[: level - 1] == label[:-1]
                     and o[level - 1].keys() & label[-1].keys()), None)
        return same is not None and _next(label[-1], same[level - 1])

    def _next_rule(self, first: int, stop: int) -> tuple[int, int | None, bool]:
        """Of the lines up to ``stop``: the one before which the rule ends by its number, the first
        one that leaves the end open, and whether the numbers go on behind the rule."""
        n = self._numbers[first]
        ahead = [i for i in range(first + 1, stop) if self._numbers[i]]
        if n is None:
            return (ahead[0] if ahead else stop), None, False
        odd = [i for i in ahead if not _part_of(self._numbers[i], n)]
        for before, i in zip([None, *odd], odd):
            if _follows(n, self._numbers[i]):
                if before is not None and _follows(self._numbers[before], self._numbers[i]):
                    return odd[0], odd[0], False  # a count from 1 has come up to this number
                return i, None, True
        if not odd:
            behind = next((m for m in self._numbers[stop:] if m), None)
            return stop, None, behind is not None and (
                _follows(n, behind) or (behind > n and not _late(behind)))
        m = self._numbers[odd[0]]
        for before, i in pairwise(odd):
            k = self._numbers[i]
            if n < k and (k < m or m < n) and not _late(k) and not _follows(self._numbers[before], k):
                return i, None, True
        if m > n and (_late(n) or not _late(m)):
            return odd[0], None, True  # the page has lost the rules in between, or quotes only some
        return odd[0], odd[0], False

    def _other_text(self, first: int, end: int) -> int | None:
        """The first heading of the rule's lines up to ``end`` that has text under it of which the
        page does not tell whether it is the rule's."""
        texts = [i for i in range(first, end) if not self._heading[i]]
        at = first + 1
        while at < texts[-1]:
            if self._heading[at]:
                item = self._items[at]
                if item is None or 1 not in item.values() or not _introduces(
                        self.paragraphs[at - 1]):
                    on = next((i for i in range(at, end) if self.resumes(first, at, i)), None)
                    if on is None:
                        return at
                    at = on
            at += 1
        return None

    def resumes(self, first: int, heading: int, at: int) -> bool:
        """True if the item ``at`` goes on with a list that the lines from ``first`` to ``heading``
        hold, and with none that begins behind the heading."""
        item = self._items[at]
        return item is not None and 1 not in item.values() and not self._holds(
            range(heading, at), item) and self._holds(range(first, heading), item)

    def _holds(self, lines: Iterable[int], item: Marker) -> bool:
        return any(_next(item, other) for i in lines if (other := self._items[i]))
