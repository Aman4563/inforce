"""The rows of the search table and what each ranked list counts for, worked out by hand."""

from __future__ import annotations

import dataclasses
from datetime import date
from math import log2

import pytest
from fakes import index, material, paragraphs
from small import CHUNKS, GRAPH, MD, NOW, OLD, SNAP, THEN, cited, doc, edge, passage, question

from inforce import browser_config
from inforce.graph.status import Graph
from inforce.measure import invented
from inforce.measure.search import ROWS, SIDE_ROW, figures, query, row_configs
from inforce.models import Stub
from inforce.pipeline.retrieve import Query, browser_retrieval_config, retrieve
from inforce.store import Snapshot

FEE, JACKETS, PROVISO, TAXI, ANSWERED = (f"rbi:md:10#{n:04d}" for n in range(2, 7))
LISTS, OLD_LISTS, OLD_FEE, CREW = "rbi:md:10#0001", *(f"rbi:nt:5#{n:04d}" for n in range(1, 4))
CHANGED, SOONER = "rbi:nt:20#0001", "rbi:nt:20#0002"


def one(ranked: list[str], *needed: str, as_of: date = NOW, graph: Graph = GRAPH, chunks=CHUNKS, kind="multi_hop"):
    it = question("What?", kind, as_of, *needed)
    return figures([it], {it.id: ranked}, graph, chunks)[it.id]


def test_each_row_has_one_stage_more_and_the_same_depths():
    cfg = browser_config.load()
    rows = row_configs(cfg)
    assert tuple(rows) == ROWS == ("keywords", "vectors", "both", "reranker", "issued_by", "in_force")
    stages = [(c.bm25, c.dense, c.fusion, c.rerank_depth, c.issued_by, c.graph) for c in rows.values()]
    assert stages == [(True, False, False, None, False, False), (False, True, False, None, False, False),
                      (True, True, True, None, False, False), (True, True, True, 30, False, False),
                      (True, True, True, 30, True, False), (True, True, True, 30, False, True)]
    assert rows["in_force"] == browser_retrieval_config(cfg)
    same = {(c.bm25_k, c.dense_k, c.rrf_k, c.final_k, c.eval_k, c.variant) for c in rows.values()}
    assert len(same) == 1


# ------------------------------------------------------------------ documents issued later


def keywords_of(row: str, **changes):
    """The search of ``row`` by keyword alone, which needs no model."""
    return dataclasses.replace(row_configs(browser_config.load())[row], dense=False, fusion=False,
                               rerank_depth=None, **changes)


def searched(as_of: date, row: str = "issued_by", text: str = "What is the fee for a ferry's mooring permit?",
             graph: Graph = GRAPH, refs: dict | None = None, **changes):
    idx = dataclasses.replace(index(paragraphs(SNAP)), refs=refs or {})
    return retrieve(Query(text, as_of), keywords_of(row, **changes), idx, graph, {})


def test_plain_answers_from_the_search_without_later_documents():
    assert SIDE_ROW == {"plain": "issued_by", "ours": "in_force"}


def test_a_document_issued_later_is_left_out_before_the_ranking_is_cut():
    """It leaves its place to the next one, so as many passages are found as without it."""
    two = {"bm25_k": 2}
    assert searched(THEN, "reranker", **two).ranked == ["rbi:md:10#0002", "rbi:nt:5#0002"]
    got = searched(THEN, **two)
    assert len(got.ranked) == 2 and {i.split("#")[0] for i in got.ranked} == {"rbi:nt:5"}
    assert got.ranked[0] == "rbi:nt:5#0002"
    assert not got.upcoming and not got.superseded  # nor is it shown elsewhere


@pytest.mark.parametrize("as_of, found", [
    (date(2023, 12, 31), False), (date(2024, 1, 1), True), (NOW, True)])
def test_a_document_counts_from_the_day_of_its_issue(as_of, found):
    assert ("rbi:md:10#0002" in searched(as_of).ranked) == found


def test_what_was_replaced_stays_with_the_date_alone():
    """That is what the graph is for."""
    assert GRAPH.status_on(OLD.doc_id, NOW).status == "superseded"
    assert "rbi:nt:5#0002" in searched(NOW).ranked


def test_a_later_document_is_left_out_even_if_the_question_names_it():
    stub = Stub("rbi:nt:7", "ref", "RBI/2025-26/7", "Not held", date(2025, 7, 1), None, None)
    refs = {"RBI/2024-25/1": ["rbi:md:10"], "RBI/2025-26/7": ["rbi:nt:7"]}
    ask = {"text": "What do RBI/2024-25/1 and RBI/2025-26/7 say on the fee for a mooring permit?", "refs": refs,
           "graph": Graph(dataclasses.replace(SNAP, stubs=[stub]))}
    docs = {on: [h.doc_id for h in searched(on, **ask).in_force] for on in (THEN, NOW)}
    assert docs[NOW][:2] == ["rbi:md:10", "rbi:nt:7"]
    assert set(docs[THEN]) == {"rbi:nt:5"}


def test_of_a_document_that_is_named_the_graph_picks_a_passage_that_was_not_replaced():
    """The one thing that rows 1 to 5 take from the graph (docs/evaluation.md)."""
    ask = {"text": "What does RBI/2024-25/1 say on a complaint about a sailing?",
           "refs": {"RBI/2024-25/1": ["rbi:md:10"]}}
    for row in ROWS[:5]:
        if row != "vectors":
            assert searched(NOW, row, **ask).ranked[0] == "rbi:md:10#0001", row
            assert searched(date(2025, 5, 31), row, **ask).ranked[0] == "rbi:md:10#0006", row


def test_the_date_filter_is_for_a_search_without_the_graph():
    with pytest.raises(ValueError, match="issued_by"):
        searched(NOW, "in_force", issued_by=True)


def test_on_the_invented_pages_plain_finds_as_many_passages_and_none_of_them_is_later():
    items = [it for it in invented.questions() if it.type in ("in_force_temporal", "trap")]
    m = material(items)
    later = {"reranker": 0, "issued_by": 0}
    for it in items:
        for row in later:
            got = retrieve(query(it), keywords_of(row), m.idx, m.graph, {})
            assert len(got.ranked) == 10
            later[row] += sum(m.graph.docs[h.doc_id].issued > it.as_of for h in got.in_force[:6])
    assert later["issued_by"] == 0 < later["reranker"]


# ------------------------------------------------------------------ what a ranked list counts for


def test_all_needed_paragraphs_have_to_be_there():
    ranked = [LISTS, PROVISO, FEE, SOONER, OLD_LISTS, CREW, TAXI, CHANGED]
    got = one(ranked, "rbi:md:10/0002", "rbi:md:10/0005")  # at places 3 and 7
    assert (got["all_at_5"], got["all_at_10"]) == (0, 1)
    assert got["first"] == pytest.approx(1 / 3)
    ideal = 1 / log2(2) + 1 / log2(3)
    assert got["ndcg"] == pytest.approx((1 / log2(4) + 1 / log2(8)) / ideal)
    got = one([FEE, TAXI], "rbi:md:10/0002", "rbi:md:10/0005")
    assert [got[k] for k in ("all_at_5", "all_at_10", "first", "ndcg")] == [1, 1, 1, 1]


def test_what_is_not_found_counts_nothing():
    for ranked in ([], [LISTS, PROVISO]):
        got = one(ranked, "rbi:md:10/0002")
        assert [got[k] for k in ("all_at_5", "all_at_10", "first", "ndcg")] == [0, 0, 0, 0]


def test_one_of_two_passages_with_the_same_paragraph_is_enough():
    both = passage(MD, 2, 3)
    chunks = {**CHUNKS, "x": dataclasses.replace(both, chunk_id="x")}
    got = one(["x"], "rbi:md:10/0002", chunks=chunks)
    assert got["all_at_5"] == 1


def test_a_question_without_an_answer_is_not_in_the_table():
    it = question("What is the fine?", "unanswerable", NOW)
    assert figures([it], {it.id: [FEE]}, GRAPH, CHUNKS) == {}


@pytest.mark.parametrize("ranked, as_of, old, whole", [
    ([FEE, JACKETS], NOW, 0, 0),
    ([FEE, OLD_FEE], NOW, 1, 1),
    ([FEE, ANSWERED], NOW, 1, 1),  # only this paragraph was replaced
    ([FEE, ANSWERED], date(2025, 5, 31), 0, 0),
    ([OLD_FEE], THEN, 0, 0),
    ([FEE], THEN, 1, 1),  # not yet in force
    ([FEE, JACKETS, TAXI, LISTS, SOONER, OLD_FEE], NOW, 0, 0),  # only the sixth
    ([], NOW, 0, 0),
])
def test_a_rule_that_did_not_apply_among_the_first_five(ranked, as_of, old, whole):
    needed = "rbi:md:10/0002" if as_of != THEN else "rbi:nt:5/0002"
    got = one(ranked, needed, as_of=as_of)
    assert (got["old_at_5"], got["old_whole_at_5"]) == (old, whole)


def test_one_old_paragraph_makes_a_passage_old_but_not_the_whole_of_it():
    last = passage(MD, 5, 6)  # the taxi, which applies, and the complaint, which was replaced
    got = one(["x"], "rbi:md:10/0005", chunks={**CHUNKS, "x": dataclasses.replace(last, chunk_id="x")})
    assert (got["old_at_5"], got["old_whole_at_5"]) == (1, 0)


def test_a_heading_is_no_rule_and_an_unknown_status_is_not_old():
    d = doc("rbi:md:30", "Two", date(2024, 1, 1), "# Fees", "1. A boat shall be painted blue each year.")
    new = doc("rbi:md:31", "New", date(2025, 1, 1), "1. A boat shall be painted red.")
    whole = passage(d, 1, 2)
    chunks = {**CHUNKS, whole.chunk_id: whole}
    for kind, old in (("SUPERSEDES", 1), ("MAY_REPEAL", 0)):
        graph = Graph(Snapshot(docs=[*SNAP.docs, d, new], edges=[
            edge(kind, "rbi:md:31", "rbi:md:30", date(2025, 1, 1), "x")]))
        it = dataclasses.replace(question("What?", "single_fact", NOW), citations=[cited("rbi:md:10/0002")])
        got = figures([it], {it.id: [whole.chunk_id]}, graph, chunks)[it.id]
        assert (got["old_at_5"], got["old_whole_at_5"]) == (old, old), kind
    heading = passage(d, 1)
    it = question("What?", "single_fact", date(2020, 1, 1), "rbi:nt:5/0002")
    got = figures([it], {it.id: [heading.chunk_id]}, Graph(Snapshot(docs=[*SNAP.docs, d])),
                  {**CHUNKS, heading.chunk_id: heading})[it.id]
    assert got["old_at_5"] == 0  # not in force either, but it holds no rule


def test_a_passage_ranked_twice_is_an_error():
    with pytest.raises(ValueError, match="twice"):
        one([FEE, FEE], "rbi:md:10/0002")


def test_the_old_circular_is_as_the_tests_say():
    assert GRAPH.status_on(OLD.doc_id, NOW).status == "superseded"
