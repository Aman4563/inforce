"""BM25 postings, scored once in Python and only summed at query time.

``build_bm25`` gives our own tokens (inforce.index.tokenize) to bm25s, takes its ``lucene``
score for every (term, text) pair, and stores them by term: the vocabulary is sorted, and the
postings of term ``t`` are ``doc_ids[offsets[t]:offsets[t + 1]]``, ascending, with their
``scores``. A query is the float32 sum of the stored scores of its terms, in the order given
(``query_terms`` sorts them), so the browser gets the same numbers from the same file.

``idf[t] = ln(1 + (N - df + 0.5) / (df + 0.5))`` is kept for choosing which sentence to
highlight; search does not use it.
"""

from __future__ import annotations

import json
import struct
from bisect import bisect_left
from dataclasses import dataclass

import numpy as np

from inforce.index.tokenize import tokenize
from inforce.index.topk import top_k

K1 = 1.5
B = 0.75


@dataclass(frozen=True)
class Bm25Index:
    vocab: list[str]
    idf: np.ndarray  # float32, one per term
    offsets: np.ndarray  # uint32, one per term and one more
    doc_ids: np.ndarray  # uint32
    scores: np.ndarray  # float32


def build_bm25(texts: list[str], k1: float = K1, b: float = B) -> Bm25Index:
    """The index of ``texts``; a text's index in the list is its doc id. Raises ValueError if
    no text has a token."""
    import bm25s

    docs = [tokenize(t) for t in texts]
    vocab = sorted({w for d in docs for w in d})
    if not vocab:
        raise ValueError("no text to index")
    term = {w: i for i, w in enumerate(vocab)}
    model = bm25s.BM25(method="lucene", k1=k1, b=b, dtype="float32")
    model.index(
        ([[term[w] for w in d] for d in docs], dict(term)),
        create_empty_token=False,
        show_progress=False,
    )
    # one column per term: data[indptr[t]:indptr[t + 1]] are its scores, indices its doc ids
    offsets = np.asarray(model.scores["indptr"], dtype=np.uint32)
    rows = np.asarray(model.scores["indices"], dtype=np.uint32)
    df = np.diff(offsets.astype(np.int64))
    order = np.lexsort((rows, np.repeat(np.arange(len(vocab)), df)))
    idf = np.log(1 + (len(docs) - df + 0.5) / (df + 0.5))
    return Bm25Index(
        vocab=vocab,
        idf=idf.astype(np.float32),
        offsets=offsets,
        doc_ids=rows[order],
        scores=np.asarray(model.scores["data"], dtype=np.float32)[order],
    )


def bm25_search(idx: Bm25Index, terms: list[str], k: int = 50) -> list[tuple[int, float]]:
    """The best ``k`` texts as ``(doc id, score)``, ties to the lower id. A text that holds
    none of the terms is never returned, so there may be fewer than ``k``."""
    acc = np.zeros(int(idx.doc_ids.max()) + 1, dtype=np.float32)
    for w in terms:
        t = bisect_left(idx.vocab, w)
        if t == len(idx.vocab) or idx.vocab[t] != w:
            continue
        a, b = int(idx.offsets[t]), int(idx.offsets[t + 1])
        acc[idx.doc_ids[a:b]] += idx.scores[a:b]
    return top_k(acc, k, among=np.flatnonzero(acc))


# ------------------------------------------------------------------ files


def postings_bytes(idx: Bm25Index) -> bytes:
    """``bm25.bin``, little-endian: u32 n_terms, u32 n_postings, u32 offsets[n_terms + 1],
    u32 doc_ids[n_postings], f32 scores[n_postings]."""
    return b"".join((
        struct.pack("<II", len(idx.vocab), len(idx.doc_ids)),
        idx.offsets.astype("<u4").tobytes(),
        idx.doc_ids.astype("<u4").tobytes(),
        idx.scores.astype("<f4").tobytes(),
    ))


def vocab_bytes(idx: Bm25Index) -> bytes:
    """``bm25-vocab.json``: ``{"vocab": [...], "idf": [...]}``. Each idf is the shortest
    decimal that reads back as the same float32."""
    idf = [float(str(x)) for x in idx.idf]
    return json.dumps({"vocab": idx.vocab, "idf": idf}, separators=(",", ":")).encode("utf-8")
