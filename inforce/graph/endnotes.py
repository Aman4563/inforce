"""The dates a page's own endnotes give its passages.

RBI marks changed wording with a footnote mark, usually round brackets ("6[13A. ... ]"), and says
at the foot of the page what was done and when. ``added_later`` reads, for each marked paragraph,
a date before which its held wording was certainly not in force.

**The date** is taken only where it can be read for certain:

- "with effect from <date>" (or "w.e.f."): that date;
- else "dated <date>", or just the date behind the instrument's number: the date of the amending
  instrument, which the wording cannot be older than. This may be all that a note says ("Vide
  circular ... dated ...");
- "Ibid." is the note directly above it, if that one is a dated note on a change.

A note with neither gives nothing, and the passage is then like any other: all that can be said of
it on an earlier date is that the wording of that date is not held. A paragraph may hold several
notes; each ends where the next begins. A mark finds its note by number alone, so where a page has
two notes of one number, one of them undated or not on a change, the number gives nothing; where
both are dated, the earlier date is taken, so that both say at least that much. A table may have
notes of its own: a mark that they explain is not the page's.

**The wording** a mark stands for is the paragraph holding it, and more where the page says so:

- A "[" behind the mark: every paragraph up to the one that closes it. A page may lose one of the
  two. A "[" that is never closed marks what stands under its line, and a "]" that closes nothing
  ends the wording of the last dated mark above it, if no heading stands in between.
- "Inserted" on a whole line, with the mark at its head or in a heading: what stands under that
  line came with it (``inforce.graph.outline.last_under``). A line that was "substituted" may head
  older wording, so it stands for itself. Where the note does not say which it was ("Vide circular
  ..."), the line's own number does: RBI gives a letter ("2A.", "(1A)") to what it puts in between
  two others.
- A note that names the rules it is on ("Paras 15A and 15B inserted vide ..."): each of them.

The note itself came to the foot of the page with the change, so its line has the same date.

**Without a note.** RBI also changes a page and has no note on it. ``page_dates`` reads three more
signs from the text itself:

- The days of its versions at the head of the page: "Updated as on ...", "amended up to ...". One
  that is not after its issue is that of an older text which the page prints.
- A date behind "dated", anywhere on the page: the page was changed then, or later.
- A paragraph that links a held document by its title, where that document was issued after the
  page's last change: its wording cannot be older than the document it names. The title has to
  give the year of issue. "Master Circular - Token Files" is the title of every edition, and RBI
  may lead an old link to a newer one.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from itertools import dropwhile, takewhile

from inforce.graph.outline import last_under, put_in_between, rule_number
from inforce.ingest.rbi_pages import DATE, parse_date
from inforce.models import Doc, FootnoteMark, Paragraph

_VERB = (r"(?:I?nserted|Substituted|Deleted|Omitted|Added|Amended|Modified|Replaced|Introduced"
         r"|Repealed)\b")
# what follows the number of a note on a change: "Inserted with effect from ...", also "Paras 15A
# and 15B inserted vide ..." and just "Vide circular ..."
_CHANGE = re.compile(
    rf"\s*(?:{_VERB}|(?P<vide>Vide\b)|[A-Z][^.\[]{{0,120}}?\b(?:inserted|substituted|deleted|omitted|introduced"
    r"|renumbered)\b[^.]{0,40}\bvide\b)")
_NEW = re.compile(r"nserted|dded|ntroduced")
_RULES = re.compile(r"\b[Pp]ara(?:graph)?s?\s+(\d+[A-Z]*(?:(?:,\s*(?:and\s+)?|\s+and\s+)\d+[A-Z]*)*)")
_IBID = re.compile(r"\s*Ibid\b", re.IGNORECASE)
_FROM = re.compile(rf"\b(?:with\s+effect\s+from|w\.\s?e\.\s?f\.?)\s+({DATE})", re.IGNORECASE)
_DATED = re.compile(rf"(?:\bdated(?:\s+the)?|\d(?:dated)?)\s+({DATE})", re.IGNORECASE)
_SAID = re.compile(rf"(?:\b|(?<=\d))dated(?:\s+the)?\s+({DATE})", re.IGNORECASE)
_UPDATED = re.compile(r"\(updated as on [^)]*\)", re.IGNORECASE)
_VERSION = re.compile(rf"\b(?:updated\s+as\s+on|amended\s+up\s*to)\s+({DATE})", re.IGNORECASE)
_HEAD = 6  # paragraphs: below them such words are about another text
_UNMARKED = re.compile(rf"(?<=\s)(\d{{1,3}})\.\s*(?={_VERB})")


@dataclass(frozen=True)
class _Note:
    """A dated note on a change: whether wording was put in (None if the note does not say), and
    the rules it names as put in."""

    day: date
    new: bool | None
    rules: tuple[str, ...]


def _days(pattern: re.Pattern[str], text: str) -> set[date]:
    found = set()
    for m in pattern.finditer(text):
        try:
            found.add(parse_date(m[1]))
        except ValueError:
            continue
    return found


def _latest(pattern: re.Pattern[str], text: str) -> date | None:
    return max(_days(pattern, text), default=None)


def _spaced(text: str) -> str:
    """``text`` with "October 29,2008" as "October 29, 2008"."""
    return re.sub(r"\s*,\s*(?=\d{4}\b)", ", ", text)


def _is_note(p: Paragraph) -> bool:
    """True if ``p`` is a note at the foot of the page: it begins with its number, and then a
    space or the words of a change."""
    if p.number is not None or not p.footnotes or p.footnotes[0].start != 0:
        return False
    rest = p.text[p.footnotes[0].end :]
    return rest[:1].isspace() or bool(_CHANGE.match(rest) or _IBID.match(rest))


def _split(p: Paragraph) -> Iterator[tuple[str, str]]:
    """The notes in ``p``, each with its number. The page may have left a later number unmarked:
    "... dated May 2, 2025 13. Inserted vide ..."."""
    begins = {m.start: (m.text, m.end) for m in p.footnotes}
    begins |= {m.start(): (m[1], m.end()) for m in _UNMARKED.finditer(p.text)}
    starts = sorted(begins)
    for start, end in zip(starts, [*starts[1:], len(p.text)]):
        label, text = begins[start]
        yield label, p.text[text:end]


def _read(text: str) -> _Note | None:
    change = _CHANGE.match(text)
    text = _spaced(text)
    day = (_latest(_FROM, text) or _latest(_DATED, text)) if change else None
    if day is None:
        return None
    new = None if change["vide"] else _NEW.search(change[0]) is not None
    rules = _RULES.search(change[0]) if new else None
    return _Note(day, new, tuple(re.findall(r"\d+[A-Z]*", rules[1])) if rules else ())


def _every(paragraphs: list[Paragraph]) -> Iterator[tuple[str, str, _Note | None]]:
    """The line and the number of each note on the page and what it says, None where it cannot
    be read."""
    note: _Note | None = None
    for p in paragraphs:
        if not _is_note(p):
            note = None
            continue
        for label, text in _split(p):
            note = note if _IBID.match(text) else _read(text)
            yield p.para_id, label, note


def _notes(paragraphs: list[Paragraph]) -> dict[str, _Note]:
    """What each note number says, where it can be read."""
    out: dict[str, _Note] = {}
    unread: set[str] = set()
    for _, label, note in _every(paragraphs):
        if note is None:
            unread.add(label)
        elif (other := out.get(label)) is None:
            out[label] = note
        else:
            same = note.new is other.new
            out[label] = _Note(min(note.day, other.day), note.new if same else False, ())
    return {k: v for k, v in out.items() if k not in unread}


def _of_table(body: list[Paragraph], at: int, label: str) -> bool:
    """True if ``body[at]`` is a row of a table that has its own note ``label``, below a row that
    says "Notes"."""
    rows = takewhile(lambda p: p.kind == "table_row", body[at:])
    notes = dropwhile(lambda p: not re.fullmatch(r"Notes?\W*", p.text), rows)
    return any(re.match(rf"{re.escape(label)}(?!\w)", p.text) for p in notes)


def _brackets(body: list[Paragraph]) -> tuple[dict[tuple[int, int], int], list[tuple[int, int]]]:
    """The square brackets of the page, each by its paragraph and place in it: for a "[", the
    paragraph that closes it; and the "]" that close nothing."""
    closed: dict[tuple[int, int], int] = {}
    lone: list[tuple[int, int]] = []
    open_: list[tuple[int, int]] = []
    for i, p in enumerate(body):
        for m in re.finditer(r"[\[\]]", p.text):
            if m[0] == "[":
                open_.append((i, m.start()))
            elif open_:
                closed[open_.pop()] = i
            else:
                lone.append((i, m.start()))
    return closed, lone


def _last(body: list[Paragraph], at: int, mark: FootnoteMark, new: bool | None,
          closed: dict[tuple[int, int], int]) -> int:
    """The index of the last paragraph of the wording that ``mark`` in ``body[at]`` stands for."""
    p = body[at]
    behind = mark.end + len(p.text[mark.end :]) - len(p.text[mark.end :].lstrip())
    if (at, behind) in closed:
        return closed[at, behind]
    before = p.text[: mark.start].strip(" |.")
    whole = p.kind == "heading" or " " not in before or before.replace(" ", "") == rule_number(p)
    if new is None:
        new = put_in_between(p)
    if whole and (new or p.text[behind : behind + 1] == "["):
        return last_under(body, at)
    return at


def change_notes(doc: Doc) -> list[str]:
    """The page's notes on changes, each without its number."""
    return [text for p in doc.paragraphs if _is_note(p) for _, text in _split(p) if _CHANGE.match(text)]


def noted_days(doc: Doc) -> set[date]:
    """The dates that the page's notes on changes give, whichever wording they are on."""
    return {note.day for _, _, note in _every(doc.paragraphs) if note}


def head_days(doc: Doc) -> set[date]:
    """The days after its issue that the head of the page gives as those of its versions."""
    return {day for p in doc.paragraphs[:_HEAD] for day in _days(_VERSION, _spaced(p.text))
            if day > doc.issued}


def last_endnote(doc: Doc) -> date | None:
    """The latest date that a note on a change or the head of the page gives, or that the text gives
    behind "dated": the page was updated then, or later."""
    said = {day for p in doc.paragraphs if (day := _latest(_SAID, p.text))}
    return max(noted_days(doc) | head_days(doc) | said, default=None)


def added_later(doc: Doc) -> dict[str, date]:
    """``{para_id: date}``: the paragraphs whose held wording dates from no earlier than ``date``.
    Of several notes on one paragraph, the latest counts."""
    notes = _notes(doc.paragraphs)
    if not notes:
        return {}
    body = [p for p in doc.paragraphs if not _is_note(p)]
    closed, lone = _brackets(body)
    marked = [(at, mark, notes[mark.text]) for at, p in enumerate(body) for mark in p.footnotes
              if mark.text in notes and not _of_table(body, at, mark.text)]
    spans = [(at, _last(body, at, mark, note.new, closed), note.day) for at, mark, note in marked]
    for i, k in lone:
        above = [(at, note.day) for at, mark, note in marked if (at, mark.end) <= (i, k)]
        if above and not any(p.kind == "heading" for p in body[above[-1][0] + 1 : i + 1]):
            spans.append((above[-1][0], i, above[-1][1]))
    for note in notes.values():
        for rule in note.rules:
            places = [i for i, p in enumerate(body) if rule_number(p) == rule]
            if len(places) == 1:
                spans.append((places[0], last_under(body, places[0]), note.day))
    out: dict[str, date] = {}
    for first, last, day in spans:
        for p in body[first : last + 1]:
            out[p.para_id] = max(day, out.get(p.para_id, day))
    return out


def _words(text: str) -> str:
    return f" {' '.join(re.findall(r'[a-z0-9]+', _UPDATED.sub('', text).lower()))} "


def page_dates(docs: dict[str, Doc]) -> tuple[dict[str, date], dict[str, date]]:
    """Of the held ``docs``: ``{para_id: date}``, the paragraphs whose wording dates from no
    earlier than ``date``, by the page's endnotes or by a document the paragraph names; and
    ``{doc_id: date}``, the latest day on which a page is known to have been changed."""
    later: dict[str, date] = {}
    changed: dict[str, date] = {}
    for doc_id, doc in docs.items():
        later |= added_later(doc)
        for para_id, _, note in _every(doc.paragraphs):
            if note:
                later[para_id] = max(note.day, later.get(para_id, note.day))
        last = last_endnote(doc)
        since = max(doc.version_date, last or doc.version_date)
        for p in doc.paragraphs:
            for link in p.links:
                named = docs.get(link.target)
                if (named and named.issued > since
                        and str(named.issued.year) in _words(named.title).split()
                        and _words(named.title) in _words(link.text)):
                    later[p.para_id] = max(named.issued, later.get(p.para_id, named.issued))
                    last = max(named.issued, last or named.issued)
        if last is not None:
            changed[doc_id] = last
    return later, changed
