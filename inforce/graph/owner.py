"""The owner's own edits to the graph: hand-written edges, drops and re-points.

Every edit is verified before anything is written, and every edit is recorded: the edge
file says what holds now, and ``review_log.jsonl`` in the snapshot folder says who changed
what on which date (one JSON line per action, appended, never rewritten).

- ``owner_edge`` makes a hand-written edge: ``review="confirmed"``, ``observed`` the day it
  is written, evidence from ``src``'s own document, and by default ``provenance="inferred"``
  (a link the owner draws, such as content carried into a consolidated Direction) with
  ``effective`` the source document's effective date, else its issue date.
- ``refusals`` lists what stops an edge from being written even before verification. An
  end named ``rbi:ref:<key>`` must be a held document: a ref stub exists only while an
  extracted edge names it, so an edge to one would drop out of the graph on a later
  rebuild with nothing said. An anchor must be a paragraph of the evidence document.
- A drop records the owner's rejection (``review="rejected"``) rather than deleting the
  edge, so a rebuild or a new proposal does not bring it back. A re-point rejects the old
  edge and writes a new one to the new ``dst``, verified like any other.
- A restore takes a rejection back: the edge must verify as it stands now, and is then
  ``confirmed``. It works on any rejected edge, a row of a list included, which ``add``
  cannot write.
- The log record of a rejection keeps what was judged (``judged``: the ends, the date and
  the evidence), so that ``rejection_is_stale`` can tell when a rebuild has since given the
  edge other evidence. The review session shows those edges again.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import date
from pathlib import Path
from typing import Any

from inforce.graph.edges import EDGE_TYPES, make_edge
from inforce.graph.status import Graph
from inforce.graph.verify import Verifier
from inforce.models import Edge, Evidence
from inforce.store import read_jsonl

LOG = "review_log.jsonl"
OWNER_EXTRACTOR = "owner_added"
REPOINT_EXTRACTOR = "owner_repointed"
# NEW_EDITION_OF is never written by hand: which edition is the next one follows from all that are
# known (inforce.graph.editions). A document that replaces another is a SUPERSEDES or an AMENDS.
WRITABLE_TYPES = tuple(t for t in EDGE_TYPES if t != "NEW_EDITION_OF")
_REF = "rbi:ref:"


class EdgeRefused(ValueError):
    """An edit that may not be written; ``reasons`` says why."""

    def __init__(self, reasons: list[str]) -> None:
        super().__init__("; ".join(reasons))
        self.reasons = reasons


def append_log(snapshot_dir: str | Path, record: dict[str, Any]) -> None:
    path = Path(snapshot_dir) / LOG
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n")


def read_log(snapshot_dir: str | Path) -> list[dict[str, Any]]:
    path = Path(snapshot_dir) / LOG
    if not path.exists():
        return []
    return read_jsonl(path)


def judged(edge: Edge) -> dict[str, Any]:
    """What an owner's verdict on ``edge`` is about."""
    return {"src": edge.src, "dst": edge.dst,
            "effective": edge.effective.isoformat() if edge.effective is not None else None,
            "evidence": {"doc_id": edge.evidence.doc_id, "quote": edge.evidence.quote}}


def last_judged(log: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """For each edge id, what its last logged rejection judged."""
    return {r["edge_id"]: r["judged"] for r in log if "judged" in r}


def rejection_is_stale(edge: Edge, last: dict[str, dict[str, Any]]) -> bool:
    """True if ``edge`` is rejected but what it now says is not what the owner rejected: a
    rebuild changed its ends, date or evidence, or gave it a new id (then no rejection is
    logged under it)."""
    return edge.review == "rejected" and last.get(edge.edge_id) != judged(edge)


def ref_end_refusal(graph: Graph, name: str, end: str) -> str | None:
    """Why an edge end named ``rbi:ref:<key>`` may not be written, or None for any other
    end (see the module docstring)."""
    if not end.startswith(_REF):
        return None
    target = graph.resolve(end)
    if target in graph.docs:
        return (f"{name} {end} names the held document {target}: use that id, so the edge "
                "does not hang on a ref stub")
    return (f"{name} {end} names no held document: a ref stub exists only while an "
            "extracted edge names it, so the edge would drop out of the graph on a rebuild; "
            "name a held document or a page id (rbi:md:<id>, rbi:nt:<id>)")


def refusals(snap, edge: Edge, graph: Graph | None = None) -> list[str]:
    """Why ``edge`` may not be written, before verification (see the module docstring)."""
    graph = graph or Graph(snap)
    out = []
    if edge.type not in WRITABLE_TYPES:
        out.append(f"{edge.type} edges are not written; use SUPERSEDES or AMENDS")
    for name, end in (("src", edge.src), ("dst", edge.dst)):
        reason = ref_end_refusal(graph, name, end)
        if reason is not None:
            out.append(reason)
    anchor = edge.evidence.anchor
    if anchor is not None:
        doc = next((d for d in snap.docs if d.doc_id == edge.evidence.doc_id), None)
        if doc is None or anchor not in {p.para_id for p in doc.paragraphs}:
            out.append(f"anchor {anchor} is not a paragraph of {edge.evidence.doc_id}")
    return out


def check(snap, edge: Edge, graph: Graph | None = None) -> Edge:
    """``edge`` with ``verified`` set, or EdgeRefused with every reason it may not be
    written: a refusal, or a failed verification."""
    reasons = refusals(snap, edge, graph)
    verifier = Verifier(snap)
    edge = dataclasses.replace(edge, evidence=dataclasses.replace(
        edge.evidence, matched_by=verifier.match_method(edge)))
    result = verifier.verify(edge)
    reasons += result.reasons
    if reasons:
        raise EdgeRefused(reasons)
    return dataclasses.replace(edge, verified=True)


def owner_edge(snap, *, type: str, src: str, dst: str, quote: str, on: date,
               provenance: str = "inferred", effective: date | None = None,
               anchor: str | None = None) -> Edge:
    """A hand-written edge (not yet checked; see ``check``). ``on`` is the day it is
    written, its ``observed``. ``effective`` defaults to the source document's effective
    date, else its issue date."""
    v = Verifier(snap)
    node = v.node(src)
    doc = v.docs.get(v.doc_of(node)) if node is not None else None
    if doc is None:
        raise EdgeRefused([f"src {src} is not a held document or one of its paragraphs"])
    if effective is None:
        effective = doc.effective or doc.issued
    return make_edge(
        type, src, dst, effective=effective, observed=on,  # type: ignore[arg-type]
        provenance=provenance, evidence=Evidence(doc.doc_id, quote, anchor),  # type: ignore[arg-type]
        extractor=OWNER_EXTRACTOR, review="confirmed",
    )


def add(snap, edge: Edge, on: date) -> tuple[list[Edge], dict[str, Any]]:
    """The edges with ``edge`` checked and written in (replacing an edge with its id), and
    the log record."""
    edge = check(snap, edge)
    before = next((e for e in snap.edges if e.edge_id == edge.edge_id), None)
    edges = [e for e in snap.edges if e.edge_id != edge.edge_id] + [edge]
    record = {"action": "add", "date": on.isoformat(), "edge_id": edge.edge_id,
              "type": edge.type, "src": edge.src, "dst": edge.dst,
              "replaced_review": before.review if before is not None else None}
    return edges, record


def _find(snap, edge_id: str) -> Edge:
    hit = next((e for e in snap.edges if e.edge_id == edge_id), None)
    if hit is None:
        raise EdgeRefused([f"no edge {edge_id} in edges.jsonl"])
    return hit


def drop(snap, edge_id: str, on: date) -> tuple[list[Edge], dict[str, Any]]:
    """The edges with ``edge_id`` rejected, and the log record."""
    old = _find(snap, edge_id)
    edges = [dataclasses.replace(e, review="rejected") if e.edge_id == edge_id else e
             for e in snap.edges]
    record = {"action": "drop", "date": on.isoformat(), "edge_id": edge_id,
              "review_before": old.review, "verified": old.verified, "judged": judged(old)}
    return edges, record


def restore(snap, edge_id: str, on: date) -> tuple[list[Edge], dict[str, Any]]:
    """The edges with the rejected edge ``edge_id`` confirmed, and the log record. Refused if
    the edge is not rejected or does not verify now."""
    old = _find(snap, edge_id)
    if old.review != "rejected":
        raise EdgeRefused([f"edge {edge_id} is not rejected (its review is {old.review!r})"])
    new = dataclasses.replace(old, review="confirmed")
    if old.provenance == "inferred":
        new = check(snap, dataclasses.replace(new, observed=on))
    else:  # the extractors' own edge: it may point at a ref stub, which they keep alive
        result = Verifier(snap).verify(new)
        if not result.ok:
            raise EdgeRefused(result.reasons)
        new = dataclasses.replace(new, verified=True)
    edges = [new if e.edge_id == edge_id else e for e in snap.edges]
    record = {"action": "restore", "date": on.isoformat(), "edge_id": edge_id,
              "review_before": old.review, "review_after": new.review, "type": new.type,
              "src": new.src, "dst": new.dst}
    return edges, record


def repoint(snap, edge_id: str, dst: str, on: date) -> tuple[list[Edge], dict[str, Any]]:
    """The edges with ``edge_id`` rejected and a checked copy pointing at ``dst`` written in
    its place, and the log record."""
    old = _find(snap, edge_id)
    new = make_edge(
        old.type, old.src, dst, effective=old.effective, observed=on, audience=old.audience,
        provenance=old.provenance, evidence=old.evidence, extractor=REPOINT_EXTRACTOR,
        review="confirmed",
    )
    if new.edge_id == old.edge_id:
        raise EdgeRefused([f"edge {edge_id} already points at {dst}"])
    new = check(snap, new)
    edges = [dataclasses.replace(e, review="rejected") if e.edge_id == edge_id else e
             for e in snap.edges if e.edge_id != new.edge_id] + [new]
    record = {"action": "repoint", "date": on.isoformat(), "edge_id": edge_id,
              "replaced_by": new.edge_id, "dst_before": old.dst, "dst_after": dst,
              "judged": judged(old)}
    return edges, record
