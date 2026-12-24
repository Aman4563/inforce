"""The dates a page's own endnotes give its passages.

RBI marks changed wording with a footnote mark, usually round brackets ("6[13A. ... ]"), and says
at the foot of the page what was done and when. ``added_later`` reads, for each marked paragraph,
a date before which its held wording was certainly not in force.

A date is taken only where it can be read for certain:

- "with effect from <date>" (or "w.e.f."): that date;
- else "dated <date>", the date of the amending instrument, which the wording cannot be older than;
- "Ibid." is the note directly above it, if that one is a dated note on a change.

A note with neither gives nothing, and the passage is then like any other: all that can be said of
it on an earlier date is that the wording of that date is not held. A mark finds its note by number
alone, so where a page has two notes of one number, one of them undated or not on a change, the
number gives nothing; where both are dated, the earlier date is taken, so that both say at least
that much.

The marked wording is the paragraph holding the mark, and, where a "[" follows the mark, every
paragraph up to the one that closes it. A bracket that is never closed marks its first paragraph
only.
"""

from __future__ import annotations

import re
from datetime import date

from inforce.ingest.rbi_pages import DATE, parse_date
from inforce.models import Doc, Paragraph

# what follows the number of a note on a change: "Inserted with effect from ...", also "Paras 15A
# and 15B inserted vide ..."
_CHANGE = re.compile(
    r"\s*(?:(?:I?nserted|Substituted|Deleted|Omitted|Added|Amended|Modified|Replaced|Introduced"
    r"|Repealed)\b|[A-Z][^.\[]{0,120}?\b(?:inserted|substituted|deleted|omitted|introduced"
    r"|renumbered)\b[^.]{0,40}\bvide\b)")
_IBID = re.compile(r"\s*Ibid\b", re.IGNORECASE)
_FROM = re.compile(rf"\b(?:with\s+effect\s+from|w\.\s?e\.\s?f\.?)\s+({DATE})", re.IGNORECASE)
_DATED = re.compile(rf"\bdated\s+(?:the\s+)?({DATE})", re.IGNORECASE)


def _latest(pattern: re.Pattern[str], text: str) -> date | None:
    found = []
    for m in pattern.finditer(text):
        try:
            found.append(parse_date(m[1]))
        except ValueError:
            continue
    return max(found, default=None)


def _is_note(p: Paragraph) -> bool:
    """True if ``p`` is a note at the foot of the page: it begins with its number, and then a
    space or the words of a change."""
    if p.number is not None or not p.footnotes or p.footnotes[0].start != 0:
        return False
    rest = p.text[p.footnotes[0].end :]
    return rest[:1].isspace() or bool(_CHANGE.match(rest) or _IBID.match(rest))


def _note_dates(paragraphs: list[Paragraph]) -> dict[str, date]:
    """The date each note number gives, where one can be read."""
    out: dict[str, date] = {}
    unread: set[str] = set()
    above: date | None = None  # that of the paragraph directly above, if it is a dated note
    for p in paragraphs:
        if not _is_note(p):
            above = None
            continue
        mark = p.footnotes[0]
        rest = p.text[mark.end :]
        if _IBID.match(rest):
            day = above
        else:
            day = (_latest(_FROM, rest) or _latest(_DATED, rest)) if _CHANGE.match(rest) else None
        above = day
        if day is None:
            unread.add(mark.text)
        else:
            out[mark.text] = min(day, out.get(mark.text, day))
    return {k: v for k, v in out.items() if k not in unread}


def _span(body: list[Paragraph], at: int, after: int) -> int:
    """The index of the last paragraph of the wording marked at ``body[at].text[after]``."""
    depth = 0
    start = after + len(body[at].text[after:]) - len(body[at].text[after:].lstrip())
    if body[at].text[start : start + 1] != "[":
        return at
    for i in range(at, len(body)):
        for c in body[i].text[start if i == at else 0 :]:
            depth += (c == "[") - (c == "]")
            if depth == 0:
                return i
    return at


def added_later(doc: Doc) -> dict[str, date]:
    """``{para_id: date}``: the paragraphs whose held wording dates from no earlier than ``date``.
    Of several notes on one paragraph, the latest counts."""
    dates = _note_dates(doc.paragraphs)
    if not dates:
        return {}
    body = [p for p in doc.paragraphs if not _is_note(p)]
    out: dict[str, date] = {}
    for at, p in enumerate(body):
        for mark in p.footnotes:
            day = dates.get(mark.text)
            if day is None:
                continue
            for q in body[at : _span(body, at, mark.end) + 1]:
                out[q.para_id] = max(day, out.get(q.para_id, day))
    return out
