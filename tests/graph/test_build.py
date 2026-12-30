"""`inforce graph build` on a fixture snapshot, lock and raw folder (no network)."""

from __future__ import annotations

import dataclasses
import json
import shutil
import sys
from datetime import date
from pathlib import Path

from graph_fixtures import ALL, FIX, LISTED_ON, carried_forward, fixture_lists, parse, rows_of
from typer.testing import CliRunner

from inforce.cli import app
from inforce.graph import build_graph
from inforce.graph.clauses import repeal_clauses
from inforce.graph.edges import edge_id, make_edge
from inforce.ingest.lock import Lock
from inforce.models import Edge, Evidence, LockEntry, UnreadDoc
from inforce.store import Snapshot, read_snapshot, write_edges, write_snapshot

LISTINGS = {"rbi:list:wd": "withdrawn.html", "rbi:list:md": "md_list.html",
            "rbi:list:amend": "amend.html"}
PSL_REF = "rbi:ref:FIDD.CO.PLAN.BC.5/04.09.01/2020-21"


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
        "notice": "rbi:nt:13170", "cutoff": "2025-11-28", "rows": 8, "same_page": 0,
        "same_entry": 0, "nodes": 8, "in_part": [], "stated": 9445, "difference": 8 - 9445,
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
        "SUPERSEDES", "rbi:md:12957", "rbi:nt:12848", effective=date(2025, 11, 28),
        observed=LISTED_ON,
        provenance="inferred", evidence=Evidence("rbi:md:12957", "Not a sentence of md12957."),
        extractor="owner", review="confirmed", verified=True,
    )
    rejected = make_edge(  # an edge the extractors do not make, so nothing refreshes it
        "REPEALS", "rbi:md:12957", "rbi:nt:12848", effective=date(2025, 11, 28),
        observed=LISTED_ON, provenance="explicit",
        evidence=Evidence("rbi:md:12957", "not there either"), extractor="owner",
        review="rejected", verified=True,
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
    gone = "rbi:ref:GONE/01.01.001/2020-21"
    stale = dataclasses.replace(e0, review="confirmed", dst=gone,
                                edge_id=edge_id(e0.type, e0.src, gone, e0.audience))
    snap2, rows2 = fresh()
    again = build_graph(snap2, rows2, previous=[stale])
    assert again.report["carried_unresolved"] == [{
        "edge_id": stale.edge_id, "type": stale.type, "src": stale.src, "dst": stale.dst,
        "missing": ["dst"],
    }]
    (f,) = [f for f in again.failed if f["edge_id"] == stale.edge_id]
    assert f["carried"] is True


def test_reviewed_edge_whose_date_the_evidence_changed_is_refreshed():
    # A reviewed listing SUPERSEDES edge made while the newer page was not held is undated.
    # Once md12799 is held, the build makes the same relation from its own "shall supersede"
    # sentence, dated, and naming the older Direction by its ref stub (the listing's page is
    # now that stub's alias). The carried edge takes that edge's id, ends and evidence, and a
    # confirmed review goes back to "proposed": it verifies and waits to be reviewed again.
    parsed = fixture_lists()
    first = build_graph(Snapshot(docs=[], lists=parsed), rows_of(parsed), previous=[])
    (sup,) = [e for e in first.edges if e.type == "SUPERSEDES" and e.src == "rbi:md:12799"]
    assert sup.effective is None and sup.verified and sup.dst == "rbi:md:11959"
    for review, after in (("confirmed", "proposed"), ("rejected", "rejected")):
        reviewed = dataclasses.replace(sup, review=review)
        parsed2 = fixture_lists()
        again = build_graph(Snapshot(docs=[parse("md12799")], lists=parsed2),
                            rows_of(parsed2), previous=[reviewed])
        (kept,) = [e for e in again.edges if e.type == "SUPERSEDES" and e.src == sup.src]
        assert (kept.review, kept.effective, kept.verified) == (after, date(2025, 4, 1), True)
        assert (kept.dst, kept.extractor) == (PSL_REF, "supersedes_clause")
        assert kept.evidence.doc_id == "rbi:md:12799"
        assert [f for f in again.failed if f["carried"]] == []  # (the notice is not held)
        assert again.report["refreshed"] == [{
            "edge_id": sup.edge_id, "replaced_by": kept.edge_id,
            "fields": ["dst", "effective", "observed", "evidence", "extractor"],
            "review_before": review, "review_after": after,
        }]


def test_refresh_keeps_the_review_when_only_observed_moves():
    parsed = fixture_lists()
    first = build_graph(Snapshot(docs=[], lists=parsed), rows_of(parsed), previous=[])
    e0 = next(e for e in first.edges if e.type == "WITHDRAWN_BY" and e.effective is None)
    old = dataclasses.replace(e0, review="confirmed", observed=date(2026, 1, 1))
    parsed2 = fixture_lists()
    again = build_graph(Snapshot(docs=[], lists=parsed2), rows_of(parsed2), previous=[old])
    (kept,) = [e for e in again.edges if e.edge_id == e0.edge_id]
    assert (kept.review, kept.observed) == ("confirmed", e0.observed)
    assert again.report["refreshed"] == [{
        "edge_id": e0.edge_id, "replaced_by": None, "fields": ["observed"],
        "review_before": "confirmed", "review_after": "confirmed",
    }]


def test_refresh_dates_an_inferred_edge_from_its_source_document():
    snap, _ = fresh()
    confirmed = carried_forward(snap, "confirmed", "sbr")
    stale = dataclasses.replace(confirmed, effective=date(2026, 1, 1))
    snap2, rows2 = fresh()
    again = build_graph(snap2, rows2, previous=[stale])
    (kept,) = [e for e in again.edges if e.edge_id == stale.edge_id]
    assert (kept.effective, kept.review, kept.verified) == (date(2025, 11, 28), "proposed", True)
    assert again.report["refreshed"][0]["fields"] == ["effective"]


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


def test_graph_build_says_what_the_graph_was_made_from(tmp_path):
    from inforce.graph.stamp import stamp
    ws = workspace(tmp_path)
    assert run(ws).exit_code == 0
    snap = read_snapshot(ws["snapshot"])
    entries = Lock.load(ws["lock"], raw_dir=ws["raw"]).entries
    assert snap.stamp == stamp(snap, entries)
    assert snap.stamp["listings"] != stamp(snap)["listings"]  # the lock it was given, not ours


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


def test_unread_pages_are_marked_stubs():
    # one page a withdrawn list also names, and one nothing names
    lists = fixture_lists()
    listed = next(r for r in rows_of(lists) if r.source == "wd_dor" and r.page_id)
    listed_id = f"rbi:{listed.page_kind}:{listed.page_id}"
    empty = UnreadDoc(listed_id, "empty", listed.title, "the page has a title and no text")
    alone = UnreadDoc("rbi:nt:7", "unparsed", "Notification No. DNBS. 130/CGM(VSNM)-98",
                      "no issue date in the page header")
    snap = Snapshot(docs=[], lists=lists, unread=[empty, alone])
    result = build_graph(snap, rows_of(lists), previous=[])
    stubs = {s.doc_id: s for s in snap.stubs}
    assert (stubs[listed_id].source, stubs[listed_id].page_state) == ("wd_dor", "empty")
    seven = stubs["rbi:nt:7"]
    assert (seven.source, seven.page_state, seven.date) == ("page", "unparsed", None)
    assert result.report["stubs"]["page_state"] == {"empty": 1, "unparsed": 1}
    assert [u["doc_id"] for u in result.report["unread"]] == [listed_id, "rbi:nt:7"]


def test_a_confirmed_inferred_edge_that_stops_verifying_is_reported(tmp_path):
    ws = workspace(tmp_path)
    assert run(ws).exit_code == 0
    folder = Path(ws["snapshot"])
    snap = read_snapshot(folder)
    good = carried_forward(snap, "confirmed")
    cut = dataclasses.replace(good, evidence=Evidence(good.evidence.doc_id, "repealed"),
                              verified=True)
    write_edges([*snap.edges, cut], folder)
    result = run(ws)
    assert result.exit_code == 0, result.output  # it counts for nothing, so it blocks nothing
    (row,) = json.loads(result.stdout)["inferred_unverified"]
    assert (row["edge_id"], row["review"]) == (cut.edge_id, "confirmed")
    assert "must include the clause's subject" in row["reasons"][0]
    assert f"confirmed edge {cut.edge_id} no longer verifies" in result.stderr
    after = {e.edge_id: e for e in read_snapshot(folder).edges}
    assert after[cut.edge_id].verified is False


def test_graph_build_writes_nothing_if_the_two_ids_of_a_page_disagree(tmp_path, monkeypatch):
    from inforce import graph
    pairs = [{"md": f"rbi:md:{n}", "nt": f"rbi:nt:{n}", "joined": n == 3, "disagree_on": day}
             for n, day in ((1, "2016-09-28"), (2, "2020-01-01"), (3, None))]
    monkeypatch.setattr(graph, "page_pairs", lambda g: pairs)
    ws = workspace(tmp_path)
    result = run(ws)
    assert result.exit_code == 1
    assert json.loads(result.stdout)["written"] is False
    assert not (Path(ws["snapshot"]) / "edges.jsonl").exists()
    for n, day in ((1, "2016-09-28"), (2, "2020-01-01")):
        assert f"rbi:md:{n} and rbi:nt:{n} have one page number and their statuses differ on {day}" \
            in result.stderr
    assert "rbi:md:3" not in result.stderr


def test_graph_build_stops_at_an_amendment_nothing_accounts_for(tmp_path, monkeypatch):
    module = sys.modules["inforce.graph.extract"]  # the package has a function of that name
    monkeypatch.setattr(module._DocPass, "amends", lambda self: None)
    ws = workspace(tmp_path)
    result = run(ws)
    assert result.exit_code == 1
    report = json.loads(result.stdout)
    assert report["written"] is False
    assert report["amendments"]["unaccounted"] == ["rbi:nt:13755"]
    assert "rbi:nt:13755 is an amendment, or looks like one, and has neither" in result.stderr
    assert not (Path(ws["snapshot"]) / "edges.jsonl").exists()


def test_graph_build_stops_at_a_decision_it_cannot_read(tmp_path):
    ws = workspace(tmp_path)
    path = tmp_path / "amendments.md"
    path.write_text("- [x] rbi:nt:13755 changes something\n")
    args = ["graph", "build", "--snapshot", ws["snapshot"], "--lock", ws["lock"],
            "--raw-dir", ws["raw"], "--amendments", str(path)]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 1 and "amendments.md:1" in result.stderr
    assert not (Path(ws["snapshot"]) / "edges.jsonl").exists()
