"""Rules that a clause ends by their subject. A list of RBI's says of each that it ended, and gives no day.
All pages and lists here are invented, not RBI text."""

from __future__ import annotations

import dataclasses
from datetime import date, timedelta
from pathlib import Path

import pytest
from graph_fixtures import by, dor_row, invented, rows_of

from inforce.graph import subjects
from inforce.graph.extract import extract
from inforce.graph.status import Graph
from inforce.graph.subjects import BY_SUBJECT, READ, End, ends, listed_rules, lost
from inforce.graph.verify import Verifier
from inforce.models import ListSnapshot
from inforce.store import Snapshot, read_snapshot

RULE, NEWER, LIST = "rbi:nt:1", "rbi:md:9", "rbi:list:wd_dos"
ISSUED, DAY, SEEN = date(2032, 3, 1), date(2035, 4, 1), date(2036, 1, 1)
EVE = DAY - timedelta(1)
CLAUSE = "9. All existing rules relating to the care of tokens as applicable to NBFCs stand repealed."
CHAPTERS = "9. All existing rules relating to areas covered in these Directions, only as applicable to NBFCs, stand repealed."
LINE = End(RULE, NEWER, "care of tokens")
FOR_NBFCS, FOR_MORE = "Care of tokens by NBFCs", "Care of tokens by banks and NBFCs"


def newer(*blocks: str, **kw):
    return invented(NEWER, "1. A lender counts its tokens twice.", *(blocks or (CLAUSE,)),
                    title="Token Directions, 2035", issued=DAY, **kw)


def linked(*docs, title: str = FOR_NBFCS, held: bool = True, on_list: bool = True) -> tuple[Snapshot, list, list[dict]]:
    """The snapshot of the rule and of ``docs``, its links but for those of the list, and what was not resolved."""
    old = [invented(RULE, "1. A lender counts its tokens.", title=title, issued=ISSUED)] if held else []
    rows = [dor_row(1, ISSUED, title, source="wd_dos")] if on_list else []
    lists = [ListSnapshot(list_id=LIST, heading="Withdrawn by one department", rows=rows,
                          row_titles=[r.title for r in rows], footnotes=[], fetched_on=SEEN, first_seen=SEEN)]
    snap = Snapshot(docs=[*old, *docs], lists=lists if rows else [])
    found = extract(snap, rows_of(snap.lists))
    snap.edges = [e for e in found.edges if e.type != "REFERS_TO"]
    return snap, [e for e in snap.edges if e.src != LIST], found.unresolved


@pytest.fixture(autouse=True)
def read(monkeypatch):
    monkeypatch.setattr(subjects, "READ", (LINE,))


@pytest.mark.parametrize("held", [True, False])
def test_a_clause_that_was_read_gives_the_day_that_the_list_lacks(held):
    """Also of a rule that is known by its row on the list only."""
    snap, (edge,), unresolved = linked(newer(), held=held)
    assert (edge.type, edge.src, edge.dst, edge.effective, edge.audience) == ("REPEALS", NEWER, RULE, DAY, None)
    assert (edge.evidence.quote, edge.evidence.matched_by) == (CLAUSE, BY_SUBJECT)
    assert (edge.verified, edge.provenance, edge.review) == (True, "explicit", "none")
    assert unresolved == []
    graph = Graph(snap)
    before, ended = graph.status_on(RULE, EVE), graph.status_on(RULE, DAY)
    assert (before.status, before.pending, before.notes) == ("in_force", [edge.edge_id], [])
    assert (ended.status, ended.since, graph.successors(RULE, DAY)) == ("repealed", DAY, [NEWER])


@pytest.mark.parametrize("title", [
    FOR_MORE, "Care of tokens", "Reserve Bank of India (Care of Tokens) Directions, 2032",
    "Care of tokens by NBFCs and RRBs", "Care of tokens by NBFCs and All India Financial Institutions"])
def test_it_ends_for_nbfcs_only_a_rule_that_may_bind_others(title):
    """For the others its end is as unknown as before."""
    snap, (edge,), unresolved = linked(newer(), title=title)
    assert (edge.type, edge.effective, edge.audience, edge.verified) == ("REPEALS", DAY, "nbfc", True)
    assert unresolved == []
    graph = Graph(snap)
    no_day = "withdrawal date not stated; on RBI's list by 2036-01-01"
    assert [(graph.status_on(RULE, on).status, graph.status_on(RULE, on).notes) for on in (EVE, DAY)] == [
        ("unknown", [no_day]), ("unknown", ["repealed for nbfc", no_day])]
    assert [graph.status_on(RULE, on, "nbfc").status for on in (EVE, DAY)] == ["in_force", "repealed"]


@pytest.mark.parametrize("title", [
    FOR_NBFCS, "Care of tokens by Non-Banking Financial Companies",
    "Reserve Bank of India (Care of tokens by NBFCs) Directions, 2032"])
def test_a_title_with_nbfcs_alone_shows_that_it_binds_nobody_else(title):
    assert linked(newer(), title=title)[1][0].audience is None


def test_a_clause_for_everyone_ends_any_rule_and_one_for_other_firms_none():
    whole = CLAUSE.replace(" as applicable to NBFCs", "")
    assert linked(newer(whole), title=FOR_MORE)[1][0].audience is None
    other = CLAUSE.replace("applicable to NBFCs", "applicable to Commercial Banks")
    assert linked(newer(other))[1] == []


def test_a_chapter_names_the_subject_where_the_clause_means_them_all():
    heading = "# Chapter IV - Care of Tokens"
    (edge,) = linked(newer(heading, CHAPTERS))[1]
    assert (edge.dst, edge.evidence.quote) == (RULE, CHAPTERS)
    for blocks in ((CHAPTERS,), ("2. The care of tokens is for lenders.", CHAPTERS), (heading, CLAUSE.replace("tokens", "coins"))):
        assert linked(newer(*blocks))[1] == [], blocks


def test_rules_that_begin_later_end_it_later():
    first = date(2035, 7, 1)
    assert linked(newer(effective=first))[1][0].effective == first


def test_nothing_is_ended_by_a_clause_without_a_line(monkeypatch):
    monkeypatch.setattr(subjects, "READ", ())
    assert linked(newer())[1:] == ([], [])


@pytest.mark.parametrize("change", [
    {"clause": CLAUSE.replace("care of tokens", "sale of coins")}, {"clause": "9. A lender keeps a list."},
    {"clause": "9. The care of tokens by lenders is good."}, {"title": "Sale of coins by NBFCs"}, {"on_list": False}])
def test_a_line_makes_no_link_once_a_part_of_it_is_gone_and_is_reported(change):
    """The clause, the same words in the title of the rule, and the list that says that it ended."""
    clause = change.pop("clause", CLAUSE)
    _, edges, unresolved = linked(newer(clause), **change)
    assert edges == []
    assert [(u["kind"], u["doc_id"], u["para_id"], u["text"]) for u in unresolved] == [
        ("repeals_subject", NEWER, RULE, "care of tokens")]


def test_a_build_without_one_of_the_two_says_nothing_of_it():
    assert linked(newer(), held=False, on_list=False)[1:] == linked()[1:] == ([], [])


@pytest.mark.parametrize("title, audience", [(FOR_NBFCS, None), (FOR_MORE, "nbfc")])
def test_the_checker_asks_for_all_of_it_again(monkeypatch, title, audience):
    other = invented("rbi:nt:2", "1. A lender sells no token.", title="Token sale")
    snap, (edge,), _ = linked(other, newer(CLAUSE, "10. All existing rules relating to coins stand repealed."), title=title)
    assert edge.audience == audience

    def said(**change) -> list[str]:
        evidence = {k: change.pop(k) for k in ("quote", "matched_by") if k in change}
        return Verifier(snap).verify(dataclasses.replace(
            edge, evidence=dataclasses.replace(edge.evidence, **evidence), **change)).reasons

    assert said() == []
    for change in ({"dst": "rbi:nt:2"}, {"src": "rbi:nt:2"}, {"effective": DAY + timedelta(1)}, {"effective": None},
                   {"matched_by": None}, {"matched_by": "title"}, {"type": "SUPERSEDES"}, {"type": "MAY_REPEAL"},
                   {"quote": "existing rules"}, {"quote": "10. All existing rules relating to coins stand repealed."},
                   {"audience": "nbfc" if audience is None else None}, {"audience": "bank"}):
        assert said(**change), change
    monkeypatch.setattr(subjects, "READ", ())
    assert said()


# ---- the pages held, where they are


SNAPSHOT = Path("data/snapshot/rbi")
END = date(2026, 7, 31)


@pytest.mark.skipif(not (SNAPSHOT / "edges.jsonl").exists(), reason="the pages are not in the repo")
def test_each_rule_that_was_read_ends_on_the_day_of_its_clause(monkeypatch):
    monkeypatch.undo()
    snap = read_snapshot(SNAPSHOT)
    graph = Graph(snap)
    listed = listed_rules(snap.lists)
    assert lost(graph.docs, graph.stubs, listed) == []
    found = {x.line.rule: x.audience for x in ends(graph.docs, graph.stubs, listed)}
    assert found.keys() == {x.rule for x in READ}
    # what their titles show: five bind NBFCs only, and four may bind others too
    assert {i for i, who in found.items() if who is None} == {
        "rbi:nt:12704", "rbi:nt:12290", "rbi:nt:12208", "rbi:nt:12543", "rbi:nt:12247"}
    for line in READ:
        last, first = graph.status_on(line.rule, END - timedelta(1)), graph.status_on(line.rule, END)
        if found[line.rule] is None:
            assert (last.status, last.by) == ("in_force", []), line
            assert (first.status, first.since, graph.successors(line.rule, END)) == ("repealed", END, [line.said_in]), line
        else:
            assert last.status == first.status == "unknown" and "repealed for nbfc" in first.notes, line
        (edge,) = by(snap.edges, src=line.said_in, dst=line.rule, type="REPEALS")
        assert (edge.effective, edge.audience, edge.verified) == (END, found[line.rule], True)
