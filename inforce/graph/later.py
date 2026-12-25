"""Rules that bind some firms, or in some parts, only from a day after their first.

Many of RBI's Directions begin on the day they are issued, and give small firms or one paragraph
a later day. Until the last of these days the rule must not look as if it bound everyone, in full.

**The day** comes from RBI's clause. **Whom or what it is for** is said in a few plain words, which
stand here and not on RBI's page. So no pattern decides it: each clause of the kind is read once
and gets a line in ``READ``: the rule, the document that says it (the rule, or a later one that
puts a part off), a clue to find the clause by, the day, and the words. A line counts only while
that document has a paragraph with the clue and the day.

``unread_clauses`` finds clauses of the kind without a line, and lines without their clause.
``inforce graph build`` reports both, and shows nothing of either.

A duty with a day of its own ("a lender shall send its first return by ...") is not of the kind,
nor is what a rule says about contracts made before it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from inforce.graph.clauses import in_effect
from inforce.ingest.rbi_pages import DATE, parse_date
from inforce.models import Doc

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


@dataclass(frozen=True)
class Later:
    """From ``day`` on a rule also binds ``group``, or also applies in ``part``: one of the two."""

    day: date
    group: str | None = None
    part: str | None = None


@dataclass(frozen=True)
class Read:
    """One clause that has been read. With neither ``group`` nor ``part`` it is about other
    Directions than ``rule``."""

    rule: str
    said_in: str
    clue: str
    day: date
    group: str | None = None
    part: str | None = None


READ = (
    # Annex I lists the steps in which they had to follow, the last of them for this day
    Read("rbi:md:10563", "rbi:md:10563", "Govt.", date(2022, 3, 31),
         group="government-owned firms in full"),
    Read("rbi:md:12898", "rbi:md:12898", "compliance", date(2026, 4, 1),
         group="banks and payment firms"),
    Read("rbi:md:12898", "rbi:md:12898", "cross-border", date(2026, 10, 1),
         part="the rules for card payments abroad"),
    Read("rbi:md:12945", "rbi:md:12945", "guided by", date(2026, 1, 1)),
    Read("rbi:md:12945", "rbi:md:12945", "guided by", date(2026, 4, 1)),
    Read("rbi:md:12952", "rbi:md:12952", "Part B", date(2026, 1, 1), part="Part B on co-lending"),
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
)


def _stands(line: Read, held: dict[str, Doc]) -> bool:
    """True if the document of ``line`` still has a paragraph with its clue and its day."""
    doc = held.get(line.said_in)
    return doc is not None and any(
        line.clue in p.text and any(parse_date(d) == line.day for d in _ANY_DATE.findall(p.text))
        for p in doc.paragraphs)


def later_days(docs: Iterable[Doc], read: Sequence[Read] = READ) -> dict[str, list[Later]]:
    """By rule, whom or what it reaches only later, the soonest first."""
    held = {d.doc_id: d for d in docs}
    out: dict[str, list[Later]] = {}
    for line in sorted(read, key=lambda r: (r.rule, r.day)):
        if (line.group or line.part) and line.rule in held and _stands(line, held) \
                and line.day > in_effect(held[line.rule]):
            out.setdefault(line.rule, []).append(Later(line.day, line.group, line.part))
    return out


def unread_clauses(docs: Iterable[Doc], read: Sequence[Read] = READ) -> list[tuple[str, str, str]]:
    """``(document, paragraph, text)`` of each clause of the kind that has no line, and ``(rule,
    document, clue and day)`` of each line of a held rule whose clause is gone."""
    held = {d.doc_id: d for d in docs}
    known = {(r.said_in, r.day) for r in read}
    out = []
    for doc in held.values():
        for p in doc.paragraphs:
            days = {parse_date(m[1]) for c in _CLAUSES for m in c.finditer(p.text)} \
                if p.kind != "table_row" else set()
            if any(day > in_effect(doc) and (doc.doc_id, day) not in known for day in days):
                out.append((doc.doc_id, p.para_id, p.text))
    out += [(r.rule, r.said_in, f"{r.clue}, {r.day.isoformat()}")
            for r in read if r.rule in held and not _stands(r, held)]
    return sorted(out)
