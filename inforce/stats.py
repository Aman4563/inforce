"""inforce stats: corpus sizes over whatever snapshot exists (default data/snapshot/rbi).

Measured: documents, paragraphs, words (whitespace-separated, over each Doc.text), chunks and
their tokens (the active embedder's tokenizer, no special tokens; ``tokens`` is the sum over
chunks), and the chunk text in bytes, raw and gzip -9. Two text measures are given so later
figures compare like with like:

- ``chunk_text_mb``: the UTF-8 bytes of the chunk texts, the measure of design §4's 2.58 MB
  (the spike's 1,717 research chunks hold 2,572,667 bytes of text); its gzip is over the texts
  joined by newlines;
- ``chunks_json_mb``: the spike's ``chunks.json`` layout (``id``, ``doc_id``, ``text``,
  ``tokens``), whose gzip the G1 download cap counted (706,208 bytes for the spike).

Estimates, computed rather than measured, carry ``_estimate`` in their names:

- ``dense_int8_mb_estimate``: the spike's ``dense.bin`` layout for one vector per chunk (u32 n,
  u32 dim, int8 codes padded to 4 bytes, f32 scales), dim from the embedder's pinned config.json;
  raw bytes, since no vectors are built here;
- ``colbert_1bit_mb_estimate``: tokens × 6 bytes (48 dimensions at 1 bit), raw. It counts
  embedder tokens, not ColBERT tokens: on the spike's chunks those were 539,968 against 500,465,
  so it runs high.

MB is 1,000,000 bytes, as in the G1 cap.
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

from inforce import browser_config, models_lock
from inforce.index.chunker import MAX_TOKENS, chunk_doc, embedder_role, load_tokenizer
from inforce.store import SNAPSHOT_DIR, read_snapshot

MB = 1_000_000
COLBERT_BYTES_PER_TOKEN = 6  # 48 dimensions at 1 bit (mxbai-edge-colbert-v0-17m)


def dense_int8_bytes(n: int, dim: int) -> int:
    """Bytes of the spike's dense.bin for n vectors of dim: u32 n, u32 dim, int8 codes[n*dim]
    zero-padded to 4 bytes, f32 scales[n]."""
    return 8 + n * dim + (-n * dim) % 4 + 4 * n


def _mb(n: int) -> float:
    return round(n / MB, 6)


def _gzip(data: bytes) -> int:
    return len(gzip.compress(data, 9, mtime=0))


def corpus_stats(
    snapshot_dir: str | Path = SNAPSHOT_DIR,
    *,
    max_tokens: int = MAX_TOKENS,
    lock: dict | None = None,
    dest: str | Path = ".models",
    config_path: str | Path = browser_config.CONFIG_PATH,
) -> dict[str, Any]:
    lock = lock if lock is not None else models_lock.load_lock()
    role = embedder_role(config_path)
    tok = load_tokenizer(role, lock=lock, dest=dest)
    config = json.loads(models_lock.read_pinned(role, "config.json", dest=dest, lock=lock))
    dim = int(config["hidden_size"])

    snap = read_snapshot(snapshot_dir)
    chunks = [c for d in snap.docs for c in chunk_doc(d, tok, max_tokens)]
    texts = [c.text for c in chunks]
    tokens = sum(c.tokens for c in chunks)
    chunks_json = json.dumps(
        [{"id": c.chunk_id, "doc_id": c.doc_id, "text": c.text, "tokens": c.tokens} for c in chunks],
        ensure_ascii=False,
    ).encode("utf-8")
    return {
        "snapshot": str(snapshot_dir),
        "tokenizer": {
            "role": role,
            "repo": lock[role]["repo"],
            "revision": lock[role]["revision"],
            "special_tokens": False,
        },
        "max_tokens": max_tokens,
        "docs": len(snap.docs),
        "paragraphs": sum(len(d.paragraphs) for d in snap.docs),
        "words": sum(len(d.text.split()) for d in snap.docs),
        "tokens": tokens,
        "chunks": len(chunks),
        "mean_chunk_tokens": round(tokens / len(chunks), 1) if chunks else None,
        "max_chunk_tokens": max((c.tokens for c in chunks), default=None),
        "chunk_text_mb": _mb(sum(len(t.encode("utf-8")) for t in texts)),
        "chunk_text_mb_gzip": _mb(_gzip("\n".join(texts).encode("utf-8"))),
        "chunks_json_mb": _mb(len(chunks_json)),
        "chunks_json_mb_gzip": _mb(_gzip(chunks_json)),
        "dense_dim": dim,
        "dense_int8_mb_estimate": _mb(dense_int8_bytes(len(chunks), dim)),
        "colbert_1bit_mb_estimate": _mb(tokens * COLBERT_BYTES_PER_TOKEN),
    }
