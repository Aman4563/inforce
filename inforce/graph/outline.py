"""How the lines of a page stand to each other: which lines open the list that a line stands in, and
which lines stand under it.

RBI's pages keep the numbers of their rules and lists, but not what belongs to what. A line begins
with a rule's number ("13A.", "6.2"), with an item's marker ("(3)", "(iv)", "b."), with both
("3. (1)"), with several markers ("(2) (i)"), or with none. A rule is read from its top, as a reader
does:

- An item whose marker comes next in an open list goes on with that list. It has the opening lines
  of the item before it, and the lists inside that item are over. The "(1)" of "3. (1)" is such an
  item for "(2)".
- Any other item begins a list. What opens it is the item it stands under, or the line above that
  introduces it ("Where:"), or the rule, or the first line under the heading.
- "(i)" may be the first numeral or the ninth letter. It is the letter where it comes next after
  "(h)" and no line in between introduces a list.
- An item that comes next in no list, because the page has lost the one before it, goes on with the
  innermost list of its kind. Where no list is of its kind and it cannot be the first of one, as
  "(2)", it stands beside the line above it, not under it, unless that line introduces a list or
  holds the item before it.
- A list may begin with what was put in before its first item: "(i)" goes on from "(ia)".
- An item may repeat its marker: "(e) (ii)" after "(e) (i)" goes on with the list inside "(e)".
- A line with no marker, such as an explanation, stands in the list of the line above it, unless it
  introduces a list of its own.
- A line with no marker right above a first item opens its list if it introduces one or has no full
  stop. The list then also has the rules and items that open the list the line stands in, but not
  if the line begins with a number and no full stop, as "37 The lender": that is a rule of its own.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from itertools import islice, pairwise

from inforce.models import Paragraph

# the lists an item may belong to, each named by its first marker, and its place in it
Marker = dict[str, float]

# "13A.", also written "13 A." and with a footnote mark before its stop, or "6.2"
_NUMBER = re.compile(r"(\d+[A-Z]*(?:\.\d+[A-Z]*)+|\d+(?: ?[A-Z]+)?(?=\s*\.))\s*\.?(?=\s|\(|$)")
# "(1)", "(iv)", "(a)", "(3A)", "1)", "ii)", "b."; a "9." is a rule's number
_MARKER = re.compile(
    r"\s*\[?\s*(?:\(\s*(\d{1,3}|[ivxl]+|[a-z]|[IVXL]+|[A-Z])([a-zA-Z]?)\s*\)"
    r"|(\d{1,3}(?=\))|[ivxl]+|[a-z]|[IVXL]+|[A-Z])[.)](?=\s|\(|$))")
_INTRODUCES = re.compile(r"(?:[:\-]|\b(?:namely|following|below|under)\b\W?)\s*$", re.IGNORECASE)
_NUMERALS = {"i": 1, "v": 5, "x": 10, "l": 50}
# the number of a rule on a page that leaves out the full stop behind it: "37 The lender"
_NO_STOP = re.compile(r"\s*\d{1,3}[A-Z]{0,2} (?=[A-Z])")
# a marker within a line: "(1)", "1)"; the "(1)" of a reference such as "6(1)" is none
_WITHIN = re.compile(r"(?<![\w)])\(\s*(\d{1,3}|[ivxl]+|[a-z]|[A-Z])([a-zA-Z]?)\s*\)"
                     r"|(?<![\w(])(\d{1,3}|[ivxl]+|[a-z])\)")


def _bare(p: Paragraph) -> str:
    """``p.text`` with its footnote marks blanked."""
    text = p.text
    for m in p.footnotes:
        text = text[: m.start] + " " * (m.end - m.start) + text[m.end :]
    return text


def rule_number(p: Paragraph) -> str | None:
    """The number of the rule that begins with ``p``. A new rule that an amendment quotes ("13A.
    ...) begins none here."""
    m = _NUMBER.match(_bare(p).lstrip(" [")) if p.kind != "table_row" else None
    return m[1].replace(" ", "") if m else None


def _places(label: str, late: str) -> Marker:
    """"v" is the fifth of "i" and the 22nd of "a". What was put in later comes after its number:
    "3A" is at 3.01."""
    after = (ord(late.lower()) - 96) / 100 if late else 0
    if label.isdigit():
        return {"1": int(label) + after}
    low = label.lower()
    out: Marker = {}
    if set(low) <= set(_NUMERALS):
        values = [_NUMERALS[c] for c in low]
        out["i"] = after + sum(-a if a < b else a for a, b in zip(values, [*values[1:], 0]))
    if len(low) == 1:
        out["a"] = after + ord(low) - 96
    return {k.upper(): v for k, v in out.items()} if label.isupper() else out


def _markers(p: Paragraph) -> list[Marker]:
    """The markers ``p`` begins with, after its rule's number: two for "(2) (i)"."""
    text = _bare(p).lstrip(" |[\"'")
    number = _NUMBER.match(text)
    at = number.end() if number else 0
    out: list[Marker] = []
    while m := _MARKER.match(text, at):
        if m[1] is None and p.kind == "heading":
            break  # "A. Definitions"
        bracket = "(" if m[1] else ""
        out.append({bracket + k: v for k, v in _places(m[1] or m[3], m[2] or "").items()})
        at = m.end()
    return out


def _introduces(p: Paragraph) -> bool:
    return _INTRODUCES.search(_bare(p)) is not None


def _stops(p: Paragraph) -> bool:
    """True if ``p`` ends with a full stop."""
    return _bare(p).rstrip(" \"'\u201d\u2019])").endswith(".")


def _next(marker: Marker, last: Marker) -> bool:
    return any(0 < marker[x] - last[x] <= 1 or (marker[x] == 1 and 1 < last[x] < 2)
               for x in marker.keys() & last.keys())


def _holds(p: Paragraph, marker: Marker) -> bool:
    """True if ``p`` has, further on than its beginning, the marker that comes before ``marker``."""
    for m in _WITHIN.finditer(_bare(p), 2):
        places = _places(m[1] or m[3], m[2] or "")
        if any(0 < marker.get(key, 0) - v <= 1 for x, v in places.items() for key in ("(" + x, x)):
            return True
    return False


def _goes_on(marker: Marker, lists: list[tuple[Marker, list[int]]], due: bool) -> int | None:
    """Which of the open ``lists`` the item goes on with, or None if it begins one. ``due``: a
    list would begin here, after a heading or a line that introduces it."""
    first = 1 in marker.values()
    if first and due:
        return None
    inner = range(len(lists) - 1, -1, -1)
    near = next((k for k in inner if _next(marker, lists[k][0])), None)
    if near is not None or first:
        return near
    return next((k for k in inner if marker.keys() & lists[k][0].keys()), None)


def _read(lines: list[Paragraph], rows: bool = False) -> Iterator[tuple[int | None, list[int]]]:
    """For each of the ``lines`` of a rule, from its top: how deep in its lists the item stands,
    None if the line has no marker; and the places of the lines that open the lists it stands in.
    The rows of a table are not lines of the rule; with ``rows``, ``lines`` are those of a table."""
    lists: list[tuple[Marker, list[int]]] = []  # the open ones: the last item, the opening lines
    due: list[int] = []  # the opening lines of a list that begins at the next line
    # of the line above, if it has no marker: the rules and items that open the list it stands in
    above: list[int] | None = None
    for i, p in enumerate(lines):
        markers = _markers(p) if rows or p.kind != "table_row" else []
        if len(markers) > 1 and any(markers[0] == outer and _next(markers[1], inner)
                                    for (outer, _), (inner, _) in pairwise(lists)):
            markers = markers[1:]  # "(e) (ii)" after "(e) (i)"
        depth: int | None = None
        own: list[int] = []
        for marker in markers:
            k = None  # a second marker begins a list inside the first
            if depth is None:
                k = _goes_on(marker, lists, not due or _introduces(lines[due[-1]]))
            if k is None:
                beside = (depth is None and lists and due and 1 not in marker.values()
                          and not _introduces(lines[due[-1]])
                          and not any(_holds(lines[j], marker) for j in {due[-1], i - 1}))
                if beside:
                    lists[-1:] = [(marker, lists[-1][1])]
                else:
                    opens = own
                    if depth is None:
                        opens = due
                        line = lines[i - 1]
                        if above is not None and 1 in marker.values() and (
                                due[-1:] == [i - 1] or (line.kind == "text" and not _stops(line))):
                            opens = sorted({*due, *above, i - 1})
                    lists.append((marker, opens))
            else:
                lists[k:] = [(marker, lists[k][1])]
            if depth is None:
                depth, own = len(lists), lists[-1][1]
        above = None
        if depth is None and p.kind != "heading" and due and not _NO_STOP.match(_bare(p)):
            stands = due if _introduces(lines[due[-1]]) else due[:-1]
            above = [j for j in stands if _markers(lines[j]) or rule_number(lines[j])]
        elif depth is None and p.kind != "heading":
            above = []
        if p.kind == "heading":
            due = [i] if _introduces(p) else []
        elif depth is not None:
            due = [*own, i]
        elif not due or (p.kind == "text" and _introduces(p)):
            due = [i]
        else:
            own = due if _introduces(lines[due[-1]]) else due[:-1]
        yield depth, own


def _top(paragraphs: list[Paragraph], at: int) -> int:
    """The first line of the rule, or of the table, that ``paragraphs[at]`` stands in."""
    if paragraphs[at].kind == "table_row":
        while at > 0 and paragraphs[at - 1].kind == "table_row":
            at -= 1
    else:
        while at > 0 and rule_number(paragraphs[at]) is None:
            at -= 1
    return at


def openers(paragraphs: list[Paragraph], at: int) -> list[Paragraph]:
    """The lines that open the lists ``paragraphs[at]`` stands in, outermost first. None for a
    heading and a row of a table."""
    if paragraphs[at].kind != "text":
        return []
    top = _top(paragraphs, at)
    *_, (_, own) = _read(paragraphs[top : at + 1])
    return [paragraphs[top + i] for i in own]


def _is_title(p: Paragraph) -> bool:
    """A heading, or what the page should have marked as one: words that mostly begin with a
    capital, and no stop at the end."""
    text = _bare(p).strip()
    words = re.findall(r"[A-Za-z][\w-]*", text)
    capitals = sum(w[0].isupper() for w in words)
    return p.kind == "heading" or (
        p.kind == "text" and text[-1:] not in ".;:," and 2 * capitals > len(words))


def last_under(paragraphs: list[Paragraph], at: int) -> int:
    """The index of the last line that stands under ``paragraphs[at]``, or ``at`` if none does.

    A rule reaches to the next one that is not a part of it ("6.2" is a part of "6."), an item to
    the next one of its list or of a list around it, a row in the same way within its table, and a
    title to the next heading. A heading ends a rule and an item as well, but not one with a marker,
    which is an item itself. Nothing stands under any other line."""
    line, top = paragraphs[at], _top(paragraphs, at)
    rule, rows = rule_number(line), line.kind == "table_row"
    reading = _read(paragraphs[top:], rows)
    *_, (mine, _) = islice(reading, at - top + 1)
    if rule is None and mine is None and not _is_title(line):
        return at
    last = at
    for p, (depth, _) in zip(paragraphs[at + 1 :], reading):
        number = rule_number(p)
        if number is not None:
            part = rule is not None and number.startswith(rule + ".")
            over = not part and (p.kind == "heading" or rule is not None or mine is not None)
        elif depth is None:
            over = p.kind == "heading"
        else:
            over = rule is None and mine is not None and depth <= mine
        if over or (rows and p.kind != "table_row"):
            break
        last += 1
    return last


def put_in_between(p: Paragraph) -> bool:
    """True if ``p`` begins with a number that RBI gives to what it puts in between two others: a
    rule "13A." or an item "(1A)"."""
    number = rule_number(p)
    if number is not None:
        return number[-1].isalpha()
    return any(place % 1 for marker in _markers(p)[:1] for place in marker.values())
