"""inforce stats: sizes of whatever snapshot exists, here one written from the six goldens.

These numbers describe the golden documents only, never the corpus.
"""

from __future__ import annotations

import dataclasses
import gzip
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from inforce import models_lock
from inforce.cli import app
from inforce.index.chunker import chunk_doc, embedder_role, load_tokenizer
from inforce.ingest.rbi_pages import parse_page
from inforce.ingest.scope import MD_URL, PageTarget
from inforce.models import Doc
from inforce.stats import COLBERT_BYTES_PER_TOKEN, corpus_stats, dense_int8_bytes
from inforce.store import Snapshot, read_snapshot, write_snapshot

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "tests" / "golden"

KEYS = {
    "snapshot", "tokenizer", "max_tokens", "docs", "paragraphs", "words", "tokens", "chunks",
    "mean_chunk_tokens", "max_chunk_tokens", "split_paragraphs", "chunks_ending_in_heading",
    "blocks_over_limit", "docs_ending_in_heading",
    "chunk_text_mb", "chunk_text_mb_gzip",
    "chunks_json_mb", "chunks_json_mb_gzip", "dense_dim", "dense_int8_mb_estimate",
    "colbert_1bit_mb_estimate",
}


@pytest.fixture(scope="module")
def snap_dir(tmp_path_factory) -> Path:
    docs = [
        Doc.from_dict(json.loads(p.read_text(encoding="utf-8")))
        for p in sorted(GOLDEN.glob("*.json"))
    ]
    out = tmp_path_factory.mktemp("golden") / "snap"
    write_snapshot(Snapshot(docs=docs), out)
    return out


def test_stats_on_golden_snapshot(snap_dir):
    out = corpus_stats(snap_dir)
    assert set(out) == KEYS
    tok = load_tokenizer()
    snap = read_snapshot(snap_dir)
    chunks = [c for d in snap.docs for c in chunk_doc(d, tok)]
    texts = [c.text for c in chunks]
    tokens = sum(c.tokens for c in chunks)
    assert out["docs"] == 6
    assert out["paragraphs"] == sum(len(d.paragraphs) for d in snap.docs)
    assert out["words"] == sum(len(d.text.split()) for d in snap.docs)
    assert out["chunks"] == len(chunks)
    assert out["tokens"] == tokens
    assert out["max_chunk_tokens"] == max(c.tokens for c in chunks) <= 350
    assert out["mean_chunk_tokens"] == round(tokens / len(chunks), 1)
    # no golden paragraph is over 350 tokens, and none of the six ends with a heading
    assert out["split_paragraphs"] == 0
    assert out["chunks_ending_in_heading"] == 0
    assert out["blocks_over_limit"] == out["docs_ending_in_heading"] == 0
    raw = "\n\n".join(texts).encode("utf-8")  # one text, measured raw and gzipped
    assert out["chunk_text_mb"] == round(len(raw) / 1e6, 6)
    assert out["chunk_text_mb_gzip"] == round(len(gzip.compress(raw, 9, mtime=0)) / 1e6, 6)
    assert out["chunks_json_mb_gzip"] < out["chunks_json_mb"]
    assert out["dense_dim"] == 384
    assert out["dense_int8_mb_estimate"] == round(dense_int8_bytes(len(chunks), 384) / 1e6, 6)
    assert out["colbert_1bit_mb_estimate"] == round(tokens * COLBERT_BYTES_PER_TOKEN / 1e6, 6)
    lock = models_lock.load_lock()
    role = embedder_role()
    assert out["tokenizer"] == {
        "role": role,
        "repo": lock[role]["repo"],
        "revision": lock[role]["revision"],
        "special_tokens": False,
    }
    assert out["max_tokens"] == 350


def test_stats_counts_splits_and_heading_ends(tmp_path):
    """md12958's definition (14)(ii) (361 tokens) is the one paragraph split at 350; cut after
    "F. Issuance and Listing", md12951 ends with headings, which stay in its last chunk."""
    html = (ROOT / "tests" / "fixtures" / "rbi" / "md12958.html").read_text(encoding="utf-8")
    target = PageTarget("rbi:md:12958", MD_URL.format(id=12958), "md_current", ["nbfc"])
    md12951 = Doc.from_dict(json.loads((GOLDEN / "md12951.json").read_text(encoding="utf-8")))
    k = next(i for i, p in enumerate(md12951.paragraphs) if p.text == "F. Issuance and Listing")
    cut = dataclasses.replace(md12951, paragraphs=md12951.paragraphs[: k + 1])
    write_snapshot(Snapshot(docs=[parse_page(html, target), cut]), tmp_path / "snap")
    out = corpus_stats(tmp_path / "snap")
    assert out["split_paragraphs"] == 1
    assert out["chunks_ending_in_heading"] == out["docs_ending_in_heading"] == 1
    assert out["blocks_over_limit"] == 1  # clause (ii)


def test_dense_int8_bytes_matches_the_spike_layout():
    # the spike's dense_embedder_alt.bin for 1,717 chunks was 666,204 bytes
    assert dense_int8_bytes(1717, 384) == 666_204
    assert dense_int8_bytes(3, 3) == 8 + 9 + 3 + 12  # codes padded to 4 bytes


def test_stats_cli(snap_dir):
    result = CliRunner().invoke(app, ["stats", "--snapshot", str(snap_dir)])
    assert result.exit_code == 0, result.output
    out = json.loads(result.stdout)
    assert set(out) == KEYS
    assert out["docs"] == 6
    assert out["snapshot"] == str(snap_dir)


def test_stats_cli_without_a_snapshot(tmp_path):
    result = CliRunner().invoke(app, ["stats", "--snapshot", str(tmp_path / "none")])
    assert result.exit_code == 1
    assert "no snapshot" in result.stderr
