"""Rules that a clause ends by their subject, where a person has read that it means them. All pages
here are invented, not RBI text."""

from __future__ import annotations

import dataclasses
from datetime import date, timedelta
from pathlib import Path

import pytest
from graph_fixtures import invented

from inforce.graph import subjects
from inforce.graph.extract import extract
from inforce.graph.status import Graph
from inforce.graph.subjects import BY_SUBJECT, READ, End, lost
from inforce.graph.verify import Verifier
from inforce.store import Snapshot, read_snapshot

RULE, NEWER, DAY = "rbi:nt:1", "rbi:md:9", date(2035, 4, 1)
CLAUSE = "9. All existing rules relating to the care of tokens by lenders stand repealed."
LINE = End(RULE, NEWER, "care of tokens")

OLD = invented(RULE, "1. A lender counts its tokens.", title="Token care")


def newer(*blocks: str, **kw):
    return invented(NEWER, "1. A lender counts its tokens twice.", *(blocks or (CLAUSE,)),
                    title="Token Care of Lenders Directions, 2035", issued=DAY, **kw)


def linked(*docs) -> tuple[Snapshot, list, list[dict]]:
    snap = Snapshot(docs=list(docs))
    found = extract(snap, [])
    snap.edges = [e for e in found.edges if e.type != "REFERS_TO"]
    return snap, snap.edges, found.unresolved


@pytest.fixture(autouse=True)
def read(monkeypatch):
    monkeypatch.setattr(subjects, "READ", (LINE,))


def test_a_clause_that_was_read_ends_the_rule_from_its_day():
    snap, (edge,), unresolved = linked(OLD, newer())
    assert (edge.type, edge.src, edge.dst, edge.effective) == ("REPEALS", NEWER, RULE, DAY)
    assert (edge.evidence.quote, edge.evidence.matched_by) == (CLAUSE, BY_SUBJECT)
    assert (edge.verified, edge.provenance, edge.review) == (True, "explicit", "none")
    assert unresolved == []
    graph = Graph(snap)
    assert graph.status_on(RULE, DAY - timedelta(1)).pending == [edge.edge_id]
    ended = graph.status_on(RULE, DAY)
    assert (ended.status, ended.since, graph.successors(RULE, DAY)) == ("repealed", DAY, [NEWER])


def test_rules_that_begin_later_end_it_later():
    first = date(2035, 7, 1)
    assert linked(OLD, newer(effective=first))[1][0].effective == first


def test_nothing_is_ended_by_a_clause_that_nobody_read(monkeypatch):
    monkeypatch.setattr(subjects, "READ", ())
    assert linked(OLD, newer())[1:] == ([], [])


@pytest.mark.parametrize("clause", [
    CLAUSE.replace("care of tokens", "sale of coins"), "9. A lender keeps a list.",
    "9. The care of tokens by lenders is good."])
def test_a_line_whose_clause_is_gone_makes_no_link_and_is_reported(clause):
    _, edges, unresolved = linked(OLD, newer(clause))
    assert edges == []
    assert [(u["kind"], u["doc_id"], u["para_id"], u["text"]) for u in unresolved] == [
        ("repeals_subject", NEWER, RULE, "care of tokens")]
    # a build without one of the two pages says nothing of it
    assert linked(newer(clause))[1:] == linked(OLD)[1:] == ([], [])


def test_the_checker_asks_for_all_of_it_again(monkeypatch):
    other = invented("rbi:nt:2", "1. A lender sells no token.", title="Token sale")
    snap, (edge,), _ = linked(OLD, other, newer(CLAUSE, "10. All existing rules relating to coins stand repealed."))

    def said(**change) -> list[str]:
        evidence = {k: change.pop(k) for k in ("quote", "matched_by") if k in change}
        return Verifier(snap).verify(dataclasses.replace(
            edge, evidence=dataclasses.replace(edge.evidence, **evidence), **change)).reasons

    assert said() == []
    for change in ({"dst": "rbi:nt:2"}, {"src": "rbi:nt:2"}, {"effective": DAY + timedelta(1)}, {"effective": None},
                   {"matched_by": None}, {"matched_by": "title"}, {"type": "SUPERSEDES"}, {"type": "MAY_REPEAL"},
                   {"quote": "existing rules"}, {"quote": "10. All existing rules relating to coins stand repealed."}):
        assert said(**change), change
    monkeypatch.setattr(subjects, "READ", ())
    assert said()


# ---- the pages held, where they are


SNAPSHOT = Path("data/snapshot/rbi")


@pytest.mark.skipif(not (SNAPSHOT / "edges.jsonl").exists(), reason="the pages are not in the repo")
def test_each_rule_that_was_read_ends_on_the_day_of_its_clause(monkeypatch):
    monkeypatch.undo()
    snap = read_snapshot(SNAPSHOT)
    graph = Graph(snap)
    assert lost(graph.docs) == [] and all(x.rule in graph.docs and x.said_in in graph.docs for x in READ)
    fraud, end = "rbi:nt:12704", date(2026, 7, 31)
    for on in (date(2024, 7, 15), date(2025, 8, 1), end - timedelta(1)):  # RBI's list gives no day
        got = graph.status_on(fraud, on)
        assert (got.status, got.by, got.notes) == ("in_force", [], []), on
    assert (graph.status_on(fraud, end).status, graph.successors(fraud, end)) == ("repealed", ["rbi:md:13590"])
