# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12616
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12965
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=13586
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13170&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13778&Mode=0

from __future__ import annotations

import dataclasses
import hashlib
from datetime import date, timedelta

import pytest
from graph_fixtures import (
    ALL,
    DEFERRAL_NOTE,
    LISTED_ON,
    build,
    by,
    dor_list,
    dor_row,
    fixture_lists,
    numbered,
    parse,
    rows_of,
    stub,
)

from inforce.graph.clauses import repeal_clauses, sentences
from inforce.graph.edges import edge_id, make_edge
from inforce.graph.extract import extract, extract_explicit
from inforce.graph.late_end import next_july
from inforce.graph.repeal_lists import repeal_lists
from inforce.graph.status import Graph
from inforce.graph.stubs import Nodes, wd_stub_id
from inforce.graph.verify import verify
from inforce.graph.withdrawal import (
    DEFERRAL_DATE,
    NOTICE_SENTENCE,
    WITHDRAWAL_DATE,
    WITHDRAWAL_NOTICE,
)
from inforce.ingest.rbi_listings import ListingRow
from inforce.models import Evidence, ListSnapshot, Paragraph, Stub
from inforce.refs import canonical_ref
from inforce.store import Snapshot

DOR = "Circulars Withdrawn by the Department of Regulation"
PSL_REF = "rbi:ref:FIDD.CO.PLAN.BC.5/04.09.01/2020-21"


# ------------------------------------------------------------------ AMENDS


def test_amends_para_26():
    snap, edges = build("n13755", "md12951", lists=False)
    para26 = numbered(snap.doc("rbi:md:12951"), "26")
    hits = by(edges, type="AMENDS", src="rbi:nt:13755", dst=para26.para_id)
    assert len(hits) == 1
    e = hits[0]
    assert e.effective == date(2027, 4, 1)
    assert e.verified and e.provenance == "explicit" and e.review == "none"
    assert e.evidence.doc_id == "rbi:nt:13755"
    assert e.evidence.quote == "(1) Para 26 shall be substituted by the following, namely:"
    assert e.edge_id == edge_id("AMENDS", "rbi:nt:13755", para26.para_id, None)
    assert e.observed == date(2026, 11, 23)  # the version of the text the edge was read from


def test_amends_para_27_and_inserted_27a():
    snap, edges = build("n13755", "md12951", lists=False)
    md = snap.doc("rbi:md:12951")
    amends = by(edges, type="AMENDS")
    assert {e.dst for e in amends} == {
        numbered(md, "26").para_id,
        numbered(md, "27").para_id,
        "rbi:md:12951",  # 27A is inserted: there is no paragraph 27A to point at yet
    }
    assert all(e.verified and e.effective == date(2027, 4, 1) for e in amends)
    inserted = by(amends, dst="rbi:md:12951")[0]
    assert inserted.evidence.quote == "(3) Paragraph 27A shall be inserted as below"


def test_amends_never_goes_by_parent_ids():
    # The real n13778 page's "Please refer to" paragraph links a FEMA notification and the
    # Directions being repealed: neither is a parent. n13778 is not an amendment.
    n13778 = dataclasses.replace(parse("n13778"), parent_ids=["rbi:nt:12099", "rbi:md:12765"])
    _, edges = build(lists=False, docs=[n13778])
    assert by(edges, type="AMENDS") == []


def test_amends_without_para_clause_targets_the_parent():
    n13755 = parse("n13755")
    cut = dataclasses.replace(n13755, paragraphs=n13755.paragraphs[:6])  # up to para 4
    _, edges = build("md12951", lists=False, docs=[cut])
    amends = by(edges, type="AMENDS")
    assert [e.dst for e in amends] == ["rbi:md:12951"]
    assert amends[0].verified
    assert amends[0].evidence.quote.startswith("4. The Amendment Directions modify the")


def test_amends_unresolved_paragraph_is_reported():
    md = parse("md12951")
    no26 = dataclasses.replace(
        md, paragraphs=[p for p in md.paragraphs if p.number != "26"]
    )
    snap = Snapshot(docs=[parse("n13755"), no26])
    result = extract(snap, [])
    assert not any(e.dst.endswith("/0010") for e in result.edges)
    assert any(u["kind"] == "amends" and "Para 26" in u["text"] for u in result.unresolved)


def _unclose(doc, ending):
    """``doc`` with the closing quote of the paragraph ending in ``ending`` lost."""
    paras = [
        dataclasses.replace(p, text=p.text[:-1]) if p.text.endswith(ending) else p
        for p in doc.paragraphs
    ]
    return dataclasses.replace(doc, paragraphs=paras)


def test_amends_unclosed_quote_is_reported():
    # Replacement text is skipped from its opening quote to its closing one. If a closing
    # quote is lost, the next clause would be skipped silently: a clause-shaped paragraph
    # ("(2) Para 27 shall be ...") ends the quote, and the lost quote is reported.
    n13755, md = parse("n13755"), parse("md12951")
    whole = by(build("md12951", "n13755", lists=False)[1], type="AMENDS")
    result = extract(Snapshot(docs=[_unclose(n13755, 'complied with."'), md]), [])
    assert sorted(e.dst for e in result.edges if e.type == "AMENDS") == sorted(
        e.dst for e in whole
    )
    (u,) = [u for u in result.unresolved if u["kind"] == "amends_quote"]
    assert u["para_id"] == n13755.paragraphs[8].para_id  # where the quote opened
    assert u["text"].startswith('"27. With respect')


def test_amends_quote_over_several_paragraphs_is_one_quote():
    """The new text may run on: its quote opens in one paragraph and closes two later. The two
    added here are made up."""
    n13755, md = parse("n13755"), parse("md12951")
    paras = _unclose(n13755, 'complied with."').paragraphs
    more = [dataclasses.replace(paras[8], text=t) for t in (
        "Provided that paragraph 26 shall be deleted.", 'Explanation: None is needed."')]
    longer = dataclasses.replace(n13755, paragraphs=[
        dataclasses.replace(p, para_id=f"rbi:nt:13755/{n:04d}", ordinal=n)
        for n, p in enumerate([*paras[:9], *more, *paras[9:]], 1)])
    short, long = (extract(Snapshot(docs=[d, md]), []) for d in (n13755, longer))
    assert [(e.dst, e.evidence.quote) for e in long.edges] == [
        (e.dst, e.evidence.quote) for e in short.edges]
    assert not [u for u in long.unresolved if u["kind"] == "amends_quote"]


def test_amends_quote_open_at_the_end_is_reported():
    n13755 = parse("n13755")
    result = extract(Snapshot(docs=[_unclose(n13755, 'above."'), parse("md12951")]), [])
    (u,) = [u for u in result.unresolved if u["kind"] == "amends_quote"]
    assert u["para_id"] == n13755.paragraphs[10].para_id
    assert u["text"].startswith('"27A.')


# ------------------------------------------------------------------ SUPERSEDES


def test_psl_supersedes():
    snap, edges = build("md12799")  # with the listing, whose row 11959 is "[superseded by]"
    sup = by(edges, type="SUPERSEDES")
    assert len(sup) == 1, sup
    e = sup[0]
    assert (e.src, e.dst) == ("rbi:md:12799", PSL_REF)
    assert e.effective == date(2025, 4, 1) and e.verified and e.provenance == "explicit"
    ref = stub(snap, PSL_REF)
    assert ref.source == "ref" and ref.aliases == ["rbi:md:11959"]
    assert ref.date == date(2020, 9, 4)
    # one node, not two: the listing row's page is an alias of the ref stub
    assert "rbi:md:11959" not in {s.doc_id for s in snap.stubs}


def test_psl_both_spellings_resolve_to_one_stub():
    md = parse("md12799")
    text = md.text
    assert "(Ref. FIDD.CO.Plan.BC.5/04.09.01/2020-21)" in text  # cover letter para 2
    assert "(Ref. FIDD.CO. Plan.BC.5/04.09.01/2020-21)" in text  # clause 1.2
    cover = dataclasses.replace(md, paragraphs=md.paragraphs[:7])
    body = dataclasses.replace(md, paragraphs=md.paragraphs[7:])
    for part, spelling in ((cover, "FIDD.CO.Plan.BC.5"), (body, "FIDD.CO. Plan.BC.5")):
        _, edges = build(lists=False, docs=[part])
        sup = by(edges, type="SUPERSEDES")
        assert [e.dst for e in sup] == [PSL_REF]
        assert spelling in sup[0].evidence.quote and sup[0].verified
    assert canonical_ref("FIDD.CO. Plan.BC.5/04.09.01/2020-21") == PSL_REF.removeprefix("rbi:ref:")


def test_listing_row_supersedes_alone():
    snap, edges = build()  # listings only: neither 12799 nor 11959 is held
    sup = by(edges, type="SUPERSEDES")
    assert len(sup) == 1
    e = sup[0]
    assert (e.src, e.dst) == ("rbi:md:12799", "rbi:md:11959")
    assert e.evidence.doc_id == "rbi:list:md"
    assert "[superseded by Master Directions" in e.evidence.quote
    assert e.verified and e.effective is None and e.observed == LISTED_ON
    assert stub(snap, "rbi:md:11959").source == "link"
    assert stub(snap, "rbi:md:12799").source == "link"


def _with_paragraph(doc, text):
    last = doc.paragraphs[-1]
    extra = Paragraph(
        para_id=f"{doc.doc_id}/{last.ordinal + 1:04d}", doc_id=doc.doc_id,
        ordinal=last.ordinal + 1, number=None, chapter=last.chapter, section=last.section,
        kind="text", text=text, start=last.end + 1, end=last.end + 1 + len(text),
    )
    return dataclasses.replace(doc, paragraphs=[*doc.paragraphs, extra]), extra


def test_passive_superseded_by_is_not_a_supersedes_edge():
    # "X, since superseded by Y" names the newer document after the verb: reading it as
    # "this document supersedes Y" would reverse the edge. Only active forms count.
    text = ("The circular DOR.ABC.REC.1/01.01.001/2020-21 has since been superseded by "
            "circular DOR.ABC.REC.9/01.01.001/2024-25. Thus. These Directions supersede the "
            "circular DOR.ABC.REC.5/01.01.001/2022-23.")
    doc, _ = _with_paragraph(parse("md12951"), text)
    _, edges = build(lists=False, docs=[doc])
    sup = by(edges, type="SUPERSEDES")
    assert [e.dst for e in sup] == ["rbi:ref:DOR.ABC.REC.5/01.01.001/2022-23"]
    assert sup[0].evidence.quote == (
        "These Directions supersede the circular DOR.ABC.REC.5/01.01.001/2022-23."
    )


# ------------------------------------------------------------------ WITHDRAWN_BY


def test_withdrawal_dates():
    snap, edges = build("n13170")
    wd = by(edges, type="WITHDRAWN_BY")
    assert len(wd) == 5 + 13 + 5
    assert all(e.verified for e in wd), [e for e in wd if not e.verified]
    assert all(e.provenance == "withdrawn_no_successor" for e in wd)

    # row 44, Digital Lending (May 8, 2025): withdrawn by the notice of November 28, 2025
    (dl,) = by(wd, dst="rbi:nt:12848")
    assert dl.src == "rbi:nt:13170" == WITHDRAWAL_NOTICE
    assert dl.effective == date(2025, 11, 28) == WITHDRAWAL_DATE
    assert dl.evidence.doc_id == "rbi:nt:13170"
    para3 = numbered(snap.doc("rbi:nt:13170"), "3")
    assert dl.evidence.quote in para3.text  # a span of the parsed paragraph, not a typed literal
    assert dl.evidence.quote.startswith("9445 circulars listed in the Annex")
    assert dl.evidence.quote.endswith("are withdrawn by the Reserve Bank with immediate effect "
                                      "and are hereby repealed.")

    # the "@" row: repealed from January 1, 2026, by the list's own footnote
    (at,) = by(wd, dst="rbi:nt:12407")
    assert at.src == "rbi:nt:13170"
    assert at.effective == date(2026, 1, 1) == DEFERRAL_DATE
    assert at.evidence.doc_id == "rbi:list:wd_dor"
    assert at.evidence.quote == (
        f"{DOR} | Eligibility Criteria for offering Internet Banking Facility by Regional Rural "
        "Banks, 2022@ | @-circulars shall be repealed with effect from January 01, 2026"
    )

    # row 1 (February 13, 2026), after the notice: the list itself, date unknown
    (row1,) = by(wd, dst="rbi:nt:13297")
    assert row1.src == "rbi:list:wd_dor" and row1.effective is None
    assert row1.observed == LISTED_ON
    assert row1.evidence.doc_id == "rbi:list:wd_dor"
    assert row1.evidence.quote == (
        f"{DOR} | Reserve Bank of India (Commercial Banks – Credit Facilities) Amendment "
        "Directions, 2026"
    )

    # an RRA row with no page: undated, with a stable rbi:wd: id
    rra = next(r for r in rows_of(fixture_lists()) if r.source == "wd_rra" and not r.page_id)
    expected = "rbi:wd:" + hashlib.sha1(
        f"wd_rra|{rra.date.isoformat()}|{rra.title}".encode()
    ).hexdigest()[:12]
    assert wd_stub_id(rra.source, rra.date, rra.title, rra.ref) == expected
    (rra_edge,) = by(wd, dst=expected)
    assert rra_edge.src == "rbi:list:wd_rra" and rra_edge.effective is None
    assert rra_edge.verified
    _, again = build("n13170")
    assert expected in {e.dst for e in again}


def test_withdrawn_stubs_carry_the_row():
    snap, _ = build("n13170")
    dl = stub(snap, "rbi:nt:12848")
    assert dl.source == "wd_dor" and dl.page_id == 12848
    assert dl.title == "Reserve Bank of India (Digital Lending) Directions, 2025"
    assert dl.ref == "DOR.STR.REC.19/21.07.001/2025-26"
    assert dl.date == date(2025, 5, 8) and dl.department == "Department of Regulation"
    assert dl.first_seen == LISTED_ON and not dl.deferred
    assert stub(snap, "rbi:nt:12407").deferred
    lists = {s.list_id: s for s in snap.lists}
    assert set(lists) == {"rbi:list:wd_rra", "rbi:list:wd_dor", "rbi:list:wd_dos", "rbi:list:md"}
    dor = lists["rbi:list:wd_dor"]
    assert dor.rows == [] and len(dor.stub_ids) == len(dor.row_titles) == 13
    assert dor.heading == DOR and dor.first_seen == LISTED_ON


def test_dated_rows_need_the_notice_held():
    # Without n13170 the dated rows still get their edges; they fail verification.
    snap, edges = build()
    dated = by(edges, type="WITHDRAWN_BY", src=WITHDRAWAL_NOTICE)
    assert len(dated) == 8  # DoR rows 44-50 and 208, dated before November 28, 2025
    assert not any(e.verified for e in dated)  # src rbi:nt:13170 must resolve
    (deferred,) = [e for e in dated if e.effective == DEFERRAL_DATE]
    # the "@" row's evidence is the list footnote, which is there: only its src fails
    assert verify(deferred, snap).reasons == [
        "src rbi:nt:13170 is not a known document, paragraph, stub or list"
    ]


def test_notice_report():
    snap = Snapshot(docs=[parse("n13170")], lists=fixture_lists())
    result = extract(snap, rows_of(snap.lists))
    assert result.notice == {
        "notice": "rbi:nt:13170",
        "cutoff": "2025-11-28",
        "rows": 8,
        "same_page": 0,
        "same_entry": 0,
        "nodes": 8,
        "in_part": [],
        "stated": 9445,
        "difference": 8 - 9445,
    }


def _unpaged(ref, day=date(2021, 3, 1), title="Same subject"):
    return ListingRow(source="wd_dor", page_kind=None, page_id=None, ref=ref, title=title,
                      date=day, department="Department of Regulation")


def test_a_circular_without_a_page_is_told_apart_by_its_number():
    """RBI issued one text to several kinds of lenders on one day, each under a number of its own.
    The list has a row for each, and no page for any."""
    rows = [_unpaged("DOR.A.1/01.01.001/2020-21"), _unpaged("DOR.B.2/01.01.001/2020-21"),
            _unpaged("DOR A. 1/01.01.001/2020-21"),  # the first one, spelled otherwise
            _unpaged(None), _unpaged("")]  # RBI gives these two no number: one, for all we know
    snap = Snapshot(docs=[parse("n13170")], lists=[dor_list(rows)])
    result = extract(snap, rows)
    assert {s.ref for s in snap.stubs} == {rows[0].ref, rows[1].ref, None}
    assert len({s.doc_id for s in snap.stubs}) == 3 and result.merged_rows == 2
    assert {e.dst for e in result.edges} == {s.doc_id for s in snap.stubs}
    assert all(e.verified and e.effective == WITHDRAWAL_DATE for e in result.edges)


def test_the_notice_report_says_where_every_row_went():
    """What RBI counts and what we can tell apart differ by rows that are missing from the list, by
    rows that share a page, and by rows that repeat another one. Nothing else."""
    rows = [_unpaged("DOR.A.1/01.01.001/2020-21"), _unpaged("DOR.A.1/01.01.001/2020-21"),
            _unpaged("DOR.B.2/01.01.001/2020-21"),
            dor_row(999001, date(2021, 3, 1), "A circular"),
            dor_row(999001, date(2021, 3, 1), "The notification under it"),
            dor_row(999001, date(2022, 3, 1), "Another version of it"),
            dor_row(999002, date(2026, 2, 1), "After the notice")]
    result = extract(Snapshot(docs=[parse("n13170")], lists=[dor_list(rows)]), rows)
    said = result.notice
    assert (said["rows"], said["nodes"]) == (6, 3)
    assert (said["same_page"], said["same_entry"]) == (2, 1)
    assert said["difference"] == said["rows"] - said["stated"]
    assert said["rows"] - said["same_page"] - said["same_entry"] == said["nodes"]


def test_what_was_issued_on_the_day_of_the_notice_is_not_withdrawn_by_it():
    """On that day RBI also issued what took the place of the circulars it withdrew. Some of that
    has left RBI's current list since, on a day that no list gives."""
    row = dor_row(999020, WITHDRAWAL_DATE, "New on that day")
    snap = Snapshot(docs=[parse("n13170")], lists=[dor_list([row], [DEFERRAL_NOTE])])
    result = extract(snap, [row])
    (e,) = result.edges
    assert e.src == "rbi:list:wd_dor" and e.effective is None and e.verified
    assert result.notice["rows"] == 0
    g = Graph(dataclasses.replace(snap, edges=[e]))
    july = next_july(WITHDRAWAL_DATE)
    said = [g.status_on(e.dst, on).status for on in (
        WITHDRAWAL_DATE - timedelta(1), WITHDRAWAL_DATE, july - timedelta(1), july, LISTED_ON - timedelta(1), LISTED_ON)]
    assert said == ["not_yet_effective", "in_force", "in_force", "unknown", "unknown", "withdrawn"]
    # nor does the notice count as a source for it
    wrong = make_edge(
        "WITHDRAWN_BY", WITHDRAWAL_NOTICE, e.dst, effective=WITHDRAWAL_DATE, observed=LISTED_ON,
        provenance="withdrawn_no_successor", extractor="withdrawn_notice",
        evidence=Evidence(WITHDRAWAL_NOTICE, extract_quote(snap)))
    assert verify(wrong, snap).reasons == [
        f"dst {e.dst} is not a row of rbi:list:wd_dor dated before 2025-11-28"]
    marked = dor_row(999021, WITHDRAWAL_DATE, "New on that day", deferred=True)
    (d,) = extract(Snapshot(docs=[parse("n13170")], lists=[dor_list([marked], [DEFERRAL_NOTE])]),
                   [marked]).edges
    assert d.src == "rbi:list:wd_dor" and d.effective is None


def extract_quote(snap):
    return next(NOTICE_SENTENCE.search(p.text)[0] for p in snap.doc(WITHDRAWAL_NOTICE).paragraphs
                if NOTICE_SENTENCE.search(p.text))


def test_footnote_date_is_the_deferral_date():
    from inforce.ingest.rbi_pages import parse_date

    dor = next(s for s in fixture_lists() if s.list_id == "rbi:list:wd_dor")
    assert [parse_date(f) for f in dor.footnotes] == [DEFERRAL_DATE]


def test_colliding_rows_share_one_stub():
    # The live DoR list names one page in several rows (one per version of a Direction).
    # Constructed rows, since no fixture row repeats a page: the same page, two dates and two
    # titles, either side of the cutoff.
    def row(day, title):
        return ListingRow(
            source="wd_dor", page_kind="nt", page_id=999001, ref="DOR.X.1/01.01.001/2025-26",
            title=title, date=day, department="Department of Regulation",
        )

    rows = [row(date(2026, 2, 1), "Direction (Updated as on 01-02-2026)"),
            row(date(2025, 2, 1), "Direction (Updated as on 01-02-2025)")]
    lst = ListSnapshot(
        list_id="rbi:list:wd_dor", heading=DOR, rows=rows, row_titles=[r.title for r in rows],
        fetched_on=LISTED_ON, first_seen=LISTED_ON,
    )
    snap = Snapshot(docs=[parse("n13170")], lists=[lst])
    result = extract(snap, rows)
    (s,) = snap.stubs
    assert s.doc_id == "rbi:nt:999001"
    assert s.title == "Direction (Updated as on 01-02-2026)"  # the first row's
    assert s.date == date(2025, 2, 1)  # the earliest row's
    assert result.merged_rows == 1
    assert {e.src for e in result.edges} == {"rbi:list:wd_dor", WITHDRAWAL_NOTICE}
    assert all(e.verified for e in result.edges), result.edges
    # the same src and dst from two rows is one edge
    twice = [row(date(2025, 3, 1), "A"), row(date(2025, 2, 1), "B")]
    lst2 = dataclasses.replace(lst, rows=twice, row_titles=["A", "B"])
    result2 = extract(Snapshot(docs=[parse("n13170")], lists=[lst2]), twice)
    assert len(result2.edges) == 1 and result2.duplicate_edges == 1


def test_merged_row_keeps_its_ref():
    # The live list names rbi:md:10564 under "DoR(NBFC).PD.003/..." and "DNBR.PD.003/...":
    # a document citing the second spelling must reach the same page stub, not a new node.
    def row(day, ref):
        return ListingRow(
            source="wd_dor", page_kind="md", page_id=999002, ref=ref, title="A Direction",
            date=day, department="Department of Regulation",
        )

    rows = [row(date(2025, 5, 5), "DoR(NBFC).PD.003/03.10.119/2016-17"),
            row(date(2019, 11, 22), "DNBR.PD.003/03.10.119/2016-17")]
    lst = ListSnapshot(
        list_id="rbi:list:wd_dor", heading=DOR, rows=rows, row_titles=[r.title for r in rows],
        fetched_on=LISTED_ON, first_seen=LISTED_ON,
    )
    doc, extra = _with_paragraph(
        parse("md12951"), "This replaces circular DNBR.PD.003/03.10.119/2016-17 in full."
    )
    snap = Snapshot(docs=[doc], lists=[lst])
    edges = extract_explicit(snap, rows)
    (s,) = [x for x in snap.stubs if x.source == "wd_dor"]
    assert s.ref == "DoR(NBFC).PD.003/03.10.119/2016-17"
    assert s.aliases == ["rbi:ref:DNBR.PD.003/03.10.119/2016-17"]
    (ref_edge,) = by(edges, type="REFERS_TO", src=extra.para_id)
    assert ref_edge.dst == "rbi:md:999002" and ref_edge.verified
    assert not [x for x in snap.stubs if x.source == "ref"]


def test_rows_must_match_their_list():
    lists = fixture_lists()
    rows = rows_of(lists)[1:]  # one RRA row missing
    try:
        extract_explicit(Snapshot(lists=lists), rows)
    except ValueError as exc:
        assert "wd_rra" in str(exc)
    else:
        raise AssertionError("rows out of step with their list were accepted")


# ------------------------------------------------------------------ REPEALS and repeal clauses


def test_rule_removed_fixture():
    snap, edges = build("n13778", lists=False)
    rep = by(edges, type="REPEALS")
    assert len(rep) == 1
    e = rep[0]
    assert (e.src, e.dst) == ("rbi:nt:13778", "rbi:md:12765")
    assert e.verified and e.effective == date(2026, 12, 4)
    assert e.evidence.quote.startswith("With the issue of these Directions, the existing Master")
    assert e.evidence.quote.endswith("stand repealed.")
    s = stub(snap, "rbi:md:12765")
    assert s.source == "link" and s.page_id == 12765
    assert s.title == (
        "Master Direction - Reserve Bank of India (Non-resident Investment in Debt "
        "Instruments) Directions, 2025 dated January 07, 2025"
    )
    assert s.date == date(2025, 1, 7)
    assert "rbi:md:13779" not in {x.dst for x in edges}  # the new Directions are not repealed


def test_unnamed_repeal_is_clause_not_edge():
    snap, edges = build("md12957", "md12965", "n13170", lists=False)
    clauses = repeal_clauses(snap)
    p112 = numbered(snap.doc("rbi:md:12957"), "112")
    p69 = numbered(snap.doc("rbi:md:12965"), "69")
    assert [(c.doc_id, c.para_id) for c in clauses] == [
        ("rbi:md:12957", p112.para_id),
        ("rbi:md:12965", p69.para_id),
    ]
    assert clauses[0].subject == "credit facilities for Non-Banking Financial Companies"
    assert clauses[1].subject == (
        "Registration, Exemptions and Framework for Scale Based Regulation as applicable to "
        "Non-Banking Financial Companies"
    )
    for c, p in zip(clauses, (p112, p69), strict=True):
        assert c.quote in p.text and "stand repealed" in c.quote
    # No supersession edge comes from either paragraph. Para 69 also names the notice that
    # communicated the repeal ("as communicated vide circular DOR.RRC.REC.302/..."): that is a
    # reference after the verb, so it stays a REFERS_TO and never a REPEALS.
    assert by(edges, type="REPEALS") == []

    def from_para(e, p):
        quoted = e.evidence.doc_id == p.doc_id and e.evidence.quote in p.text
        return e.src == p.para_id or (e.src == p.doc_id and quoted)

    from_clauses = [e for e in edges if from_para(e, p112) or from_para(e, p69)]
    assert [(e.type, e.src, e.dst) for e in from_clauses] == [
        ("REFERS_TO", p69.para_id, "rbi:nt:13170")
    ]
    assert from_clauses[0].verified


# ------------------------------------------------------------------ CONSOLIDATES


def test_consolidates_appendix():
    snap, edges = build("md12799", lists=False)
    cons = by(edges, type="CONSOLIDATES")
    md = snap.doc("rbi:md:12799")
    rows = [p for p in md.paragraphs if p.kind == "table_row"][1:]  # after the header row
    assert len(rows) == 10 and len(cons) == 10
    assert all(e.src == "rbi:md:12799" and e.verified for e in cons)
    texts = [p.text for p in rows]
    cons.sort(key=lambda e: texts.index(e.evidence.quote))  # one edge per row, in row order
    assert [e.evidence.quote for e in cons] == texts
    first = cons[0]
    assert first.dst == "rbi:ref:FIDD.CO.PSD.BC.NO.10/04.09.001/2026-27"
    assert stub(snap, first.dst).aliases == ["rbi:nt:13698"]
    assert first.effective == date(2026, 9, 11)  # consolidated no earlier than it was issued
    last = cons[-1]
    assert last.effective == date(2025, 4, 1)  # md12799's commencement
    assert stub(snap, last.dst).aliases == []  # row 10 has no link


def test_consolidates_unresolved_row_is_reported():
    md = parse("md12799")
    row = next(p for p in md.paragraphs if p.text.startswith("10 | "))
    cells = ["10", "Circular without a number", "October 8, 2021", "Some subject"]
    bad = dataclasses.replace(row, text=" | ".join(cells), cells=cells, links=[])
    paras = [bad if p.para_id == row.para_id else p for p in md.paragraphs]
    snap = Snapshot(docs=[dataclasses.replace(md, paragraphs=paras)])
    result = extract(snap, [])
    assert len(by(result.edges, type="CONSOLIDATES")) == 9
    assert {"kind": "consolidates", "doc_id": "rbi:md:12799", "para_id": row.para_id,
            "text": bad.text} in result.unresolved


# ------------------------------------------------------------------ REFERS_TO


def test_refers_to_para_of_these_directions():
    md = parse("md12951")
    last = md.paragraphs[-1]
    text = "28. The requirements in paragraph 26 of these Directions apply to every note."
    extra = Paragraph(
        para_id=f"{md.doc_id}/{last.ordinal + 1:04d}", doc_id=md.doc_id,
        ordinal=last.ordinal + 1, number="28", chapter=last.chapter, section=last.section,
        kind="text", text=text, start=last.end + 1, end=last.end + 1 + len(text),
    )
    doc = dataclasses.replace(md, paragraphs=[*md.paragraphs, extra])
    _, edges = build(lists=False, docs=[doc])
    (e,) = by(edges, type="REFERS_TO", src=extra.para_id)
    assert e.dst == numbered(doc, "26").para_id
    assert e.evidence.quote == text and e.verified and e.effective is None


def test_no_edge_to_itself():
    _, edges = build(*ALL)
    for e in edges:
        assert e.src.split("/")[0] != e.dst.split("/")[0] or e.type == "REFERS_TO", e
        assert e.src != e.dst


# ------------------------------------------------------------------ the whole fixture graph


def test_every_fixture_edge_verifies_and_ids_are_unique():
    snap, edges = build(*ALL)
    assert edges and all(e.verified for e in edges), [e for e in edges if not e.verified]
    assert len({e.edge_id for e in edges}) == len(edges)
    for e in edges:
        assert e.edge_id == edge_id(e.type, e.src, e.dst, e.audience)
    ids = [s.doc_id for s in snap.stubs]
    assert len(ids) == len(set(ids))
    held = {d.doc_id for d in snap.docs}
    assert not any(s.doc_id in held for s in snap.stubs if s.source in ("link", "ref"))


def test_extraction_is_deterministic():
    _, a = build(*ALL)
    _, b = build(*reversed(ALL))
    assert [e.to_dict() for e in a] == [e.to_dict() for e in b]


# ------------------------------------------------------------------ sentences and reports


def test_abbreviation_before_a_capital_ends_the_sentence():
    # "Annex.", "Dept.", "Co." and "Ltd." end sentences when a capital follows; read as
    # abbreviations they joined the next sentence, whose ref became a false SUPERSEDES dst.
    then = " The circular DOR.ABC.REC.7/01.01.001/2021-22 shall continue to apply."
    for first in (
        "These Directions shall supersede the instructions in the circulars listed in the Annex.",
        "These Directions shall supersede the circular issued by the Dept.",
        "These Directions shall supersede the guidelines issued to XYZ Co. Ltd.",
    ):
        text = first + then
        assert text[sentences(text)[-1][0]:].startswith("The circular DOR.ABC"), text
        doc, _ = _with_paragraph(parse("md12951"), text)
        _, edges = build(lists=False, docs=[doc])
        assert by(edges, type="SUPERSEDES") == [], text
    # still abbreviations before a number or a lower-case word
    text = "See Annex. 2 and the Dept. of Regulation. Then this."
    assert [text[a:b] for a, b in sentences(text)] == [
        "See Annex. 2 and the Dept. of Regulation.", "Then this."
    ]


def test_supersede_naming_nothing_is_reported():
    # md12616 para 4: "... shall supersede the regulations cited in para 1." It names no
    # document, so there is no edge to make; the sentence is reported for review.
    md = parse("md12616")
    result = extract(Snapshot(docs=[md]), [])
    assert "para 1" not in " ".join(e.evidence.quote for e in by(result.edges, type="SUPERSEDES"))
    para4 = numbered(md, "4")
    assert {
        "kind": "supersedes", "doc_id": "rbi:md:12616", "para_id": para4.para_id,
        "text": "4. These Directions shall be applicable from April 01, 2024 and shall "
                "supersede the regulations cited in para 1.",
        "reason": "it names no document in a way that is read",
    } in result.unresolved


def test_repeal_naming_nothing_is_reported():
    doc, extra = _with_paragraph(
        parse("md12951"), "The circulars listed in the Annex stand repealed. Thus."
    )
    result = extract(Snapshot(docs=[doc, parse("md12965"), parse("md12957")]), [])
    repeals = [u for u in result.unresolved if u["kind"] == "repeals"]
    assert repeals == [{
        "kind": "repeals", "doc_id": "rbi:md:12951", "para_id": extra.para_id,
        "text": "The circulars listed in the Annex stand repealed.",
        "reason": "it names no document in a way that is read",
    }]  # md12965 para 69 and md12957 para 112 are repeal clauses, not reported


# ------------------------------------------------------------------ withdrawn rows: edge cases


def test_deferred_row_after_the_cutoff_is_undated():
    # Only rows the notice withdrew take the footnote's date; any other "@" row is the
    # list's own edge with its date unknown, quoted without the footnote.
    row = dor_row(999010, date(2026, 2, 1), "A circular", deferred=True)
    snap = Snapshot(docs=[parse("n13170")], lists=[dor_list([row], [DEFERRAL_NOTE])])
    (e,) = extract_explicit(snap, [row])
    assert e.src == "rbi:list:wd_dor" and e.effective is None
    assert e.evidence.quote == "Circulars Withdrawn by the Department of Regulation | A circular@"
    assert e.verified


def test_deferred_row_takes_the_footnote_date():
    note = "@-circulars shall be repealed with effect from February 02, 2026"
    row = dor_row(999011, date(2025, 3, 1), "A circular", deferred=True)
    snap = Snapshot(docs=[parse("n13170")], lists=[dor_list([row], [note])])
    (e,) = extract_explicit(snap, [row])
    assert e.src == WITHDRAWAL_NOTICE and e.effective == date(2026, 2, 2) and e.verified


def test_deferred_row_without_a_dated_footnote_falls_back_to_the_list():
    # The row is still withdrawn: dropping its edge would leave the circular reading as in
    # force. Without a dated footnote the notice's date for it is unknown, so it becomes the
    # list's own edge, date unknown, and is reported.
    for notes in ([], ["@-circulars shall be repealed later"]):
        row = dor_row(999012, date(2025, 3, 1), "A circular", deferred=True)
        snap = Snapshot(docs=[parse("n13170")], lists=[dor_list([row], notes)])
        result = extract(snap, [row])
        (e,) = result.edges
        assert e.src == "rbi:list:wd_dor" and e.effective is None and e.verified, notes
        assert e.evidence.quote == (
            "Circulars Withdrawn by the Department of Regulation | A circular@"
        )
        assert result.unresolved == [{
            "kind": "withdrawn_footnote", "doc_id": "rbi:list:wd_dor",
            "para_id": "rbi:nt:999012", "text": "A circular@",
        }], notes
        assert result.notice["rows"] == 0 and result.notice["nodes"] == 0  # not the notice's


def test_dedup_conflicts_are_counted():
    # One page in two rows that disagree: "@" on one only (so two effective dates for one
    # edge), and in two lists (so two sources for one stub). The first row wins; the
    # disagreements are counted, not hidden.
    rows = [dor_row(999020, date(2025, 3, 1), "A circular", deferred=True),
            dor_row(999020, date(2025, 2, 1), "A circular")]
    rra = dor_row(999020, date(2019, 1, 1), "A circular", source="wd_rra")
    lists = [dor_list(rows, [DEFERRAL_NOTE]),
             ListSnapshot(list_id="rbi:list:wd_rra", heading="Circulars Withdrawn (RRA)",
                          rows=[rra], row_titles=[rra.title], fetched_on=LISTED_ON,
                          first_seen=LISTED_ON)]
    result = extract(Snapshot(docs=[parse("n13170")], lists=lists), [*rows, rra])
    # the "@" row made the stub: the plain DoR row and the RRA row differ in "@" (2), the RRA
    # row in its list (1); the two DoR rows give one notice edge with two dates (1)
    assert result.conflicts == {"effective": 1, "deferred": 2, "source": 1}


def test_annex_label_ends_the_sentence():
    # "Annex I." before a capital ends a sentence (md12937, md12938, md12942, md12951 and
    # md12955 each have one); read as an initial, it joined the next sentence, whose ref
    # became a false SUPERSEDES dst.
    then = " The circular DOR.ABC.REC.7/01.01.001/2021-22 shall continue to apply."
    for label in ("Annex I", "Annex A", "Schedule B", "Appendix II", "Annexure IV", "Part C",
                  "Chapter X"):
        text = f"These Directions shall supersede the instructions listed in {label}." + then
        assert len(sentences(text)) == 2, label
        doc, _ = _with_paragraph(parse("md12951"), text)
        _, edges = build(lists=False, docs=[doc])
        assert by(edges, type="SUPERSEDES") == [], label
    # an initial elsewhere still does not end a sentence
    assert len(sentences("Issued by Shri A. Kumar, General Manager.")) == 1


def test_passive_supersede_by_this_document_is_reported():
    # md12616 para 9: "Following guidelines and circulars issued in connection with BBPS have
    # been superseded by these Directions:". This document is the superseder, but with no
    # table after it the sentence names nothing; it is reported, not turned into an edge.
    md = parse("md12616")
    md = dataclasses.replace(md, paragraphs=[p for p in md.paragraphs if p.kind != "table_row"])
    result = extract(Snapshot(docs=[md]), [])
    assert by(result.edges, type="SUPERSEDES") == []
    texts = [u["text"] for u in result.unresolved if u["kind"] == "supersedes"]
    assert ("Following guidelines and circulars issued in connection with BBPS have been "
            "superseded by these Directions:") in texts


def test_modal_supersede_of_no_document_is_not_reported():
    # md13586: "(v) RBI may supersede the Board under the RBI Act and appoint an
    # Administrator." A board is not a document: nothing to report.
    doc, _ = _with_paragraph(
        parse("md12951"),
        "(v) RBI may supersede the Board under the RBI Act and appoint an Administrator.",
    )
    result = extract(Snapshot(docs=[doc]), [])
    assert [u for u in result.unresolved if u["kind"] == "supersedes"] == []
    # a modal supersede of instructions is still reported
    doc2, _ = _with_paragraph(parse("md12951"), "RBI may supersede these instructions later.")
    result2 = extract(Snapshot(docs=[doc2]), [])
    assert [u["text"] for u in result2.unresolved if u["kind"] == "supersedes"] == [
        "RBI may supersede these instructions later."
    ]


def test_footnote_date_reads_with_effect_from():
    from inforce.graph.withdrawal import footnote_date

    two = "@-circulars issued up to March 31, 2025 shall be repealed with effect from January 01, 2026"
    assert footnote_date(two) == date(2026, 1, 1)  # not the first date
    assert footnote_date(DEFERRAL_NOTE) == DEFERRAL_DATE
    assert footnote_date("@-circulars issued up to March 31, 2025") is None


# ------------------------------------------------------------------ REPEALS from a list of circulars


def test_repeal_list_rows_become_repeals():
    doc = parse("md13374")
    snap = Snapshot(docs=[doc])
    x = extract(snap, [])
    intro = next(p for p in doc.paragraphs if "following circulars" in p.text)
    rows = [p for p in doc.paragraphs if p.kind == "table_row"][1:]  # after the header
    reps = by(x.edges, type="REPEALS")
    assert len(reps) == 7  # rows 1-4 and 6-8; row 5 names no circular
    assert {e.evidence.quote for e in reps} == {r.text for r in rows if r.number != "5."} - {
        rows[4].text}
    for e in reps:
        assert e.src == "rbi:md:13374" and e.extractor == "repeals_list" and e.verified
        assert e.evidence.anchor == intro.para_id
        assert e.effective == date(2026, 4, 21) and e.observed == doc.version_date
    # row 1 is named by its ref, inside a link to the notification page
    first = next(e for e in reps if e.evidence.quote == rows[0].text)
    assert first.dst == "rbi:ref:DPSS.CO.PD.NO.447/02.14.003/2019-20"
    assert stub(snap, first.dst).aliases == ["rbi:nt:11668"]
    assert stub(snap, first.dst).date == date(2019, 8, 21)
    # row 4's ref has no year, so its link names it
    assert any(e.dst == "rbi:nt:12051" for e in reps)
    # row 5 is reported, the sentence that opens the list is not, and no row refers twice
    assert [(u["kind"], u["para_id"]) for u in x.unresolved] == [("repeals_list", rows[4].para_id)]
    assert not by(x.edges, type="REFERS_TO")


def test_repeal_list_with_dotted_dates_and_links_in_another_column():
    snap = Snapshot(docs=[parse("md13502")])
    x = extract(snap, [])
    reps = by(x.edges, type="REPEALS")
    assert len(reps) == 5 and all(e.verified for e in reps)
    # the press release in row 1 names no circular page or ref
    assert [u["kind"] for u in x.unresolved] == ["repeals_list"]
    assert "Press Release" in x.unresolved[0]["text"]
    surrender = stub(snap, "rbi:ref:DPSS.CO.AD.NO.2627/02.27.005/2015-16")
    assert surrender.date == date(2016, 5, 12)  # "12.05.2016", day first
    assert surrender.aliases == ["rbi:nt:10396"]  # the row's one notification link


def test_repeal_list_with_an_exception_is_reported_not_asserted():
    doc = parse("md12896")
    x = extract(Snapshot(docs=[doc]), [])
    assert not by(x.edges, type="REPEALS")
    (u,) = [u for u in x.unresolved if u["kind"] == "repeals_list_conditional"]
    assert u["text"].startswith("The following circulars are hereby repealed except for")
    (rl,) = repeal_lists(doc)
    assert rl.kind == "lettered" and rl.conditional
    assert [p.number for p in rl.items] == ["a", "b", "c"]  # para 20 ends the list


def test_lettered_repeal_list_without_an_exception():
    # Test double: md12896's sentence with its exception cut off, so the lettered items are
    # a plain repeal list. The items are the page's own paragraphs.
    doc = parse("md12896")
    paras = [dataclasses.replace(p, text="19. The following circulars are hereby repealed:")
             if p.number == "19" else p for p in doc.paragraphs]
    snap = Snapshot(docs=[dataclasses.replace(doc, paragraphs=paras)])
    reps = by(extract(snap, []).edges, type="REPEALS")
    # A.P. (DIR Series) refs carry no year, so each item is named by its link
    assert sorted(e.dst for e in reps) == ["rbi:nt:10037", "rbi:nt:6107", "rbi:nt:8030"]
    assert all(e.verified and e.evidence.anchor == f"{doc.doc_id}/0008" for e in reps)


def test_repeals_quote_must_be_a_row_of_a_repeal_list():
    snap = Snapshot(docs=[parse("md13374"), parse("md12799")])
    edges = extract_explicit(snap, [])
    rep = next(e for e in by(edges, type="REPEALS") if e.dst.endswith("447/02.14.003/2019-20"))
    assert verify(rep, snap).ok
    other = next(e for e in by(edges, type="REPEALS") if e.dst != rep.dst)
    moved = dataclasses.replace(rep, dst=other.dst)  # the row names another circular
    assert verify(moved, snap).reasons == [f"the quote does not name dst {other.dst}"]
    # a row of a consolidated-circulars table names its circular, but repeals nothing
    con = by(edges, type="CONSOLIDATES")[0]
    as_repeal = dataclasses.replace(con, type="REPEALS")
    expected = ("the quote neither states a repeal nor is a row of a list of circulars "
                "introduced as repealed")
    assert verify(as_repeal, snap).reasons == [expected]


@pytest.mark.parametrize(("listed", "cited"), [
    # RBI's own spellings: the withdrawn list's, then a page's
    ("DNBS.PD/CC.No.130/03.05.002/2008-09", "CC.No.130 /03.05.002 /2008-09"),
    ("DNBS.(PD).CC.No.159/03.03.01/2009-10", "DNBS (PD) CC.No. 159/03.03.01/2009-10"),
    ("DNBS.(RID).C.C.No.57/02.05.15/2005-06", "DNBS (RID) C.C. No. 57/02.05.15/2005-06"),
    ("DOR (NBFC).CC.PD.No.109/22.10.106/2019-20", "DOR (NBFC).CC.PDNo.109/22.10.106/2019-20"),
    ("DOR.STR.REC.51/21.04.048/2021-22", "Ref:DOR.STR.REC.51/21.04.048/2021-22"),
])
def test_another_spelling_of_a_ref_reaches_the_same_node(listed, cited):
    stub = Stub("rbi:nt:1", "wd_dor", listed, "t", None, None, 1)
    nodes = Nodes([], [stub])
    assert nodes.ref([cited], None, None, None) == "rbi:nt:1"
    assert list(nodes.stubs) == ["rbi:nt:1"]


@pytest.mark.parametrize("cited", [
    "DBOD.CC.No.130/03.05.002/2008-09",  # another department
    "DNBS.PD.CC.No.131/03.05.002/2008-09",  # another serial
    "DNBS.PD.CC.No.130/03.05.003/2008-09",  # another file
    "DNBS.PD.CC.No.130/03.05.002/2009-10",  # another year
])
def test_a_different_ref_is_a_different_node(cited):
    nodes = Nodes([], [Stub("rbi:nt:1", "wd_dor", "DNBS.PD/CC.No.130/03.05.002/2008-09", "t",
                            None, None, 1)])
    assert nodes.ref([cited], None, None, None).startswith("rbi:ref:")


def test_a_spelling_that_fits_two_documents_picks_neither():
    nodes = Nodes([], [
        Stub("rbi:nt:1", "wd_dor", "DNBS.PD.CC.No.130/03.05.002/2008-09", "t", None, None, 1),
        Stub("rbi:nt:2", "wd_dor", "DNBS.RID.CC.No.130/03.05.002/2008-09", "t", None, None, 2)])
    assert nodes.ref(["CC.No.130/03.05.002/2008-09"], None, None, None).startswith("rbi:ref:")
