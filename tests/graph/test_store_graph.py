"""stubs.jsonl, lists.jsonl and edges.jsonl in the snapshot folder (inforce.store)."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest
from graph_fixtures import ALL, build, carried_forward, fixture_lists

from inforce import store
from inforce.graph.verify import Verifier
from inforce.models import Edge, Evidence
from inforce.store import Snapshot, read_snapshot, write_snapshot


def files(d: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(d.iterdir())}


def test_graph_files_round_trip_and_parse_leaves_them(tmp_path):
    snap, edges = build(*ALL)
    snap.edges = edges
    write_snapshot(snap, tmp_path)
    store.write_graph(snap, tmp_path)
    names = {"docs.jsonl", "paragraphs.jsonl", "unread.jsonl", "stubs.jsonl", "lists.jsonl",
             "edges.jsonl"}
    assert set(files(tmp_path)) == names
    before = files(tmp_path)
    keys = {"stubs.jsonl": "doc_id", "lists.jsonl": "list_id", "edges.jsonl": "edge_id"}
    for name, key in keys.items():
        raw = before[name]
        assert raw.endswith(b"\n") and b"\r" not in raw
        lines = raw.decode("utf-8").splitlines()
        for line in lines:
            assert line == json.dumps(json.loads(line), sort_keys=True, ensure_ascii=False)
        ids = [json.loads(line)[key] for line in lines]
        assert ids == sorted(ids) and len(ids) == len(set(ids))
    # `inforce parse` rewrites docs and paragraphs only: the graph (and its reviews) stays
    write_snapshot(Snapshot(docs=snap.docs), tmp_path)
    assert files(tmp_path) == before
    again = read_snapshot(tmp_path)
    assert [e.to_dict() for e in again.edges] == [e.to_dict() for e in sorted(
        edges, key=lambda e: e.edge_id)]
    assert [s.to_dict() for s in again.stubs] == [s.to_dict() for s in sorted(
        snap.stubs, key=lambda s: s.doc_id)]
    assert [x.to_dict() for x in again.lists] == [x.to_dict() for x in sorted(
        snap.lists, key=lambda x: x.list_id)]


def test_read_snapshot_without_graph_files(tmp_path):
    snap, _ = build("n13755", lists=False)
    write_snapshot(snap, tmp_path)
    again = read_snapshot(tmp_path)
    assert again.stubs == [] and again.edges == [] and again.lists == []


def test_write_graph_refuses_lists_with_rows(tmp_path):
    with pytest.raises(ValueError, match="rows"):
        store.write_graph(Snapshot(lists=fixture_lists()), tmp_path)


def test_evidence_anchor_is_optional_and_round_trips():
    _, edges = build(*ALL)
    plain = edges[0]
    assert "anchor" not in plain.to_dict()["evidence"]  # absent, not null
    assert Edge.from_dict(plain.to_dict()) == plain
    anchored = dataclasses.replace(
        plain, evidence=Evidence(plain.evidence.doc_id, plain.evidence.quote, anchor="x/0001"))
    row = anchored.to_dict()
    assert row["evidence"]["anchor"] == "x/0001"
    assert Edge.from_dict(json.loads(json.dumps(row))) == anchored


def test_verifier_does_not_read_the_anchor():
    snap, _ = build("md12957", "md12965")  # the lists make the withdrawn stubs
    for which in ("dl", "sbr"):
        e = carried_forward(snap, "confirmed", which)
        assert e.verified
        for anchor in (None, "rbi:md:12957/0004", "not a paragraph"):
            moved = dataclasses.replace(
                e, evidence=Evidence(e.evidence.doc_id, e.evidence.quote, anchor=anchor))
            assert Verifier(snap).verify(moved).ok, (which, anchor)
