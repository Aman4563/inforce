"""Graph v1: canonical refs, explicit and withdrawn edges, stubs, list evidence, verification.

``inforce graph build`` reads the parsed snapshot and the held listing pages, and writes
``stubs.jsonl``, ``lists.jsonl`` and ``edges.jsonl`` (inforce.store.write_graph). It
regenerates only the edges the extractors own; an edge that is ``inferred`` or carries a
review (``review != "none"``) is carried over unchanged (pre-flight H4).
"""

from __future__ import annotations

import dataclasses
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from inforce.graph.extract import extract
from inforce.graph.verify import Verifier
from inforce.ingest.rbi_listings import ListingRow, md_list_snapshot, withdrawn_snapshots
from inforce.models import Edge, ListSnapshot

# Lock keys of the listing pages the graph reads. The lock keeps all three withdrawn lists
# as one page, rbi:list:wd; the graph's list nodes are rbi:list:wd_dor, _wd_rra and _wd_dos.
WITHDRAWN_KEY = "rbi:list:wd"
MD_LIST_KEY = "rbi:list:md"


class MissingListings(ValueError):
    def __init__(self, keys: list[str]) -> None:
        super().__init__(f"listings not held in the lock and raw folder: {', '.join(keys)}")
        self.keys = keys


def load_lists(lock) -> tuple[list[ListSnapshot], list[ListingRow]]:
    """The withdrawn lists and the Master Directions listing from the held raw pages, with
    ``fetched_on`` and ``first_seen`` from their lock entries, and their rows in order."""
    from inforce.ingest.fetch import HELD

    pages: dict[str, tuple[str, Any]] = {}
    missing = []
    for key in (WITHDRAWN_KEY, MD_LIST_KEY):
        entry = lock.entries.get(key)
        path = lock.raw_path(key)
        if entry is None or entry.status not in HELD or not path.exists():
            missing.append(key)
            continue
        pages[key] = (path.read_bytes().decode("utf-8", errors="replace"), entry)
    if missing:
        raise MissingListings(missing)

    def dated(snap: ListSnapshot, entry: Any) -> ListSnapshot:
        return dataclasses.replace(
            snap,
            fetched_on=date.fromisoformat(entry.fetched_on),
            first_seen=date.fromisoformat(entry.first_seen),
        )

    wd_html, wd_entry = pages[WITHDRAWN_KEY]
    md_html, md_entry = pages[MD_LIST_KEY]
    lists = [dated(s, wd_entry) for s in withdrawn_snapshots(wd_html).values()]
    lists.append(dated(md_list_snapshot(md_html), md_entry))
    return lists, [r for s in lists for r in s.rows]


@dataclass
class BuildResult:
    edges: list[Edge]
    report: dict[str, Any] = field(default_factory=dict)

    @property
    def failed(self) -> list[dict[str, Any]]:
        return self.report["failed"]


def carried_over(edges: list[Edge]) -> list[Edge]:
    """Edges a rebuild must keep as they are: inferred ones and any with a review."""
    return [e for e in edges if e.provenance == "inferred" or e.review != "none"]


def build_graph(snap, rows: list[ListingRow], previous: list[Edge]) -> BuildResult:
    """Extract and verify the graph of ``snap`` (whose ``lists`` hold the parsed lists),
    carry over ``previous`` reviewed and inferred edges, and report.

    Sets ``snap.stubs`` and ``snap.lists``; the caller writes them with the edges. An edge
    fails if it is not inferred, not rejected by a review, and does not verify.
    """
    snap.stubs = []
    result = extract(snap, rows)
    carried = carried_over(previous)
    keep = {e.edge_id for e in carried}
    edges = sorted(
        [e for e in result.edges if e.edge_id not in keep] + carried,
        key=lambda e: e.edge_id,
    )
    verifier = Verifier(snap)
    stubs = {s.doc_id: s for s in snap.stubs}
    failed, stub_dst = [], []
    for e in edges:
        if e.provenance != "inferred" and e.review != "rejected":
            check = verifier.verify(e)
            if not check.ok:
                failed.append(
                    {"edge_id": e.edge_id, "type": e.type, "src": e.src, "dst": e.dst,
                     "reasons": check.reasons}
                )
        dst = verifier.node(e.dst)
        if dst in stubs and stubs[dst].source in ("link", "ref"):
            stub_dst.append(
                {"edge_id": e.edge_id, "type": e.type, "src": e.src, "dst": dst,
                 "stub_source": stubs[dst].source}
            )
    report = {
        "edges": len(edges),
        "by_type": dict(sorted(Counter(e.type for e in edges).items())),
        "by_provenance": dict(sorted(Counter(e.provenance for e in edges).items())),
        "stub_dst_edges": stub_dst,
        "r10": result.r10,
        "failed": failed,
        "unresolved": result.unresolved,
        "carried": len(carried),
        "stubs": {
            "total": len(snap.stubs),
            "by_source": dict(sorted(Counter(s.source for s in snap.stubs).items())),
            "merged_rows": result.merged_rows,
        },
        "duplicate_edges": result.duplicate_edges,
        "written": False,
    }
    return BuildResult(edges, report)
