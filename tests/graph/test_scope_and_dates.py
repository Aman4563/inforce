"""What a list of old circulars covers, and from when: partial consolidations, rows added by
an amendment, circulars deemed in force, and circulars whose start is not known."""

from __future__ import annotations

import dataclasses
from datetime import date

import pytest
from graph_fixtures import by, constructed_edge, dor_row, parse
from test_unsettled import built, status, stub

from inforce.graph.extract import extract
from inforce.graph.status import Graph, page_pairs
from inforce.graph.stubs import Nodes
from inforce.graph.verify import Verifier, verify
from inforce.models import Evidence
from inforce.store import Snapshot

SEEN = date(2026, 12, 22)
R622 = "rbi:ref:DPSS.PD.CO.NO.622/02.27.019/2011-12"
R1344 = "rbi:ref:DPSS.CO.AD.NO.1344/02.27.005/2014-15"
R1381 = "rbi:ref:DPSS.CO.OSD.NO.1381/06.08.001/2010-11"
COBRAND = "rbi:ref:RPCD.CO.RF.BC.NO.2/07.06.00/2005-06"
UCB = "rbi:ref:DCBR.CO.BPD.(SCB).NO.1/13.05.000/2014-15"
OVERDRAFT = "rbi:ref:DOR.FSD.BC.NO.67/24.01.041/2019-20"


def replace_text(doc, old, new):
    return dataclasses.replace(doc, paragraphs=[
        dataclasses.replace(p, text=p.text.replace(old, new)) for p in doc.paragraphs])


# ---- consolidated only in part


def test_a_partly_consolidated_table_consolidates_nothing():
    _, x = built("md12156")
    con = by(x.edges, type="CONSOLIDATES")
    assert {e.evidence.quote.split(" | ")[2] for e in con} == {
        "27.04.2009", "14.08.2009", "04.11.2010", "27.12.2010"}  # Table 1 only
    partial = [u["text"] for u in x.unresolved if u["kind"] == "consolidates_partial"]
    assert len(partial) == 1 and partial[0].startswith("Table 2: List of Circulars partially")


@pytest.mark.parametrize("quote", ["row", "sentence"])
def test_a_consolidation_in_part_does_not_verify(quote):
    # by the row of Table 2, and by a sentence that names the circular
    doc = parse("md12156")
    snap = Snapshot(docs=[doc])
    snap.edges = extract(snap, []).edges
    row = next(p for p in doc.paragraphs if "No.1344" in p.text)
    text = row.text
    if quote == "sentence":
        text = ("DPSS.CO.AD.No.1344 / 02.27.005/2014-15 is partially consolidated to the extent "
                "it is applicable to PPIs.")
        doc = dataclasses.replace(doc, paragraphs=[
            dataclasses.replace(p, text=text, links=[]) if p.text.startswith("The instructions")
            else p for p in doc.paragraphs])
    nodes = Nodes([doc])
    node = nodes.ref(["DPSS.CO.AD.No.1344/02.27.005/2014-15"], None, "Computation of Net-worth",
                     date(2015, 1, 16))
    e = dataclasses.replace(
        constructed_edge("CONSOLIDATES", doc.doc_id, node, doc.issued),
        evidence=Evidence(doc.doc_id, text))
    assert any("only in part" in r
               for r in verify(e, Snapshot(docs=[doc], stubs=nodes.stub_list())).reasons)


# ---- repeals added to an updated page by an amendment


def test_a_repeal_added_by_an_amendment_has_the_amendments_date():
    # nt:12300 took effect on 2022-07-01; nt:12620 of 2024-03-07 added two rows to its list
    snap, x = built("n12300", "n12620")
    dates = {e.dst: e.effective for e in by(x.edges, type="REPEALS", src="rbi:nt:12300")}
    assert dates[COBRAND] == dates[UCB] == date(2024, 3, 7)
    assert dates[OVERDRAFT] == date(2022, 7, 1)  # in the list from the start
    assert status(snap, COBRAND, "2024-03-07") == status(snap, UCB, "2024-03-07") == "repealed"
    assert status(snap, COBRAND, "2024-03-06") != "repealed"
    early = dataclasses.replace(
        by(x.edges, type="REPEALS", src="rbi:nt:12300", dst=COBRAND)[0],
        effective=date(2022, 7, 1))
    assert any("added on 2024-03-07" in r for r in verify(early, snap).reasons)


def test_an_amended_list_with_no_amendment_held_does_not_assert_the_earlier_date():
    # the page marks its repeal section "Amended vide Circular dated March 07, 2024"
    snap, x = built("n12300")
    assert {e.effective for e in by(x.edges, type="REPEALS")} == {date(2024, 3, 7)}
    assert {e.effective for e in by(x.edges, type="MAY_REPEAL")} == {date(2022, 7, 1)}
    assert "repeals_list_amended" in {u["kind"] for u in x.unresolved}
    for day, expected in (("2022-06-30", "in_force"), ("2022-07-01", "unknown"),
                          ("2024-03-06", "unknown"), ("2024-03-07", "repealed")):
        assert status(snap, OVERDRAFT, day) == expected, day
    early = dataclasses.replace(by(x.edges, type="REPEALS")[0], effective=date(2022, 7, 1))
    assert any("2024-03-07" in r for r in verify(early, snap).reasons)


# ---- "subsumed ... and repealed", and a table of superseded circulars


def test_subsumed_and_repealed_is_a_repeal():
    _, x = built("md13752")
    assert {(e.dst, e.effective) for e in by(x.edges, type="REPEALS")} == {
        (R622, date(2026, 11, 11)),
        ("rbi:ref:CO.DPSS.POLC.NO.S415/02.27.019/2024-25", date(2026, 11, 11))}
    assert not [u for u in x.unresolved if u["kind"].startswith("repeals")]


def test_a_table_of_superseded_circulars():
    snap, x = built("md12616")
    sup = by(x.edges, type="SUPERSEDES")
    assert len(sup) == 4 and {e.effective for e in sup} == {date(2024, 4, 1)}
    assert {e.evidence.anchor for e in sup} == {"rbi:md:12616/0011"}
    assert [u["text"][:2] for u in x.unresolved if u["kind"] == "supersedes"] == ["4."]
    assert status(snap, "rbi:nt:11686", "2024-04-01") == "superseded"
    assert Graph(snap).successors("rbi:nt:11686", SEEN) == ["rbi:md:12616"]


def test_a_superseded_table_with_an_exception_makes_no_edge():
    doc = replace_text(parse("md12616"), "with BBPS have been", "with BBPS, unless cited in an "
                       "authorisation, have been")
    x = extract(Snapshot(docs=[doc]), [])
    assert not by(x.edges, type="SUPERSEDES")
    assert "supersedes_list_conditional" in {u["kind"] for u in x.unresolved}


# ---- deemed in force until the repeal


def test_a_cited_circular_is_in_force_only_where_the_repeal_says_it_was():
    # nt:12300 para 34(d): "deemed to have been in force ... prior to the coming into effect"
    snap, x = built("n12300", "n12620")
    assert {e.deemed_until for e in by(x.edges, src="rbi:nt:12300", type="REPEALS")} == {
        date(2022, 7, 1)}
    r = Graph(snap).status_on(OVERDRAFT, date(2022, 6, 30))
    assert (r.status, r.since) == ("in_force", date(2020, 4, 23))
    assert r.notes == ["the document that ends it says it was in force until 2022-07-01"]
    # the two rows added in 2024: the sentence reaches only to 2022-07-01
    assert status(snap, COBRAND, "2022-06-30") == "in_force"
    assert status(snap, COBRAND, "2022-07-01") == status(snap, COBRAND, "2024-03-06") == "unknown"
    # md13502 says nothing of the kind
    snap, x = built("md13502")
    assert {e.deemed_until for e in by(x.edges, type="REPEALS")} == {None}
    assert status(snap, R1344, "2025-01-20") == "unknown"
    assert status(snap, R1344, "2026-06-15") == "repealed"


def test_a_deemed_date_needs_its_sentence():
    snap, x = built("md13502")
    e = dataclasses.replace(by(x.edges, type="REPEALS")[0], deemed_until=date(2026, 6, 15))
    assert any("deemed" in r for r in verify(e, snap).reasons)
    snap, x = built("n12300", "n12620")
    e = dataclasses.replace(by(x.edges, type="REPEALS", src="rbi:nt:12300")[0],
                            deemed_until=date(2024, 3, 7))
    assert any("deemed" in r for r in verify(e, snap).reasons)


def test_a_deemed_date_survives_the_edge_file():
    _, x = built("n12300", "n12620")
    e = by(x.edges, type="REPEALS", src="rbi:nt:12300")[0]
    assert type(e).from_dict(e.to_dict()) == e
    assert "deemed_until" not in dataclasses.replace(e, deemed_until=None).to_dict()


# ---- starts


def test_a_table_row_dates_a_circular_first_named_without_a_date():
    nodes = Nodes([])
    node = nodes.ref(["DPSS.CO.OD.No.S-182/06.07.011/2021-22"], None, None, None)
    nodes.ref(["DPSS.CO.OD.No.S-182/06.07.011/2021-22"], None, "Interchange", date(2021, 6, 10))
    assert nodes.stubs[node].date == date(2021, 6, 10)


@pytest.mark.parametrize("text", ["03-10-2022", "03.10.2022", "03/10/2022", "October 3,2022",
                                  "October 03, 2022"])
def test_row_dates(text):
    from inforce.graph.clauses import row_date
    assert row_date(text) == date(2022, 10, 3)


def test_consolidated_rows_are_dated():
    snap, _ = built("md12156")
    assert status(snap, "rbi:nt:5216", "2009-08-13") == "not_yet_effective"
    assert status(snap, "rbi:nt:5216", "2021-08-27") == "superseded"


def test_an_undated_page_is_unknown_before_the_listing_that_shows_it():
    snap = Snapshot(stubs=[stub("rbi:md:7", "link", listed_on=SEEN)])
    assert status(snap, "rbi:md:7", "2026-12-21") == "unknown"
    assert status(snap, "rbi:md:7", "2026-12-22") == "in_force"
    dated = Snapshot(stubs=[stub("rbi:md:7", "link", listed_on=SEEN, date=date(2025, 1, 1))])
    assert status(dated, "rbi:md:7", "2026-12-21") == "in_force"


def test_the_listing_row_dates_a_cited_page():
    nodes = Nodes([])
    nodes.page("md", 7, "a Direction", None)
    nodes.mark_listed("rbi:md:7", date(2025, 3, 24), SEEN)
    s = nodes.stubs["rbi:md:7"]
    assert (s.date, s.listed_on) == (date(2025, 3, 24), SEEN)


def test_a_row_of_an_updated_version_does_not_date_the_first():
    nodes = Nodes([])
    row = dor_row(7, date(2024, 10, 10), "Microfinance Directions, 2022 (Updated as on 10-10-2024)")
    nid = nodes.list_row(row, SEEN)
    assert nodes.stubs[nid].updated
    snap = Snapshot(stubs=nodes.stub_list())
    assert status(snap, nid, "2024-10-09") == "unknown"
    assert Graph(snap).status_on(nid, date(2024, 10, 9)).notes == [
        "its start is not known; first shown on 2024-10-10"]
    r = Graph(snap).status_on(nid, date(2024, 10, 10))
    assert (r.status, r.since) == ("in_force", None)
    # a row of the first version gives the start, whichever row comes first
    nodes.list_row(dor_row(7, date(2022, 3, 14), "Microfinance Directions, 2022"), SEEN)
    assert not nodes.stubs[nid].updated
    snap = Snapshot(stubs=nodes.stub_list())
    assert status(snap, nid, "2022-03-13") == "not_yet_effective"
    assert status(snap, nid, "2022-03-14") == "in_force"


def test_page_pairs_look_at_every_date_a_status_can_change():
    # unlike titles, and one id undated until the listing shows it
    snap = Snapshot(stubs=[stub("rbi:md:7", "link", listed_on=SEEN, title="Housing Finance"),
                           stub("rbi:nt:7", "link", title="Payment Aggregators")])
    assert page_pairs(Graph(snap))[0]["disagree_on"] == SEEN.isoformat()


# ---- one number, two dates


def test_a_number_given_two_dates_is_unknown():
    # md12156: "27.12.2010 | Collection of Statistics on prepaid instruments"; md12896:
    # "dated December 20, 2010 on 'Directions for opening and operation of Accounts ...'"
    snap, _ = built("md12156", "md12896")
    g = Graph(snap)
    assert g.status_on(R1381, date(2010, 12, 19)).status == "not_yet_effective"
    for day in ("2010-12-20", "2015-01-01", "2021-08-27", "2026-12-22"):
        r = g.status_on(R1381, date.fromisoformat(day))
        assert (r.status, r.by) == ("unknown", []), day
        assert "RBI's documents give this number two dates; it may be two circulars" in r.notes


# ---- a list row that gives a date and a subject, and no number


def bare_row(day, title):
    return dataclasses.replace(dor_row(1, day, title, source="wd_rra"), page_kind=None,
                               page_id=None, ref=None)


REF2074 = "DPSS.CO.PD.No.2074/02.14.006/2013-14"
SUBJECT = "Issuance and Operation of Prepaid Payment Instruments in India - Revised Guidelines"


def test_a_numbered_circular_is_its_list_row_with_no_number():
    nodes = Nodes([])
    row = nodes.list_row(bare_row(date(2014, 3, 28), SUBJECT.replace("Prepaid", "Pre-paid")), SEEN)
    nodes.list_row(bare_row(date(2014, 3, 28), "Submission of System Audit Reports"), SEEN)
    assert nodes.ref([REF2074], "rbi:nt:8814", SUBJECT, date(2014, 3, 28)) == row
    assert nodes.resolve("rbi:nt:8814") == nodes.resolve(
        "rbi:ref:DPSS.CO.PD.NO.2074/02.14.006/2013-14") == row
    # another date in another document: the number may be two circulars, the row is still one
    number = nodes.ref([REF2074], None, None, date(2014, 3, 20))
    assert number == nodes.resolve("rbi:ref:DPSS.CO.PD.NO.2074/02.14.006/2013-14") != row
    assert nodes.stubs[number].dates_differ and nodes.stubs[number].date == date(2014, 3, 20)
    assert not nodes.stubs[row].dates_differ and nodes.stubs[row].date == date(2014, 3, 28)
    assert nodes.ref([REF2074], None, None, None) == number


def test_an_older_snapshots_stubs_still_load():
    old = stub("rbi:md:7", "link").to_dict()
    del old["listed_on"], old["updated"], old["dates_differ"]
    assert type(stub("x")).from_dict({**old, "listed": True}).listed_on is None


@pytest.mark.parametrize(("day", "titles"), [
    (date(2014, 3, 27), [SUBJECT]), (date(2014, 3, 28), ["Collection of Statistics"]),
    (date(2014, 3, 28), [SUBJECT, SUBJECT + " - Amendments"])])
def test_no_join_on_another_date_or_subject_or_with_two_rows(day, titles):
    nodes = Nodes([])
    for t in titles:
        nodes.list_row(bare_row(day, t), SEEN)
    assert nodes.ref([REF2074], None, SUBJECT, date(2014, 3, 28)).startswith("rbi:ref:")


def test_another_spelling_of_a_merged_rows_ref_reaches_its_page():
    nodes = Nodes([])
    first = dor_row(6110, date(2010, 11, 15), "Maximum Limit on Unsecured Loans")
    nid = nodes.list_row(first, SEEN)
    nodes.list_row(dataclasses.replace(first, ref="UBD.BPD.(PCB).Cir.No.21/13.05.000/2010-11"),
                   SEEN)
    assert nodes.ref(["UBD.BPD.(PCB)Cir.No.21/13.05.000/2010-11"], None, None, None) == nid


# ---- limits in the repeal sentence, and dates before the source is in effect


@pytest.mark.parametrize("limit", [
    "with the exception of paragraph 4", "excepting existing contracts", "barring para 3",
    "unless already implemented", "only for NBFCs", "with effect from April 1, 2027",
    "from 01.04.2027"])
def test_a_limit_or_a_later_date_in_the_sentence_is_not_a_plain_repeal(limit):
    doc = parse("n12848")
    doc = replace_text(doc, "stand repealed", f"stand repealed {limit}")
    snap = Snapshot(docs=[doc])
    x = extract(snap, [])
    assert not by(x.edges, type="REPEALS") and len(by(x.edges, type="MAY_REPEAL")) == 3
    assert "repeals_list_conditional" in {u["kind"] for u in x.unresolved}
    v = Verifier(snap)
    assert all(v.verify(e).ok for e in by(x.edges, type="MAY_REPEAL"))
    plain = dataclasses.replace(by(x.edges, type="MAY_REPEAL")[0], type="REPEALS")
    assert not v.verify(plain).ok


def test_the_documents_own_date_is_not_a_later_date():
    doc = replace_text(parse("n12848"), "stand repealed", "stand repealed from May 08, 2025")
    x = extract(Snapshot(docs=[doc]), [])
    assert len(by(x.edges, type="REPEALS")) == 3


def test_an_edge_dated_before_its_source_is_in_effect_does_not_verify():
    snap, x = built("n12848")
    e = dataclasses.replace(by(x.edges, type="REPEALS")[0], effective=date(2025, 5, 7))
    assert any("before rbi:nt:12848 is in effect" in r for r in verify(e, snap).reasons)
