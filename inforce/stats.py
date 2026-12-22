"""inforce stats: corpus sizes over whatever snapshot exists (default data/snapshot/rbi).

Measured: documents, paragraphs, words (whitespace-separated, over each Doc.text), chunks and
their tokens (the active embedder's tokenizer, no special tokens; ``tokens`` is the sum over
chunks), and the chunk text in bytes, raw and gzip -9. Two text measures are given:

- ``chunk_text_mb``: the UTF-8 bytes of the chunk texts joined by blank lines, raw and gzipped
  (2,576,099 bytes raw for the spike's 1,717 research chunks);
- ``chunks_json_mb``: the spike's ``chunks.json`` layout (``id``, ``doc_id``, ``text``,
  ``tokens``): 2,734,799 bytes for the spike, and 706,208 gzip, the figure the browser spike's
  download cap counted.

The chunker's rules are re-checked on whatever is measured: ``split_paragraphs`` counts the
paragraphs that span more than one chunk (only those over the limit, with their headings, should),
and ``chunks_ending_in_heading`` the chunks whose last paragraph is a heading (only a document's
last chunk, when the document ends with headings, may). ``blocks_over_limit`` (a paragraph with the
headings that lead into it, over the limit on its own) and ``docs_ending_in_heading`` are what those
two counts are compared with.

Estimates, computed rather than measured, carry ``_estimate`` in their names:

- ``dense_int8_mb_estimate``: the spike's ``dense.bin`` layout for one vector per chunk (u32 n,
  u32 dim, int8 codes padded to 4 bytes, f32 scales), dim from the embedder's pinned config.json;
  raw bytes, since no vectors are built here;
- ``colbert_1bit_mb_estimate``: tokens × 6 bytes (48 dimensions at 1 bit), raw. It counts
  embedder tokens, not ColBERT tokens: on the spike's chunks the bge tokenizer gave 539,968
  against ColBERT's 500,465, so it runs high.

MB is 1,000,000 bytes, as in the browser spike's download cap.
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

from inforce import browser_config, models_lock
from inforce.index.chunker import (
    MAX_TOKENS,
    blocks_over_limit,
    chunk_doc,
    embedder_role,
    load_tokenizer,
)
from inforce.store import SNAPSHOT_DIR, read_snapshot

MB = 1_000_000
COLBERT_BYTES_PER_TOKEN = 6  # the colbert role's 48 dimensions at 1 bit (the spike's colbert_dim)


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
    chunks = []
    split = ending_in_heading = over = docs_heading = 0
    for d in snap.docs:
        doc_chunks = chunk_doc(d, tok, max_tokens)
        kind = {p.para_id: p.kind for p in d.paragraphs}
        spans: dict[str, int] = {}
        for c in doc_chunks:
            for pid in c.para_ids:
                spans[pid] = spans.get(pid, 0) + 1
            ending_in_heading += kind[c.para_ids[-1]] == "heading"
        split += sum(1 for n in spans.values() if n > 1)
        over += blocks_over_limit(d, tok, max_tokens)
        docs_heading += bool(d.paragraphs) and d.paragraphs[-1].kind == "heading"
        chunks.extend(doc_chunks)
    texts = [c.text for c in chunks]
    joined = "\n\n".join(texts).encode("utf-8")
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
        "split_paragraphs": split,
        "chunks_ending_in_heading": ending_in_heading,
        "blocks_over_limit": over,
        "docs_ending_in_heading": docs_heading,
        "chunk_text_mb": _mb(len(joined)),
        "chunk_text_mb_gzip": _mb(_gzip(joined)),
        "chunks_json_mb": _mb(len(chunks_json)),
        "chunks_json_mb_gzip": _mb(_gzip(chunks_json)),
        "dense_dim": dim,
        "dense_int8_mb_estimate": _mb(dense_int8_bytes(len(chunks), dim)),
        "colbert_1bit_mb_estimate": _mb(tokens * COLBERT_BYTES_PER_TOKEN),
    }
