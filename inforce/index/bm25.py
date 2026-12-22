"""BM25 postings: term counts and text lengths are stored, scores are worked out at load.

``bm25.bin`` holds, for each term, the texts it is in and how often, and each text's length. The
scores follow from those, so Python and the browser each compute them once, when they read the
file. This is what both must do, in IEEE 754 arithmetic: float64 for every step, and rounding to
float32 only where ``f32`` stands (``Math.fround`` in JavaScript).

    idf[t]      = f32(ln(1 + (N - df + 0.5) / (df + 0.5)))
    norm[i]     = k1 * ((1 - b) + (b * length[i]) / average)
    score[t, i] = f32((idf[t] * count) / (count + norm[i]))
    total[i]    = f32(total[i] + score[t, i])      for each query term t, starting from 0

``N`` is the number of texts, ``df`` how many hold the term, ``count`` how often text ``i`` holds
it, ``length[i]`` its number of tokens, and ``average`` the mean length.

- ``idf`` is computed here only and read from ``bm25-vocab.json``: the languages' logarithms may
  differ in the last bit, so nothing else may take one.
- The terms of a query are its distinct tokens in ascending order (``query_terms``). They are
  added in that order, because float32 sums depend on it. An unknown term adds nothing.
- The grouping is binding. ``b * (length / average)`` or ``idf * (count / (count + norm))`` is
  equal on paper and may differ in float64's last bit. That reaches a float32 score so
  rarely that no shared case shows it, so it has to be right by reading.
- Results go by descending total, ties to the lower index. A text with none of the terms is not
  a result.

This is the "lucene" BM25 of bm25s, which the tests compare it with. bm25s rounds in another
order, so its scores may differ in the last bit; ``tests/shared/bm25_cases.json`` has exact ones.
"""

from __future__ import annotations

import json
import struct
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from itertools import pairwise

import numpy as np

from inforce.index.tokenize import tokenize
from inforce.index.topk import top_k

K1 = 1.5
B = 0.75
VERSION = 2  # of the file layout; 1 stored finished scores
IDF_TOLERANCE = 1e-6  # of a stored idf against its formula, when a file is read
_HEADER = struct.Struct("<4I3d")


@dataclass(frozen=True)
class Bm25Index:
    """The postings of term ``t`` are ``doc_ids[offsets[t]:offsets[t + 1]]``, ascending, with
    their ``counts`` and ``scores``. A doc id is the text's place in the list indexed."""

    vocab: list[str]  # ascending
    idf: np.ndarray  # float32, one per term
    offsets: np.ndarray  # uint32, one per term and one more
    doc_ids: np.ndarray  # uint32
    counts: np.ndarray  # uint8
    lengths: np.ndarray  # uint16, tokens in each text
    k1: float
    b: float
    average: float  # mean of lengths
    scores: np.ndarray  # float32, worked out from the rest


def _index(vocab, idf, df, doc_ids, counts, lengths, k1, b, average) -> Bm25Index:
    """The index with its scores (see the module docstring for the formula)."""
    norm = k1 * ((1 - b) + (b * lengths.astype(np.float64)) / average)
    weight = np.repeat(idf.astype(np.float64), df)
    count = counts.astype(np.float64)
    return Bm25Index(
        vocab=vocab, idf=idf, offsets=np.concatenate([[0], np.cumsum(df)]).astype(np.uint32),
        doc_ids=doc_ids, counts=counts, lengths=lengths, k1=k1, b=b, average=average,
        scores=((weight * count) / (count + norm[doc_ids])).astype(np.float32),
    )


def build_bm25(texts: list[str], k1: float = K1, b: float = B) -> Bm25Index:
    """The index of ``texts``. Raises ValueError if no text has a token, or if the file could
    not hold it: over 65,536 texts, a text over 65,535 tokens, or a term over 255 times in one."""
    docs = [tokenize(t) for t in texts]
    postings: dict[str, list[tuple[int, int]]] = {}
    for i, doc in enumerate(docs):
        for w, n in Counter(doc).items():
            postings.setdefault(w, []).append((i, n))
    if not postings:
        raise ValueError("no text to index")
    vocab = sorted(postings)
    pairs = np.array([p for w in vocab for p in postings[w]], dtype=np.int64)
    lengths = np.array([len(d) for d in docs], dtype=np.int64)
    if len(docs) > 65_536 or lengths.max() > 65_535 or pairs[:, 1].max() > 255:
        raise ValueError(
            "bm25.bin holds at most 65,536 texts of at most 65,535 tokens, and a term at most "
            "255 times in a text"
        )
    df = np.array([len(postings[w]) for w in vocab], dtype=np.int64)
    idf = np.log(1 + (len(docs) - df + 0.5) / (df + 0.5)).astype(np.float32)
    return _index(
        vocab, idf, df, pairs[:, 0].astype(np.uint32), pairs[:, 1].astype(np.uint8),
        lengths.astype(np.uint16), k1, b, int(lengths.sum()) / len(docs),
    )


def bm25_search(idx: Bm25Index, terms: list[str], k: int = 50) -> list[tuple[int, float]]:
    """The best ``k`` texts as ``(doc id, score)``, ties to the lower id. A text that holds
    none of the terms is never returned, so there may be fewer than ``k``."""
    total = np.zeros(len(idx.lengths), dtype=np.float32)
    for w in terms:
        t = bisect_left(idx.vocab, w)
        if t == len(idx.vocab) or idx.vocab[t] != w:
            continue
        a, b = int(idx.offsets[t]), int(idx.offsets[t + 1])
        total[idx.doc_ids[a:b]] += idx.scores[a:b]
    return top_k(total, k, among=np.flatnonzero(total))


# ------------------------------------------------------------------ files


def postings_bytes(idx: Bm25Index) -> bytes:
    """``bm25.bin``, little-endian, with no padding (T terms, N texts, P postings):

    | Offset         | Type   | Count | Content                                       |
    |----------------|--------|-------|-----------------------------------------------|
    | 0              | u32    | 4     | version (2), T, N, P                          |
    | 16             | f64    | 3     | k1, b, average                                |
    | 40             | u32    | T     | df: postings of each term, in vocabulary order |
    | 40 + 4T        | u16    | N     | length of each text                           |
    | 40 + 4T + 2N   | u8     | P     | gap, low byte                                 |
    | ... + P        | u8     | P     | gap, high byte                                |
    | ... + 2P       | u8     | P     | count                                         |

    A posting's gap is its doc id less the one before it in the same term; a term's first gap is
    its first doc id. Low and high bytes are kept apart because they then compress better.

    A reader must refuse the pair of files unless all of these hold:

    - the header is complete, the version is 2, and the file is exactly as long as T, N and P say;
    - the vocabulary has T words and T idf, T is at least 1, and the words are strictly ascending;
    - k1 is finite and not negative, and b is from 0 to 1;
    - every df is at least 1, and they add up to P;
    - N is at least 1, and average equals the sum of the lengths divided by N, exactly;
    - every gap after a term's first is at least 1, and every doc id is below N;
    - every count is at least 1, and the counts of a text add up to its length;
    - every idf is finite as a float32 and within one part in a million of the formula for its df.
      This comparison is the one place a reader may take a logarithm: the stored idf is what
      it scores with.
    """
    ids = idx.doc_ids.astype(np.int64)
    gaps = np.diff(ids, prepend=0)
    first = idx.offsets[:-1].astype(np.int64)  # every term has a posting
    gaps[first] = ids[first]
    return b"".join((
        _HEADER.pack(VERSION, len(idx.vocab), len(idx.lengths), len(ids),
                     idx.k1, idx.b, idx.average),
        np.diff(idx.offsets).astype("<u4").tobytes(),
        idx.lengths.astype("<u2").tobytes(),
        (gaps & 255).astype(np.uint8).tobytes(),
        (gaps >> 8).astype(np.uint8).tobytes(),
        idx.counts.tobytes(),
    ))


def vocab_bytes(idx: Bm25Index) -> bytes:
    """``bm25-vocab.json``: ``{"vocab": [...], "idf": [...]}``. Each idf is the shortest
    decimal that reads back as the same float32."""
    idf = [float(str(x)) for x in idx.idf]
    return json.dumps({"vocab": idx.vocab, "idf": idf}, separators=(",", ":")).encode("utf-8")


def read_bm25(postings: bytes, vocab: bytes) -> Bm25Index:
    """The index from its two files. Raises ValueError unless every check listed with the
    layout (``postings_bytes``) passes: a damaged file would give wrong results, not an error."""

    def need(ok: bool, what: str) -> None:
        if not ok:
            raise ValueError(f"bm25 files: {what}")

    need(len(postings) >= _HEADER.size, "bm25.bin ends inside its header")
    version, terms, texts, n, k1, b, average = _HEADER.unpack_from(postings)
    need(version == VERSION, f"bm25.bin has version {version}, not {VERSION}")
    size = _HEADER.size + 4 * terms + 2 * texts + 3 * n
    need(len(postings) == size, f"bm25.bin has {len(postings)} bytes, not {size}")
    names = json.loads(vocab)
    need(isinstance(names, dict), "the vocabulary file is not an object")
    words, stored = names.get("vocab") or [], names.get("idf") or []
    need(isinstance(words, list) and isinstance(stored, list),
         "the vocabulary or its idf is not a list")
    need(terms == len(words) == len(stored) and terms > 0,
         f"bm25.bin has {terms} terms, the vocabulary {len(words)} and {len(stored)} idf")
    need(all(x < y for x, y in pairwise(words)),
         "the vocabulary is not strictly ascending")
    need(0 <= k1 < np.inf and 0 <= b <= 1, "k1 or b is out of range")

    at = _HEADER.size
    df = np.frombuffer(postings, "<u4", terms, at).astype(np.int64)
    need(df.min() >= 1 and df.sum() == n, "a df is 0, or they do not add up to the postings")
    at += 4 * terms
    lengths = np.frombuffer(postings, "<u2", texts, at).astype(np.uint16)
    need(texts > 0 and average == int(lengths.sum()) / texts,
         "the average is not that of the lengths")
    at += 2 * texts
    low, high, counts = np.frombuffer(postings, np.uint8, 3 * n, at).reshape(3, n)
    gaps = low.astype(np.int64) + 256 * high.astype(np.int64)
    first = np.cumsum(df) - df  # where each term begins
    later = np.ones(n, dtype=bool)
    later[first] = False
    need((gaps[later] >= 1).all(), "a gap after a term's first is 0")
    # running sum of all gaps, less what had been summed before each term began
    total = np.cumsum(gaps)
    ids = total - np.repeat(np.concatenate([[0], total])[first], df)
    need(ids.max() < texts, "an id is past the last text")
    need(counts.min() >= 1, "a count is 0")
    held = np.bincount(ids, weights=counts, minlength=texts)
    need(np.array_equal(held, lengths), "the counts of a text do not add up to its length")

    with np.errstate(over="ignore", invalid="ignore"):
        idf = np.array(stored, dtype=np.float32)
        want = np.log(1 + (texts - df + 0.5) / (df + 0.5))
        need(np.isfinite(idf).all() and (np.abs(idf - want) <= IDF_TOLERANCE * want).all(),
             "an idf is not finite, or not that of its df")
    return _index(words, idf, df, ids.astype(np.uint32), counts.copy(), lengths, k1, b, average)
