"""Write the shared in-force fixtures: tests/shared/graph_fixture.json and status_cases.json.

Both are contracts: inforce/graph/status.py and any later port must pass every case. The
graph is the one ``inforce graph build`` makes from the committed fixture pages and
listings (tests/graph/graph_fixtures.py); nothing is fetched and no date is read from the
clock. Each case's expected result is written out by hand below. The script computes every
case from the JSON graph alone, as a port would, and stops without writing if any result
differs from its expected one.

    uv run python scripts/export_shared_fixtures.py          # write both files
    uv run python scripts/export_shared_fixtures.py --check  # exit 1 if either is stale
"""

from __future__ import annotations

import dataclasses
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "graph"))

from graph_fixtures import (
    ALL,
    DL,
    LISTED_ON,
    SBR,
    build,
    carried_forward,
    fixture_lists,
    numbered,
    parse,
    rows_of,
)

from inforce.graph.edges import edge_id
from inforce.graph.status import Graph
from inforce.graph.stubs import wd_stub_id
from inforce.models import Doc, Edge, Paragraph, Stub
from inforce.store import Snapshot

SHARED = ROOT / "tests" / "shared"
GRAPH_PATH = SHARED / "graph_fixture.json"
CASES_PATH = SHARED / "status_cases.json"

GRAPH_DESCRIPTION = (
    "The graph that 'inforce graph build' makes from the committed RBI fixture pages and "
    "listings (tests/fixtures/rbi), the input of every case in status_cases.json. 'docs' are "
    "the held documents without their text; 'para_ids' lists each document's paragraphs in "
    "order (a paragraph id is '<doc_id>/<ordinal:04d>'). 'stubs' are nodes for documents not "
    "held: withdrawn-list rows, linked pages and refs that resolve to nothing held. 'edges' "
    "are every extracted edge, verified against its evidence; 'src' is the acting or newer "
    "node and 'dst' the affected or older one. Dates are ISO YYYY-MM-DD. Lists are sorted by "
    "id."
)

CASES_DESCRIPTION = (
    "Shared contract for the in-force calculator: inforce/graph/status.py and any later port "
    "must pass every case. Load graph_fixture.json; add the case's 'extra_stubs' to its "
    "stubs, and its 'extra_edges' to its edges (an extra edge replaces the edge with its "
    "edge_id); then status_on(node, on, audience) must equal 'expected' without "
    "'successors', and successors(node, on) must equal 'expected.successors'. "
    "NODES: a held document's id names it, and it wins over a stub with the same id; a stub "
    "names a held document that is one of its aliases or carries its ref, else itself; an "
    "alias names what its stub names; 'rbi:ref:<canonical ref>' names a held document "
    "carrying that ref. Any other id is an error. "
    "QUALIFYING EDGES into a node are verified, not reviewed 'rejected', and, if provenance "
    "is 'inferred', reviewed 'confirmed'. A verified inferred edge reviewed neither "
    "'confirmed' nor 'rejected' goes into 'possible' only and never changes a status. "
    "REPEALS sets 'repealed', WITHDRAWN_BY 'withdrawn', SUPERSEDES and CONSOLIDATES "
    "'superseded', RESCINDS_FOR 'repealed'. An edge with an audience counts only when the "
    "query's audience equals it; with audience null, one dated on or before 'on' adds the "
    "note '<verb> for <audience>' ('rescinded' for RESCINDS_FOR). AMENDS never changes a "
    "document's status. "
    "AN EDGE'S DATE is 'effective', or 'observed' when effective is null; such an edge adds "
    "the note '<kind> date not stated; on RBI's list by <observed>' when it decides or makes "
    "the status unknown (kind: withdrawal, supersession, consolidation, repeal, rescission, "
    "amendment). "
    "STATUS: (1) 'not_yet_effective' if on is before the start (a document's effective date, "
    "else its issue date; a stub's date; a stub with no date has no start). (2) Else the "
    "earliest qualifying edge dated on or before 'on' decides; on the same date REPEALS and "
    "RESCINDS_FOR outrank WITHDRAWN_BY, which outranks SUPERSEDES, CONSOLIDATES and AMENDS, "
    "then the lower edge_id wins. (3) Else 'unknown' if a qualifying edge with null "
    "effective has observed after 'on'. (4) Else 'in_force'. A paragraph takes its "
    "document's start and edges, plus the edges that target it; an AMENDS edge into it "
    "dated after the document's version_date supersedes it from its date, and one dated on "
    "or before is ignored (the held wording has it). If 'on' is before a held document's "
    "version_date and the status is not 'not_yet_effective', add the note 'wording as "
    "updated on <version_date>; wording in force on <on> not held'. Notes keep this order: "
    "audience notes, date notes, the wording note. "
    "RESULT: 'since' is the deciding edge's date, the start for 'in_force' (null for a stub "
    "with no date), null for 'not_yet_effective' and 'unknown'. 'by' is the deciding edge, "
    "or for 'unknown' the undated edges after 'on', by edge_id. 'pending' is the qualifying "
    "edges that count for the query's audience and have effective after 'on', by date then "
    "edge_id. 'possible' is sorted by edge_id. Each note appears once. "
    "SUCCESSORS: the document ids (a paragraph src stands for its document), sorted and "
    "unique, of qualifying SUPERSEDES, CONSOLIDATES and REPEALS edges into the node (for a "
    "paragraph also the AMENDS edges that supersede it), with no audience, dated on or "
    "before 'on', whose source document is 'in_force' on 'on'. "
    "Extra edges marked with extractor 'owner_review' are what an owner's review of a "
    "repeal clause produces; the others are fixture edges in another review or "
    "verification state."
)


# ------------------------------------------------------------------ the graph


def fixture_snapshot() -> Snapshot:
    snap, edges = build(*ALL)
    snap.edges = edges
    return snap


def graph_json(snap: Snapshot) -> dict[str, Any]:
    docs = []
    for d in sorted(snap.docs, key=lambda d: d.doc_id):
        row = d.to_dict(paragraphs=False)
        row["para_ids"] = [p.para_id for p in d.paragraphs]
        docs.append(row)
    return {
        "description": GRAPH_DESCRIPTION,
        "docs": docs,
        "stubs": [s.to_dict() for s in sorted(snap.stubs, key=lambda s: s.doc_id)],
        "edges": [e.to_dict() for e in sorted(snap.edges, key=lambda e: e.edge_id)],
    }


def _paragraph(para_id: str, doc_id: str) -> Paragraph:
    # The calculator reads only which document a paragraph belongs to.
    ordinal = int(para_id.rsplit("/", 1)[1])
    return Paragraph(para_id=para_id, doc_id=doc_id, ordinal=ordinal, number=None,
                     chapter=None, section=None, kind="text", text="", start=0, end=0)


def graph_from_fixture(graph: dict[str, Any], case: dict[str, Any]) -> Graph:
    """The Graph of a case: graph_fixture.json plus the case's extra stubs and edges."""
    docs = [
        Doc.from_dict({k: v for k, v in row.items() if k != "para_ids"},
                      paragraphs=[_paragraph(p, row["doc_id"]) for p in row["para_ids"]])
        for row in graph["docs"]
    ]
    stubs = [Stub.from_dict(s) for s in graph["stubs"] + case["extra_stubs"]]
    extra = [Edge.from_dict(e) for e in case["extra_edges"]]
    replaced = {e.edge_id for e in extra}
    edges = [Edge.from_dict(e) for e in graph["edges"] if e["edge_id"] not in replaced]
    return Graph(Snapshot(docs=docs, stubs=stubs, edges=edges + extra))


# ------------------------------------------------------------------ the cases


def _expected(status: str, since: date | None = None, by=(), pending=(), possible=(),
              notes=(), successors=()) -> dict[str, Any]:
    return {
        "status": status,
        "since": since.isoformat() if since else None,
        "by": list(by),
        "pending": list(pending),
        "possible": list(possible),
        "notes": list(notes),
        "successors": list(successors),
    }


def _case(name: str, node: str, on: date, expected: dict[str, Any], audience: str | None = None,
          extra_edges=(), extra_stubs=()) -> dict[str, Any]:
    return {
        "name": name,
        "node": node,
        "on": on.isoformat(),
        "audience": audience,
        "extra_edges": [e.to_dict() for e in extra_edges],
        "extra_stubs": [s.to_dict() for s in extra_stubs],
        "expected": expected,
    }


def cases(snap: Snapshot) -> list[dict[str, Any]]:
    """Every case, with its expected result written out by hand."""
    eid = edge_id
    para26 = numbered(parse("md12951"), "26").para_id
    notice = "rbi:nt:13170"
    psl = "rbi:ref:FIDD.CO.PLAN.BC.5/04.09.01/2020-21"
    second_amendment = "rbi:ref:FIDD.CO.PSD.BC.NO.08/04.09.001/2026-27"
    rra_row = next(r for r in rows_of(fixture_lists()) if r.source == "wd_rra" and not r.page_id)
    rra = wd_stub_id(rra_row.source, rra_row.date, rra_row.title)

    amend26 = eid("AMENDS", "rbi:nt:13755", para26, None)
    wd_dl = eid("WITHDRAWN_BY", notice, DL, None)
    wd_sbr = eid("WITHDRAWN_BY", notice, SBR, None)
    wd_at = eid("WITHDRAWN_BY", notice, "rbi:nt:12407", None)
    wd_rra = eid("WITHDRAWN_BY", "rbi:list:wd_rra", rra, None)
    sup_psl = eid("SUPERSEDES", "rbi:md:12799", psl, None)
    con = eid("CONSOLIDATES", "rbi:md:12799", second_amendment, None)
    rep = eid("REPEALS", "rbi:nt:13778", "rbi:md:12765", None)

    wd_dl_edge = next(e for e in snap.edges if e.edge_id == wd_dl)
    dl = {r: carried_forward(snap, r, "dl") for r in ("proposed", "confirmed", "rejected")}
    sbr = {r: carried_forward(snap, r, "sbr") for r in ("proposed", "confirmed")}
    early, _ = build("n13755", lists=False)  # a build that did not hold md12951
    (stale_12951,) = [s for s in early.stubs if s.doc_id == "rbi:md:12951"]

    sec_start, dl_start = date(2025, 11, 28), date(2025, 5, 8)
    listed = f"withdrawal date not stated; on RBI's list by {LISTED_ON.isoformat()}"
    d = date
    return [
        # amended, not yet effective: md12951 para 26 and amendment notice 13755
        _case("amended: para 26 before the amendment", para26, d(2026, 12, 21),
              _expected("in_force", sec_start, pending=[amend26])),
        _case("amended: para 26 the day before the amendment", para26, d(2027, 3, 31),
              _expected("in_force", sec_start, pending=[amend26])),
        _case("amended: para 26 superseded from the amendment's date", para26, d(2027, 4, 1),
              _expected("superseded", d(2027, 4, 1), by=[amend26],
                        successors=["rbi:nt:13755"])),
        _case("amended: the amendment before its effective date", "rbi:nt:13755",
              d(2026, 12, 21), _expected("not_yet_effective")),
        _case("amended: the amendment in force", "rbi:nt:13755", d(2027, 4, 1),
              _expected("in_force", d(2027, 4, 1))),
        _case("amended: the parent Direction keeps its status", "rbi:md:12951", d(2027, 4, 1),
              _expected("in_force", sec_start)),
        # mass withdrawal by notice 13170
        _case("withdrawn: Digital Lending the day before the notice", DL, d(2025, 11, 27),
              _expected("in_force", dl_start, pending=[wd_dl])),
        _case("withdrawn: Digital Lending by the notice", DL, d(2025, 11, 28),
              _expected("withdrawn", d(2025, 11, 28), by=[wd_dl])),
        _case("withdrawn: '@' row the day before its footnote date", "rbi:nt:12407",
              d(2025, 12, 31), _expected("in_force", d(2022, 11, 1), pending=[wd_at])),
        _case("withdrawn: '@' row from its footnote date", "rbi:nt:12407", d(2026, 1, 1),
              _expected("withdrawn", d(2026, 1, 1), by=[wd_at])),
        _case("withdrawn: an unverified edge decides nothing", DL, d(2026, 12, 21),
              _expected("in_force", dl_start),
              extra_edges=[dataclasses.replace(wd_dl_edge, verified=False)]),
        _case("withdrawn: a rejected edge decides nothing", DL, d(2026, 12, 21),
              _expected("in_force", dl_start),
              extra_edges=[dataclasses.replace(wd_dl_edge, review="rejected")]),
        # withdrawn, content carried forward: inferred edges need confirmation
        _case("carried forward: Digital Lending, proposed, is only possible", DL,
              d(2026, 12, 21),
              _expected("withdrawn", d(2025, 11, 28), by=[wd_dl],
                        possible=[dl["proposed"].edge_id]),
              extra_edges=[dl["proposed"]]),
        _case("carried forward: Digital Lending, confirmed, names its successor", DL,
              d(2026, 12, 21),
              _expected("withdrawn", d(2025, 11, 28), by=[wd_dl],
                        successors=["rbi:md:12957"]),
              extra_edges=[dl["confirmed"]]),
        _case("carried forward: Digital Lending, rejected, is not shown", DL, d(2026, 12, 21),
              _expected("withdrawn", d(2025, 11, 28), by=[wd_dl]),
              extra_edges=[dl["rejected"]]),
        _case("carried forward: Scale Based Regulation, proposed, is only possible", SBR,
              d(2026, 12, 21),
              _expected("withdrawn", d(2025, 11, 28), by=[wd_sbr],
                        possible=[sbr["proposed"].edge_id]),
              extra_edges=[sbr["proposed"]]),
        _case("carried forward: Scale Based Regulation, confirmed, same day: the withdrawal "
              "outranks the supersession", SBR, d(2025, 11, 28),
              _expected("withdrawn", d(2025, 11, 28), by=[wd_sbr],
                        successors=["rbi:md:12965"]),
              extra_edges=[sbr["confirmed"]]),
        # explicit supersession: PSL 2020 by md12799
        _case("psl: the 2020 Directions the day before the 2025 ones", psl, d(2025, 3, 31),
              _expected("in_force", d(2020, 9, 4), pending=[sup_psl])),
        _case("psl: the 2020 Directions superseded", psl, d(2025, 4, 1),
              _expected("superseded", d(2025, 4, 1), by=[sup_psl],
                        successors=["rbi:md:12799"])),
        _case("psl: the 2020 Directions named by their page id", "rbi:md:11959", d(2025, 4, 1),
              _expected("superseded", d(2025, 4, 1), by=[sup_psl],
                        successors=["rbi:md:12799"])),
        _case("psl: a consolidated amendment the day before its date", second_amendment,
              d(2026, 8, 6), _expected("not_yet_effective", pending=[con])),
        _case("psl: a consolidated amendment is superseded from its own date",
              second_amendment, d(2026, 8, 7),
              _expected("superseded", d(2026, 8, 7), by=[con], successors=["rbi:md:12799"])),
        # rule removed: notice 13778 repeals md12765
        _case("repealed: the day before the repeal", "rbi:md:12765", d(2026, 12, 3),
              _expected("in_force", d(2025, 1, 7), pending=[rep])),
        _case("repealed: from the repeal", "rbi:md:12765", d(2026, 12, 4),
              _expected("repealed", d(2026, 12, 4), by=[rep], successors=["rbi:nt:13778"])),
        # dates and notes
        _case("dates: wording held is a later version", "rbi:md:12951", d(2026, 1, 15),
              _expected("in_force", sec_start, notes=[
                  "wording as updated on 2026-07-01; wording in force on 2026-01-15 not held"])),
        _case("dates: before its issue date", "rbi:md:12957", d(2025, 11, 27),
              _expected("not_yet_effective")),
        _case("dates: undated withdrawal, before the list was seen", rra, d(2026, 12, 21),
              _expected("unknown", by=[wd_rra], notes=[listed])),
        _case("dates: undated withdrawal, once the list was seen", rra, LISTED_ON,
              _expected("withdrawn", LISTED_ON, by=[wd_rra], notes=[listed])),
        # a held document wins over a stub with its id
        _case("nodes: a held document wins over a stub with its id", "rbi:md:12951",
              d(2025, 11, 27), _expected("not_yet_effective"), extra_stubs=[stale_12951]),
    ]


# ------------------------------------------------------------------ output


def _dump(obj: Any) -> bytes:
    return (json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def render() -> dict[Path, bytes]:
    """Both files' bytes. Raises AssertionError if a case's result is not its expected one."""
    snap = fixture_snapshot()
    graph = graph_json(snap)
    all_cases = sorted(cases(snap), key=lambda c: c["name"])
    names = [c["name"] for c in all_cases]
    if len(names) != len(set(names)):
        raise AssertionError("case names must be unique")
    for case in all_cases:
        g = graph_from_fixture(graph, case)
        on = date.fromisoformat(case["on"])
        got = g.status_on(case["node"], on, case["audience"]).to_dict()
        got["successors"] = g.successors(case["node"], on)
        if got != case["expected"]:
            raise AssertionError(f"{case['name']}: got {got}, expected {case['expected']}")
    return {
        GRAPH_PATH: _dump(graph),
        CASES_PATH: _dump({"description": CASES_DESCRIPTION, "cases": all_cases}),
    }


def main(argv: list[str]) -> int:
    check = "--check" in argv
    stale = []
    for path, body in render().items():
        if path.exists() and path.read_bytes() == body:
            continue
        stale.append(path.name)
        if not check:
            path.write_bytes(body)
    if stale:
        print(("stale: " if check else "wrote: ") + ", ".join(stale))
    return 1 if check and stale else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
