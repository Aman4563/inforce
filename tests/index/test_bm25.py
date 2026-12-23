"""BM25 postings: term counts and lengths in the file, scores worked out when it is read.

tests/shared/bm25_cases.json is the contract with the web app: files, queries and the exact
float32 scores. bm25s is the outside reference, and tests/node/bm25.mjs reads the same files in
Node, whose numbers are the browser's."""

from __future__ import annotations

import base64
import json
import math
import re
import subprocess
from pathlib import Path

import numpy as np
import pytest
from index_fixtures import ROOT, fixture_chunks

from inforce.index.bm25 import (
    Bm25Index,
    bm25_search,
    build_bm25,
    postings_bytes,
    read_bm25,
    vocab_bytes,
)
from inforce.index.chunker import load_tokenizer
from inforce.index.passages import index_chunks, index_text
from inforce.index.tokenize import query_terms, tokenize
from inforce.store import SNAPSHOT_DIR, read_snapshot

LOCAL = ROOT / SNAPSHOT_DIR
SHARED = json.loads((ROOT / "tests" / "shared" / "bm25_cases.json").read_text(encoding="utf-8"))
NODE_SCRIPT = ROOT / "tests" / "node" / "bm25.mjs"
REL = 1e-6  # how far a score may be from bm25s's, which rounds in another order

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
    assert len(texts) >= 35


def assert_matches_bm25s(index, reference, q, k=10):
    """bm25s promises no order among equal scores, so the scores are compared in order, and
    the ids above the last score; ids at the last score may be any of the texts that tie."""
    terms = query_terms(q)
    ours = bm25_search(index, terms, k=k)
    ids, scores = reference.retrieve([terms], k=k, show_progress=False)
    theirs = [(int(i), float(s)) for i, s in zip(ids[0], scores[0], strict=True) if s > 0]
    assert ours
    assert [s for _, s in ours] == pytest.approx([s for _, s in theirs], rel=REL)
    everyone = reference.get_scores(terms)
    for i, s in ours:
        assert everyone[i] == pytest.approx(s, rel=REL)
    last = ours[-1][1] * (1 + REL)
    assert {i for i, s in ours if s > last} == {i for i, s in theirs if s > last}


def run_node(tmp_path: Path, bm25: bytes, vocab: bytes, queries: list[dict]):
    for name, data in (("bm25.bin", bm25), ("bm25-vocab.json", vocab),
                       ("queries.json", json.dumps(queries).encode())):
        (tmp_path / name).write_bytes(data)
    return subprocess.run(["node", str(NODE_SCRIPT), str(tmp_path)], capture_output=True,
                          text=True, check=False)


def in_node(tmp_path: Path, bm25: bytes, vocab: bytes, queries: list[dict]) -> list:
    """The hits tests/node/bm25.mjs finds, reading the files as the web app will."""
    p = run_node(tmp_path, bm25, vocab, queries)
    assert p.returncode == 0, p.stderr
    return [[(i, s) for i, s in hits] for hits in json.loads(p.stdout)]


@pytest.mark.parametrize("q", QUERIES)
def test_bm25_matches_bm25s(q, index, reference):
    assert_matches_bm25s(index, reference, q)


def test_node_gives_the_same_floats(tmp_path, index):
    queries = [{"terms": query_terms(q), "k": 10} for q in QUERIES]
    got = in_node(tmp_path, postings_bytes(index), vocab_bytes(index), queries)
    assert got == [bm25_search(index, q["terms"], q["k"]) for q in queries]


def test_full_local_corpus(tmp_path):
    """Every query, on the variant the web app ships: bm25s within REL, and Node exactly."""
    if not (LOCAL / "docs.jsonl").exists():
        pytest.skip("the parsed corpus is not in the repo: `inforce parse` writes it locally")
    import bm25s

    chunks = index_chunks(read_snapshot(LOCAL), load_tokenizer())
    texts = [index_text(c, "breadcrumb") for c in chunks]
    idx = build_bm25(texts)
    ref = bm25s.BM25(method="lucene", k1=1.5, b=0.75)
    ref.index([tokenize(t) for t in texts], show_progress=False)
    for q in QUERIES:
        assert_matches_bm25s(idx, ref, q)
    queries = [{"terms": query_terms(q), "k": 50} for q in QUERIES]
    got = in_node(tmp_path, postings_bytes(idx), vocab_bytes(idx), queries)
    assert got == [bm25_search(idx, q["terms"], q["k"]) for q in queries]


# ------------------------------------------------------------------ shared cases


def shared_index(case) -> Bm25Index:
    return read_bm25(base64.b64decode(case["bm25_bin_base64"]), case["bm25_vocab"].encode())


@pytest.mark.parametrize("case", SHARED["indexes"], ids=[c["note"] for c in SHARED["indexes"]])
def test_shared_cases(case, tmp_path):
    built = build_bm25(case["texts"])
    assert postings_bytes(built) == base64.b64decode(case["bm25_bin_base64"])
    assert vocab_bytes(built) == case["bm25_vocab"].encode()
    import bm25s

    ref = bm25s.BM25(method="lucene", k1=1.5, b=0.75)
    ref.index([tokenize(t) for t in case["texts"]], show_progress=False)
    want = []
    for q in case["queries"]:
        assert query_terms(q["query"]) == q["terms"], q["note"]
        hits = [(i, s) for i, s in q["hits"]]
        assert bm25_search(shared_index(case), q["terms"], q["k"]) == hits, q["note"]
        known = [t for t in q["terms"] if t in built.vocab]
        scores = ref.get_scores(known) if known else np.zeros(len(case["texts"]))
        for i, s in hits:
            assert scores[i] == pytest.approx(s, rel=REL)
        assert len(hits) == min(q["k"], int((scores > 0).sum())), q["note"]
        want.append(hits)
    assert in_node(tmp_path, base64.b64decode(case["bm25_bin_base64"]),
                   case["bm25_vocab"].encode(), case["queries"]) == want


def test_shared_cases_cover_what_can_go_wrong():
    queries = {q["note"]: (c, q) for c in SHARED["indexes"] for q in c["queries"]}

    def hits(note):
        return queries[note][1]["hits"]

    tie = hits("equal scores: the lower index first, and the cut falls inside the tie")
    assert len({s for _, s in tie}) == 1
    assert [i for i, _ in tie] == sorted(i for i, _ in tie)
    case, q = queries["a term in every text still scores"]
    assert len(q["hits"]) == len(case["texts"])
    assert hits("a repeated query term counts once") == hits("the same term once")
    assert hits("an unknown term changes nothing") == hits("the same term once")
    assert hits("only unknown terms: nothing is found") == []
    # adding in another order, or rounding only at the end, gives another float32
    case, q = queries["the order of the sum shows in the last bit"]
    idx = shared_index(case)
    assert bm25_search(idx, q["terms"][::-1], q["k"]) != [tuple(h) for h in q["hits"]]
    exact = np.zeros(len(case["texts"]))
    for w in q["terms"]:
        t = idx.vocab.index(w)
        a, b = int(idx.offsets[t]), int(idx.offsets[t + 1])
        exact[idx.doc_ids[a:b]] += idx.scores[a:b].astype(np.float64)
    assert [float(np.float32(exact[i])) for i, _ in q["hits"]] != [s for _, s in q["hits"]]


def test_layout(texts, index):
    docs = [tokenize(t) for t in texts]
    assert index.vocab == sorted({w for d in docs for w in d})
    assert [a.dtype for a in (index.idf, index.offsets, index.doc_ids, index.scores)] == [
        np.float32, np.uint32, np.uint32, np.float32]
    assert len(index.offsets) == len(index.vocab) + 1
    assert index.offsets[0] == 0
    assert index.offsets[-1] == len(index.doc_ids) == len(index.scores)
    assert (index.scores > 0).all()
    assert (index.counts.dtype, index.lengths.dtype) == (np.uint8, np.uint16)
    assert index.lengths.tolist() == [len(d) for d in docs]
    assert (index.k1, index.b) == (1.5, 0.75)
    assert index.average == sum(map(len, docs)) / len(docs)
    for t, w in enumerate(index.vocab):
        a, b = int(index.offsets[t]), int(index.offsets[t + 1])
        ids = [i for i, d in enumerate(docs) if w in d]
        assert index.doc_ids[a:b].tolist() == ids
        assert index.counts[a:b].tolist() == [docs[i].count(w) for i in ids]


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


def test_file_layout(index):
    """The byte layout in the docstring of postings_bytes, read here without the module."""
    data = postings_bytes(index)
    version, terms, texts, postings = np.frombuffer(data, "<u4", 4).tolist()
    assert (version, terms, texts) == (2, len(index.vocab), len(index.lengths))
    assert postings == len(index.doc_ids)
    assert np.frombuffer(data, "<f8", 3, 16).tolist() == [1.5, 0.75, index.average]
    at = 40
    df = np.frombuffer(data, "<u4", terms, at)
    assert np.array_equal(np.cumsum(df), index.offsets[1:])
    at += 4 * terms
    assert np.array_equal(np.frombuffer(data, "<u2", texts, at), index.lengths)
    at += 2 * texts
    low = np.frombuffer(data, "u1", postings, at).astype(int)
    high = np.frombuffer(data, "u1", postings, at + postings).astype(int)
    ids = []
    for t in range(terms):
        a, b = int(index.offsets[t]), int(index.offsets[t + 1])
        ids += np.cumsum(low[a:b] + 256 * high[a:b]).tolist()
    assert ids == index.doc_ids.tolist()
    assert np.array_equal(np.frombuffer(data, "u1", -1, at + 2 * postings), index.counts)
    vocab = json.loads(vocab_bytes(index))
    assert vocab["vocab"] == index.vocab
    assert np.array_equal(np.array(vocab["idf"], dtype=np.float32), index.idf)


def test_read_gives_back_the_index(index):
    got = read_bm25(postings_bytes(index), vocab_bytes(index))
    assert (got.vocab, got.k1, got.b, got.average) == (
        index.vocab, index.k1, index.b, index.average)
    for name in ("idf", "offsets", "doc_ids", "counts", "lengths", "scores"):
        a, b = getattr(got, name), getattr(index, name)
        assert a.dtype == b.dtype, name
        assert np.array_equal(a, b), name


DAMAGE_TEXTS = ["loan value", "loan loan rate", "deposit", "loan deposit value"]


class Files:
    """The two files of a small index, with the parts of bm25.bin to damage."""

    def __init__(self):
        idx = build_bm25(DAMAGE_TEXTS)
        assert idx.vocab == ["deposit", "loan", "rate", "value"]
        self.data = bytearray(postings_bytes(idx))
        self.vocab = json.loads(vocab_bytes(idx))
        self.lengths_at = 40 + 4 * 4
        self.low_at = self.lengths_at + 2 * 4
        self.high_at = self.low_at + 8
        self.counts_at = self.high_at + 8

    def u32(self, at, value):
        self.data[at : at + 4] = int(value).to_bytes(4, "little")

    def f64(self, at, value):
        self.data[at : at + 8] = np.float64(value).tobytes()

    def pair(self) -> tuple[bytes, bytes]:
        return bytes(self.data), json.dumps(self.vocab).encode()


def _set(at, value):
    def damage(f):
        f.data[at(f)] = value
    return damage


def _df_zero(f):
    f.u32(40, 0)
    f.u32(44, 5)


# deposit is in texts 2 and 3; loan in 0, 1 and 3; rate in 1; value in 0 and 3
DAMAGE = {
    "no header": ("header", lambda f: f.data.__delitem__(slice(0, None))),
    "a cut header": ("header", lambda f: f.data.__delitem__(slice(39, None))),
    "another version": ("version", lambda f: f.u32(0, 1)),
    "a byte short": ("bytes", lambda f: f.data.pop()),
    "a byte long": ("bytes", lambda f: f.data.append(0)),
    "a vocabulary of another size": ("terms", lambda f: f.vocab["vocab"].pop()),
    "an idf short": ("terms", lambda f: f.vocab["idf"].pop()),
    "no vocabulary": ("terms", lambda f: f.vocab.pop("vocab")),
    "a word twice": ("ascending", lambda f: f.vocab["vocab"].__setitem__(1, "deposit")),
    "words out of order": ("ascending", lambda f: f.vocab["vocab"].reverse()),
    "df too large in all": ("df", lambda f: f.u32(40, 3)),
    "a term with no postings": ("df", _df_zero),
    "the same text twice": ("gap", _set(lambda f: f.low_at + 1, 0)),
    "an id past the last text": ("id", _set(lambda f: f.high_at + 7, 1)),
    "an id just past the last text": ("id", _set(lambda f: f.low_at + 7, 4)),
    "a count of nothing": ("count", _set(lambda f: f.counts_at, 0)),
    "a count that is not in the length": ("length", _set(lambda f: f.counts_at, 2)),
    "another average": ("average", lambda f: f.f64(32, 2.0)),
    "an average that is no number": ("average", lambda f: f.f64(32, np.nan)),
    "k1 that is no number": ("k1", lambda f: f.f64(16, np.nan)),
    "b over 1": ("k1", lambda f: f.f64(24, 1.5)),
    "an endless idf": ("idf", lambda f: f.vocab["idf"].__setitem__(0, 1e39)),
    "an idf that is no number": ("idf", lambda f: f.vocab["idf"].__setitem__(0, None)),
    "the idf of another df": ("idf", lambda f: f.vocab["idf"].__setitem__(
        0, f.vocab["idf"][1])),
}


@pytest.mark.parametrize("vocab", [b"[]", b"3", b"null", b'{"vocab": 3, "idf": []}',
                                   b'{"vocab": [], "idf": {}}'])
def test_a_vocabulary_of_another_shape_is_refused(index, vocab):
    with pytest.raises(ValueError, match="bm25 files"):
        read_bm25(postings_bytes(index), vocab)


def test_undamaged_files_are_read(tmp_path):
    data, vocab = Files().pair()
    assert read_bm25(data, vocab).vocab == ["deposit", "loan", "rate", "value"]
    assert len(in_node(tmp_path, data, vocab, [{"terms": ["loan"], "k": 9}])[0]) == 3


@pytest.mark.parametrize("name", DAMAGE)
def test_damaged_files_are_refused_in_both_languages(name, tmp_path):
    word, damage = DAMAGE[name]
    f = Files()
    damage(f)
    data, vocab = f.pair()
    with pytest.raises(ValueError, match=rf"bm25.*\b{word}\b"):
        read_bm25(data, vocab)
    p = run_node(tmp_path, data, vocab, [{"terms": ["loan"], "k": 9}])
    assert p.returncode != 0
    assert re.search(rf"Error: bm25.*\b{word}\b", p.stderr), p.stderr


def test_gaps_past_one_byte_and_counts_at_the_limit():
    texts = ["loan"] + ["deposit"] * 700 + ["loan " * 255]
    idx = build_bm25(texts)
    got = read_bm25(postings_bytes(idx), vocab_bytes(idx))
    assert got.doc_ids[-2:].tolist() == [0, 701]
    assert got.counts[-1] == 255
    with pytest.raises(ValueError, match="255"):
        build_bm25(["loan " * 256])
