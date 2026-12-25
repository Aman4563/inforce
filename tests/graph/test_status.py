"""The in-force calculator on the fixture graph: which status a document, a paragraph or a stub
has on a given date, and what replaced it.

Every date is passed in; nothing reads today's date. The graph is the one ``inforce graph
build`` makes from the committed fixture pages and listings. The Digital Lending (row 44) and
Scale Based Regulation (row 45) Directions are not held as pages: no fixture has them, and the
corpus fetch that would say whether RBI still serves them has not been run. They are the
withdrawn-list stubs ``rbi:nt:12848`` and ``rbi:nt:12550``.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from datetime import date, timedelta
from functools import cache
from pathlib import Path

import pytest
from graph_fixtures import (
    ALL,
    DL,
    LISTED_ON,
    SBR,
    build,
    constructed_edge,
    constructed_list_stub,
    fixture_lists,
    numbered,
    parse,
    rows_of,
)
from graph_fixtures import carried_forward as fixture_carried_forward

from inforce.graph.edges import edge_id
from inforce.graph.status import _LATE_END_NOTE, Graph, StatusResult
from inforce.graph.stubs import wd_stub_id
from inforce.models import Edge, Stub
from inforce.store import Snapshot

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import export_shared_fixtures as export

PSL_REF = "rbi:ref:FIDD.CO.PLAN.BC.5/04.09.01/2020-21"
NOTICE = "rbi:nt:13170"


@cache
def _fixture() -> Snapshot:
    snap, edges = build(*ALL)
    snap.edges = edges
    return snap


def graph(*extra: Edge, stubs=()) -> Graph:
    """The fixture graph; an ``extra`` edge replaces the graph's edge with its id."""
    snap = _fixture()
    ids = {e.edge_id for e in extra}
    return Graph(
        Snapshot(
            docs=snap.docs,
            stubs=[*snap.stubs, *stubs],
            lists=snap.lists,
            edges=[e for e in snap.edges if e.edge_id not in ids] + list(extra),
        )
    )


def eid(type: str, src: str, dst: str, audience: str | None = None) -> str:
    return edge_id(type, src, dst, audience)


def edge(type: str, src: str, dst: str) -> Edge:
    hits = [e for e in _fixture().edges if (e.type, e.src, e.dst) == (type, src, dst)]
    assert len(hits) == 1, hits
    return hits[0]


def para26() -> str:
    return numbered(parse("md12951"), "26").para_id


def carried_forward(review: str, which: str = "dl") -> Edge:
    return fixture_carried_forward(_fixture(), review, which)


def result(status, since=None, by=(), pending=(), possible=(), notes=()) -> StatusResult:
    return StatusResult(status=status, since=since, by=list(by), pending=list(pending),
                        possible=list(possible), notes=list(notes))


# ------------------------------------------------------------------ amended, not yet effective


def test_securitisation():
    g = graph()
    amend = eid("AMENDS", "rbi:nt:13755", para26())
    assert g.status_on(para26(), date(2026, 12, 21)) == result(
        "in_force", date(2025, 11, 28), pending=[amend])
    assert g.status_on(para26(), date(2027, 3, 31)) == result(
        "in_force", date(2025, 11, 28), pending=[amend])
    assert g.status_on(para26(), date(2027, 4, 1)) == result(
        "superseded", date(2027, 4, 1), by=[amend])
    # the paragraph is replaced by the amendment, once the amendment is in force
    assert g.successors(para26(), date(2027, 3, 31)) == []
    assert g.successors(para26(), date(2027, 4, 1)) == ["rbi:nt:13755"]

    # the amendment itself: issued 2026-11-23, in force from 2027-04-01
    assert g.status_on("rbi:nt:13755", date(2026, 12, 21)) == result("not_yet_effective")
    assert g.status_on("rbi:nt:13755", date(2027, 4, 1)) == result("in_force", date(2027, 4, 1))

    # amendments never change the parent Direction's own status, not even the one that inserts
    # a new paragraph 27A and so points at the document
    assert edge("AMENDS", "rbi:nt:13755", "rbi:md:12951").verified
    assert g.status_on("rbi:md:12951", date(2027, 4, 1)) == result("in_force", date(2025, 11, 28))


def test_amendment_already_in_the_held_text_is_ignored():
    # The held md12951 is the version of 2026-07-01. An amendment in force by then is already
    # in its wording, so it neither supersedes the paragraph nor waits in pending.
    amend = dataclasses.replace(edge("AMENDS", "rbi:nt:13755", para26()),
                                effective=date(2026, 7, 1))
    g = graph(amend)
    assert g.status_on(para26(), date(2026, 12, 21)) == result("in_force", date(2025, 11, 28))
    assert g.successors(para26(), date(2026, 12, 21)) == []


def test_paragraph_without_amendment_takes_document_status():
    g = graph()
    md = parse("md12951")
    para1 = numbered(md, "1").para_id
    for on in (date(2025, 11, 27), date(2026, 1, 15), date(2027, 4, 1)):
        assert g.status_on(para1, on) == g.status_on("rbi:md:12951", on)


def test_amended_paragraph_of_a_withdrawn_document_stays_withdrawn():
    # A constructed withdrawal of md12951 before the amendment's date: the earliest change
    # decides, so para 26 is withdrawn with its document, not superseded by the amendment.
    gone = constructed_edge("WITHDRAWN_BY", NOTICE, "rbi:md:12951", date(2027, 1, 1))
    g = graph(gone)
    assert g.status_on(para26(), date(2027, 4, 1)) == result(
        "withdrawn", date(2027, 1, 1), by=[gone.edge_id])


# ------------------------------------------------------------------ mass withdrawal


def test_mass_withdrawal():
    g = graph()
    wd = eid("WITHDRAWN_BY", NOTICE, DL)
    assert g.status_on(DL, date(2025, 11, 27)) == result(
        "in_force", date(2025, 5, 8), pending=[wd])
    assert g.status_on(DL, date(2025, 11, 28)) == result(
        "withdrawn", date(2025, 11, 28), by=[wd])

    # the "@" row: repealed from January 1, 2026, by the list's footnote. It is a circular of 2022,
    # so from the next July 1 on it is open if it still applied.
    at = eid("WITHDRAWN_BY", NOTICE, "rbi:nt:12407")
    assert g.status_on("rbi:nt:12407", date(2023, 6, 30)) == result(
        "in_force", date(2022, 11, 1), pending=[at])
    assert g.status_on("rbi:nt:12407", date(2025, 12, 31)) == result(
        "in_force", date(2022, 11, 1), pending=[at], notes=[_LATE_END_NOTE.format("2026-01-01")])
    assert g.status_on("rbi:nt:12407", date(2026, 1, 1)) == result(
        "withdrawn", date(2026, 1, 1), by=[at])


def test_unverified_and_rejected_edges_never_decide():
    wd = edge("WITHDRAWN_BY", NOTICE, DL)
    on = date(2026, 12, 21)
    for changed in (dataclasses.replace(wd, verified=False),
                    dataclasses.replace(wd, review="rejected")):
        assert graph(changed).status_on(DL, on) == result("in_force", date(2025, 5, 8))
    rejected = carried_forward("rejected")
    assert graph(rejected).status_on(DL, on).possible == []
    assert graph(dataclasses.replace(carried_forward("proposed"), verified=False)).status_on(
        DL, on).possible == []


# ------------------------------------------------------------------ content carried forward


def test_carried_forward_needs_confirmation():
    wd = eid("WITHDRAWN_BY", NOTICE, DL)
    on = date(2026, 12, 21)

    proposed = carried_forward("proposed")
    assert proposed.verified and proposed.src.startswith("rbi:md:12957/")
    g = graph(proposed)
    assert g.status_on(DL, on) == result(
        "withdrawn", date(2025, 11, 28), by=[wd], possible=[proposed.edge_id])
    assert g.successors(DL, on) == []

    confirmed = carried_forward("confirmed")
    assert confirmed.edge_id == proposed.edge_id
    g = graph(confirmed)
    assert g.status_on(DL, on) == result("withdrawn", date(2025, 11, 28), by=[wd])
    # the paragraph src stands for its document
    assert g.successors(DL, on) == ["rbi:md:12957"]
    assert [e.edge_id for e in g.successor_edges(DL, on)] == [confirmed.edge_id]


def test_same_day_withdrawal_outranks_supersession():
    # The confirmed edge and the notice's withdrawal both fall on 2025-11-28. The withdrawal
    # decides because of its type: for Scale Based Regulation the supersession's edge id sorts
    # first, so the id order alone would pick it.
    for which, dst in (("dl", DL), ("sbr", SBR)):
        confirmed = carried_forward("confirmed", which)
        wd = eid("WITHDRAWN_BY", NOTICE, dst)
        assert confirmed.verified and confirmed.effective == date(2025, 11, 28)
        g = graph(confirmed)
        assert g.status_on(dst, date(2025, 11, 28)) == result(
            "withdrawn", date(2025, 11, 28), by=[wd])
    assert carried_forward("confirmed", "sbr").edge_id < eid("WITHDRAWN_BY", NOTICE, SBR)
    assert graph(carried_forward("confirmed", "sbr")).successors(SBR, date(2026, 12, 21)) == [
        "rbi:md:12965"]


def test_same_day_repeal_outranks_withdrawal():
    # A constructed REPEALS on the notice's day: a repeal outranks a withdrawal on the same date.
    rep = constructed_edge("REPEALS", "rbi:md:12957", DL, date(2025, 11, 28))
    assert graph(rep).status_on(DL, date(2025, 11, 28)) == result(
        "repealed", date(2025, 11, 28), by=[rep.edge_id])


# ------------------------------------------------------------------ explicit supersession (PSL)


CITED_NOTE = "known only from a citation; RBI's page or list entry for it is not held"


def test_psl():
    g = graph()
    sup = eid("SUPERSEDES", "rbi:md:12799", PSL_REF)
    assert edge("SUPERSEDES", "rbi:md:12799", PSL_REF).review == "none"
    for node in (PSL_REF, "rbi:md:11959"):  # the ref stub and the listing's page: one node
        assert g.resolve(node) == PSL_REF
        # nothing held says it was still in force until then
        assert g.status_on(node, date(2025, 3, 31)) == result(
            "unknown", pending=[sup], notes=[CITED_NOTE])
        assert g.status_on(node, date(2025, 4, 1)) == result(
            "superseded", date(2025, 4, 1), by=[sup])
        assert g.successors(node, date(2025, 3, 31)) == []
        assert g.successors(node, date(2025, 4, 1)) == ["rbi:md:12799"]


def test_consolidated_amendment_is_superseded_from_its_own_date():
    # md12799's appendix consolidates the Second Amendment of 2026-08-07. The edge's date is
    # the earliest the consolidation can hold: the amendment's own date, later than md12799's.
    node = "rbi:ref:FIDD.CO.PSD.BC.NO.08/04.09.001/2026-27"
    con = eid("CONSOLIDATES", "rbi:md:12799", node)
    g = graph()
    assert g.status_on(node, date(2026, 8, 6)) == result("not_yet_effective", pending=[con])
    # md12799 is in force the day before, but has not replaced the amendment yet
    assert g.status_on("rbi:md:12799", date(2026, 8, 6)).status == "in_force"
    assert g.successors(node, date(2026, 8, 6)) == []
    assert g.status_on(node, date(2026, 8, 7)) == result("superseded", date(2026, 8, 7), by=[con])
    assert g.successors(node, date(2026, 8, 7)) == ["rbi:md:12799"]


# ------------------------------------------------------------------ rule removed


def test_rule_removed():
    g = graph()
    rep = eid("REPEALS", "rbi:nt:13778", "rbi:md:12765")
    assert g.status_on("rbi:md:12765", date(2026, 12, 3)) == result(
        "unknown", pending=[rep], notes=[CITED_NOTE])
    assert g.status_on("rbi:md:12765", date(2026, 12, 4)) == result(
        "repealed", date(2026, 12, 4), by=[rep])
    assert g.successors("rbi:md:12765", date(2026, 12, 4)) == ["rbi:nt:13778"]


# ------------------------------------------------------------------ dates and notes


def test_version_note():
    g = graph()
    note = ("wording as updated on 2026-07-01; we don't have the text that applied on 2026-01-15; "
            "it may differ")
    assert g.status_on("rbi:md:12951", date(2026, 1, 15)) == result(
        "in_force", date(2025, 11, 28), notes=[note])
    assert g.status_on("rbi:md:12951", date(2026, 7, 1)).notes == []


def _rra_row():
    return next(r for r in rows_of(fixture_lists()) if r.source == "wd_rra" and not r.page_id)


def _rra_stub() -> str:
    row = _rra_row()
    return wd_stub_id(row.source, row.date, row.title, row.ref)


def test_undated_withdrawal_unknown():
    # An RRA row with no page: the list gives no withdrawal date, only that the circular was
    # on it when the list was first fetched. It is certain until the first July 1 after its issue.
    g = graph()
    node, issued = _rra_stub(), _rra_row().date
    assert issued == date(2019, 12, 24)
    wd = eid("WITHDRAWN_BY", "rbi:list:wd_rra", node)
    note = f"withdrawal date not stated; on RBI's list by {LISTED_ON.isoformat()}"
    assert g.status_on(node, issued - timedelta(days=1)) == result("not_yet_effective")
    assert g.status_on(node, issued) == g.status_on(node, date(2020, 6, 30)) == result("in_force", issued)
    assert g.status_on(node, date(2020, 7, 1)) == result("unknown", by=[wd], notes=[note])
    day_before = LISTED_ON - timedelta(days=1)
    assert g.status_on(node, day_before) == result("unknown", by=[wd], notes=[note])
    assert g.status_on(node, LISTED_ON) == result("withdrawn", LISTED_ON, by=[wd], notes=[note])
    assert g.status_on(node, date(2027, 6, 1)) == result(
        "withdrawn", LISTED_ON, by=[wd], notes=[note])


def test_undated_listing_supersession_names_its_own_kind():
    # Built from the listings alone, md12799 is not held, so the listing's "[superseded by]"
    # edge has no date. Its note names a supersession, not a withdrawal.
    snap, edges = build()
    snap.edges = edges
    g = Graph(snap)
    sup = eid("SUPERSEDES", "rbi:md:12799", "rbi:md:11959")
    note = f"supersession date not stated; on RBI's list by {LISTED_ON.isoformat()}"
    assert g.status_on("rbi:md:11959", date(2025, 4, 1)) == result("unknown", by=[sup],
                                                                   notes=[note])
    assert g.status_on("rbi:md:11959", LISTED_ON) == result("superseded", LISTED_ON, by=[sup],
                                                            notes=[note])


def test_before_issue():
    g = graph()
    for doc in _fixture().docs:
        before = doc.issued - timedelta(days=1)
        got = g.status_on(doc.doc_id, before)
        assert (got.status, got.since, got.by) == ("not_yet_effective", None, []), doc.doc_id
        assert got.notes == []  # no wording was in force yet, so none is missing
        assert g.status_on(doc.paragraphs[0].para_id, before).status == "not_yet_effective"


def test_unknown_node_raises():
    with pytest.raises(KeyError):
        graph().status_on("rbi:md:1", date(2026, 1, 1))
    with pytest.raises(KeyError):
        graph().successors("rbi:list:wd_dor", date(2026, 1, 1))


# ------------------------------------------------------------------ audiences


def test_rescission_applies_to_its_audience():
    # Constructed: release 1 holds no RBI rescission for one type of entity.
    res = constructed_edge("RESCINDS_FOR", "rbi:nt:13778", "rbi:md:12938", date(2026, 12, 4),
                           audience="nbfc")
    g = graph(res)
    on = date(2026, 12, 21)
    assert g.status_on("rbi:md:12938", on, audience="nbfc") == result(
        "repealed", date(2026, 12, 4), by=[res.edge_id])
    assert g.status_on("rbi:md:12938", on, audience="bank") == result(
        "in_force", date(2025, 11, 28))
    assert g.status_on("rbi:md:12938", on) == result(
        "in_force", date(2025, 11, 28), notes=["rescinded for nbfc"])
    # before the rescission there is nothing to note
    assert g.status_on("rbi:md:12938", date(2026, 12, 3)).notes == []
    # a rescission for one audience replaces nothing for everyone
    assert g.successors("rbi:md:12938", on) == []


# ------------------------------------------------------------------ a held document wins


def test_held_doc_wins_over_stub():
    # Stubs from builds that did not hold the page: a link stub of md12951 with no date, and
    # md12965 alone names notice 13170 by ref.
    ref_only, _ = build("md12965", lists=False)
    linked = Stub("rbi:md:12951", "link", None, "Securitisation Transactions", None, None, 12951)
    stale = [linked] + [s for s in ref_only.stubs if s.source in ("link", "ref")]
    assert {s.doc_id for s in stale} == {"rbi:md:12951",
                                         "rbi:ref:DOR.RRC.REC.302/33.01.010/2025-26"}
    g = graph(stubs=stale)
    # the Doc's dates, not the stub's (a stub with no date would be in force)
    assert g.resolve("rbi:md:12951") == "rbi:md:12951"
    assert g.status_on("rbi:md:12951", date(2025, 11, 27)) == result("not_yet_effective")
    # a held document carrying the stub's ref is the node the stub names: through the link
    # the ref sat in (an alias), and through the ref alone, had it sat in no link
    ref_id = "rbi:ref:DOR.RRC.REC.302/33.01.010/2025-26"
    assert g.resolve(ref_id) == NOTICE
    (ref_stub,) = [s for s in stale if s.doc_id == ref_id]
    assert ref_stub.aliases == [NOTICE]
    unlinked = graph(stubs=[dataclasses.replace(ref_stub, aliases=[])])
    assert unlinked.resolve(ref_id) == NOTICE
    # and with no stub at all, a ref id names the held document that carries the ref
    assert graph().resolve(ref_id) == NOTICE
    assert graph().resolve("rbi:ref:DOR.RRC.REC.999/33.01.010/2025-26") is None


def test_year_less_ref_line_joins_nothing():
    # n13778's second ref line, "A.P. (DIR Series) Circular No. 31", has no year: the number
    # comes back every year. A withdrawn-list row with the same line names another circular,
    # so it must stay its own node and its withdrawal must not reach n13778.
    assert "A.P. (DIR Series) Circular No. 31" in parse("n13778").refs
    old = constructed_list_stub("A.P. (DIR Series) Circular No. 31", date(2019, 8, 1),
                                "An older circular with the same number")
    wd = constructed_edge("WITHDRAWN_BY", "rbi:list:wd_rra", old.doc_id, None,
                          observed=LISTED_ON)
    g = graph(wd, stubs=[old])
    assert g.resolve(old.doc_id) == old.doc_id
    assert g.status_on("rbi:nt:13778", date(2026, 12, 21)) == result(
        "in_force", date(2026, 12, 4))
    assert g.status_on(old.doc_id, date(2026, 12, 21)).status == "unknown"


def test_list_stub_carrying_a_held_ref_names_the_document():
    # A list row whose ref line is md12951's own ref names md12951: the document's dates and
    # wording note apply, not the row's.
    row = constructed_list_stub("DOR.STR.REC.272/21.04.177/2025-26", date(2025, 12, 1),
                                "A row naming md12951 by ref", source="wd_dor")
    g = graph(stubs=[row])
    assert g.resolve(row.doc_id) == "rbi:md:12951"
    assert g.status_on(row.doc_id, date(2026, 1, 15)) == g.status_on("rbi:md:12951",
                                                                     date(2026, 1, 15))


def test_successor_must_be_in_force():
    # A constructed withdrawal of md12799 from 2026-01-01: PSL 2020 stays superseded, but
    # md12799 no longer counts as what replaced it.
    gone = constructed_edge("WITHDRAWN_BY", NOTICE, "rbi:md:12799", date(2026, 1, 1))
    g = graph(gone)
    assert g.successors(PSL_REF, date(2025, 12, 31)) == ["rbi:md:12799"]
    assert g.successors(PSL_REF, date(2026, 1, 1)) == []
    assert g.status_on(PSL_REF, date(2026, 1, 1)).status == "superseded"


def test_references_are_the_counting_refers_to_edges_of_a_node():
    a = constructed_edge("REFERS_TO", "rbi:md:12951/0010", "rbi:md:12957", None)
    b = constructed_edge("REFERS_TO", "rbi:md:12951/0010", "rbi:md:12799", None)
    unverified = dataclasses.replace(
        constructed_edge("REFERS_TO", "rbi:md:12951/0010", "rbi:md:12938", None), verified=False)
    lost = constructed_edge("REFERS_TO", "rbi:md:12951/0010", "rbi:nt:1", None)
    g = graph(a, b, unverified, lost)
    assert g.references("rbi:md:12951/0010") == sorted([a, b], key=lambda e: e.edge_id)
    assert g.references("rbi:md:12951") == []
    assert g.references("rbi:md:12951/0001") == []


# ------------------------------------------------------------------ the shared fixtures


def test_shared_fixtures_current():
    rendered = export.render()
    assert {p.name for p in rendered} == {
        "graph_fixture.json", "status_cases.json", "pipeline_cases.json", "bm25_top10.json"}
    for path, body in rendered.items():
        assert path.read_bytes() == body, f"{path.name} is stale: run the export script"


def test_shared_cases_run_from_the_json_alone():
    graph_data = json.loads(export.GRAPH_PATH.read_text(encoding="utf-8"))
    cases = json.loads(export.CASES_PATH.read_text(encoding="utf-8"))
    assert cases["description"] and graph_data["description"]
    names = [c["name"] for c in cases["cases"]]
    assert names == sorted(names) and len(names) == len(set(names))
    for case in cases["cases"]:
        g = export.graph_from_fixture(graph_data, case)
        on = date.fromisoformat(case["on"])
        got = g.status_on(case["node"], on, case["audience"]).to_dict()
        got["successors"] = g.successors(case["node"], on)
        got["amendments"] = [
            a.to_dict() for a in g.document_amendments(g.doc_of(case["node"]), on)]
        assert got == case["expected"], case["name"]


def test_the_shared_cases_catch_a_port_that_leaves_out_the_endnotes():
    graph_data = json.loads(export.GRAPH_PATH.read_text(encoding="utf-8"))
    caught = set()
    for case in json.loads(export.CASES_PATH.read_text(encoding="utf-8"))["cases"]:
        g = export.graph_from_fixture(graph_data, case)
        g.added_later, g.last_endnote = {}, {}
        got = g.status_on(case["node"], date.fromisoformat(case["on"]), case["audience"])
        if got.status != case["expected"]["status"]:
            caught.add("status")
        elif got.notes != case["expected"]["notes"]:
            caught.add("note")
    assert caught == {"status", "note"}


def test_shared_cases_cover_every_case_above():
    cases = json.loads(export.CASES_PATH.read_text(encoding="utf-8"))["cases"]
    seen = {(c["node"], c["on"], c["expected"]["status"]) for c in cases}
    for node, on, status in [
        (para26(), "2026-12-21", "in_force"),
        (para26(), "2027-03-31", "in_force"),
        (para26(), "2027-04-01", "superseded"),
        ("rbi:nt:13755", "2026-12-21", "not_yet_effective"),
        ("rbi:nt:13755", "2027-04-01", "in_force"),
        (DL, "2025-11-27", "in_force"),
        (DL, "2025-11-28", "withdrawn"),
        ("rbi:nt:12407", "2025-12-31", "in_force"),
        ("rbi:nt:12407", "2026-01-01", "withdrawn"),
        (DL, "2026-12-21", "withdrawn"),
        (PSL_REF, "2025-03-31", "unknown"),
        (PSL_REF, "2025-04-01", "superseded"),
        ("rbi:md:12951", "2026-01-15", "in_force"),
        (_rra_stub(), "2026-12-21", "unknown"),
        (_rra_stub(), "2026-12-22", "withdrawn"),
        ("rbi:md:12765", "2026-12-04", "repealed"),
    ]:
        assert (node, on, status) in seen, (node, on, status)
