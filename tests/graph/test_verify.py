# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13755&Mode=0

from __future__ import annotations

import dataclasses
from datetime import date

from graph_fixtures import (
    ALL,
    DL,
    LISTED_ON,
    build,
    by,
    carried_forward,
    dor_list,
    dor_row,
    numbered,
    parse,
)

from inforce.graph.edges import make_edge
from inforce.graph.extract import extract_explicit
from inforce.graph.verify import Verifier, split_list_quote, verify
from inforce.models import Evidence
from inforce.store import Snapshot, read_snapshot, write_graph, write_snapshot

DOR = "Circulars Withdrawn by the Department of Regulation"
NOTICE = "rbi:nt:13170"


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
    # A list quote joins separate pieces of the listing page: it is shown as its parts,
    # never as one RBI quote.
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
    not_found = "quote is not in src paragraph"

    def found(e) -> bool:  # wherever the quote is, these rows name no other document
        return not any(r.startswith(not_found) for r in v.verify(e).reasons)

    assert found(base)  # "(iii) | Investments | " with its empty last cell
    first = dataclasses.replace(base, src=empty_first.para_id)  # a paragraph quotes itself
    assert found(with_quote(first, empty_first.text))  # " | (a) | ..." empty first cell
    assert found(with_quote(base, "(iii) | Investments"))  # whole cells
    assert found(with_quote(base, "Investments"))  # inside one cell
    assert not found(with_quote(base, "(iii) | Invest"))  # cuts a cell
    assert not found(with_quote(base, "ii) | Investments"))  # cuts a cell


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


# ------------------------------------------------------------------ list evidence binds src


def test_footnote_fixes_effective():
    snap, edges = build("n13170")
    (at,) = by(edges, dst="rbi:nt:12407")
    v = Verifier(snap)
    assert v.verify(at).ok
    early = dataclasses.replace(at, effective=date(2025, 11, 28))  # not the footnote's date
    assert any("footnote" in r for r in v.verify(early).reasons)
    undated = dataclasses.replace(at, effective=None)
    assert not v.verify(undated).ok


def test_notice_edge_from_a_list_needs_the_footnote():
    snap, edges = build("n13170")
    (at,) = by(edges, dst="rbi:nt:12407")
    no_foot = with_quote(at, at.evidence.quote.rsplit(" | ", 1)[0])
    result = Verifier(snap).verify(no_foot)
    assert not result.ok and any("footnote" in r for r in result.reasons)


def test_list_edge_src_must_be_the_list():
    snap, edges = build("n13170", "md12951")
    (row1,) = by(edges, dst="rbi:nt:13297")  # February 13, 2026: after the notice
    v = Verifier(snap)
    other = dataclasses.replace(row1, src="rbi:md:12951")
    assert any("src" in r for r in v.verify(other).reasons)
    as_notice = dataclasses.replace(row1, src="rbi:nt:13170")
    assert not v.verify(as_notice).ok


def test_listing_supersedes_src_must_be_the_newer_page():
    snap, _ = build("md12799", "md12951")
    md = next(x for x in snap.lists if x.list_id == "rbi:list:md")
    i = next(i for i, t in enumerate(md.row_titles) if "superseded by" in t)
    newer = snap.doc("rbi:md:12799")
    base = make_edge(
        "SUPERSEDES", "rbi:md:12799", md.stub_ids[i], effective=newer.effective or newer.issued,
        observed=LISTED_ON, provenance="explicit",
        evidence=Evidence("rbi:list:md", md.row_titles[i]), extractor="test",
    )
    v = Verifier(snap)
    assert v.verify(base).ok, v.verify(base).reasons
    wrong = dataclasses.replace(base, src="rbi:md:12951")
    assert any("superseded by" in r for r in v.verify(wrong).reasons)


# ------------------------------------------------------------------ document evidence binds src


def test_paragraph_src_quotes_its_own_paragraph():
    snap, edges = build("md12965", lists=False)
    md = snap.doc("rbi:md:12965")
    p69 = numbered(md, "69")
    heading = next(p for p in md.paragraphs if p.text.startswith("A. Repeal"))
    (ref,) = by(edges, type="REFERS_TO", src=p69.para_id)
    v = Verifier(snap)
    assert v.verify(ref).ok
    moved = dataclasses.replace(ref, src=heading.para_id)  # para 69's words, heading's src
    assert any("paragraph" in r for r in v.verify(moved).reasons)


def test_notice_edge_needs_a_dated_dor_row():
    snap, edges = build("n13170", "md12951")
    (dl,) = by(edges, dst="rbi:nt:12848")
    v = Verifier(snap)
    assert v.verify(dl).ok
    # held, but on no withdrawn list
    unlisted = dataclasses.replace(dl, dst="rbi:md:12951")
    assert any("rbi:list:wd_dor" in r for r in v.verify(unlisted).reasons)
    # on the DoR list, but dated after the notice (February 13, 2026)
    later = dataclasses.replace(dl, dst="rbi:nt:13297", effective=None)
    assert any("rbi:list:wd_dor" in r for r in v.verify(later).reasons)


# ------------------------------------------------------------------ effective follows the evidence


def test_notice_sentence_edge_is_dated_the_notice():
    snap, edges = build("n13170")
    (dl,) = by(edges, dst="rbi:nt:12848")
    v = Verifier(snap)
    for effective in (date(2030, 1, 1), None):  # another date, or none
        result = v.verify(dataclasses.replace(dl, effective=effective))
        assert any("effective" in r for r in result.reasons), effective


def test_deferred_row_cannot_cite_the_notice_sentence():
    # an "@" row backed by the notice's sentence instead of the footnote, dated the notice
    snap, edges = build("n13170")
    (dl,) = by(edges, dst="rbi:nt:12848")
    (at,) = by(edges, dst="rbi:nt:12407")
    moved = dataclasses.replace(at, evidence=dl.evidence, effective=date(2025, 11, 28))
    result = Verifier(snap).verify(moved)
    assert any("footnote" in r for r in result.reasons), result.reasons


def test_list_edge_without_a_footnote_is_undated():
    # the list's own edge, given a date the list does not state
    snap, edges = build("n13170")
    (row1,) = by(edges, dst="rbi:nt:13297")
    result = Verifier(snap).verify(dataclasses.replace(row1, effective=date(2026, 3, 1)))
    assert any("effective" in r for r in result.reasons), result.reasons


def test_footnote_is_evidence_only_for_the_notice():
    # an "@" row after the notice is the list's own edge; quoting the footnote and
    # taking its date would date a withdrawal the list does not date
    note = "@-circulars shall be repealed with effect from March 02, 2026"
    row = dor_row(999030, date(2026, 2, 1), "A circular", deferred=True)
    snap = Snapshot(docs=[parse("n13170")], lists=[dor_list([row], [note])])
    (e,) = extract_explicit(snap, [row])
    assert e.verified and e.effective is None
    dated = dataclasses.replace(e, effective=date(2026, 3, 2),
                                evidence=Evidence(e.evidence.doc_id,
                                                  f"{e.evidence.quote} | {note}"))
    result = Verifier(snap).verify(dated)
    assert any("footnote" in r for r in result.reasons), result.reasons


def test_listing_supersedes_takes_the_newer_page_date():
    snap, _ = build("md12799", "md12951")
    md = next(x for x in snap.lists if x.list_id == "rbi:list:md")
    i = next(i for i, t in enumerate(md.row_titles) if "superseded by" in t)
    newer = snap.doc("rbi:md:12799")
    base = make_edge(
        "SUPERSEDES", "rbi:md:12799", md.stub_ids[i], effective=newer.effective or newer.issued,
        observed=LISTED_ON, provenance="explicit",
        evidence=Evidence("rbi:list:md", md.row_titles[i]), extractor="test",
    )
    v = Verifier(snap)
    assert v.verify(base).ok, v.verify(base).reasons
    for effective in (None, date(2026, 3, 1)):
        result = v.verify(dataclasses.replace(base, effective=effective))
        assert any("effective" in r for r in result.reasons), effective


# ------------------------------------------------------------------ support: the quote must back
# the claim, not merely exist


def reasons(e, snap):
    return Verifier(snap).verify(e).reasons


def test_quote_must_not_start_or_end_inside_a_word():
    snap, e = amends_26()
    for quote in ("ara 26 shall be substituted", "Para 26 shall be substitut"):
        assert reasons(with_quote(e, quote), snap) == ["quote starts or ends inside a word"], quote
    # punctuation and spaces are boundaries
    for quote in ("Para 26 shall be substituted", "1) Para 26", "Para 26 shall be substituted by"):
        assert verify(with_quote(e, quote), snap).ok, quote


def test_amends_quote_must_name_the_target_paragraph():
    snap, e = amends_26()
    n13755 = snap.doc("rbi:nt:13755")
    other = next(p.text for p in n13755.paragraphs if p.text.startswith("(2) Para 27"))
    assert reasons(with_quote(e, other), snap) == ["the quote names para 27, not dst's para 26"]
    unnamed = "3. The Amendment Directions shall come into effect from April 01, 2027."
    (why,) = reasons(with_quote(e, unnamed), snap)
    assert why.startswith("the quote names no paragraph, but dst is para 26")
    # an AMENDS edge into the whole document names no paragraph, and needs none
    whole = dataclasses.replace(e, dst="rbi:md:12951")
    assert verify(with_quote(whole, unnamed), snap).ok


def test_list_quote_backs_only_what_the_list_states():
    snap, edges = build("n13170")
    (row1,) = by(edges, dst="rbi:nt:13297")  # withdrawn by the DoR list itself
    (sup,) = by(edges, type="SUPERSEDES", extractor="supersedes_listing")
    v = Verifier(snap)
    assert v.verify(row1).ok and v.verify(sup).ok
    for e, other in ((row1, "REPEALS"), (row1, "SUPERSEDES"), (sup, "CONSOLIDATES"),
                     (sup, "WITHDRAWN_BY")):
        result = v.verify(dataclasses.replace(e, type=other))
        states = "SUPERSEDES" if e is sup else "WITHDRAWN_BY"
        assert f"{e.evidence.doc_id} states {states} only; it cannot back a {other} edge" in (
            result.reasons), (e.type, other)


def test_notice_edge_must_quote_the_withdrawal_sentence():
    snap, edges = build("n13170")
    (dl,) = by(edges, type="WITHDRAWN_BY", dst=DL)
    assert dl.evidence.doc_id == NOTICE and verify(dl, snap).ok
    notice = snap.doc(NOTICE)
    for para in notice.paragraphs:
        if "hereby repealed" in para.text:
            continue
        result = verify(with_quote(dl, para.text), snap)
        assert any("must quote its withdrawal sentence" in r for r in result.reasons), para.text
    # the whole of paragraph 3 holds the sentence, so it still backs the edge
    para3 = next(p.text for p in notice.paragraphs if "hereby repealed" in p.text)
    assert verify(with_quote(dl, para3), snap).ok


def test_repeals_from_the_notice_needs_a_listed_circular():
    snap, edges = build("n13170")
    (dl,) = by(edges, type="WITHDRAWN_BY", dst=DL)
    sentence = dl.evidence.quote

    def repeal(dst):
        return make_edge("REPEALS", NOTICE, dst, effective=date(2025, 11, 28),
                         observed=LISTED_ON, provenance="explicit",
                         evidence=Evidence(NOTICE, sentence), extractor="test")

    assert verify(repeal(DL), snap).ok  # a DoR row dated on or before the notice
    (later,) = by(edges, type="WITHDRAWN_BY", dst="rbi:nt:13297")  # a DoR row of 2026-02-13
    rra = next(e.dst for e in edges if e.src == "rbi:list:wd_rra")
    for dst in (later.dst, rra):  # (the later row is also dated after the notice)
        why = [r for r in reasons(repeal(dst), snap) if r.startswith("notice 13170 repeals")]
        expected = ("notice 13170 repeals only the circulars in its Annex, the rows of "
                    f"rbi:list:wd_dor dated on or before 2025-11-28; dst {dst} is not one")
        assert why == [expected]


def test_repeals_quote_must_name_dst_and_state_the_repeal():
    snap, edges = build("n13778")
    (rep,) = by(edges, type="REPEALS")
    assert verify(rep, snap).ok
    moved = dataclasses.replace(rep, dst=DL)  # a known node the sentence does not name
    assert f"the quote does not name dst {moved.dst}" in reasons(moved, snap)
    doc = snap.doc(rep.src)
    plain = next(p.text for p in doc.paragraphs
                 if p.kind == "text" and "repeal" not in p.text.lower() and p.number)
    assert ("the quote neither states a repeal nor is a row of a list of circulars introduced "
            "as repealed") in reasons(with_quote(rep, plain), snap)


def test_inferred_edge_carries_content_forward_from_a_clause():
    snap, _ = build("md12957", "md12965")
    e = carried_forward(snap, "proposed", "sbr")
    assert verify(e, snap).ok
    bad = {
        "type": dataclasses.replace(e, type="REPEALS"),
        "src": dataclasses.replace(e, src="rbi:md:12965"),
        "effective": dataclasses.replace(e, effective=date(2026, 7, 1)),
    }
    heading = next(p for p in snap.doc("rbi:md:12965").paragraphs
                   if p.text.startswith("Chapter-VI"))
    bad["quote"] = dataclasses.replace(e, src=heading.para_id,
                                       evidence=Evidence(e.evidence.doc_id, "Chapter-VI"))
    expect = {
        "type": "an inferred edge carries content forward, so it is SUPERSEDES, not REPEALS",
        "src": "an inferred edge's src must be the paragraph of its clause, not rbi:md:12965",
        "effective": "effective 2026-07-01 is not 2025-11-28, the effective or issue date of "
                     "rbi:md:12965",
        "quote": "an inferred edge quotes the clause that repeals or supersedes; the quote "
                 "does neither",
    }
    for key, edge in bad.items():
        assert expect[key] in reasons(edge, snap), key
