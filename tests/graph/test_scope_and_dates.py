"""What a list of old circulars covers, and from when: partial consolidations, rows added by
an amendment, circulars deemed in force, and circulars whose start is not known."""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12156
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=13751
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=10622&Mode=0

from __future__ import annotations

import dataclasses
import io
import random
from datetime import date

import pytest
from graph_fixtures import by, constructed_edge, dor_list, dor_row, invented, parse
from rich.console import Console
from test_unsettled import built, status, stub

from inforce.graph.extract import extract
from inforce.graph.owner import check
from inforce.graph.review import _show_asserted, _View
from inforce.graph.status import Graph, page_pairs
from inforce.graph.stubs import Mention, Nodes
from inforce.graph.verify import Verifier, verify
from inforce.models import Edge, Evidence, Link
from inforce.refs import canonical_ref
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
        "27.04.2009", "14.08.2009", "04.11.2010", "24.11.2010", "27.12.2010"}  # Table 1 only
    partial = [u["text"] for u in x.unresolved if u["kind"] == "consolidates_partial"]
    assert len(partial) == 1 and partial[0].startswith("Table 2: List of Circulars partially")


def test_the_graph_knows_whose_parts_a_partly_consolidated_table_took_in():
    snap, x = built("md12156")
    g = Graph(snap)
    whole = {g.resolve(e.dst) for e in by(x.edges, type="CONSOLIDATES")}
    assert len(whole) == 5 and R1344 in g.partly_taken_in  # a row of Table 1 each, and one of Table 2
    assert not whole & g.partly_taken_in.keys()
    assert {tuple(v) for v in g.partly_taken_in.values()} == {("rbi:md:12156",)}
    # a part that was taken in ends nothing
    assert g.status_on(R1344, SEEN).status not in ("repealed", "superseded")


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
                               page_id=None, ref=None,
                               department="Department of Payment and Settlement Systems")


def with_rows(docs, rows):
    """``docs`` with a Regulations Review Authority list of ``rows``, extracted."""
    lst = dataclasses.replace(dor_list(rows), list_id="rbi:list:wd_rra")
    snap = Snapshot(docs=docs, lists=[lst])
    x = extract(snap, rows)
    snap.edges = x.edges
    return snap, x


REF2074 = "DPSS.CO.PD.No.2074/02.14.006/2013-14"
N2074 = "rbi:ref:DPSS.CO.PD.NO.2074/02.14.006/2013-14"
SUBJECT = "Issuance and Operation of Prepaid Payment Instruments in India - Revised Guidelines"
DAY = date(2014, 3, 28)


def settled(rows, *mentions):
    """The nodes after the list rows ``(day, title)`` and the citations are settled."""
    nodes = Nodes([])
    ids = [nodes.list_row(bare_row(day, title), SEEN) for day, title in rows]
    nodes.settle(mentions)
    return nodes, ids


def test_a_numbered_circular_is_its_list_row_with_no_number():
    nodes, (row, _) = settled(
        [(DAY, SUBJECT.replace("Prepaid", "Pre-paid")), (DAY, "Submission of Audit Reports")],
        Mention((REF2074,), "rbi:nt:8814", SUBJECT, DAY), Mention((REF2074,), None, None, None))
    assert nodes.ref([REF2074], "rbi:nt:8814", SUBJECT, DAY) == row
    assert nodes.ref([REF2074], None, None, None) == row
    assert nodes.resolve("rbi:nt:8814") == nodes.resolve(N2074) == row
    assert nodes.matched(row)


def test_a_number_with_two_dates_keeps_an_entry_of_its_own_in_any_order():
    fits = Mention((REF2074,), None, SUBJECT, DAY)
    other = Mention((REF2074,), None, None, date(2014, 3, 20))
    seen = []
    for order in ([fits, other], [other, fits]):
        nodes, (row,) = settled([(DAY, SUBJECT)], *order)
        assert nodes.ref([REF2074], None, SUBJECT, DAY) == row
        assert nodes.ref([REF2074], None, None, date(2014, 3, 20)) == N2074
        assert nodes.ref([REF2074], None, None, None) == nodes.resolve(N2074) == N2074
        assert nodes.stubs[N2074].dates_differ and not nodes.stubs[row].dates_differ
        assert nodes.stubs[N2074].date == date(2014, 3, 20)
        seen.append(nodes.stub_list())
    assert seen[0] == seen[1]


@pytest.mark.parametrize(("day", "titles"), [
    (date(2014, 3, 27), [SUBJECT]), (DAY, ["Collection of Statistics"]),
    (DAY, [SUBJECT, SUBJECT + " - Amendments"])])
def test_no_join_on_another_date_or_subject_or_with_two_rows(day, titles):
    nodes, _ = settled([(day, t) for t in titles], Mention((REF2074,), None, SUBJECT, DAY))
    assert nodes.ref([REF2074], None, SUBJECT, DAY) == N2074


@pytest.mark.parametrize("order", [1, -1])
def test_two_numbers_that_claim_one_row_both_stay_apart(order):
    refs = [REF2074, "DPSS.CO.PD.No.2075/02.14.006/2013-14"][::order]
    nodes, (row,) = settled([(DAY, SUBJECT)], *(Mention((r,), None, SUBJECT, DAY) for r in refs))
    assert row not in {nodes.ref([r], None, SUBJECT, DAY) for r in refs}
    assert nodes.stubs[row].aliases == [] and not nodes.matched(row)


R9001, R9002 = "DPSS.CO.PD.No.9001/02.14.006/2013-14", "DPSS.CO.PD.No.9002/02.14.006/2013-14"


@pytest.mark.parametrize("known", ["held, cited", "held, not cited", "listed", "held, by link"])
@pytest.mark.parametrize("order", [1, -1])
def test_a_number_already_known_is_a_rival_for_the_row(order, known):
    # two made-up circulars of one department, date and subject: the row may be either
    link = "rbi:nt:9002" if known == "held, by link" else None
    citing = parse("md13752")
    head, one, two = citing.paragraphs[-3:]
    rows = [dataclasses.replace(p, cells=[str(i), r, "March 28, 2014", SUBJECT],
                                text=f"{i} | {r} | March 28, 2014 | {SUBJECT}", links=[])
            for i, (p, r) in enumerate([(one, R9001), (two, R9002)], 1)]
    if known in ("held, not cited", "listed"):
        rows = rows[:1]
    if link is not None:
        a = rows[1].text.index(R9002)
        rows[1] = dataclasses.replace(rows[1], links=[Link(link, R9002, a, a + len(R9002))])
    citing = dataclasses.replace(
        citing, paragraphs=[*citing.paragraphs[:-3], head, *rows[::order]])
    docs = [citing]
    bare = [bare_row(DAY, SUBJECT)]
    if known == "listed":
        bare.append(dataclasses.replace(bare[0], page_kind="nt", page_id=9002, ref=R9002))
    else:
        docs.append(dataclasses.replace(
            parse("md13752"), doc_id="rbi:nt:9002", title=SUBJECT, issued=DAY, version_date=DAY,
            effective=None, refs=[] if link else [R9002], paragraphs=[]))
    snap, _ = with_rows(docs[::order], bare)
    g = Graph(snap)
    row = next(s for s in snap.stubs if s.doc_id.startswith("rbi:wd:"))
    assert row.aliases == []
    n9001 = "rbi:ref:DPSS.CO.PD.NO.9001/02.14.006/2013-14"
    assert g.resolve(n9001) == n9001
    assert g.status_on(n9001, date(2020, 1, 1)).status == "unknown"
    assert g.status_on(row.doc_id, date(2026, 12, 22)).status == "withdrawn"


@pytest.mark.parametrize("order", [1, -1])
def test_a_number_of_another_department_does_not_take_the_row(order):
    ubd = "UBD.BPD.(PCB).Cir.No.45/13.05.000/2013-14"
    refs = [REF2074, ubd][::order]
    nodes, (row,) = settled([(DAY, SUBJECT)], *(Mention((r,), None, SUBJECT, DAY) for r in refs))
    assert nodes.ref([REF2074], None, SUBJECT, DAY) == row
    assert nodes.ref([ubd], None, SUBJECT, DAY) != row


@pytest.mark.parametrize(("department", "ref", "ok"), [
    # as the numbered rows of RBI's lists have them
    ("Department of Regulation", "RPCD.CO.RRB.BC.No.57/07.02.03/2010-11", True),
    ("Department of Regulation", "UBD.BPD.(PCB).Cir.No.41/12.05.001/2010-11", True),
    ("Department of Supervision", "DBOD.CO.BP.BC.No.55/21.04.178/2012-13", True),
    ("Department of Supervision", "FED.CO.No.5/12.05.001/2010-11", False),
    ("Department of Payment and Settlement Systems", "DBOD.No.5/12.05.001/2010-11", False),
    ("Department of Payment and Settlement Systems", "XYZ.No.5/12.05.001/2010-11", True),
    ("A new department", "DBOD.No.5/12.05.001/2010-11", True)])
def test_a_department_code_refuses_only_when_both_are_known(department, ref, ok):
    nodes = Nodes([])
    row = nodes.list_row(dataclasses.replace(bare_row(DAY, SUBJECT), department=department), SEEN)
    nodes.settle([Mention((ref,), None, SUBJECT, DAY)])
    assert (nodes.ref([ref], None, SUBJECT, DAY) == row) is ok


def test_a_subject_is_kept_over_a_title_that_only_repeats_the_number():
    ref = "CO.DPSS.POLC.No.S33/02-14-008/2020-2021"
    subject = "Guidelines on Regulation of Payment Aggregators and Payment Gateways"
    nodes, _ = settled(
        [], Mention((ref,), "rbi:nt:12050", f"RBI Circular {ref} dated March 31, 2021", DAY),
        Mention((ref,), "rbi:nt:12050", f"{subject}, {ref}", DAY),
        Mention((ref,), None, subject, None))
    (stub_,) = nodes.stub_list()
    assert stub_.title == subject


def test_two_spellings_of_one_number_are_one_claim():
    nodes, (row,) = settled(
        [(DAY, SUBJECT)], Mention((REF2074,), None, SUBJECT, DAY),
        Mention(("DPSS.CO.PD.2074/02.14.006/2013-14",), None, SUBJECT, DAY))
    assert nodes.ref(["DPSS.CO.PD.2074/02.14.006/2013-14"], None, SUBJECT, DAY) == row


def test_the_match_is_recorded_in_the_evidence_and_required_there():
    subject = "Policy Guidelines for issuance and operation of Prepaid Payment Instruments in India"
    snap, x = with_rows([parse("md12156")], [bare_row(date(2009, 4, 27), subject)])
    row = next(s.doc_id for s in snap.stubs if s.source == "wd_rra")
    (e,) = by(x.edges, type="CONSOLIDATES", dst=row)
    assert e.evidence.matched_by == "date and subject" and e.verified
    assert Edge.from_dict(e.to_dict()) == e
    others = [o for o in x.edges if o is not e]
    assert not any(o.evidence.matched_by or "matched_by" in o.to_dict()["evidence"]
                   for o in others)
    v = Verifier(snap)
    bare = dataclasses.replace(e, evidence=dataclasses.replace(e.evidence, matched_by=None))
    assert any("matched_by" in r for r in v.verify(bare).reasons)
    wrong = dataclasses.replace(others[0], evidence=dataclasses.replace(
        others[0].evidence, matched_by="date and subject"))
    assert any("matched_by" in r for r in v.verify(wrong).reasons)
    # a row no number was matched to has no method to name
    lone = dataclasses.replace(next(t for t in snap.stubs if t.doc_id == row), aliases=[])
    assert Verifier(Snapshot(docs=snap.docs, stubs=[lone])).match_method(e) is None
    # an edge the owner writes gets it, and the review screen shows it
    assert check(snap, bare).evidence.matched_by == "date and subject"
    out = io.StringIO()
    console = Console(file=out, width=200)
    _show_asserted(_View(snap, Graph(snap), console), e, 1, 1)
    assert "by date and subject; the list row gives no number" in out.getvalue()


def test_a_number_split_over_a_slash_in_a_table_cell_is_read():
    title = "Issuance and Operation of Prepaid Payment Instruments"
    snap, x = with_rows([parse("md12156")], [bare_row(date(2010, 11, 24), title)])
    row = next(s for s in snap.stubs if s.source == "wd_rra")
    assert row.aliases == ["rbi:ref:DPSS.CO.AD.NO.780/02.27.004/2010-11", "rbi:nt:6115"]
    (e,) = by(x.edges, type="CONSOLIDATES", dst=row.doc_id)
    assert e.verified and e.effective == date(2021, 8, 27)
    assert "consolidates" not in {u["kind"] for u in x.unresolved}


# ---- the order the pages are read in


STATISTICS = "Collection of Statistics on pre-paid instruments"


def test_nothing_depends_on_the_order_the_pages_are_read_in():
    names = ["md12156", "md12896", "md12616", "md13751", "md13752", "md13502", "n12300",
             "n12620", "md10563", "md13374", "md12951", "n13755", "md12799"]
    docs = [parse(n) for n in names]
    rows = [bare_row(date(2010, 12, 27), STATISTICS),
            bare_row(date(2009, 4, 27), "Policy Guidelines for issuance and operation of "
                     "Prepaid Payment Instruments in India")]
    days = [date(2009, 1, 1), date(2010, 12, 20), date(2012, 1, 1), date(2021, 8, 27),
            date(2023, 1, 1), date(2025, 9, 15), date(2026, 12, 22), date(2028, 4, 1)]
    seen = []
    for seed in range(8):
        order = docs[::-1] if seed == 1 else list(docs)
        if seed > 1:
            random.Random(seed).shuffle(order)
        snap, _ = with_rows(order, rows)
        g = Graph(snap)
        ids = sorted({*g.docs, *g.stubs, *(a for s in snap.stubs for a in s.aliases)})
        seen.append(([e.to_dict() for e in snap.edges], [s.to_dict() for s in snap.stubs],
                     {(i, d): dataclasses.asdict(g.status_on(i, d)) for i in ids for d in days}))
    for other in seen[1:]:
        assert other == seen[0]
    g = Graph(snap)
    row = next(s.doc_id for s in snap.stubs if s.title == STATISTICS)
    assert g.status_on(row, date(2026, 12, 22)).status == "superseded"
    assert g.status_on(R1381, date(2026, 12, 22)).status == "unknown"


def test_making_edges_settles_nothing_further(monkeypatch):
    after = []
    settle = Nodes.settle

    def spy(self, mentions):
        settle(self, mentions)
        after.append(self.stub_list())

    monkeypatch.setattr(Nodes, "settle", spy)
    docs = [parse(n) for n in ("md12156", "md12896", "md13751", "n12300", "n12620", "md10563")]
    snap, _ = with_rows(docs, [bare_row(date(2010, 12, 27), STATISTICS)])
    assert after == [snap.stubs]


# ---- a page linked under a number that is already known


def test_the_page_a_known_number_links_to_is_another_name_for_it():
    held = parse("md13502")
    ref = held.refs[-1]
    nodes = Nodes([held])
    nodes.settle([Mention((ref,), "rbi:nt:13502", ref, None)])
    snap = Snapshot(docs=[held], stubs=nodes.stub_list())
    assert Graph(snap).resolve("rbi:nt:13502") == "rbi:md:13502"
    assert Verifier(snap).node("rbi:nt:13502") is not None


def test_two_refs_that_link_one_page_both_name_its_circular():
    # md13751 gives "RBI/2010-11/340" and md12156 "DPSS.CO.OSD.No.1444/...", one page
    a, b = ("RBI/2010-11/340",), ("DPSS.CO.OSD.No.1444/06.11.001/2010-11",)
    nodes, _ = settled([], Mention(a, "rbi:nt:6177", "x", DAY), Mention(b, "rbi:nt:6177", "x", DAY))
    names = ["rbi:ref:RBI/2010-11/340", "rbi:ref:DPSS.CO.OSD.NO.1444/06.11.001/2010-11"]
    assert {nodes.resolve(n) for n in names} == {names[1]} == {nodes.resolve("rbi:nt:6177")}


def test_every_ref_of_a_citation_names_its_circular():
    long = "DoS.CO/CSITE/BC.4084/31.01.015/2019-20"
    nodes, _ = settled([], Mention(("RBI/2019-20/130",), None, "ATM switch controls", DAY),
                       Mention(("RBI/2019-20/130", long), None, None, None))
    assert nodes.resolve(f"rbi:ref:{long.upper()}") == "rbi:ref:RBI/2019-20/130"


def test_a_page_linked_under_two_numbers_names_neither():
    nodes, _ = settled([], Mention((REF2074,), None, SUBJECT, DAY),
                       Mention(("DPSS.CO.PD.No.5/02.14.006/2013-14",), None, "x", DAY),
                       Mention((REF2074,), "rbi:nt:9", "x", None),
                       Mention(("DPSS.CO.PD.No.5/02.14.006/2013-14",), "rbi:nt:9", "x", None))
    assert nodes.resolve("rbi:nt:9") is None


def test_an_older_snapshots_stubs_still_load():
    old = stub("rbi:md:7", "link").to_dict()
    del old["listed_on"], old["updated"], old["dates_differ"]
    assert type(stub("x")).from_dict({**old, "listed": True}).listed_on is None


def test_another_spelling_of_a_merged_rows_ref_reaches_its_page():
    nodes = Nodes([])
    first = dor_row(6110, date(2010, 11, 15), "Maximum Limit on Unsecured Loans")
    nid = nodes.list_row(first, SEEN)
    nodes.list_row(dataclasses.replace(first, ref="UBD.BPD.(PCB).Cir.No.21/13.05.000/2010-11"),
                   SEEN)
    assert nodes.ref(["UBD.BPD.(PCB)Cir.No.21/13.05.000/2010-11"], None, None, None) == nid


OTHER = "DBR.Leg.BC.99/09.07.005/2030-31"


@pytest.mark.parametrize(("day", "title", "text", "same"), [
    (date(2031, 7, 2), "Discipline in opening current accounts", "", False),
    (date(2031, 7, 1), "Discipline in opening current accounts", "", True),  # of the day of the page
    (date(2031, 7, 2), "Prudential norms, 2031 (updated)", "", True),  # on its subject
    (date(2031, 7, 2), "Discipline in opening current accounts", f"Notification {OTHER} is printed here.", True),
])
def test_a_row_that_links_the_wrong_page_gives_it_no_number(day, title, text, same):
    """RBI's list links one circular to the page of another. Its day, its subject and its number are not the page's."""
    held = invented("rbi:nt:7", "1. A made-up firm keeps a token.", *([text] if text else []),
                    title="Prudential Norms for made-up firms", issued=date(2031, 7, 1), refs=("RBI/2031-32/22",))
    own = dataclasses.replace(dor_row(7, date(2031, 7, 1), "Prudential Norms for made-up firms"), ref=None)
    wrong = dataclasses.replace(own, date=day, title=title, ref=OTHER)
    for rows in ([own, wrong], [wrong, own]):
        nodes = Nodes([held])
        assert {nodes.list_row(r, SEEN) for r in rows} == {"rbi:nt:7"}  # the link stays what it is
        assert (canonical_ref(OTHER) in str(nodes.stub_list()).upper()) is same
        assert (nodes.ref([OTHER], None, None, None) == "rbi:nt:7") is same


# ---- limits in the repeal sentence, and dates before the source is in effect


@pytest.mark.parametrize("limit", [
    "with the exception of paragraph 4", "excepting existing contracts", "barring para 3",
    "unless already implemented", "only for NBFCs", "with effect from April 1, 2027",
    "from 01.04.2027", "apart from para 4", "subject to para 9",
    "but paragraph 4 shall continue to apply", "but para 4 will remain in force",
    "one year from the date of issue", "after six months from the date of this circular",
    "on the expiry of 90 days from the date of these Directions"])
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
