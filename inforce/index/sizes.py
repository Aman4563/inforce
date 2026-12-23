"""inforce index sizes: what the index files weigh, for each variant, against the caps.

For each variant, the files are built and measured raw and gzip -9:

- ``chunks.json``: ``id, doc, text, bc, para_ids, start, end`` of each chunk, the same for every
  variant (``bc`` is the breadcrumb, for the reranker; a model-written context is never put in);
- ``bm25.bin`` and ``bm25-vocab.json`` (inforce.index.bm25), over the variant's text;
- ``dense.bin`` (inforce.index.dense), over the variant's text.

These are the local index's files. The web app gets no text and has other files, which
``inforce bundle build`` writes and measures (inforce.index.bundle).

The caps are the recorded ones, and are only reported against, never changed here:

- ``bundle_gzip``: 6 MB for every data file the web app downloads. The index is part of that;
  ``bundle_headroom`` is what it leaves for the documents, stubs, references and graph;
- ``visit``: 100 MB per visit, for everything evidence mode downloads by itself. The models,
  runtime and page JS are taken from the browser spike's record, and its data files are replaced
  by the ones built here.

``left_out`` names the pages with no rule on them (inforce.index.passages.opening_only).

``snapshot_files`` are the snapshot's own document and graph files, measured as they are stored.
The web app's versions are other files, so they only show the order of size.
``breadcrumb_llm`` is measured only if ``llm_context.jsonl`` exists.

``over_model_limit`` counts the texts the embedder has to cut at its token limit.
MB is 1,000,000 bytes.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from inforce import browser_config
from inforce.index.bm25 import build_bm25, postings_bytes, vocab_bytes
from inforce.index.chunker import embedder_role, load_tokenizer
from inforce.index.dense import CACHE_DIR, MAX_TOKENS, Embedder, dense_bytes, quantize_int8
from inforce.index.llm_context import CONTEXT_FILE, read_contexts
from inforce.index.passages import Variant, index_chunks, index_text, opening_only
from inforce.models import Chunk
from inforce.stats import _gzip
from inforce.store import SNAPSHOT_DIR, read_snapshot

if TYPE_CHECKING:
    from tokenizers import Tokenizer

BUNDLE_CAP_BYTES = 6_000_000  # gzip, every data file of the web app; models are outside it
RECORD_PATH = browser_config.ROOT / "docs" / "decisions" / "0001-browser-spike.json"
SNAPSHOT_FILES = ("docs.jsonl", "stubs.jsonl", "edges.jsonl")


def chunks_bytes(chunks: list[Chunk]) -> bytes:
    rows = [
        {"id": c.chunk_id, "doc": c.doc_id, "text": c.text, "bc": c.breadcrumb,
         "para_ids": c.para_ids, "start": c.start, "end": c.end}
        for c in chunks
    ]
    return json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _size(data: bytes) -> dict[str, int]:
    return {"raw": len(data), "gzip": _gzip(data)}


def index_sizes(
    snapshot_dir: str | Path = SNAPSHOT_DIR,
    *,
    tok: Tokenizer | None = None,
    cache_dir: str | Path = CACHE_DIR,
) -> dict[str, Any]:
    src = Path(snapshot_dir)
    role = embedder_role()
    snap = read_snapshot(src)
    chunks = index_chunks(snap, tok or load_tokenizer(role))
    embedder = Embedder(role, cache_dir=cache_dir)
    record = json.loads(RECORD_PATH.read_text(encoding="utf-8"))

    variants: list[Variant] = ["text", "breadcrumb"]
    contexts: dict[str, str] = {}
    if (src / CONTEXT_FILE).exists():
        variants.append("breadcrumb_llm")
        contexts = read_contexts(src / CONTEXT_FILE)

    chunks_json = _size(chunks_bytes(chunks))
    out: dict[str, Any] = {}
    for variant in variants:
        texts = [index_text(c, variant, contexts) for c in chunks]
        bm25 = build_bm25(texts)
        files = {
            "chunks.json": chunks_json,
            "bm25.bin": _size(postings_bytes(bm25)),
            "bm25-vocab.json": _size(vocab_bytes(bm25)),
            "dense.bin": _size(dense_bytes(*quantize_int8(embedder.embed_passages(texts)))),
        }
        total = sum(f["gzip"] for f in files.values())
        visit = {}
        for backend in browser_config.BACKENDS:
            parts = browser_config.download_parts(record, backend, role)
            visit[backend] = parts["total"] - parts["data"] + total
        out[variant] = {
            "files": files,
            "terms": len(bm25.vocab),
            "postings": len(bm25.doc_ids),
            "index_raw": sum(f["raw"] for f in files.values()),
            "index_gzip": total,
            "bundle_headroom": BUNDLE_CAP_BYTES - total,
            "visit": visit,
            "over_model_limit": sum(embedder.exceeds_limit(t) for t in texts),
        }
    return {
        "snapshot": str(snapshot_dir),
        "documents": len({c.doc_id for c in chunks}),
        "left_out": sorted(d.doc_id for d in snap.docs if opening_only(d)),
        "chunks": len(chunks),
        "embedder": role,
        "model_token_limit": MAX_TOKENS,
        "caps": {"bundle_gzip": BUNDLE_CAP_BYTES, "visit": browser_config.CAP_BYTES},
        "variants": out,
        "snapshot_files": {
            f: _size((src / f).read_bytes()) for f in SNAPSHOT_FILES if (src / f).exists()
        },
    }
