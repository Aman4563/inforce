"""The rows of the search table and what each ranked list counts for, worked out by hand."""

from __future__ import annotations

import dataclasses
from datetime import date
from math import log2

import pytest
from small import CHUNKS, GRAPH, MD, NOW, OLD, SNAP, THEN, cited, doc, edge, passage, question

from inforce import browser_config
from inforce.graph.status import Graph
from inforce.measure.search import ROWS, figures, row_configs
from inforce.pipeline.retrieve import browser_retrieval_config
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
    assert tuple(rows) == ROWS == ("keywords", "vectors", "both", "reranker", "in_force")
    stages = [(c.bm25, c.dense, c.fusion, c.rerank_depth, c.graph) for c in rows.values()]
    assert stages == [(True, False, False, None, False), (False, True, False, None, False),
                      (True, True, True, None, False), (True, True, True, 30, False),
                      (True, True, True, 30, True)]
    assert rows["in_force"] == browser_retrieval_config(cfg)
    same = {(c.bm25_k, c.dense_k, c.rrf_k, c.final_k, c.eval_k, c.variant) for c in rows.values()}
    assert len(same) == 1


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
