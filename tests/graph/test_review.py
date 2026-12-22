"""The owner's review: hand-written edges, drops and re-points (inforce.graph.owner), the
review session and the precision report (inforce.graph.review), and their CLI."""

from __future__ import annotations

import dataclasses
import io
import json
from datetime import date
from pathlib import Path

from graph_fixtures import ALL, DL, SBR, build
from rich.console import Console
from typer.testing import CliRunner

from inforce.cli import app
from inforce.graph.extract import repeal_clauses
from inforce.graph.review import precision_report, review_session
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


# ------------------------------------------------------------------ review session


def proposed(snap, *olds: str, clause_doc: str = "rbi:md:12957") -> list[Edge]:
    """Model proposals as ``edges propose`` writes them: the clause paragraph to each old."""
    from datetime import date as _date

    from inforce.graph.edges import make_edge
    from inforce.graph.verify import Verifier
    from inforce.models import Evidence

    c = next(c for c in repeal_clauses(snap) if c.doc_id == clause_doc)
    out = []
    for old in olds:
        e = make_edge("SUPERSEDES", c.para_id, old, effective=_date(2025, 11, 28),
                      observed=_date(2026, 12, 20), provenance="inferred",
                      evidence=Evidence(clause_doc, c.quote), extractor="infer_successor",
                      review="proposed")
        assert Verifier(snap).verify(e).ok
        out.append(dataclasses.replace(e, verified=True))
    return out


def proposal_records(edges: list[Edge]) -> list[dict]:
    return [{"cand_id": f"c{i}", "edge_id": e.edge_id, "status": "proposed",
             "rationale": f"rationale {i}", "reasons": []} for i, e in enumerate(edges)]


def review_workspace(tmp_path: Path, *olds: str):
    snap, built = build(*ALL)
    props = proposed(snap, *olds)
    ws = workspace(tmp_path, built + props)
    (ws / "proposals.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in proposal_records(props)), encoding="utf-8")
    return ws, props


def keys(*answers: str):
    it = iter(answers)
    return lambda prompt="": next(it)


def quiet():
    return Console(file=io.StringIO(), width=120, color_system=None)


def test_review_persists_each_decision(tmp_path):
    ws, props = review_workspace(tmp_path, DL, SBR, "rbi:nt:12030")
    order = sorted(props, key=lambda e: e.edge_id)  # the session's order
    before = edges_of(ws)
    snapshots = []

    def answer(prompt=""):
        snapshots.append(edges_of(ws))  # what is on disk when each key is asked for
        return next(script)

    script = iter(["y", "n", "q"])
    stats = review_session(ws, input=answer, console=quiet(), on=date(2026, 12, 22))
    after = edges_of(ws)
    first, second, third = (after[e.edge_id] for e in order)
    assert (first["review"], first["observed"]) == ("confirmed", DAY)
    assert (second["review"], second["observed"]) == ("rejected", DAY)
    assert third == before[order[2].edge_id]  # unchanged
    assert {k: v for k, v in after.items() if k not in {e.edge_id for e in order[:2]}} == {
        k: v for k, v in before.items() if k not in {e.edge_id for e in order[:2]}}
    # saved after each key: the second prompt already sees the first decision on disk
    assert snapshots[1][order[0].edge_id]["review"] == "confirmed"
    assert snapshots[2][order[1].edge_id]["review"] == "rejected"
    assert (stats.shown, stats.confirmed, stats.rejected, stats.skipped, stats.quit) == (
        3, 1, 1, 0, True)
    log = log_of(ws)
    assert [(r["action"], r["edge_id"], r["reviewed_on"]) for r in log] == [
        ("confirm", order[0].edge_id, DAY), ("reject", order[1].edge_id, DAY)]


def test_review_shows_the_quote_in_its_paragraph(tmp_path):
    ws, props = review_workspace(tmp_path, DL)
    out = io.StringIO()
    console = Console(file=out, width=200, color_system=None)
    stats = review_session(ws, input=keys("s"), console=console, on=date(2026, 12, 22))
    text = out.getvalue()
    assert "Reserve Bank of India (Digital Lending) Directions, 2025" in text  # old title
    assert "withdrawn since 2025-11-28" in text  # its status on the review date
    assert "Reserve Bank of India (Non-Banking Financial Companies - Credit Facilities)" in text
    assert "A. Repeal and saving" in text  # the paragraph before the clause
    assert "112. With the issue of these Directions" in text
    assert "rationale 0" in text
    assert stats.skipped == 1 and edges_of(ws)[props[0].edge_id]["review"] == "proposed"


def test_review_asks_again_on_an_unknown_key(tmp_path):
    ws, props = review_workspace(tmp_path, DL)
    stats = review_session(ws, input=keys("x", "", "Y"), console=quiet(),
                           on=date(2026, 12, 22))
    assert stats.confirmed == 1 and edges_of(ws)[props[0].edge_id]["review"] == "confirmed"


def test_review_sample_of_explicit_edges(tmp_path):
    ws, _ = review_workspace(tmp_path, DL)
    stats = review_session(ws, input=keys("s", "y", "n", "y"), console=quiet(),
                           on=date(2026, 12, 22), sample_explicit=3)
    rows = [json.loads(x) for x in (ws / "edge_sample.jsonl").read_text().splitlines()]
    assert [r["verdict"] for r in rows] == ["correct", "wrong", "correct"]
    explicit = {k: v for k, v in edges_of(ws).items()
                if v["provenance"] in ("explicit", "withdrawn_no_successor")}
    assert all(r["edge_id"] in explicit for r in rows)
    assert all((r["reviewed_on"], r["seed"]) == (DAY, 4563) for r in rows)
    assert (stats.sample_checked, stats.sample_correct) == (3, 2)
    # the sample is seeded: the same seed draws the same edges, and edges already judged
    # are not asked again
    again = review_session(ws, input=keys("y", "y", "y"), console=quiet(),
                           on=date(2026, 12, 22), sample_explicit=3)
    rows2 = [json.loads(x) for x in (ws / "edge_sample.jsonl").read_text().splitlines()]
    assert rows2[:3] == rows and again.sample_checked == 0
    # the sample changes no edge
    assert {k: v["review"] for k, v in explicit.items()} == {
        k: edges_of(ws)[k]["review"] for k in explicit}


# ------------------------------------------------------------------ precision


def test_precision_report(tmp_path):
    snap, _ = build(*ALL)
    props = proposed(snap, DL, SBR, "rbi:nt:12030", "rbi:md:10564")
    edges = [dataclasses.replace(props[0], review="confirmed"),
             dataclasses.replace(props[1], review="rejected"),
             dataclasses.replace(props[2], review="confirmed"),
             props[3],  # not yet reviewed
             dataclasses.replace(props[0], extractor="owner_added", edge_id="hand")]
    records = proposal_records(props) + [
        {"cand_id": "x1", "edge_id": None, "status": "dropped_unverifiable"},
        {"cand_id": "x2", "edge_id": None, "status": "dropped_unverifiable"},
        {"cand_id": "x3", "edge_id": None, "status": "unrelated"},
    ]
    sample = [{"edge_id": "a", "verdict": "correct"}, {"edge_id": "b", "verdict": "correct"},
              {"edge_id": "c", "verdict": "wrong"}, {"edge_id": "d", "verdict": "correct"}]
    assert precision_report(edges, records, sample) == {
        "proposed": 4, "dropped_unverifiable": 2, "reviewed": 3, "confirmed": 2,
        "rejected": 1, "precision": 2 / 3,
        "explicit_sample": {"n": 4, "correct": 3, "precision": 0.75},
    }
    empty = precision_report([], [], [])
    assert empty["precision"] is None and empty["explicit_sample"]["precision"] is None


def test_report_cli(tmp_path):
    ws, _ = review_workspace(tmp_path, DL, SBR)
    review_session(ws, input=keys("y", "n"), console=quiet(), on=date(2026, 12, 22))
    result = cli("report", "--snapshot", str(ws))
    assert result.exit_code == 0, result.output
    rep = json.loads(result.stdout)
    assert (rep["proposed"], rep["reviewed"], rep["confirmed"], rep["precision"]) == (
        2, 2, 1, 0.5)


def test_review_cli_reads_keys_from_the_terminal(tmp_path):
    ws, props = review_workspace(tmp_path, DL)
    result = CliRunner().invoke(app, ["edges", "review", "--snapshot", str(ws), "--date", DAY],
                                input="y\n")
    assert result.exit_code == 0, result.output
    # (the typed key is not echoed, so the stats follow the prompt on its line)
    assert json.loads(result.stdout[result.stdout.rindex("{"):])["confirmed"] == 1
    assert edges_of(ws)[props[0].edge_id]["review"] == "confirmed"


def test_review_takes_back_an_asserted_edge_the_rebuild_reopened(tmp_path):
    # A rebuild sends a confirmed asserted edge whose date or evidence changed back to
    # "proposed"; the review session is where it is confirmed again. Its src is a list,
    # and its observed date stays the extractor's.
    _, built = build(*ALL)
    listing = next(e for e in built if e.src.startswith("rbi:list:") and e.verified)
    reopened = dataclasses.replace(listing, review="proposed")
    ws = workspace(tmp_path, [reopened if e.edge_id == listing.edge_id else e for e in built])
    out = io.StringIO()
    stats = review_session(ws, input=keys("y"), console=Console(file=out, width=200),
                           on=date(2026, 12, 22))
    after = edges_of(ws)[listing.edge_id]
    assert (after["review"], after["observed"]) == ("confirmed", listing.observed.isoformat())
    assert stats.confirmed == 1
    assert "re-review" in out.getvalue() and listing.evidence.quote[:40] in out.getvalue()
    assert log_of(ws)[-1]["action"] == "confirm"
