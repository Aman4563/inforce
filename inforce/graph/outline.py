"""Which lines open the list that a line of a page stands in.

RBI's pages keep the numbers of their rules and lists, but not what belongs to what. A line begins
with a rule's number ("13A.", "6.2"), with an item's marker ("(3)", "(iv)", "b."), with both
("3. (1)"), with several markers ("(2) (i)"), or with none. ``openers`` reads a rule from its top,
as a reader does:

- An item whose marker comes next in an open list goes on with that list. It has the opening lines
  of the item before it, and the lists inside that item are over. The "(1)" of "3. (1)" is such an
  item for "(2)".
- Any other item begins a list. What opens it is the item it stands under, or the line above that
  introduces it ("Where:"), or the rule, or the first line under the heading.
- "(i)" may be the first numeral or the ninth letter. It is the letter where it comes next after
  "(h)" and no line in between introduces a list.
- An item that comes next in no list, because the page has lost the one before it, goes on with the
  innermost list of its kind.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from inforce.models import Paragraph

# the lists an item may belong to, each named by its first marker, and its place in it
Marker = dict[str, float]

# "13A." or "6.2"
_NUMBER = re.compile(r"(\d+[A-Z]*(?:\.\d+[A-Z]*)+|\d+[A-Z]*(?=\.))\.?(?=\s|\(|$)")
# "(1)", "(iv)", "(a)", "(3A)", "1)", "ii)", "b."; a "9." is a rule's number
_MARKER = re.compile(
    r"\s*(?:\(\s*(\d{1,3}|[ivxl]+|[a-z]|[IVXL]+|[A-Z])([a-zA-Z]?)\s*\)"
    r"|(\d{1,3}(?=\))|[ivxl]+|[a-z]|[IVXL]+|[A-Z])[.)](?=\s|\(|$))")
_INTRODUCES = re.compile(r"(?:[:\-]|\b(?:namely|following|below|under)\b\W?)\s*$", re.IGNORECASE)
_NUMERALS = {"i": 1, "v": 5, "x": 10, "l": 50}


def _bare(p: Paragraph) -> str:
    """``p.text`` with its footnote marks blanked."""
    text = p.text
    for m in p.footnotes:
        text = text[: m.start] + " " * (m.end - m.start) + text[m.end :]
    return text


def _number(p: Paragraph) -> str | None:
    """The number of the rule that begins with ``p``."""
    m = _NUMBER.match(_bare(p).lstrip(" [")) if p.kind != "table_row" else None
    return m[1] if m else None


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
    text = _bare(p).lstrip(" [\"'")
    number = _NUMBER.match(text)
    at = number.end() if number else 0
    out: list[Marker] = []
    while p.kind != "table_row" and (m := _MARKER.match(text, at)):
        if m[1] is None and p.kind == "heading":
            break  # "A. Definitions"
        bracket = "(" if m[1] else ""
        out.append({bracket + k: v for k, v in _places(m[1] or m[3], m[2] or "").items()})
        at = m.end()
    return out


def _introduces(p: Paragraph) -> bool:
    return _INTRODUCES.search(_bare(p)) is not None


def _goes_on(marker: Marker, lists: list[tuple[Marker, list[int]]], due: bool) -> int | None:
    """Which of the open ``lists`` the item goes on with, or None if it begins one. ``due``: a
    list would begin here, after a heading or a line that introduces it."""
    first = 1 in marker.values()
    if first and due:
        return None
    inner = range(len(lists) - 1, -1, -1)
    for k in inner:
        last = lists[k][0]
        if any(0 < marker[x] - last[x] <= 1 for x in marker.keys() & last.keys()):
            return k
    return None if first else next((k for k in inner if marker.keys() & lists[k][0].keys()), None)


def _read(lines: list[Paragraph]) -> Iterator[list[int]]:
    """For each of the ``lines`` of a rule, from its top, the places of those that open its list."""
    lists: list[tuple[Marker, list[int]]] = []  # the open ones: the last item, the opening lines
    due: list[int] = []  # the opening lines of a list that begins at the next line
    for i, p in enumerate(lines):
        own: list[int] | None = None
        for marker in _markers(p):
            k = None  # a second marker begins a list inside the first
            if own is None:
                k = _goes_on(marker, lists, not due or _introduces(lines[due[-1]]))
            if k is None:
                lists.append((marker, due if own is None else own))
            else:
                lists[k:] = [(marker, lists[k][1])]
            own = lists[-1][1] if own is None else own
        if p.kind == "heading":
            due = [i] if _introduces(p) else []
        elif own is not None:
            due = [*own, i]
        elif not due or (p.kind == "text" and _introduces(p)):
            due = [i]
        yield own or []


def openers(paragraphs: list[Paragraph], at: int) -> list[Paragraph]:
    """The lines that open the lists ``paragraphs[at]`` is an item of, outermost first; none if it
    is not an item."""
    if paragraphs[at].kind != "text" or not _markers(paragraphs[at]):
        return []
    top = at
    while top > 0 and _number(paragraphs[top]) is None:
        top -= 1
    *_, own = _read(paragraphs[top : at + 1])
    return [paragraphs[top + i] for i in own]
