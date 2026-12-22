"""Late interaction. PyLate is optional and not installed in CI, where the model tests skip."""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12951

from __future__ import annotations

import copy
import importlib.metadata
import struct
import sys

import numpy as np
import pytest

from inforce import models_lock
from inforce.index.colbert import ColbertScorer

TEXTS = [
    "The Chief Compliance Officer shall certify the data.",
    "The minimum ticket size for issuance of securitisation notes shall be 1 crore.",
    "Loans to staff carry a weight of 100 per cent.",
]
Q = "minimum ticket size for securitisation notes"


def test_without_the_package_the_error_says_what_to_do(monkeypatch):
    monkeypatch.setitem(sys.modules, "pylate", None)
    with pytest.raises(ImportError, match="uv run --group spike"):
        ColbertScorer()


def bare(vectors, offsets) -> ColbertScorer:
    """A scorer with these passage vectors and no model."""
    s = object.__new__(ColbertScorer)
    s._vectors = np.array(vectors, dtype=np.float32)
    s._offsets = np.array(offsets, dtype=np.int64)
    return s


def test_rescore_sums_each_question_tokens_best_match(monkeypatch):
    s = bare([[1, 0], [0, 1], [1, 0], [1, 0], [0, 1]], [0, 2, 3, 5])
    monkeypatch.setattr(ColbertScorer, "_encode", lambda *_a, **_k: [
        np.array([[1, 0], [0, 2]], dtype=np.float32)])
    assert s.rescore(Q, [2, 1, 0], 3) == [(0, 3.0), (2, 3.0), (1, 1.0)]  # a tie: lower first
    assert s.rescore(Q, [2, 1], 1) == [(2, 3.0)]
    assert s.rescore(Q, [], 5) == []


def test_kept_vectors_are_for_one_version_of_the_package(tmp_path, monkeypatch):
    calls = []

    def encode(_self, texts, *, is_query):
        calls.append(len(texts))
        return [np.ones((1, 2), dtype=np.float32) for _ in texts]

    monkeypatch.setattr(ColbertScorer, "_encode", encode)
    for version, runs in (("1.6.0", 1), ("1.6.0", 1), ("1.7.0", 2)):
        s = bare([[0, 0]], [0, 1])
        s._pins, s._version = {"model.safetensors": "0" * 64}, version
        s.build(TEXTS, cache_dir=tmp_path)
        assert len(calls) == runs


def test_write_1bit(tmp_path):
    s = bare([[0.5, -1, 0, 1, 0, 0, 0, 0], [-1] * 7 + [1]], [0, 1, 1, 2])
    s.write_1bit(tmp_path / "x.bin")
    assert (tmp_path / "x.bin").read_bytes() == (
        b"CB1\0" + struct.pack("<II4I", 3, 8, 0, 1, 1, 2) + bytes([0b00001001, 0b10000000]))


def test_a_file_that_is_not_the_pinned_one_is_refused():
    pytest.importorskip("pylate")
    lock = copy.deepcopy(models_lock.load_lock())
    lock["colbert"]["files"]["model.safetensors"] = "0" * 64
    with pytest.raises(models_lock.ModelHashError):
        ColbertScorer(lock=lock)


def test_the_model_ranks_the_answer_first_and_keeps_its_vectors(tmp_path, monkeypatch):
    pytest.importorskip("pylate")
    s = ColbertScorer()
    assert s._version == importlib.metadata.version("pylate")
    s.build(TEXTS, cache_dir=tmp_path)
    got = s.rescore(Q, [0, 1, 2], 2)
    assert got[0][0] == 1 and len(got) == 2

    again = ColbertScorer()
    encode = ColbertScorer._encode

    def questions_only(self, texts, *, is_query):
        assert is_query, "the passages were encoded again"
        return encode(self, texts, is_query=is_query)

    monkeypatch.setattr(ColbertScorer, "_encode", questions_only)
    again.build(TEXTS, cache_dir=tmp_path)
    assert again.rescore(Q, [0, 1, 2], 2) == got
    with pytest.raises(AssertionError):
        again.build(TEXTS[:2], cache_dir=tmp_path)  # other passages: not the kept vectors
