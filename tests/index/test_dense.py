"""Dense vectors: the pinned ONNX file the browser loads, one text per call, then int8."""

from __future__ import annotations

import base64
import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from index_fixtures import golden_chunks

from inforce import models_lock
from inforce.index.chunker import embedder_role
from inforce.index.dense import Embedder, dense_bytes, dense_search, quantize_int8, read_dense

SHARED = Path(__file__).resolve().parents[1] / "shared"
ROLE = embedder_role()


@pytest.fixture(scope="module")
def embedder() -> Embedder:
    return Embedder(ROLE)


@pytest.fixture(scope="module")
def vectors(embedder) -> np.ndarray:
    return embedder.embed_passages([c.text for c in golden_chunks()])


def cosine(a, b) -> float:
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))


def test_vectors_are_unit_float32(vectors):
    assert vectors.dtype == np.float32
    assert vectors.shape == (len(golden_chunks()), 384)
    assert np.linalg.norm(vectors, axis=1) == pytest.approx(1, abs=1e-5)


def test_no_passages(embedder):
    assert embedder.embed_passages([]).shape == (0, 384)


def test_query_prefix_applied(tmp_path):
    e = Embedder(ROLE, cache_dir=tmp_path)
    prefix = models_lock.load_lock()[ROLE]["query_prefix"]
    assert prefix
    q = "minimum ticket size for securitisation notes"
    got = e.embed_query(q)
    assert got.dtype == np.float32
    assert got.shape == (384,)
    assert np.array_equal(got, e.embed_passages([prefix + q])[0])
    assert cosine(got, e.embed_passages([q])[0]) < 0.99


def test_a_vector_does_not_depend_on_the_other_texts(tmp_path):
    texts = [c.text for c in golden_chunks()[:3]]
    alone = Embedder(ROLE, cache_dir=tmp_path / "a").embed_passages(texts[:1])
    among = Embedder(ROLE, cache_dir=tmp_path / "b").embed_passages(texts)
    assert np.array_equal(alone[0], among[0])


def test_long_text_is_cut_at_the_model_limit(tmp_path):
    e = Embedder(ROLE, cache_dir=tmp_path)
    assert e.count_tokens("loan " * 100) == 102  # with [CLS] and [SEP]
    assert not e.exceeds_limit("loan " * 510)
    assert e.exceeds_limit("loan " * 511)
    a, b = e.embed_passages(["loan " * 600, "loan " * 700])
    assert np.array_equal(a, b)


def test_passages_are_cached_by_text(tmp_path, monkeypatch):
    e = Embedder(ROLE, cache_dir=tmp_path)
    text = "₹1 crore"
    first = e.embed_passages([text])
    revision = models_lock.load_lock()[ROLE]["revision"]
    (path,) = tmp_path.rglob("*.npy")
    assert path.stem == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert path.parent.parent == tmp_path / revision
    assert np.array_equal(np.load(path), first[0])

    again = Embedder(ROLE, cache_dir=tmp_path)
    monkeypatch.setattr(again, "_embed", lambda text: pytest.fail("embedded again"))
    assert np.array_equal(again.embed_passages([text]), first)


@pytest.mark.parametrize("changed", ["onnx/model_quantized.onnx", "tokenizer.json", "runtime"])
def test_a_vector_is_kept_for_its_model_tokenizer_and_runtime_only(tmp_path, monkeypatch, changed):
    """The revision alone does not say which file was run: one revision holds several."""
    import onnxruntime

    Embedder(ROLE, cache_dir=tmp_path).embed_passages(["para 26"])
    lock, read = models_lock.load_lock(), models_lock.read_pinned
    if changed == "runtime":
        monkeypatch.setattr(onnxruntime, "__version__", "0.0.0")
    else:
        lock[ROLE]["files"][changed] = "0" * 64  # another file of the same revision
        monkeypatch.setattr(models_lock, "read_pinned",
                            lambda role, file, *, dest, lock: read(role, file, dest=dest))
    other = Embedder(ROLE, lock=lock, cache_dir=tmp_path)
    made = []
    monkeypatch.setattr(other, "_embed", lambda t: made.append(t) or np.ones(384, np.float32))
    other.embed_passages(["para 26"])
    assert made == ["para 26"]
    assert len(list(tmp_path.rglob("*.npy"))) == 2


@pytest.mark.parametrize("bad", [b"", b"not an array", None])
def test_a_damaged_cache_file_is_replaced(tmp_path, bad):
    e = Embedder(ROLE, cache_dir=tmp_path)
    first = e.embed_passages(["para 26"])
    (path,) = tmp_path.rglob("*.npy")
    if bad is None:
        np.save(path, np.zeros(3, dtype=np.float32))
    else:
        path.write_bytes(bad)
    assert np.array_equal(e.embed_passages(["para 26"]), first)
    assert np.array_equal(np.load(path), first[0])


def test_the_model_file_is_checked_against_its_pin():
    lock = models_lock.load_lock()
    lock[ROLE]["files"][lock[ROLE]["onnx"]] = "0" * 64
    with pytest.raises(models_lock.ModelHashError):
        Embedder(ROLE, lock=lock)


# ------------------------------------------------------------------ int8


def test_int8_cosine(vectors):
    codes, scales = quantize_int8(vectors)
    assert codes.dtype == np.int8
    assert scales.dtype == np.float32
    assert codes.shape == vectors.shape
    assert scales.shape == (len(vectors),)
    back = codes.astype(np.float32) * scales[:, None]
    assert np.mean([cosine(a, b) for a, b in zip(back, vectors, strict=True)]) >= 0.995


def test_int8_scale_is_the_largest_value_over_127():
    v = np.array([[0.5, -1.27, 0.1], [0, 0, 0]], dtype=np.float32)
    codes, scales = quantize_int8(v)
    assert scales.tolist() == pytest.approx([0.01, 0])
    assert codes.tolist() == [[50, -127, 10], [0, 0, 0]]


def test_dense_search_ranks_by_score_then_index():
    codes = np.array([[127, 0], [0, 127], [127, 0], [-127, 0]], dtype=np.int8)
    scales = np.full(4, 1 / 127, dtype=np.float32)
    hits = dense_search(np.array([1, 0], dtype=np.float32), codes, scales, k=3)
    assert [i for i, _ in hits] == [0, 2, 1]
    assert hits[0][1] == pytest.approx(1)
    assert dense_search(np.array([1, 0], dtype=np.float32), codes, scales, k=0) == []


def test_dense_search_finds_the_right_rule(embedder, vectors):
    codes, scales = quantize_int8(vectors)
    hits = dense_search(embedder.embed_query("minimum ticket size for securitisation notes"),
                        codes, scales)
    assert len(hits) == len(vectors)
    assert golden_chunks()[hits[0][0]].doc_id in ("rbi:nt:13755", "rbi:md:12951")


def test_file_layout():
    """dense.bin: u32 n, u32 dim, i8 codes, zeros to a multiple of 4, f32 scales."""
    from inforce.stats import dense_int8_bytes

    codes = np.array([[1, -2, 3], [4, 5, -6], [7, 8, 9]], dtype=np.int8)
    scales = np.array([0.5, 0.25, 0.125], dtype=np.float32)
    data = dense_bytes(codes, scales)
    assert len(data) == dense_int8_bytes(3, 3)
    assert np.frombuffer(data, "<u4", 2).tolist() == [3, 3]
    assert np.array_equal(np.frombuffer(data, "i1", 9, 8).reshape(3, 3), codes)
    assert data[17:20] == b"\0\0\0"
    assert np.array_equal(np.frombuffer(data, "<f4", 3, 20), scales)


def test_equal_rows_score_the_same_wherever_they_stand():
    rng = np.random.default_rng(4563)
    q = rng.normal(size=384).astype(np.float32)
    row = rng.integers(-127, 128, 384, dtype=np.int8)
    for n in (2, 3, 5, 17, 64):
        hits = dense_search(q, np.tile(row, (n, 1)), np.full(n, 0.002, dtype=np.float32),
                            k=n)
        assert [i for i, _ in hits] == list(range(n))
        assert len({s for _, s in hits}) == 1


def test_read_dense():
    codes = np.array([[1, -2, 3], [4, 5, -6], [7, 8, 9]], dtype=np.int8)
    scales = np.array([0.5, 0.25, 0.125], dtype=np.float32)
    data = dense_bytes(codes, scales)
    got = read_dense(data)
    assert np.array_equal(got[0], codes)
    assert np.array_equal(got[1], scales)
    for bad in (data[:-1], data + b"\0", data[:5], b""):
        with pytest.raises(ValueError, match="bytes"):
            read_dense(bad)


# ------------------------------------------------------------------ shared cases


DENSE = json.loads((SHARED / "dense_cases.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", DENSE, ids=[c["note"] for c in DENSE])
def test_shared_dense_cases(case, tmp_path):
    data = base64.b64decode(case["dense_bin_base64"])
    query = base64.b64decode(case["query_f32_base64"])
    want = [(i, s) for i, s in case["hits"]]
    assert dense_search(np.frombuffer(query, "<f4"), *read_dense(data), k=case["k"]) == want
    (tmp_path / "dense.bin").write_bytes(data)
    (tmp_path / "query.f32").write_bytes(query)
    script = SHARED.parent / "node" / "dense.mjs"
    p = subprocess.run(["node", str(script), str(tmp_path), str(case["k"])],
                       capture_output=True, text=True, check=False)
    assert p.returncode == 0, p.stderr
    assert [(i, s) for i, s in json.loads(p.stdout)] == want


def test_shared_dense_cases_cover_what_can_go_wrong():
    case = {c["note"]: c for c in DENSE}
    hits = case["equal rows tie, and the lower index comes first"]["hits"]
    codes, scales = read_dense(base64.b64decode(
        case["equal rows tie, and the lower index comes first"]["dense_bin_base64"]))
    place = {i: n for n, (i, _) in enumerate(hits)}
    score = dict(hits)
    twins = [(i, j) for i in range(len(codes)) for j in range(i + 1, len(codes))
             if np.array_equal(codes[i], codes[j]) and scales[i] == scales[j]]
    assert len(twins) >= 10
    for i, j in twins:
        assert score[i] == score[j]
        assert place[i] < place[j]
    # the sum runs from dimension 0 up: in any other order these would not give 0 and 1
    assert case["the order of the sum decides the result"]["hits"] == [[1, 1.0], [0, 0.0]]


def test_embed_cases_current(tmp_path):
    """The stored vectors were made on Apple silicon. The q8 file's integer kernels differ
    between processors, so another machine gives a close vector, not an equal one."""
    data = json.loads((SHARED / "embed_cases.json").read_text(encoding="utf-8"))
    entry = models_lock.load_lock()[ROLE]
    assert data["model"] == {
        "role": ROLE, "repo": entry["repo"], "revision": entry["revision"], "onnx": entry["onnx"]}
    cases = data["cases"]
    assert len(cases) == 10
    assert {c["kind"] for c in cases} == {"passage", "query"}
    e = Embedder(ROLE, cache_dir=tmp_path)  # an empty cache: the model itself is tested
    for c in cases:
        want = np.array(c["vector"], dtype=np.float32)
        assert want.shape == (384,)
        assert np.linalg.norm(want) == pytest.approx(c["norm"], abs=1e-4)
        got = e.embed_query(c["text"]) if c["kind"] == "query" else e.embed_passages([c["text"]])[0]
        assert cosine(got, want) >= 0.99, c["note"]
