"""How many of the documents we know of held on each day: the chart on the web page.

The app cannot count them. Most are known only from RBI's lists of withdrawn circulars, and its
files leave those out (inforce.index.bundle). So the numbers are worked out here, from the statuses
that inforce.graph.status gives, one entry for each address on RBI's site.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from typing import Any

from inforce.graph.status import Graph
from inforce.graph.withdrawal import WITHDRAWAL_DATE, WITHDRAWAL_NOTICE, notice_sentence
from inforce.store import Snapshot


def _iso(day: date | None) -> str | None:
    return day.isoformat() if day is not None else None


def _dates_of(snap: Snapshot, graph: Graph, known: set[str]) -> dict[str, set[date]]:
    """For each document, every date that anything says of it or of the other address of its page.
    Its status can change on no other day."""
    other = {a: b for md, nt in graph.numbered_twice() if graph.same_page(md, nt)
             for a, b in ((md, nt), (nt, md))}
    out: dict[str, set[date]] = defaultdict(set)

    def say(node: str | None, *days: date | None) -> None:
        if node in known:
            for i in (node, other.get(node, node)):
                out[i].update(d for d in days if d is not None)

    for i, d in graph.docs.items():
        say(i, d.issued, d.effective)
    for i, s in graph.stubs.items():
        say(i, s.date, s.listed_on)
    for i, first in graph.firsts.items():
        say(i, first.day)
    for e in snap.edges:
        dst = graph.resolve(e.dst)
        say(dst, e.effective, e.observed, e.deemed_until)
        if e.effective is None and dst in known:
            say(dst, graph.asked_from(dst, e))
    return out


def timeline(snap: Snapshot, graph: Graph) -> dict[str, Any]:
    """``graph`` must be of ``snap``. ``in_force`` and ``unknown`` say how many of the ``known``
    documents held, and for how many it is not known, from the day in the same place of ``days``
    until the next one. ``withdrawn`` gives, by day, how many RBI's lists say it withdrew; on the
    day of its notice ``rbi_count`` is the number the notice itself gives, of circulars that go on
    that day or, if the list marks them, later. We can tell fewer of them apart.
    ``as_of`` is the day those lists were read, the first one if there are more: what RBI has
    published since is in none of the files. None if the snapshot has no list."""
    known = [i for i in (*graph.docs, *graph.stubs) if graph.resolve(i) == i]
    dates = _dates_of(snap, graph, set(known))
    turns: dict[date, Counter[str]] = defaultdict(Counter)
    for node in known:
        before = None
        for day in (date.min, *sorted(dates[node])):
            now = graph.status_on(node, day).status
            if now != before:
                turns[day][now] += 1
                if before is not None:
                    turns[day][before] -= 1
                before = now
    held = turns.pop(date.min, Counter())
    rows: list[tuple[date, int, int]] = []
    for day, change in sorted(turns.items()):
        held.update(change)
        row = (held["in_force"], held["unknown"])
        if not rows or rows[-1][1:] != row:
            rows.append((day, *row))
    withdrawn = Counter(e.effective for e in snap.edges if e.type == "WITHDRAWN_BY"
                        and e.effective is not None and graph.resolve(e.dst) in dates)
    rbi_count = notice_sentence(graph.docs.get(WITHDRAWAL_NOTICE))[1]
    counted = {} if rbi_count is None else {WITHDRAWAL_DATE: {"rbi_count": rbi_count}}
    return {
        "as_of": _iso(min((x.fetched_on for x in snap.lists if x.fetched_on), default=None)),
        "known": len(known),
        "days": [day.isoformat() for day, _, _ in rows],
        "in_force": [n for _, n, _ in rows],
        "unknown": [n for _, _, n in rows],
        "withdrawn": [{"day": day.isoformat(), "circulars": n, **counted.get(day, {})}
                      for day, n in sorted(withdrawn.items())],
    }
