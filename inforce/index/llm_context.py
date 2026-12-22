"""One or two model-written sentences per chunk that place it in its document.

They exist for one offline comparison: does the ``breadcrumb_llm`` index variant find more than
``breadcrumb``? They help retrieval only. They are never shown, never part of ``Chunk.text``,
and never put in the bundle the web app downloads.

``generate`` asks about each document in turn, up to 25 of its chunks a call, with the whole
document in the prompt (``prompts/llm_context.md``, version PROMPT_VERSION, through
inforce.llm.run_batch, cached and logged). Both the document and the chunks are page text, so
both go in as delimited data. The answer cache is keyed on the items, so each item carries the
hash of the document it was asked with; the hash is not shown to the model.

A context must be text of 1 to MAX_CHARS characters. One that is not is asked for once more, and
then reported. Contexts are written to ``llm_context.jsonl`` in the snapshot folder, one row per
chunk: ``chunk_id, context, model, cli_version, date, prompt_version``. A run with no usable
answer leaves the old file alone.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING, Any

from inforce import llm
from inforce.index.chunker import count_tokens, load_tokenizer
from inforce.index.passages import index_chunks
from inforce.models import Chunk, Doc
from inforce.store import SNAPSHOT_DIR, Snapshot

if TYPE_CHECKING:
    from tokenizers import Tokenizer

TASK = "llm_context"
PROMPT_VERSION = "1"
PROMPT_PATH = Path(__file__).resolve().parents[2] / "prompts" / f"{TASK}.md"
CONTEXT_FILE = "llm_context.jsonl"
MAX_CHARS = 600  # two long sentences


@dataclass
class ContextResult:
    rows: list[dict[str, Any]]
    failed: dict[str, str]  # chunk id -> why it has no context
    counts: dict[str, Any]


def _by_doc(snap: Snapshot, tok: Tokenizer) -> list[tuple[Doc, list[Chunk]]]:
    docs = {d.doc_id: d for d in snap.docs}
    return [
        (docs[doc_id], list(chunks))
        for doc_id, chunks in groupby(index_chunks(snap, tok), key=lambda c: c.doc_id)
    ]


def _document(doc: Doc) -> dict[str, str]:
    return {"doc_id": doc.doc_id, "title": doc.title, "text": doc.text}


def render(document: dict[str, str], items: list[dict]) -> str:
    """The prompt, then the document and the chunks, each as delimited untrusted data."""
    prompt = PROMPT_PATH.read_text(encoding="utf-8").strip()
    chunks = [{"id": it["id"], "text": it["text"]} for it in items]
    return f"{prompt}\n\n{llm.untrusted_block([document])}\n\n{llm.untrusted_block(chunks)}"


def _context(output: dict) -> str | None:
    """The answer's context on one line, or None if it is not usable."""
    value = output.get("context")
    if not isinstance(value, str):
        return None
    value = " ".join(value.split())
    return value if 0 < len(value) <= MAX_CHARS else None


def plan(snap: Snapshot, tok: Tokenizer) -> dict[str, int]:
    """What a run with an empty cache would send. Tokens are the embedder's, so an estimate."""
    groups = _by_doc(snap, tok)
    calls = tokens = largest = 0
    for doc, chunks in groups:
        n = -(-len(chunks) // llm.BATCH_SIZE)
        size = count_tokens(tok, doc.text)
        calls += n
        tokens += n * size + sum(c.tokens for c in chunks)
        largest = max(largest, size)
    return {
        "documents": len(groups),
        "chunks": sum(len(chunks) for _, chunks in groups),
        "calls": calls,
        "input_tokens_estimate": tokens,
        "largest_document_tokens_estimate": largest,
    }


def generate(
    snap: Snapshot,
    backend: llm.Backend = "claude",
    *,
    tok: Tokenizer | None = None,
    out_dir: str | Path = SNAPSHOT_DIR,
    cache_dir: str | Path = Path("data/cache/llm"),
    runner: llm.Runner | None = None,
    config: dict | None = None,
    run_date: str | None = None,
) -> ContextResult:
    """Write ``llm_context.jsonl`` for the indexed chunks of ``snap`` (see the module
    docstring). Raises inforce.llm.LLMConfigError if the backend is not configured."""
    rows: list[dict[str, Any]] = []
    failed: dict[str, str] = {}
    cost = 0.0
    groups = _by_doc(snap, tok or load_tokenizer())
    for doc, chunks in groups:
        document = _document(doc)
        digest = hashlib.sha256(llm.canonical_json(document).encode("utf-8")).hexdigest()
        done: dict[str, dict[str, Any]] = {}
        todo = [{"id": c.chunk_id, "text": c.text, "document": digest} for c in chunks]
        for attempt in (1, 2):
            results = llm.run_batch(
                TASK, PROMPT_VERSION, [{**it, "attempt": attempt} for it in todo],
                lambda items, document=document: render(document, items), backend,
                cache_dir=Path(cache_dir), runner=runner, config=config, run_date=run_date,
            )
            cost += sum(r.cost_usd or 0 for i, r in enumerate(results)
                        if i % llm.BATCH_SIZE == 0 and not r.cached)
            again = []
            for it, r in zip(todo, results, strict=True):
                if r.output is None:
                    failed[r.item_id] = r.error or "no answer"
                    continue
                context = _context(r.output)
                if context is None:
                    failed[r.item_id] = f"the context is not text of 1 to {MAX_CHARS} characters"
                    again.append(it)
                    continue
                failed.pop(r.item_id, None)
                done[r.item_id] = {
                    "chunk_id": r.item_id, "context": context, "model": r.model,
                    "cli_version": r.cli_version, "date": r.date,
                    "prompt_version": PROMPT_VERSION,
                }
            todo = again
            if not todo:
                break
        rows += [done[c.chunk_id] for c in chunks if c.chunk_id in done]
    if rows:
        _write(Path(out_dir) / CONTEXT_FILE, rows)
    counts = {"documents": len(groups), "chunks": sum(len(c) for _, c in groups),
              "written": len(rows), "failed": len(failed), "cost_usd": round(cost, 6)}
    return ContextResult(rows=rows, failed=failed, counts=counts)


def _write(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(
        "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8",
    )
    os.replace(tmp, path)


def read_contexts(path: str | Path) -> dict[str, str]:
    """``chunk_id`` to context, for ``index_text``."""
    # split on "\n" only: json leaves other line separators inside strings as they are
    lines = Path(path).read_text(encoding="utf-8").split("\n")
    return {r["chunk_id"]: r["context"] for r in map(json.loads, filter(None, lines))}
