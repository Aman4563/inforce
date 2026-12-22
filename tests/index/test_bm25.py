"""BM25 postings: bm25s's "lucene" scores over our own tokens, searched by float32 sums."""

from __future__ import annotations

import math

import numpy as np
import pytest
from index_fixtures import fixture_chunks

from inforce.index.bm25 import (
    Bm25Index,
    bm25_search,
    build_bm25,
    postings_bytes,
    vocab_bytes,
)
from inforce.index.tokenize import query_terms, tokenize

# Twenty questions in the words a visitor might use about the fixture pages.
QUERIES = [
    "minimum ticket size for securitisation notes",
    "can securitisation notes be traded at amortised value",
    "digital lending app disclosures",
    "which circulars stand repealed",
    "priority sector lending targets",
    "risk weight for loans to staff",
    "standalone primary dealers",
    "non-resident investment in debt instruments",
    "prepaid payment instruments",
    "when do the Directions come into force",
    "RBI/2026-27/306",
    "para 26",
    "withdrawal of circulars",
    "credit facilities for NBFCs",
    "Annex XVII of the Master Direction",
    "card issuance and conduct",
    "Payment and Settlement Systems Act",
    "applicability to housing finance companies",
    "loan service provider",
    "₹1 crore dematerialised form",
]


@pytest.fixture(scope="module")
def texts() -> list[str]:
    return [c.text for c in fixture_chunks()]


@pytest.fixture(scope="module")
def index(texts) -> Bm25Index:
    return build_bm25(texts)


@pytest.fixture(scope="module")
def reference(texts):
    import bm25s

    ref = bm25s.BM25(method="lucene", k1=1.5, b=0.75)
    ref.index([tokenize(t) for t in texts], show_progress=False)
    return ref


def test_enough_queries_and_chunks(texts):
    assert len(set(QUERIES)) == 20
    assert len(texts) >= 40


@pytest.mark.parametrize("q", QUERIES)
def test_bm25_matches_bm25s(q, texts, index, reference):
    """bm25s promises no order among equal scores, so the scores are compared in order, and
    the ids within each score; ids at the last score may be any of the chunks that tie."""
    terms = query_terms(q)
    ours = bm25_search(index, terms, k=10)
    ids, scores = reference.retrieve([terms], k=10, show_progress=False)
    theirs = [(int(i), float(s)) for i, s in zip(ids[0], scores[0], strict=True) if s > 0]
    assert ours
    assert len(ours) == len(theirs)
    assert [s for _, s in ours] == pytest.approx([s for _, s in theirs], rel=1e-5)
    everyone = reference.get_scores(terms)
    last = ours[-1][1]
    for i, s in ours:
        assert everyone[i] == pytest.approx(s, rel=1e-5)
    clear = {i for i, s in ours if s > last * (1 + 1e-5)}
    assert clear == {i for i, s in theirs if s > last * (1 + 1e-5)}


def test_layout(texts, index):
    docs = [tokenize(t) for t in texts]
    assert index.vocab == sorted({w for d in docs for w in d})
    assert [a.dtype for a in (index.idf, index.offsets, index.doc_ids, index.scores)] == [
        np.float32, np.uint32, np.uint32, np.float32]
    assert len(index.offsets) == len(index.vocab) + 1
    assert index.offsets[0] == 0
    assert index.offsets[-1] == len(index.doc_ids) == len(index.scores)
    assert (index.scores > 0).all()
    for t, w in enumerate(index.vocab):
        a, b = int(index.offsets[t]), int(index.offsets[t + 1])
        assert index.doc_ids[a:b].tolist() == [i for i, d in enumerate(docs) if w in d]


def test_idf_and_score_formula():
    texts = ["loan loan value", "loan", "deposit rate"]
    idx = build_bm25(texts)
    assert idx.vocab == ["deposit", "loan", "rate", "value"]
    df = {"deposit": 1, "loan": 2, "rate": 1, "value": 1}
    want = [math.log(1 + (3 - df[w] + 0.5) / (df[w] + 0.5)) for w in idx.vocab]
    assert idx.idf.tolist() == pytest.approx(want, rel=1e-6)
    a = int(idx.offsets[1])
    norm = 1.5 * (1 - 0.75 + 0.75 * 3 / 2)
    assert idx.scores[a] == pytest.approx(want[1] * 2 / (2 + norm), rel=1e-6)


def test_bm25_ties_by_index():
    idx = build_bm25(["other words", "loan value", "loan value", "loan value"])
    hits = bm25_search(idx, ["loan"], k=2)
    assert [i for i, _ in hits] == [1, 2]
    assert hits[0][1] == hits[1][1]


def test_search_returns_only_chunks_that_match():
    idx = build_bm25(["loan value", "deposit rate", "of the"])
    assert [i for i, _ in bm25_search(idx, ["loan"])] == [0]
    assert bm25_search(idx, ["absent"]) == []
    assert bm25_search(idx, []) == []
    assert bm25_search(idx, ["loan"], k=0) == []


def test_scores_are_summed_in_float32_in_term_order(index):
    terms = ["securitisation", "notes", "ticket", "size", "directions"]
    acc: dict[int, np.float32] = {}
    for w in terms:
        t = index.vocab.index(w)
        for p in range(int(index.offsets[t]), int(index.offsets[t + 1])):
            i = int(index.doc_ids[p])
            acc[i] = np.float32(acc.get(i, np.float32(0)) + index.scores[p])
    want = sorted(((i, float(s)) for i, s in acc.items()), key=lambda x: (-x[1], x[0]))
    assert bm25_search(index, terms, k=50) == want[:50]


def test_nothing_to_index():
    with pytest.raises(ValueError, match="no text"):
        build_bm25([])
    with pytest.raises(ValueError, match="no text"):
        build_bm25(["of the", ""])


def test_file_layouts(index):
    """bm25.bin: u32 n_terms, u32 n_postings, u32 offsets, u32 doc_ids, f32 scores."""
    data = postings_bytes(index)
    head = np.frombuffer(data, "<u4", 2)
    assert head.tolist() == [len(index.vocab), len(index.doc_ids)]
    n = len(index.vocab) + 1
    assert np.array_equal(np.frombuffer(data, "<u4", n, 8), index.offsets)
    at = 8 + 4 * n
    assert np.array_equal(np.frombuffer(data, "<u4", len(index.doc_ids), at), index.doc_ids)
    at += 4 * len(index.doc_ids)
    assert np.array_equal(np.frombuffer(data, "<f4", -1, at), index.scores)
    import json

    vocab = json.loads(vocab_bytes(index))
    assert vocab["vocab"] == index.vocab
    assert np.array_equal(np.array(vocab["idf"], dtype=np.float32), index.idf)
