"""Building the index of a snapshot, and keeping it on disk."""

from __future__ import annotations

import dataclasses
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest
from typer.testing import CliRunner

from inforce import models_lock
from inforce.cli import app
from inforce.index import build as build_module
from inforce.index.build import MissingContext, build_index, snapshot_hash
from inforce.index.chunker import embedder_role
from inforce.index.passages import index_text, rerank_text
from inforce.store import read_snapshot

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "tests" / "fixtures" / "snapshot"


@pytest.fixture(scope="module")
def snap():
    return read_snapshot(SNAPSHOT)


@pytest.fixture(scope="module")
def cache(tmp_path_factory):
    return tmp_path_factory.mktemp("index")


@pytest.fixture(scope="module")
def built(snap, cache):
    return build_index(snap, "breadcrumb", cache_dir=cache)


def test_every_part_covers_the_same_chunks(built):
    n = len(built.chunks)
    assert n > 10
    assert built.variant == "breadcrumb"
    assert built.texts == [index_text(c, "breadcrumb") for c in built.chunks]
    assert built.reads == [rerank_text(c, "breadcrumb") for c in built.chunks]
    assert len(built.bm25.lengths) == len(built.codes) == len(built.scales) == n
    assert set(built.idf) == set(built.bm25.vocab)
    assert built.idf["ticket"] == float(built.bm25.idf[built.bm25.vocab.index("ticket")])
    assert built.colbert is None
    assert not built.cache_hit


def test_doc_chunks_are_the_places_of_a_document(built):
    at = built.doc_chunks["rbi:nt:13755"]
    assert [built.chunks[i].chunk_id for i in at] == ["rbi:nt:13755#0001", "rbi:nt:13755#0002"]
    assert "rbi:nt:12835" not in built.doc_chunks


def test_refs_name_documents_and_stubs(built):
    assert built.refs["RBI/2026-27/306"] == ["rbi:nt:13755"]
    assert built.refs["DOR.STR.REC.258/21.04.177/2026-27"] == ["rbi:nt:13755"]
    assert built.refs["DOR.MCS.REC.17/01.01.003/2025-26"] == ["rbi:nt:12835"]
    assert built.refs["FIDD.CO.PLAN.BC.5/04.09.01/2020-21"] == [
        "rbi:ref:FIDD.CO.PLAN.BC.5/04.09.01/2020-21"]
    # a number with no year comes back every year, so it names nothing
    assert not [k for k in built.refs if "SERIES" in k]


def test_a_second_build_reads_the_files_and_is_the_same(snap, built, cache, monkeypatch):
    def never(*_a, **_k):
        raise AssertionError("not read from the cache")

    monkeypatch.setattr(build_module, "build_bm25", never)
    monkeypatch.setattr(build_module, "index_chunks", never)
    again = build_index(snap, "breadcrumb", cache_dir=cache)
    assert again.cache_hit
    assert again.chunks == built.chunks and again.texts == built.texts
    assert again.idf == built.idf and again.refs == built.refs
    assert np.array_equal(again.bm25.scores, built.bm25.scores)
    assert np.array_equal(again.codes, built.codes)
    assert np.array_equal(again.scales, built.scales)


def test_the_files_are_named_by_variant_and_snapshot(snap, built, cache):
    (folder,) = cache.iterdir()
    assert folder.name == f"breadcrumb-{snapshot_hash(snap)}"
    assert {p.name for p in folder.iterdir()} == {
        "chunks.jsonl", "bm25.bin", "bm25-vocab.json", "dense.bin", "sha256.json"}


@pytest.mark.parametrize("damage", ["bm25.bin", "dense.bin", "chunks.jsonl", "sha256.json"])
def test_a_damaged_file_is_made_again(snap, built, tmp_path, damage):
    build_index(snap, "breadcrumb", cache_dir=tmp_path)
    (folder,) = tmp_path.iterdir()
    good = (folder / damage).read_bytes()
    (folder / damage).write_bytes(good[: len(good) // 2])
    again = build_index(snap, "breadcrumb", cache_dir=tmp_path)
    assert not again.cache_hit
    assert again.chunks == built.chunks
    assert (folder / damage).read_bytes() == good


def test_a_missing_chunk_row_is_noticed(snap, tmp_path):
    build_index(snap, "breadcrumb", cache_dir=tmp_path)
    (folder,) = tmp_path.iterdir()
    rows = (folder / "chunks.jsonl").read_text(encoding="utf-8").split("\n")
    (folder / "chunks.jsonl").write_text("\n".join(rows[1:]), encoding="utf-8")
    assert not build_index(snap, "breadcrumb", cache_dir=tmp_path).cache_hit


def swap_rows(data: bytes) -> bytes:
    a, b, *rest = data.split(b"\n")
    return b"\n".join([b, a, *rest])


def flip_a_byte(data: bytes) -> bytes:
    return data[:100] + bytes([data[100] ^ 1]) + data[101:]


@pytest.mark.parametrize(("name", "damage"), [
    ("chunks.jsonl", swap_rows), ("dense.bin", flip_a_byte), ("bm25-vocab.json", lambda _: b"[]"),
    ("sha256.json", lambda _: b"[]"), ("sha256.json", lambda _: b"{}")])
def test_a_file_of_the_right_shape_with_other_content_is_made_again(
        snap, built, tmp_path, name, damage):
    build_index(snap, "breadcrumb", cache_dir=tmp_path)
    (folder,) = tmp_path.iterdir()
    good = (folder / name).read_bytes()
    (folder / name).write_bytes(damage(good))
    again = build_index(snap, "breadcrumb", cache_dir=tmp_path)
    assert not again.cache_hit
    assert again.chunks == built.chunks and np.array_equal(again.codes, built.codes)
    assert (folder / name).read_bytes() == good
    assert build_index(snap, "breadcrumb", cache_dir=tmp_path).cache_hit


def test_the_hash_follows_what_is_indexed(snap):
    doc = snap.docs[0]
    para = dataclasses.replace(doc.paragraphs[0], text="Changed")
    other = dataclasses.replace(doc, paragraphs=[para, *doc.paragraphs[1:]])
    changed = dataclasses.replace(snap, docs=[other, *snap.docs[1:]])
    assert snapshot_hash(changed) != snapshot_hash(snap)
    assert snapshot_hash(dataclasses.replace(snap, docs=snap.docs[::-1])) == snapshot_hash(snap)
    # statuses and references are read from the snapshot each time, never from the cache
    assert snapshot_hash(dataclasses.replace(snap, edges=[], stubs=[])) == snapshot_hash(snap)


def test_the_hash_follows_the_model_files(snap, monkeypatch):
    before = snapshot_hash(snap)
    lock, role = models_lock.load_lock(), embedder_role()
    entry = lock[role]
    changed = {**entry, "files": {**entry["files"], entry["onnx"]: "0" * 64}}
    monkeypatch.setattr(models_lock, "load_lock", lambda *_a, **_k: {**lock, role: changed})
    assert snapshot_hash(snap) != before


def test_the_hash_follows_the_code(snap, tmp_path, monkeypatch):
    before = snapshot_hash(snap)
    copy = tmp_path / "index"
    shutil.copytree(Path(build_module.__file__).parent, copy)
    monkeypatch.setattr(build_module, "__file__", str(copy / "build.py"))
    assert snapshot_hash(snap) == before
    with (copy / "tokenize.py").open("a", encoding="utf-8") as f:
        f.write("# changed\n")
    assert snapshot_hash(snap) != before


# ------------------------------------------------------------------ model-written context


def test_the_context_variant_needs_its_file(snap, tmp_path):
    with pytest.raises(MissingContext, match="llm_context.jsonl") as exc:
        build_index(snap, "breadcrumb_llm", cache_dir=tmp_path, snapshot_dir=tmp_path)
    assert "inforce index llm-context" in str(exc.value)
    assert not list(tmp_path.iterdir())


def write_contexts(folder: Path, chunks, text: str) -> None:
    (folder / "llm_context.jsonl").write_text("".join(
        json.dumps({"chunk_id": c.chunk_id, "context": text}) + "\n" for c in chunks),
        encoding="utf-8")


def test_the_context_variant_needs_every_chunk(snap, built, tmp_path):
    write_contexts(tmp_path, built.chunks[1:], "Made up.")
    with pytest.raises(MissingContext, match="1 of the .* chunks"):
        build_index(snap, "breadcrumb_llm", cache_dir=tmp_path / "c", snapshot_dir=tmp_path)


def test_the_context_is_searched_and_never_shown(snap, built, tmp_path):
    write_contexts(tmp_path, built.chunks, "Zqxword one.")
    got = build_index(snap, "breadcrumb_llm", cache_dir=tmp_path / "c", snapshot_dir=tmp_path)
    assert "zqxword" in got.idf
    assert got.chunks == built.chunks
    write_contexts(tmp_path, built.chunks, "Other words.")  # another file is another index
    again = build_index(snap, "breadcrumb_llm", cache_dir=tmp_path / "c", snapshot_dir=tmp_path)
    assert not again.cache_hit and "zqxword" not in again.idf


# ------------------------------------------------------------------ late interaction


def test_late_interaction_without_its_package_says_what_to_install(snap, cache, monkeypatch):
    monkeypatch.setitem(sys.modules, "pylate", None)
    with pytest.raises(ImportError, match="uv run --group spike"):
        build_index(snap, "breadcrumb", cache_dir=cache, late_interaction=True)


# ------------------------------------------------------------------ the command


def run(*args: str):
    return CliRunner().invoke(app, ["index", "build", *args])


def test_command_builds_one_variant(built, cache):
    res = run("--snapshot", str(SNAPSHOT), "--cache-dir", str(cache))
    assert res.exit_code == 0, res.output
    (row,) = [json.loads(x) for x in res.stdout.splitlines()]
    assert row["variant"] == "breadcrumb"
    assert (row["chunks"], row["documents"], row["cached"]) == (len(built.chunks), 8, True)


def test_command_builds_all_it_can_and_says_what_is_missing(tmp_path):
    res = run("--variant", "all", "--snapshot", str(SNAPSHOT), "--cache-dir", str(tmp_path))
    assert res.exit_code == 1
    assert [json.loads(x)["variant"] for x in res.stdout.splitlines()] == ["text", "breadcrumb"]
    assert "breadcrumb_llm not built" in res.stderr and "llm_context.jsonl" in res.stderr


def test_command_refuses_the_context_variant_without_its_file(tmp_path):
    res = run("--variant", "breadcrumb_llm", "--snapshot", str(SNAPSHOT),
              "--cache-dir", str(tmp_path))
    assert res.exit_code == 1
    assert res.stdout == "" and "llm_context.jsonl" in res.stderr


def test_command_errors(tmp_path):
    assert run("--variant", "words", "--snapshot", str(SNAPSHOT)).exit_code == 1
    res = run("--snapshot", str(tmp_path / "none"))
    assert res.exit_code == 1 and "no snapshot" in res.stderr
