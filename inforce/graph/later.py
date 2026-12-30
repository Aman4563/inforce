"""When a rule begins, where that takes more than the day of its issue: rules that bind some firms, or in
some parts, only from a later day; rules that begin as a whole on a day that their page alone does not
give; and how long after its issue a rule may begin.

Many of RBI's Directions begin on the day they are issued, and give small firms or one paragraph
a later day. Until the last of these days the rule must not look as if it bound everyone, in full.

**The day** comes from RBI's clause. **Whom or what it is for** is said in a few plain words, which
stand here and not on RBI's page. So no pattern decides it. A language model has read each clause of the
kind once and written a line for it in ``READ``: the rule, the document that says it (the rule, or
another one), a clue to find the clause by, the day, and the words. Nobody has confirmed the lines yet. A line
counts only while that document has a paragraph with the clue and the day.

**Earlier by choice.** A few Directions let a firm begin before their first day, if it so decides. Their
status goes by the first day, from which they bind every firm (``Early``, ``early_starts``).

``unread_clauses`` finds clauses of the kind without a line, and lines without their clause.
``inforce graph build`` reports both, and shows nothing of either.

A duty with a day of its own ("a lender shall send its first return by ...") is not of the kind,
nor is what a rule says about contracts made before it.

**A rule known by number only** has no page here. Its day is that of its issue, and for some RBI's later
Directions say when the same rule began: those have a line too. For the others that is open for a while.
How long is measured on the held pages (``longest_wait``): the smallest number of whole years after its
issue by which each of those that name a first day of their own had begun.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from inforce.graph.clauses import in_effect
from inforce.ingest.rbi_pages import DATE, parse_date
from inforce.models import Doc, Stub

_BEGIN = r"shall\s+(?:come\s+into\s+(?:force|effect)|be(?:come)?\s+(?:effective|applicable))"
_FROM = rf"(?:on|from|with\s+effect\s+from)\s+({DATE})"
_THESE = r"(?:the|these)\s+(?:master\s+|amendment\s+)?directions"
_PLACE = r"(?:para(?:graph)?s?|part|item|chapter|section|clause|annex)"
_CLAUSES = tuple(re.compile(rf"\b{p}", re.IGNORECASE) for p in (
    # the Directions as a whole, for some; or "the Directions under Part B"
    rf"{_THESE}\s+(?:under\s+[\w\s-]{{1,20}}\s+)?{_BEGIN}\s+{_FROM}",
    # a part of them: "except for para 6, which shall ..."
    rf"{_PLACE}\b[^.;:]{{1,60}}?\s{_BEGIN}\s+{_FROM}",
    # a day by which all, or some, must comply
    rf"(?:comply|compliance)(?:\s+with\s+{_THESE})?\s+by\s+({DATE})",
    # a later document that puts a part off
    rf"timelines?\s+for\s+(?:implementation|compliance)\b[^.;]*?\bto\s+({DATE})",
))
_ANY_DATE = re.compile(DATE, re.IGNORECASE)
_CHOICE = re.compile(r"\b(?:an|any)\s+earlier\s+date\b|\bwhichever\s+is\s+earlier\b", re.IGNORECASE)


@dataclass(frozen=True)
class Later:
    """From ``day`` on a rule also binds ``group``, or also applies in ``part``: one of the two.
    ``said_in`` is the document that says so, if it is another one."""

    day: date
    group: str | None = None
    part: str | None = None
    said_in: str | None = None


@dataclass(frozen=True)
class First:
    """When a rule begins as a whole: on ``day``, or with an ``event`` of which the day is not known.
    ``said_in``: as in ``Later``."""

    day: date | None = None
    event: str | None = None
    said_in: str | None = None


@dataclass(frozen=True)
class Early:
    """A firm may begin with a rule before its first day: if it so decides, or, if ``along`` is given, once it
    begins with that rule."""

    along: str | None = None


@dataclass(frozen=True)
class Wait:
    """How long after its issue a rule began: of the ``held`` ones ``later`` name a day after it, the
    last of them ``days`` after it. ``years`` whole ones cover them all, and are never fewer than one."""

    held: int
    later: int
    days: int
    years: int


@dataclass(frozen=True)
class Read:
    """One clause that has been read: whom or what ``rule`` reaches only from ``day`` on, or the day or
    the ``event`` with which the ``whole`` of it begins, or that a firm may begin with it before that
    ``day`` (``early``, and ``along`` with which rule). With nothing of all that it is about other
    Directions than ``rule``."""

    rule: str
    said_in: str
    clue: str
    day: date | None = None
    group: str | None = None
    part: str | None = None
    whole: bool = False
    event: str | None = None
    early: bool = False
    along: str | None = None


READ = (
    # Annex I lists the steps in which they had to follow, the last of them for this day
    Read("rbi:md:10563", "rbi:md:10563", "Govt.", date(2022, 3, 31),
         group="government-owned firms in full"),
    Read("rbi:md:12898", "rbi:md:12898", "compliance", date(2026, 4, 1),
         group="banks and payment firms"),
    Read("rbi:md:12898", "rbi:md:12898", "cross-border", date(2026, 10, 1),
         part="the rules for card payments abroad"),
    Read("rbi:md:12942", "rbi:md:12942", "pre-payment", date(2026, 1, 1),
         part="paragraph 34, for loans approved or renewed"),
    Read("rbi:md:12945", "rbi:md:12945", "guided by", date(2026, 1, 1)),
    # paragraph 95 of that part
    Read("rbi:md:12952", "rbi:md:12952", "any earlier date", date(2026, 1, 1),
         part="Part B on co-lending (a firm may choose an earlier day)"),
    Read("rbi:md:13751", "rbi:md:13751", "small", date(2028, 4, 1), group="small operators"),
    Read("rbi:nt:10999", "rbi:nt:10999", "comply", date(2018, 6, 30), group="larger firms"),
    Read("rbi:nt:10999", "rbi:nt:10999", "comply", date(2018, 9, 30), group="smaller firms"),
    Read("rbi:nt:12300", "rbi:nt:12342", "timeline", date(2022, 10, 1),
         part="paragraphs 6(a)(vi), 6(b)(v) and 9(b)(ii)"),
    # its own clause says "ninety days"; the page it amends gives the day
    Read("rbi:nt:12721", "rbi:md:11137", "effective", date(2024, 11, 15),
         part="the one-day limit on held funds"),
    Read("rbi:nt:12848", "rbi:nt:12848", "para 17", date(2025, 6, 15), part="paragraph 17"),
    Read("rbi:nt:12848", "rbi:nt:12848", "para 6", date(2025, 11, 1), part="paragraph 6"),
    # four Directions of 2025 whose pages are not held. RBI took them over into those of November 28,
    # 2025, which still say from when each of them applied
    Read("rbi:nt:12873", "rbi:md:12957", "Effective Date", date(2025, 10, 1), whole=True),
    Read("rbi:nt:12878", "rbi:md:12942", "pre-payment", date(2026, 1, 1),
         part="its limits on pre-payment charges, for loans approved or renewed"),
    Read("rbi:nt:12888", "rbi:md:12952", "any earlier date", date(2026, 1, 1),
         group="firms that chose no earlier day"),
    Read("rbi:nt:12889", "rbi:md:12945", "NFB", date(2026, 4, 1),
         group="firms that chose no earlier day"),
    # issued three weeks after the day from which it applies
    Read("rbi:nt:632", "rbi:nt:632", "stand amended", date(2002, 3, 31), whole=True),
    Read("rbi:md:10598", "rbi:md:10598", "Official Gazette", event="a notice in the Official Gazette"),
    # four amendments of January 2026. The second goes with the first, whose risk weights use its terms
    Read("rbi:nt:13244", "rbi:nt:13244", "an earlier date", date(2026, 4, 1), early=True),
    Read("rbi:nt:13245", "rbi:nt:13245", "whichever is earlier", date(2026, 4, 1), early=True, along="rbi:nt:13244"),
    Read("rbi:nt:13255", "rbi:nt:13255", "an earlier date", date(2026, 4, 1), early=True),
    Read("rbi:nt:13263", "rbi:nt:13263", "an earlier date", date(2026, 4, 1), early=True),
)


def _stands(line: Read, held: dict[str, Doc]) -> bool:
    """True if the document of ``line`` still has a paragraph with its clue and its day, and with the title
    of the rule that it goes ``along`` with."""
    doc, other = held.get(line.said_in), held.get(line.along or line.said_in)
    return doc is not None and other is not None and any(
        line.clue in p.text and (line.along is None or other.title in p.text)
        and (line.day is None or line.day in _days(p.text)) for p in doc.paragraphs)


def _days(text: str) -> set[date | None]:
    return {parse_date(d) for d in _ANY_DATE.findall(text)}


def _begin(docs: Iterable[Doc], stubs: Iterable[Stub]) -> dict[str, date]:
    """By rule, the day on which it is taken to begin if nothing else is read."""
    return ({s.doc_id: s.date for s in stubs if s.date is not None}
            | {d.doc_id: in_effect(d) for d in docs})


def _elsewhere(line: Read) -> str | None:
    return line.said_in if line.said_in != line.rule else None


def later_days(docs: Iterable[Doc], read: Sequence[Read] = READ, stubs: Iterable[Stub] = ()
               ) -> dict[str, list[Later]]:
    """By rule, whom or what it reaches only later, the soonest first."""
    held = {d.doc_id: d for d in docs}
    begin = _begin(held.values(), stubs)
    out: dict[str, list[Later]] = {}
    for line in sorted((r for r in read if r.group or r.part), key=lambda r: (r.rule, r.day)):
        if line.rule in begin and line.day > begin[line.rule] and _stands(line, held):
            out.setdefault(line.rule, []).append(
                Later(line.day, line.group, line.part, _elsewhere(line)))
    return out


def first_days(docs: Iterable[Doc], read: Sequence[Read] = READ, stubs: Iterable[Stub] = ()
               ) -> dict[str, First]:
    """By rule, how it begins as a whole, for those with a line that says it."""
    held = {d.doc_id: d for d in docs}
    begin = _begin(held.values(), stubs)
    return {r.rule: First(r.day, r.event, _elsewhere(r)) for r in read
            if (r.whole or r.event) and r.rule in begin and _stands(r, held)}


def early_starts(docs: Iterable[Doc], read: Sequence[Read] = READ) -> dict[str, Early]:
    """By held rule, that a firm may begin with it before its first day."""
    held = {d.doc_id: d for d in docs}
    return {r.rule: Early(r.along) for r in read if r.early and r.rule in held
            and r.day == in_effect(held[r.rule]) and _stands(r, held)}


def years_after(day: date, years: int) -> date:
    """The same day of a later year, and March 1 for a February 29 that the year does not have."""
    try:
        return day.replace(year=day.year + years)
    except ValueError:
        return date(day.year + years, 3, 1)


def longest_wait(docs: Iterable[Doc]) -> Wait:
    """See the module docstring. A rule with no first day of its own begins with its issue."""
    docs = list(docs)
    later = [(d.issued, d.effective) for d in docs if d.effective is not None and d.effective > d.issued]
    years = 1
    while any(years_after(issued, years) < first for issued, first in later):
        years += 1
    return Wait(len(docs), len(later), max(((b - a).days for a, b in later), default=0), years)


def unread_clauses(docs: Iterable[Doc], read: Sequence[Read] = READ, stubs: Iterable[Stub] = ()
                   ) -> list[tuple[str, str, str]]:
    """``(document, paragraph, text)`` of each clause of the kind that has no line, and ``(rule,
    document, clue and day)`` of each line whose clause is gone. Of a rule known by number only
    that is said if the document of the line is held."""
    held = {d.doc_id: d for d in docs}
    known = {(r.said_in, r.day) for r in read}
    out = []
    for doc in held.values():
        for p in doc.paragraphs:
            if p.kind == "table_row":
                continue
            first = in_effect(doc)
            days = {day for c in _CLAUSES for m in c.finditer(p.text) if (day := parse_date(m[1])) > first}
            if first > doc.issued and _CHOICE.search(p.text) and first in _days(p.text):
                days.add(first)
            if any((doc.doc_id, day) not in known for day in days):
                out.append((doc.doc_id, p.para_id, p.text))
    numbered = {s.doc_id for s in stubs}
    out += [(r.rule, r.said_in, f"{r.clue}, {r.day.isoformat()}" if r.day is not None else r.clue)
            for r in read if (r.rule in held or (r.rule in numbered and r.said_in in held))
            and not _stands(r, held)]
    return sorted(out)
