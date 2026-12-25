"""The days on which RBI changed a held text by its own word, and no link says how.

A page says when it was changed in two places: its head lists the days of its versions ("Updated
as on ..."), and notes at its foot date the changes themselves. Where a known amendment was issued
on such a day, or applies from it, that is the change. For the other days all that is known is
that the text changed, so before them it may have read otherwise.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

from inforce.graph.endnotes import noted_days
from inforce.graph.status import Graph, edge_date, qualifies
from inforce.ingest.rbi_pages import DATE, parse_date
from inforce.models import Doc
from inforce.store import Snapshot

_VERSION = re.compile(rf"\(updated\s+as\s+on\s+({DATE})", re.IGNORECASE)
_HEAD = 6  # paragraphs: below them the words are about another text


def update_days(doc: Doc) -> list[date]:
    """The days after its issue on which ``doc`` was changed, by its head and its notes."""
    days = {parse_date(d) for p in doc.paragraphs[:_HEAD] for d in _VERSION.findall(p.text)}
    return sorted(d for d in days | noted_days(doc) if d > doc.issued)


def updates(snap: Snapshot, graph: Graph) -> dict[str, list[date]]:
    """By held document, the ``update_days`` that no amendment of it explains. The two ids of one
    page share their amendments. ``graph`` must be of ``snap``."""
    twin = {a: b for md, nt in graph.numbered_twice() if graph.same_page(md, nt)
            for a, b in ((md, nt), (nt, md))}
    explained: dict[str, set[date | None]] = defaultdict(set)

    def explain(doc: str, by: str, day: date) -> None:
        node = graph.resolve(by) or by
        source = graph.docs.get(node)
        issued = source.issued if source is not None else (
            graph.stubs[node].date if node in graph.stubs else None)
        for i in (doc, twin.get(doc, doc)):
            explained[i] |= {day, issued}

    for e in snap.edges:
        if e.type == "AMENDS" and qualifies(e) and graph.resolve(e.dst) is not None:
            explain(graph.doc_of(e.dst), graph.doc_of(e.src), edge_date(e))
    for doc in graph.docs:
        for a in graph.every_document_amendment(doc):
            explain(doc, a.by, a.effective)
    found = {i: [d for d in update_days(doc) if d not in explained[i]]
             for i, doc in sorted(graph.docs.items())}
    return {i: days for i, days in found.items() if days}
