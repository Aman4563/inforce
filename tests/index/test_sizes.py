"""inforce index sizes: the files a visitor would download, per index variant."""

from __future__ import annotations

import dataclasses
import gzip
import json

import pytest
from index_fixtures import golden_chunks, golden_docs
from typer.testing import CliRunner

from inforce.browser_config import CAP_BYTES
from inforce.cli import app
from inforce.index.bm25 import build_bm25, postings_bytes
from inforce.index.chunker import load_tokenizer
from inforce.index.llm_context import CONTEXT_FILE
from inforce.index.passages import index_text
from inforce.index.sizes import BUNDLE_CAP_BYTES, RECORD_PATH, chunks_bytes, index_sizes
from inforce.store import Snapshot, write_snapshot


@pytest.fixture(scope="module")
def snap_dir(tmp_path_factory):
    out = tmp_path_factory.mktemp("snap")
    write_snapshot(Snapshot(docs=list(golden_docs())), out)
    return out


@pytest.fixture(scope="module")
def sizes(snap_dir):
    return index_sizes(snap_dir, tok=load_tokenizer())


def test_caps_are_the_recorded_ones(sizes):
    assert BUNDLE_CAP_BYTES == 6_000_000
    assert sizes["caps"] == {"bundle_gzip": 6_000_000, "visit": CAP_BYTES}


def test_each_file_is_measured(sizes):
    assert sizes["chunks"] == 12
    assert list(sizes["variants"]) == ["text", "breadcrumb"]
    n = len(golden_chunks())
    for name, row in sizes["variants"].items():
        files = row["files"]
        assert list(files) == ["chunks.json", "bm25.bin", "bm25-vocab.json", "dense.bin"]
        assert files["dense.bin"]["raw"] == 8 + n * 384 + 4 * n
        data = postings_bytes(build_bm25([index_text(c, name) for c in golden_chunks()]))
        assert files["bm25.bin"] == {
            "raw": len(data), "gzip": len(gzip.compress(data, 9, mtime=0))}
        assert row["index_gzip"] == sum(f["gzip"] for f in files.values())
        assert row["bundle_headroom"] == 6_000_000 - row["index_gzip"]
        assert row["over_model_limit"] == 0


def test_visit_totals_replace_only_the_data_files_of_the_browser_record(sizes):
    """The models, runtime and page JS are the browser record's; the data is what we built."""
    from inforce import browser_config

    record = json.loads(RECORD_PATH.read_text(encoding="utf-8"))
    row = sizes["variants"]["breadcrumb"]
    for backend in ("webgpu", "wasm"):
        parts = browser_config.download_parts(record, backend, "embedder_alt")
        assert row["visit"][backend] == parts["total"] - parts["data"] + row["index_gzip"]


def test_pages_left_out_are_named(tmp_path):
    doc = golden_docs()[4]
    assert doc.doc_id == "rbi:nt:13755"
    paras = [doc.paragraphs[i] for i in (0, 1, 2, 4)]
    page = dataclasses.replace(doc, doc_id="rbi:nt:12550", paragraphs=[
        dataclasses.replace(p, doc_id="rbi:nt:12550", para_id=f"rbi:nt:12550/{n:04d}", ordinal=n)
        for n, p in enumerate(paras, 1)])
    write_snapshot(Snapshot(docs=[page, doc]), tmp_path)
    got = index_sizes(tmp_path, tok=load_tokenizer())
    assert got["left_out"] == ["rbi:nt:12550"]
    assert (got["documents"], got["chunks"]) == (1, 2)


def test_chunks_json_holds_the_verbatim_text():
    rows = json.loads(chunks_bytes(list(golden_chunks())))
    c = golden_chunks()[1]
    assert rows[1] == {"id": c.chunk_id, "doc": c.doc_id, "text": c.text, "bc": c.breadcrumb,
                       "para_ids": c.para_ids, "start": c.start, "end": c.end}


def test_the_context_variant_is_measured_only_with_real_contexts(tmp_path):
    write_snapshot(Snapshot(docs=list(golden_docs())), tmp_path)
    (tmp_path / CONTEXT_FILE).write_text(
        "".join(json.dumps({"chunk_id": c.chunk_id, "context": "Lending targets."}) + "\n"
                for c in golden_chunks()), encoding="utf-8")
    got = index_sizes(tmp_path, tok=load_tokenizer())
    assert list(got["variants"]) == ["text", "breadcrumb", "breadcrumb_llm"]
    a, b = got["variants"]["breadcrumb"], got["variants"]["breadcrumb_llm"]
    assert b["files"]["bm25.bin"]["raw"] > a["files"]["bm25.bin"]["raw"]
    assert b["files"]["chunks.json"] == a["files"]["chunks.json"]  # no context is shipped


def test_cli(snap_dir, tmp_path):
    r = CliRunner().invoke(app, ["index", "sizes", "--snapshot", str(snap_dir)])
    assert r.exit_code == 0, r.output
    assert json.loads(r.stdout)["chunks"] == 12
    assert CliRunner().invoke(app, ["index", "sizes", "--snapshot", str(tmp_path)]).exit_code == 1
