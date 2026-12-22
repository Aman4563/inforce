"""The shared search cases, and the models' outputs they hold."""

from __future__ import annotations

import base64
import json

import numpy as np
import pytest
from pipeline_fixtures import SHARED, SNAPSHOT, index

from inforce import models_lock
from inforce.index.dense import read_dense
from inforce.textnorm import normalize

DATA = json.loads((SHARED / "pipeline_cases.json").read_text(encoding="utf-8"))
QUERIES = {c["name"]: c for c in DATA["queries"]}


def cosine(a, b) -> float:
    return float(a @ b / np.linalg.norm(a) / np.linalg.norm(b))


def test_the_questions_run_over_the_whole_snapshot():
    assert len(QUERIES) == 14
    assert DATA["chunks"] == [c.chunk_id for c in index().chunks]
    assert DATA["snapshot"] == "tests/fixtures/snapshot"
    assert SNAPSHOT.as_posix().endswith(DATA["snapshot"])
    lock = models_lock.load_lock()
    for role, model in DATA["models"].items():
        assert model == {k: lock[role][k] for k in ("repo", "revision", "onnx")}


def test_the_cases_show_what_their_names_say():
    def hits(name, group):
        return [(h["doc_id"], h["status"]["status"]) for h in QUERIES[name]["expected"][group]]

    assert ("rbi:nt:13755", "not_yet_effective") in hits(
        "a rule in force, and the amendment to come", "upcoming")
    cut = QUERIES["each list has its own cuts"]
    assert len(cut["rerank"]) == 2  # the first of each list
    assert [len(cut["expected"][k]) for k in (
        "ranked", "ranked_upcoming", "in_force", "upcoming")] == [2, 1, 1, 1]
    # of the best two of all rules, one is upcoming; those in force fill their own two places
    amended = QUERIES["the amendment in force, and the rule it amends"]["expected"]["in_force"]
    assert [a["doc_id"] for h in amended for a in h["attached"]] == ["rbi:nt:13755"] * 2
    def row(name, group, chunk_id):
        (h,) = [h for h in QUERIES[name]["expected"][group] if h["chunk_id"] == chunk_id]
        return h

    ended = {p["status"] for p in row("the amendment in force, and the rule it amends",
                                      "in_force", "rbi:md:12951#0001")["paragraphs"]}
    coming = {p["status"] for p in row("the day before that amendment", "in_force",
                                       "rbi:md:12951#0001")["paragraphs"]}
    assert (ended, coming) == ({"superseded"}, {"in_force"})
    whole = "rbi:md:12938#0002"
    gone = QUERIES["a passage with no rule left in force"]
    assert len(gone["edges"]) == 2
    assert row(gone["name"], "superseded", whole)["status"]["status"] == "superseded"
    assert whole not in gone["expected"]["ranked"]
    assert QUERIES["the same passage the day before"]["expected"]["ranked"][0] == whole
    assert hits("a withdrawn document and what replaced it", "superseded")[0] == (
        "rbi:nt:12848", "withdrawn")
    assert ("rbi:nt:12848", "in_force") in hits(
        "the same document while it was in force", "in_force")
    assert ("rbi:nt:12848", "withdrawn") in hits("no status filter", "in_force")
    assert hits("a reference to a circular of unknown status", "superseded")[0] == (
        "rbi:nt:12711", "unknown")
    assert QUERIES["out of scope"]["expected"]["out_of_scope"]


def test_held_passage_vectors_are_the_models():
    """Another processor gives close vectors, not equal ones."""
    codes, _ = read_dense(base64.b64decode(DATA["dense_bin"]))
    for held, made in zip(codes, index().codes, strict=True):
        assert cosine(held.astype(np.float64), made.astype(np.float64)) >= 0.99


@pytest.mark.parametrize("name", QUERIES)
def test_held_question_outputs_are_the_models(name):
    case = QUERIES[name]
    text = normalize(case["query"]["text"])
    vector = np.array(case["query_vector"], dtype=np.float32)
    assert cosine(vector, index().embedder.embed_query(text)) >= 0.99
    if case["rerank"]:
        texts = dict(zip((c.chunk_id for c in index().chunks), index().reads, strict=True))
        got = index().reranker.score(text, [texts[i] for i in case["rerank"]])
        assert np.abs(got - np.array(list(case["rerank"].values()))).max() <= 0.5
