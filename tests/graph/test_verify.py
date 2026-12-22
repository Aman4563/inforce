from __future__ import annotations

import dataclasses
from datetime import date

from graph_fixtures import ALL, LISTED_ON, build, by, numbered

from inforce.graph.edges import make_edge
from inforce.graph.verify import Verifier, split_list_quote, verify
from inforce.models import Evidence
from inforce.store import read_snapshot, write_graph, write_snapshot

DOR = "Circulars Withdrawn by the Department of Regulation"


def amends_26():
    snap, edges = build("n13755", "md12951", lists=False)
    para26 = numbered(snap.doc("rbi:md:12951"), "26")
    (e,) = by(edges, type="AMENDS", dst=para26.para_id)
    return snap, e


def with_quote(e, quote, doc_id=None):
    return dataclasses.replace(e, evidence=Evidence(doc_id or e.evidence.doc_id, quote))


def test_verify_accepts_extracted_edge():
    snap, e = amends_26()
    assert verify(e, snap).ok and verify(e, snap).reasons == []


def test_verify_rejects_bad_quote():
    snap, e = amends_26()
    for quote in (
        "(1) Para 26 shall be replaced by the following, namely:",  # altered
        "",  # empty
        "   ",  # nothing left after normalising
        # stitched across an elision: both halves are in n13755, the whole is not
        "(1) Para 26 shall be substituted … the minimum ticket-size requirement.",
        # two paragraphs: each part is verbatim, the join is not one paragraph
        "namely: \"26. The issuance, holding",
    ):
        result = verify(with_quote(e, quote), snap)
        assert not result.ok, quote
        assert any("quote" in r for r in result.reasons), result.reasons


def test_verify_normalises_both_sides():
    snap, e = amends_26()
    variants = ("(1)  Para 26 shall be substituted by the following,\nnamely:",
                "Para 26 shall be substituted")
    for quote in variants:
        assert verify(with_quote(e, quote), snap).ok, quote


def test_verify_rejects_unknown_target():
    snap, e = amends_26()
    for field, value in (("dst", "rbi:md:99999"), ("src", "rbi:nt:1"),
                         ("dst", "rbi:md:12951/9999"), ("dst", "rbi:list:wd_xyz")):
        result = verify(dataclasses.replace(e, **{field: value}), snap)
        assert not result.ok
        assert any(value in r for r in result.reasons), result.reasons


def test_verify_rejects_effective_before_dst_issue():
    snap, e = amends_26()
    early = dataclasses.replace(e, effective=date(2025, 11, 27))  # md12951: November 28, 2025
    result = verify(early, snap)
    assert not result.ok and any("effective" in r for r in result.reasons)
    assert verify(dataclasses.replace(e, effective=date(2025, 11, 28)), snap).ok
    assert verify(dataclasses.replace(e, effective=None), snap).ok


def test_verify_evidence_must_come_from_src_or_a_list():
    snap, e = amends_26()
    para26 = numbered(snap.doc("rbi:md:12951"), "26")
    moved = with_quote(e, para26.text, doc_id="rbi:md:12951")  # verbatim, but not src's text
    result = verify(moved, snap)
    assert not result.ok and any("evidence" in r for r in result.reasons)
    missing = with_quote(e, e.evidence.quote, doc_id="rbi:nt:4242")
    assert not verify(missing, snap).ok


def test_verify_list_quote():
    snap, edges = build("n13170")
    (row1,) = by(edges, dst="rbi:nt:13297")
    (row2,) = by(edges, dst="rbi:nt:13296")
    (at,) = by(edges, dst="rbi:nt:12407")
    v = Verifier(snap)
    assert v.verify(row1).ok and v.verify(at).ok
    title1 = row1.evidence.quote.removeprefix(f"{DOR} | ")
    bad = {
        "heading": f"Circulars Withdrawn by the Department of Supervision | {title1}",
        "row title": f"{DOR} | Reserve Bank of India (Commercial Banks) Amendment Directions",
        "another row": row2.evidence.quote,  # verbatim, but row 2 names another node
        "footnote on an unmarked row": (
            f"{row1.evidence.quote} | @-circulars shall be repealed with effect from "
            "January 01, 2026"
        ),
        "no heading": title1,
    }
    for why, quote in bad.items():
        result = v.verify(with_quote(row1, quote))
        assert not result.ok, why
    unknown_list = with_quote(row1, row1.evidence.quote, doc_id="rbi:list:wd_xyz")
    assert not v.verify(unknown_list).ok


def test_verify_list_quote_needs_the_stub_title():
    snap, edges = build("n13170")
    (row1,) = by(edges, dst="rbi:nt:13297")
    snap.stubs = [
        dataclasses.replace(s, title="Some other title") if s.doc_id == "rbi:nt:13297" else s
        for s in snap.stubs
    ]
    result = verify(row1, snap)
    assert not result.ok and any("title" in r for r in result.reasons)


def test_split_list_quote():
    # S11: list evidence is shown as its parts, never as one RBI quote.
    q = f"{DOR} | Some circular title@ | @-circulars shall be repealed with effect from x"
    assert split_list_quote(q, DOR) == (
        DOR, "Some circular title@", "@-circulars shall be repealed with effect from x"
    )
    assert split_list_quote(f"{DOR} | A title", DOR) == (DOR, "A title", None)
    assert split_list_quote("A title [superseded by B]", None) == (
        None, "A title [superseded by B]", None
    )


def test_verify_row_quote_cell_by_cell():
    snap, _ = build("md12938", lists=False)
    doc = snap.doc("rbi:md:12938")
    empty_last = next(p for p in doc.paragraphs if p.text.startswith("(iii) | Investments"))
    empty_first = next(p for p in doc.paragraphs if p.text.startswith(" | (a) |"))
    assert empty_last.cells[-1] == "" and empty_first.cells[0] == ""
    base = make_edge(
        "REFERS_TO", empty_last.para_id, "rbi:md:12938", effective=None, observed=LISTED_ON,
        provenance="explicit", evidence=Evidence(doc.doc_id, empty_last.text),
        extractor="test",
    )
    v = Verifier(snap)
    assert v.verify(base).ok  # "(iii) | Investments | " with its empty last cell
    assert v.verify(with_quote(base, empty_first.text)).ok  # " | (a) | ..." empty first cell
    assert v.verify(with_quote(base, "(iii) | Investments")).ok  # whole cells
    assert v.verify(with_quote(base, "Investments")).ok  # inside one cell
    assert not v.verify(with_quote(base, "(iii) | Invest")).ok  # cuts a cell
    assert not v.verify(with_quote(base, "ii) | Investments")).ok  # cuts a cell


def test_edges_verify_after_read_back(tmp_path):
    snap, edges = build(*ALL)
    snap.edges = edges
    write_snapshot(snap, tmp_path)
    write_graph(snap, tmp_path)
    again = read_snapshot(tmp_path)
    assert [e.to_dict() for e in again.edges] == [e.to_dict() for e in edges]
    assert [s.to_dict() for s in again.stubs] == [s.to_dict() for s in snap.stubs]
    assert [x.to_dict() for x in again.lists] == [x.to_dict() for x in snap.lists]
    v = Verifier(again)
    failed = [(e.edge_id, v.verify(e).reasons) for e in again.edges if not v.verify(e).ok]
    assert failed == []
