"""From which day it is open whether a document still applied, if nothing but RBI's notice of
November 28, 2025 is known to have ended it.

The notice (inforce.graph.withdrawal) withdrew thousands of circulars in one go, and says of them that
RBI had taken their content into new Directions or no longer needed them. So its day is the last one on
which such a circular can have ended, and it may have stopped applying years before. ``question_from``
gives the day from which that is open:

- the first July 1 after its issue, because RBI collected its circulars anew on every July 1. A row of
  a list that has only the day of an update counts from that day: RBI had it in use then. So does a
  document that RBI amended later, from the issue of the last amendment that is linked to it;
- for Directions issued from 2016 on (``is_direction``) there is no such day, as RBI kept them up to
  date. If later Directions have the same name, it is the day of those;
- an amendment is not in question as long as a text that it amends is in force, and not in question
  itself. A link says what it amends. So does a yearly print that names it in a footnote, "Inserted vide
  ...": RBI had it in the rules on the day of that print, and so on every day before.

A document that has another known end has none. An open question about its end is not one.
A row of a list that names the document and gives no day is such an end: RBI had withdrawn the document
by the day on which the list was read, and since when is not known. All is certain up to the same first
July 1 (``inforce.graph.status``, ``asked_from``), but from then on the status itself is "unknown".
``inforce.graph.status`` adds a note from that day on. The status stays "in force": RBI had not withdrawn
the document yet.
"""

from __future__ import annotations

import re
from datetime import date
from typing import TYPE_CHECKING

from inforce.graph.withdrawal import WITHDRAWAL_NOTICE

if TYPE_CHECKING:
    from inforce.graph.status import Graph

KEPT_FROM = 2016  # the year of RBI's first Master Directions
_UPDATED = re.compile(r"\(updated as on [^)]*\)", re.IGNORECASE)
_OWN_NAME = re.compile(r"\s*(?:master\s+directions?|reserve\s+bank\s+of\s+india)\b", re.IGNORECASE)
_DIRECTIONS = re.compile(r"\bdirections?\b", re.IGNORECASE)
# a circular about Directions: "Review of ...", "... Directions, 2018 : Clarifications"
_ABOUT = re.compile(r"\b(?:amend(?:ed|ments?)|review|clarifications?|modifications?|extension)\b", re.IGNORECASE)
_COMMON = frozenset({"master", "direction", "directions", "reserve", "bank", "of", "india", "on", "the"})


def is_direction(title: str) -> bool:
    """True if the title is the name of Directions, and not that of a circular about some."""
    return (_OWN_NAME.match(title) is not None and _DIRECTIONS.search(title) is not None
            and _ABOUT.search(title) is None)


def _name(title: str) -> tuple[tuple[str, ...], int | None]:
    """The words in the name of Directions that others do not have, and their year."""
    title = _UPDATED.sub("", title.lower())
    year = re.search(r"\b20\d\d\b", title)
    return tuple(w for w in re.findall(r"[a-z]+", title) if w not in _COMMON), int(year[0]) if year else None


def next_july(day: date) -> date:
    """The first July 1 after ``day``."""
    july = date(day.year, 7, 1)
    return july if day < july else date(day.year + 1, 7, 1)


def _kept(graph: Graph) -> dict[str, date]:
    """The Directions that RBI kept up to date, each with the day of later ones of the same name, or
    ``date.max``."""
    named = []
    for node in (*graph.docs, *graph.stubs):
        day = graph.issue_day(node) if graph.resolve(node) == node else None
        if day is not None and day.year >= KEPT_FROM and is_direction(graph.title(node)):
            named.append((node, day, *_name(graph.title(node))))
    out = {}
    for node, day, words, year in named:
        # with no year in its title, and the name of earlier ones: a circular about those
        if year is None and any(d < day and w and words[:len(w)] == w for _, d, w, _ in named):
            continue
        out[node] = min((d for _, d, w, y in named if w == words and year and y and y > year), default=date.max)
    return out


class _Questions:
    def __init__(self, graph: Graph) -> None:
        self.graph, self.kept = graph, _kept(graph)
        self.amended, self.printed = graph.amended_documents(), graph.printed_amendments()

    def day(self, node: str, path: frozenset[str] = frozenset()) -> date:
        """The first day on which it is open whether ``node`` still applied, ``date.max`` if none is.
        ``path`` is what was asked on the way here: a text says nothing for its own amendment."""
        ends, issued, used = self.graph.known_ends(node), self.graph.issue_day(node), self.graph.in_use(node)
        if issued is None or used is None or not ends or any(e.src != WITHDRAWAL_NOTICE for e in ends):
            return date.max
        if node in self.kept:
            return self.kept[node]
        day, path = next_july(used), path | {node}
        for text in sorted(self.printed.get(node, set()) - path):  # even if nothing was certain in between
            printed = self.graph.issue_day(text)
            day = max(day, self.certain_until(text, max(printed or issued, issued), path))
        texts = self.amended.get(node, set()) - path
        while (until := max((self.certain_until(t, day, path) for t in texts), default=day)) > day:
            day = until
        return day

    def certain_until(self, node: str, day: date, path: frozenset[str]) -> date:
        """The first day after ``day`` on which ``node`` is not in force or is in question. ``day``
        itself, if that is so on it."""
        if day == date.max or self.graph.bare_status(node, day).status != "in_force":
            return day
        return max(day, min(self.day(node, path), self.graph.next_turn(node, day)))


def question_from(graph: Graph) -> dict[str, date]:
    """See above: by document, for those that have such a day."""
    questions = _Questions(graph)
    days = {n: questions.day(n) for n in sorted({*graph.docs, *graph.stubs}) if graph.resolve(n) == n}
    # once it ended, or that is asked for another reason, this question is none
    return {n: day for n, day in days.items() if day < graph.next_turn(n, date.min)}
