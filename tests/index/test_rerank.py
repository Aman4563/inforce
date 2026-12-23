"""The cross-encoder: pinned file, one pair at a time, the passage cut and never the question."""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12951

from __future__ import annotations

import copy

import numpy as np
import pytest

from inforce import models_lock
from inforce.index.rerank import MAX_TOKENS, Reranker

Q = "minimum ticket size for securitisation notes"
GOOD = "26. The minimum ticket size for issuance of securitisation notes shall be 1 crore."
BAD = "The Chief Compliance Officer shall certify the data."


@pytest.fixture(scope="module")
def reranker():
    return Reranker()


def test_scores_are_float32_and_rank_the_answer_first(reranker):
    got = reranker.score(Q, [BAD, GOOD])
    assert got.dtype == np.float32 and got.shape == (2,)
    assert got[1] > got[0]


def test_no_texts(reranker):
    got = reranker.score(Q, [])
    assert got.dtype == np.float32 and got.shape == (0,)


def test_a_score_does_not_depend_on_the_other_texts(reranker):
    """The quantised file scales by batch, so a batch would make it depend on them."""
    alone = [reranker.score(Q, [t])[0] for t in (BAD, GOOD, GOOD * 20)]
    assert reranker.score(Q, [BAD, GOOD, GOOD * 20]).tolist() == alone


def test_only_the_passage_is_cut(reranker):
    long = "word " * 600
    ids = reranker.encode(Q, long).ids
    assert len(ids) == MAX_TOKENS == 512
    question = reranker.encode(Q, "").ids
    assert ids[: len(question) - 1] == question[:-1]
    assert reranker.score(Q, [long + GOOD]) == reranker.score(Q, [long])


def test_a_question_that_leaves_no_room_is_an_error(reranker):
    with pytest.raises(ValueError, match="question is too long"):
        reranker.score("word " * 600, [GOOD])


def test_a_file_that_is_not_the_pinned_one_is_refused():
    lock = copy.deepcopy(models_lock.load_lock())
    lock["reranker"]["files"][lock["reranker"]["onnx"]] = "0" * 64
    with pytest.raises(models_lock.ModelHashError):
        Reranker(lock=lock)
