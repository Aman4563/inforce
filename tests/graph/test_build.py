"""`inforce graph build` on a fixture snapshot, lock and raw folder (no network)."""

from __future__ import annotations

import dataclasses
import json
import shutil
from datetime import date
from pathlib import Path

from graph_fixtures import ALL, FIX, LISTED_ON, fixture_lists, parse, rows_of
from typer.testing import CliRunner

from inforce.cli import app
from inforce.graph import build_graph
from inforce.graph.edges import make_edge
from inforce.graph.extract import repeal_clauses
from inforce.ingest.lock import Lock
from inforce.models import Edge, Evidence, LockEntry
from inforce.store import Snapshot, write_snapshot

LISTINGS = {"rbi:list:wd": "withdrawn.html", "rbi:list:md": "md_list.html"}


def workspace(tmp_path: Path, names=ALL, listings=LISTINGS) -> dict[str, str]:
    snap_dir = tmp_path / "snapshot"
    write_snapshot(Snapshot(docs=[parse(n) for n in names]), snap_dir)
    lock = Lock.load(tmp_path / "corpus.lock", raw_dir=tmp_path / "raw")
    for key, name in listings.items():
        lock.raw_path(key).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(FIX / name, lock.raw_path(key))
        lock.entries[key] = LockEntry(
            doc_key=key, url="https://www.rbi.org.in/", fetched_on="2026-12-23",
            first_seen=LISTED_ON.isoformat(), raw_sha256=None, content_sha256=None,
            etag=None, last_modified=None, status="ok",
        )
    lock.save()
    return {"snapshot": str(snap_dir), "lock": str(lock.path), "raw": str(lock.raw_dir)}


def run(ws: dict[str, str]):
    args = ["graph", "build", "--snapshot", ws["snapshot"], "--lock", ws["lock"],
            "--raw-dir", ws["raw"]]
    return CliRunner().invoke(app, args)


def read_edges(snap_dir: str) -> list[dict]:
    text = (Path(snap_dir) / "edges.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def test_graph_build_writes_files_and_reports(tmp_path):
    ws = workspace(tmp_path)
    result = run(ws)
    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)
    for name in ("stubs.jsonl", "lists.jsonl", "edges.jsonl"):
        assert (Path(ws["snapshot"]) / name).exists()
    assert report["written"] is True and report["failed"] == []
    assert report["by_type"]["WITHDRAWN_BY"] == 23
    assert report["by_provenance"]["withdrawn_no_successor"] == 23
    assert sum(report["by_type"].values()) == report["edges"] == len(read_edges(ws["snapshot"]))
    assert report["notice_13170"] == {
        "notice": "rbi:nt:13170", "cutoff": "2025-11-28", "rows": 8, "nodes": 8,
        "stated": 9445, "difference": 8 - 9445,
    }
    stub_dst = {(x["type"], x["dst"], x["stub_source"]) for x in report["stub_dst_edges"]}
    assert ("REPEALS", "rbi:md:12765", "link") in stub_dst
    assert ("SUPERSEDES", "rbi:ref:FIDD.CO.PLAN.BC.5/04.09.01/2020-21", "ref") in stub_dst
    lists = [json.loads(x) for x in (Path(ws["snapshot"]) / "lists.jsonl").read_text().splitlines()]
    dor = next(x for x in lists if x["list_id"] == "rbi:list:wd_dor")
    assert dor["first_seen"] == "2026-12-22" and dor["fetched_on"] == "2026-12-23"
    assert dor["footnotes"] == ["@-circulars shall be repealed with effect from January 01, 2026"]
    # an undated list edge is observed from the page's first_seen, not its fetched_on, so a
    # re-fetch of the listing does not move it
    undated = [e for e in read_edges(ws["snapshot"])
               if e["type"] == "WITHDRAWN_BY" and e["effective"] is None]
    assert undated and {e["observed"] for e in undated} == {"2026-12-22"}


def test_unverified_explicit_edge_fails_build(tmp_path):
    ws = workspace(tmp_path, names=[n for n in ALL if n != "n13170"])
    result = run(ws)
    assert result.exit_code == 1
    report = json.loads(result.stdout)
    assert report["written"] is False
    assert not (Path(ws["snapshot"]) / "edges.jsonl").exists()
    failed = report["failed"]
    # DoR rows 44-50 quote the notice, which is not held. (The "@" row 208 quotes the list
    # footnote; its src resolves here because md12965 para 69 links the notice by its ref,
    # which makes rbi:nt:13170 an alias of that ref stub.)
    assert len(failed) == 7
    assert all(f["type"] == "WITHDRAWN_BY" and f["src"] == "rbi:nt:13170" for f in failed)
    assert all(
        f["reasons"] == ["evidence rbi:nt:13170 is not a held document or list"] for f in failed
    )
    assert not any(f["carried"] for f in failed)


def test_build_keeps_reviewed_and_inferred_edges(tmp_path):
    ws = workspace(tmp_path)
    assert run(ws).exit_code == 0
    edges = read_edges(ws["snapshot"])
    target = next(e for e in edges if e["type"] == "REPEALS")
    target["review"] = "confirmed"
    clause = next(c for c in repeal_clauses(Snapshot(docs=[parse("md12957")])))
    inferred = make_edge(
        "SUPERSEDES", clause.para_id, "rbi:nt:12848", effective=date(2025, 11, 28),
        observed=LISTED_ON, provenance="inferred",
        evidence=Evidence("rbi:md:12957", clause.quote), extractor="owner", review="proposed",
    )
    rows = [*edges, inferred.to_dict()]
    path = Path(ws["snapshot"]) / "edges.jsonl"
    path.write_text(
        "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8",
    )
    result = run(ws)
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["carried"] == 2
    after = {e["edge_id"]: e for e in read_edges(ws["snapshot"])}
    assert after[target["edge_id"]] == target  # the review survives the rebuild
    # kept as it was, except verified, which is always recomputed
    kept = Edge.from_dict(after[inferred.edge_id])
    assert kept == dataclasses.replace(inferred, verified=kept.verified)
    assert kept.verified  # the quote is in md12957
    assert len(after) == len(edges) + 1


def fresh():
    lists = fixture_lists()
    return Snapshot(docs=[parse(n) for n in ALL], lists=lists), rows_of(lists)


def test_carried_edges_are_verified_again():
    snap, rows = fresh()
    first = build_graph(snap, rows, previous=[])
    absent = make_edge(
        "SUPERSEDES", "rbi:md:12957", "rbi:nt:12848", effective=None, observed=LISTED_ON,
        provenance="inferred", evidence=Evidence("rbi:md:12957", "Not a sentence of md12957."),
        extractor="owner", review="confirmed", verified=True,
    )
    e0 = first.edges[0]
    rejected = dataclasses.replace(
        e0, review="rejected", verified=True,
        evidence=Evidence(e0.evidence.doc_id, "not there either"),
    )
    snap2, rows2 = fresh()
    again = build_graph(snap2, rows2, previous=[*first.edges, absent, rejected])
    out = {e.edge_id: e for e in again.edges}
    for e in (absent, rejected):
        kept = out[e.edge_id]
        assert kept.verified is False, e.provenance  # recomputed, not carried over
        assert (kept.review, kept.provenance) == (e.review, e.provenance)
    assert again.failed == []  # inferred and rejected edges never fail the build


def test_carried_edge_with_a_lost_end_is_reported():
    snap, rows = fresh()
    first = build_graph(snap, rows, previous=[])
    e0 = first.edges[0]
    stale = dataclasses.replace(e0, review="confirmed", dst="rbi:ref:GONE/01.01.001/2020-21")
    snap2, rows2 = fresh()
    again = build_graph(snap2, rows2, previous=[stale])
    assert again.report["carried_unresolved"] == [{
        "edge_id": stale.edge_id, "type": stale.type, "src": stale.src, "dst": stale.dst,
        "missing": ["dst"],
    }]
    (f,) = [f for f in again.failed if f["edge_id"] == stale.edge_id]
    assert f["carried"] is True


def test_reviewed_edge_whose_date_the_evidence_changed_fails():
    # A reviewed listing SUPERSEDES edge made while the newer page was not held is undated;
    # once the page is held its date is known. The review is kept, never rewritten, so the
    # edge fails, marked carried, until it is reviewed again.
    parsed = fixture_lists()
    first = build_graph(Snapshot(docs=[], lists=parsed), rows_of(parsed), previous=[])
    (sup,) = [e for e in first.edges if e.type == "SUPERSEDES" and e.src == "rbi:md:12799"]
    assert sup.effective is None and sup.verified
    confirmed = dataclasses.replace(sup, review="confirmed")
    parsed2 = fixture_lists()
    again = build_graph(Snapshot(docs=[parse("md12799")], lists=parsed2), rows_of(parsed2),
                        previous=[confirmed])
    (kept,) = [e for e in again.edges if e.edge_id == sup.edge_id]
    assert (kept.review, kept.effective, kept.verified) == ("confirmed", None, False)
    (f,) = [f for f in again.failed if f["edge_id"] == sup.edge_id]
    assert f["carried"] is True
    assert f["reasons"] == [
        "effective None is not 2025-04-01, the date of the page the row is superseded by"
    ]


def test_build_is_deterministic(tmp_path):
    a = workspace(tmp_path / "a")
    b = workspace(tmp_path / "b")
    assert run(a).exit_code == 0 and run(b).exit_code == 0
    for name in ("stubs.jsonl", "lists.jsonl", "edges.jsonl"):
        assert (Path(a["snapshot"]) / name).read_bytes() == (
            Path(b["snapshot"]) / name
        ).read_bytes()
    again = run(a)  # a rebuild over its own output changes nothing
    assert again.exit_code == 0
    assert json.loads(again.stdout)["carried"] == 0


def test_graph_build_needs_the_listings(tmp_path):
    ws = workspace(tmp_path, listings={"rbi:list:md": "md_list.html"})
    result = run(ws)
    assert result.exit_code == 1
    assert "rbi:list:wd" in result.output


def test_graph_build_needs_a_snapshot(tmp_path):
    ws = workspace(tmp_path)
    ws["snapshot"] = str(tmp_path / "nowhere")
    result = run(ws)
    assert result.exit_code == 1
    assert "inforce parse" in result.output
