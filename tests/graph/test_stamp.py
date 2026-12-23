"""The stamp that ties a graph to what it was made from."""

from __future__ import annotations

import dataclasses
import subprocess
import sys

import pytest
from graph_fixtures import ALL, build

from inforce import store
from inforce.graph import stamp as stamps
from inforce.graph.stamp import CODE, ROOT, problems, stamp
from inforce.ingest.lock import Lock


@pytest.fixture
def snap():
    snap, edges = build(*ALL)
    snap.edges = edges
    snap.stamp = stamp(snap)
    return snap


def test_a_fresh_graph_has_no_problem(snap, tmp_path):
    assert problems(snap) == []
    store.write_snapshot(snap, tmp_path)
    store.write_graph(snap, tmp_path)
    assert problems(store.read_snapshot(tmp_path)) == []


def test_each_input_counts(snap, tmp_path, monkeypatch):
    doc = snap.docs[0]
    assert problems(dataclasses.replace(snap, docs=[
        dataclasses.replace(doc, title=doc.title + " x"), *snap.docs[1:]])) == ["the parsed pages"]
    assert problems(dataclasses.replace(snap, edges=[])) == ["edges.jsonl"]
    assert problems(dataclasses.replace(snap, stubs=[])) == ["stubs.jsonl"]
    assert problems(dataclasses.replace(snap, stamp=None))
    assert problems(dataclasses.replace(snap, stamp={})) == list(stamps._MEANS.values())

    entries = Lock.load(stamps.LOCK_PATH).entries
    for change in ({"raw_sha256": "0" * 64}, {"fetched_on": "2026-01-01"}):
        other = {**entries, "rbi:list:md": dataclasses.replace(entries["rbi:list:md"], **change)}
        assert stamp(snap, other)["listings"] != snap.stamp["listings"]
    (tmp_path / "ticks.md").write_text("- [x] one\n")
    assert stamp(snap, None, tmp_path / "ticks.md")["decisions"] != snap.stamp["decisions"]
    monkeypatch.setattr(stamps, "CODE", CODE[:-1])
    assert problems(snap) == ["the code that makes the graph"]


def test_all_code_that_makes_the_graph_counts():
    code = ("import sys, inforce.graph, inforce.graph.amendment_list\n"
            "for n, m in sys.modules.items():\n"
            "    if n.startswith('inforce'): print(m.__file__)")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         cwd=ROOT)
    package = ROOT / "inforce"
    counted = {str(p) for pattern in CODE for p in package.glob(pattern)}
    # these fetch pages and write files, and decide nothing in the graph
    others = {str(package / p) for p in ("__init__.py", "store.py", "ingest/__init__.py",
                                         "ingest/http.py")}
    used = set(run.stdout.split("\n")) - {""}
    assert str(package / "graph" / "extract.py") in used
    assert used - others <= counted


def test_an_owners_edit_renews_a_stamp_that_was_right(snap, tmp_path):
    store.write_snapshot(snap, tmp_path)
    store.write_graph(snap, tmp_path)
    store.write_edges(snap.edges[1:], tmp_path)
    assert problems(store.read_snapshot(tmp_path)) == []

    # another file is put in its place: an edit of that is no proof that it was right
    (tmp_path / "edges.jsonl").write_text("", encoding="utf-8")
    store.write_edges(snap.edges, tmp_path)
    assert problems(store.read_snapshot(tmp_path)) == ["edges.jsonl"]


def test_a_graph_without_a_stamp_takes_the_old_one_away(snap, tmp_path):
    store.write_snapshot(snap, tmp_path)
    store.write_graph(snap, tmp_path)
    store.write_graph(dataclasses.replace(snap, stamp=None), tmp_path)
    assert not (tmp_path / "graph.json").exists()
    assert problems(store.read_snapshot(tmp_path))
    (tmp_path / "graph.json").write_text("{", encoding="utf-8")
    assert store.read_snapshot(tmp_path).stamp is None
