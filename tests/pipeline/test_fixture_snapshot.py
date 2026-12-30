"""The committed snapshot of the search tests: small, current, and nothing new from RBI."""

from __future__ import annotations

import html
import re
from datetime import date

import pytest
from pipeline_fixtures import ROOT, SNAPSHOT, graph, snapshot
from pipeline_fixtures import export_fixture_snapshot as export

from inforce.refs import canonical_ref
from inforce.store import SNAPSHOT_DIR, read_snapshot

ON = date(2026, 12, 21)


def test_snapshot_is_current(tmp_path):
    export.write(tmp_path)
    made = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    held = {p.name: p.read_bytes() for p in SNAPSHOT.glob("*.jsonl")}
    assert held == made, "run scripts/export_fixture_snapshot.py"


def test_snapshot_is_small():
    snap = snapshot()
    assert len(snap.docs) == 8
    assert len(snap.stubs) == 20
    assert sum(p.stat().st_size for p in SNAPSHOT.iterdir()) < 150_000


def test_the_number_beside_a_row_is_that_of_the_rule_it_names():
    snap = snapshot()
    ref = {s.doc_id: s.ref for s in snap.stubs if s.ref}
    pairs = [(ref[node], number) for x in snap.lists for node, number in zip(x.stub_ids, x.row_refs, strict=True)
             if node in ref and number is not None]
    assert len(pairs) >= 5
    assert [p for p in pairs if canonical_ref(p[0]) != canonical_ref(p[1])] == []


def _letters(s: str) -> str:
    return re.sub(r"[\W_]+", "", s)


def test_every_paragraph_is_in_a_page_already_committed():
    pages = {
        i: _letters(html.unescape(re.sub(r"<[^>]*>", " ", p.read_text(encoding="utf-8"))))
        for i, p in ((re.search(r"\d+", p.stem)[0], p)
                     for p in sorted((ROOT / "tests/fixtures/rbi").glob("*.html"))
                     if re.fullmatch(r"(md|n)\d+|nt12848", p.stem) and p.stem != "n12848")
    }
    checked = 0
    for doc in snapshot().docs:
        for p in doc.paragraphs:
            assert _letters(p.text) in pages[str(doc.rbi_id)], p.para_id
            checked += 1
    assert checked > 100


def test_the_confirmed_edge_is_marked_as_test_data():
    marked = [e for e in snapshot().edges if e.review != "none"]
    assert [(e.dst, e.src.split("/")[0], e.type, e.provenance, e.review, e.extractor)
            for e in marked] == [("rbi:nt:12848", "rbi:md:12957", "SUPERSEDES", "inferred",
                                  "confirmed", export.TEST_EDGE)]
    assert "not_owner_confirmed" in export.TEST_EDGE
    assert graph().successors("rbi:nt:12848", ON) == ["rbi:md:12957"]
    readme = (SNAPSHOT / "README.md").read_text(encoding="utf-8")
    assert export.TEST_EDGE in readme


def test_real_data_never_holds_the_test_edge():
    if not (ROOT / SNAPSHOT_DIR / "edges.jsonl").exists():
        pytest.skip("the parsed corpus is not in the repo: `inforce parse` writes it locally")
    assert not [e for e in read_snapshot(ROOT / SNAPSHOT_DIR).edges
                if e.extractor == export.TEST_EDGE]


def test_statuses_the_search_tests_rely_on():
    status = {i: graph().status_on(i, ON).status for i in (
        "rbi:md:12951", "rbi:nt:13755", "rbi:nt:12848", "rbi:nt:12835", "rbi:nt:12711")}
    assert status == {
        "rbi:md:12951": "in_force", "rbi:nt:13755": "not_yet_effective",
        "rbi:nt:12848": "withdrawn", "rbi:nt:12835": "withdrawn", "rbi:nt:12711": "unknown"}
