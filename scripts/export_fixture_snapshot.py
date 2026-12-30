"""Write tests/fixtures/snapshot: a small snapshot for the search tests.

It is made only from pages and lists this repo already holds: the golden documents
(tests/golden), the cut Digital Lending page (tests/fixtures/rbi/nt12848.html), the cut
withdrawal notice (n13170.html) and the cut listings. No other RBI text is added. The graph is
the one ``inforce graph build`` makes from them, cut to 20 stubs.

One edge is test data. RBI withdrew the Digital Lending Directions, 2025 and did not name what
replaced them; that the Credit Facilities Directions carry them on is an inference a person has
to confirm, and nobody has. The tests need a confirmed edge, so this snapshot has one, with the
extractor ``TEST_EDGE``. It must never be copied into real data.

    uv run python scripts/export_fixture_snapshot.py
"""

from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests" / "graph"), str(ROOT / "tests" / "index")]

from graph_fixtures import EXTRA, FIX, carried_forward, fixture_lists, parse, rows_of
from index_fixtures import golden_docs

from inforce.graph import build_graph
from inforce.graph.status import Graph
from inforce.graph.verify import Verifier
from inforce.ingest.rbi_pages import parse_page
from inforce.models import ListSnapshot
from inforce.store import Snapshot, write_graph, write_snapshot

OUT = ROOT / "tests" / "fixtures" / "snapshot"
TEST_EDGE = "test_data_not_owner_confirmed"

STUBS = frozenset({
    # withdrawn on 28 November 2025, or on 1 January 2026 (12407)
    "rbi:nt:12848", "rbi:nt:12550", "rbi:nt:12030", "rbi:nt:12835", "rbi:nt:12836",
    "rbi:nt:12669", "rbi:md:10564", "rbi:nt:12407",
    "rbi:md:12765",  # repealed by a named successor
    # on a withdrawn list that gives no date, so unknown until the day the list was seen
    "rbi:nt:12711", "rbi:nt:12735", "rbi:nt:11564", "rbi:nt:13295", "rbi:nt:13297",
    "rbi:wd:8aa4d3ed8e5b", "rbi:wd:8d9493fd7728",
    # known by their number only, and superseded or consolidated
    "rbi:ref:FIDD.CO.PLAN.BC.5/04.09.01/2020-21",
    "rbi:ref:CO.FIDD.PCD.NO.S725/04.09.001/2022-23",
    "rbi:ref:DOR.CRE.REC.69/07.10.002/2024-25",
    "rbi:ref:FIDD.CO.PLAN.BC.NO.15/04.09.01/2021-22",
})


def _cut(lst: ListSnapshot, keep: set[str]) -> ListSnapshot:
    """``lst`` with only the rows that name a node in ``keep``."""
    rows = [i for i, s in enumerate(lst.stub_ids) if s in keep]
    return dataclasses.replace(
        lst,
        row_titles=[lst.row_titles[i] for i in rows],
        stub_ids=[lst.stub_ids[i] for i in rows],
        row_dates=[lst.row_dates[i] for i in rows],
        row_refs=[lst.row_refs[i] for i in rows],
        superseded_by=[lst.superseded_by[i] for i in rows] if lst.superseded_by else [],
    )


def fixture_snapshot() -> Snapshot:
    lists = fixture_lists()
    page = parse_page((FIX / "nt12848.html").read_text(encoding="utf-8"), EXTRA["n12848"])
    snap = Snapshot(docs=[*golden_docs(), page, parse("n13170")], lists=lists)
    snap.edges = build_graph(snap, rows_of(lists), []).edges

    snap.stubs = [s for s in snap.stubs if s.doc_id in STUBS]
    if {s.doc_id for s in snap.stubs} != STUBS:
        raise AssertionError(f"no such stub: {STUBS - {s.doc_id for s in snap.stubs}}")
    graph = Graph(snap)
    snap.edges = [e for e in snap.edges if graph.resolve(e.dst) is not None]
    snap.lists = [_cut(x, STUBS | {d.doc_id for d in snap.docs}) for x in snap.lists]

    # carried_forward looks for the successor's repeal clause; both ends are held here
    edge = dataclasses.replace(carried_forward(snap, "confirmed"), extractor=TEST_EDGE)
    snap.edges.append(edge)
    bad = [e.edge_id for e in snap.edges if not Verifier(snap).verify(e).ok or not e.verified]
    if bad:
        raise AssertionError(f"edges that do not verify: {bad}")
    return snap


def write(out: Path = OUT) -> None:
    snap = fixture_snapshot()
    write_snapshot(snap, out)
    write_graph(snap, out)
    for f in out.glob("*.jsonl"):
        f.chmod(0o644)  # they are written through private temporary files


if __name__ == "__main__":
    write()
    print(f"wrote {OUT.relative_to(ROOT)}")
