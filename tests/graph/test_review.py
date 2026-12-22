"""The owner's review: hand-written edges, drops and re-points (inforce.graph.owner), the
review session and the precision report (inforce.graph.review), and their CLI."""

from __future__ import annotations

import json
from pathlib import Path

from graph_fixtures import ALL, DL, SBR, build
from typer.testing import CliRunner

from inforce.cli import app
from inforce.graph.extract import repeal_clauses
from inforce.models import Edge
from inforce.store import Snapshot, write_graph, write_snapshot

DAY = "2026-12-22"
PSL_REF = "rbi:ref:FIDD.CO.PLAN.BC.5/04.09.01/2020-21"


def workspace(tmp_path: Path, edges: list[Edge] | None = None) -> Path:
    """A snapshot folder holding the fixture pages and their built graph."""
    snap, built = build(*ALL)
    snap.edges = built if edges is None else edges
    out = tmp_path / "snapshot"
    write_snapshot(Snapshot(docs=snap.docs), out)
    write_graph(snap, out)
    return out


def edges_of(folder: Path) -> dict[str, dict]:
    rows = (folder / "edges.jsonl").read_text(encoding="utf-8").splitlines()
    return {r["edge_id"]: r for r in map(json.loads, rows)}


def log_of(folder: Path) -> list[dict]:
    path = folder / "review_log.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def cli(*args: str):
    return CliRunner().invoke(app, ["edges", *args])


def clause(doc_id: str):
    snap, _ = build("md12957", "md12965", lists=False)
    return next(c for c in repeal_clauses(snap) if c.doc_id == doc_id)


def add(folder: Path, *extra: str, src=None, dst=DL, quote=None):
    c = clause("rbi:md:12957")
    return cli("add", "--type", "SUPERSEDES", "--src", src or c.para_id, "--dst", dst,
               "--quote", quote or c.quote, "--snapshot", str(folder), "--date", DAY, *extra)


# ------------------------------------------------------------------ edges add


def test_add_writes_a_verified_confirmed_edge_with_its_anchor(tmp_path):
    ws = workspace(tmp_path)
    before = edges_of(ws)
    result = add(ws, "--anchor", "rbi:md:12957/0004")
    assert result.exit_code == 0, result.output
    after = edges_of(ws)
    (new_id,) = set(after) - set(before)
    e = after[new_id]
    assert (e["type"], e["src"], e["dst"]) == ("SUPERSEDES", "rbi:md:12957/0012", DL)
    assert (e["provenance"], e["review"], e["extractor"]) == ("inferred", "confirmed",
                                                              "owner_added")
    assert (e["effective"], e["observed"], e["verified"]) == ("2025-11-28", DAY, True)
    assert e["evidence"] == {"doc_id": "rbi:md:12957", "quote": clause("rbi:md:12957").quote,
                             "anchor": "rbi:md:12957/0004"}
    assert log_of(ws) == [{"action": "add", "date": DAY, "edge_id": new_id,
                           "type": "SUPERSEDES", "src": "rbi:md:12957/0012", "dst": DL,
                           "replaced_review": None}]


def test_add_refuses_an_unverified_edge_loudly(tmp_path):
    ws = workspace(tmp_path)
    before = (ws / "edges.jsonl").read_bytes()
    cases = {
        "a quote not in the clause paragraph": {"quote": "Chapter III - Digital Lending"},
        "a quote cut inside a word": {"quote": "ith the issue of these Directions"},
    }
    for why, kw in cases.items():
        result = add(ws, **kw)
        assert result.exit_code == 1, why
        assert "refused, nothing written" in result.stderr and "quote" in result.stderr, why
    # an inferred link is a SUPERSEDES, never a REPEALS
    c = clause("rbi:md:12957")
    result = cli("add", "--type", "REPEALS", "--src", c.para_id, "--dst", DL, "--quote",
                 c.quote, "--snapshot", str(ws), "--date", DAY)
    assert result.exit_code == 1 and "SUPERSEDES, not REPEALS" in result.stderr
    result = cli("add", "--type", "NEW_EDITION_OF", "--src", c.para_id, "--dst", DL,
                 "--quote", c.quote, "--snapshot", str(ws), "--date", DAY)
    assert result.exit_code == 1 and "NEW_EDITION_OF edges are not written" in result.stderr
    assert (ws / "edges.jsonl").read_bytes() == before and log_of(ws) == []


def test_add_refuses_an_end_named_by_a_ref(tmp_path):
    ws = workspace(tmp_path)
    before = (ws / "edges.jsonl").read_bytes()
    result = add(ws, dst=PSL_REF)  # a ref stub: no held document carries the ref
    assert result.exit_code == 1
    assert f"dst {PSL_REF} names no held document" in result.stderr
    held = "rbi:ref:DOR.CRE.REC.NO.266/07.01.008/2025-26"  # md12957's own ref
    result = add(ws, dst=held)
    assert result.exit_code == 1
    assert f"dst {held} names the held document rbi:md:12957: use that id" in result.stderr
    assert (ws / "edges.jsonl").read_bytes() == before


def test_add_refuses_an_anchor_outside_the_document(tmp_path):
    ws = workspace(tmp_path)
    result = add(ws, "--anchor", "rbi:md:12965/0004")
    assert result.exit_code == 1
    assert "anchor rbi:md:12965/0004 is not a paragraph of rbi:md:12957" in result.stderr


def test_edges_commands_need_a_snapshot(tmp_path):
    result = add(tmp_path / "nowhere")
    assert result.exit_code == 1 and "inforce parse" in result.stderr
    result = cli("drop", "x", "--snapshot", str(tmp_path / "nowhere"))
    assert result.exit_code == 1 and "inforce parse" in result.stderr
    assert not (tmp_path / "nowhere").exists()


# ------------------------------------------------------------------ edges drop and repoint


def test_drop_records_the_rejection(tmp_path):
    ws = workspace(tmp_path)
    target = next(e for e in edges_of(ws).values() if e["type"] == "REPEALS")
    result = cli("drop", target["edge_id"], "--snapshot", str(ws), "--date", DAY)
    assert result.exit_code == 0, result.output
    after = edges_of(ws)[target["edge_id"]]
    assert after == {**target, "review": "rejected"}  # kept, so no rebuild brings it back
    assert log_of(ws) == [{"action": "drop", "date": DAY, "edge_id": target["edge_id"],
                           "review_before": "none", "verified": True}]
    result = cli("drop", "0000000000000000", "--snapshot", str(ws), "--date", DAY)
    assert result.exit_code == 1 and "no edge 0000000000000000" in result.stderr


def test_repoint_rejects_the_old_edge_and_writes_a_verified_one(tmp_path):
    ws = workspace(tmp_path)
    assert add(ws, dst=SBR).exit_code == 0  # the wrong Direction
    (wrong,) = [e for e in edges_of(ws).values() if e["dst"] == SBR and e["provenance"]
                == "inferred"]
    result = cli("repoint", wrong["edge_id"], "--dst", DL, "--snapshot", str(ws),
                 "--date", DAY)
    assert result.exit_code == 0, result.output
    after = edges_of(ws)
    assert after[wrong["edge_id"]]["review"] == "rejected"
    (moved,) = [e for e in after.values() if e["dst"] == DL and e["provenance"] == "inferred"]
    assert (moved["review"], moved["extractor"], moved["verified"]) == (
        "confirmed", "owner_repointed", True)
    assert moved["evidence"] == wrong["evidence"] and moved["src"] == wrong["src"]
    assert log_of(ws)[-1] == {"action": "repoint", "date": DAY, "edge_id": wrong["edge_id"],
                              "replaced_by": moved["edge_id"], "dst_before": SBR,
                              "dst_after": DL}


def test_repoint_refuses_what_does_not_verify(tmp_path):
    ws = workspace(tmp_path)
    assert add(ws, dst=SBR).exit_code == 0
    (e,) = [e for e in edges_of(ws).values() if e["dst"] == SBR and e["provenance"]
            == "inferred"]
    before = (ws / "edges.jsonl").read_bytes()
    # a DoR row of 2026-02-13 cannot have been superseded on 2025-11-28
    result = cli("repoint", e["edge_id"], "--dst", "rbi:nt:13297", "--snapshot", str(ws))
    assert result.exit_code == 1 and "before dst's issue date" in result.stderr
    result = cli("repoint", e["edge_id"], "--dst", PSL_REF, "--snapshot", str(ws))
    assert result.exit_code == 1 and "names no held document" in result.stderr
    assert (ws / "edges.jsonl").read_bytes() == before
