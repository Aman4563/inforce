"""What is open about a rule on a day. A test question needs one certain answer, so none may rest on
a rule that has an open question on the day it asks about, or of which it is not known if it applied.

``Doubts.about`` finds for one passage what the page shows for a document as "not known" or "in
force, with an open question". A passage is judged for itself, as the status of a gold item is: a
change to an annex that is not held concerns only the passages that name one. An exception that a
question leaves out is not looked at, since the answer does not depend on it.

``inforce.eval.drafting.load`` refuses a listed passage by it, and ``unsure`` names the drafts that
rest on such a rule.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date
from typing import TYPE_CHECKING

from inforce.eval import gold
from inforce.graph.status import edge_date

if TYPE_CHECKING:
    from inforce.eval.candidates import Candidate
    from inforce.eval.gold import Citation
    from inforce.graph.status import Graph
    from inforce.store import Snapshot

_ANNEX = re.compile(r"\bannex", re.IGNORECASE)


class Doubts:
    """The open questions of the rules in one snapshot."""

    def __init__(self, snap: Snapshot, graph: Graph) -> None:
        self._graph = graph
        self._edges = {e.edge_id: e for e in snap.edges}
        self._text = {p.para_id: p.text for d in snap.docs for p in d.paragraphs}

    def about(self, node: str, on: date, audience: str | None = None) -> str | None:
        """What is open about ``node``, a held paragraph or document, on ``on``. None if nothing is,
        also when it had surely ended by then or not begun."""
        found = self._graph.status_on(node, on, audience)
        if found.status == "unknown":
            return "it is not known if it applied"
        if found.status != "in_force":
            return None
        doc = self._graph.doc_of(node)
        day = self._graph.question_from.get(doc)
        if day is not None and day <= on:
            return f"RBI withdrew it only later, and from {day} on it may not have applied any more"
        if self._graph.may_begin_later(doc, on):
            return "it may have begun later"
        for x in self._graph.later.get(doc, ()):  # nothing on record says which passages a part has
            if x.day > on:
                return f"{x.group or x.part} only from {x.day}"
        if any(edge_date(self._edges[e]) <= on for e in found.possible):
            return "a link that may end it is not confirmed"
        apart = node in self._text and not _ANNEX.search(self._text[node])
        for a in self._graph.document_amendments(doc, on):
            if a.in_effect and not (a.why == "annex" and apart):
                return f"{a.by} may have changed it"
        return None


def unsure(cands: Iterable[Candidate], snap: Snapshot, graph: Graph) -> list[str]:
    """The drafts that cite a rule about which something is open on their day, or whose trap is one.
    Of each only its ``cand_id`` is given. A draft without a day, or that cites a document that is
    not held, is named by the check in code."""
    doubts, docs = Doubts(snap, graph), {d.doc_id: d for d in snap.docs}

    def is_open(c: Candidate, x: Citation | None) -> bool:
        doc = docs.get(x.doc_id) if x is not None else None
        if x is None or doc is None or c.as_of is None:
            return False
        where = gold._quote_para(x.quote, doc) or x.doc_id
        return doubts.about(where, c.as_of, c.entity) is not None

    return [c.cand_id for c in cands
            if any(is_open(c, x) for x in [*(c.citations or []), c.trap_source])]
