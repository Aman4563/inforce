"""The search index of a snapshot: everything a question is run against.

``build_index`` chunks the snapshot (inforce.index.passages.index_chunks), indexes each chunk's
``index_text`` for the variant, by keyword and by int8 vector, and loads the models that read
questions. The files are kept in ``data/cache/index/<variant>-<snapshot hash>/``:

- ``chunks.jsonl``, ``bm25.bin``, ``bm25-vocab.json`` and ``dense.bin``;
- ``sha256.json``, the sha256 of each of those four;
- ``colbert.npy`` and ``colbert_offsets.npy``, if late interaction was asked for.

The hash covers all that decides those files: the documents, the contexts for
``breadcrumb_llm``, the code of ``inforce/index`` and ``inforce/textnorm.py``, the embedder's
pinned files and the onnxruntime version. If a file is missing, or is not byte for byte the one
that was written, all are made again. References are read from the snapshot each time.

``breadcrumb_llm`` needs a model-written context for every chunk (``llm_context.jsonl``).
Without it the build stops with MissingContext: it never falls back to another variant.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from inforce import models_lock, textnorm
from inforce.graph.status import ref_keys
from inforce.index.bm25 import Bm25Index, build_bm25, postings_bytes, read_bm25, vocab_bytes
from inforce.index.chunker import embedder_role, load_tokenizer
from inforce.index.dense import (
    CACHE_DIR as EMB_CACHE_DIR,
)
from inforce.index.dense import (
    Embedder,
    dense_bytes,
    quantize_int8,
    read_dense,
)
from inforce.index.llm_context import CONTEXT_FILE, read_contexts
from inforce.index.passages import Variant, index_chunks, index_text, rerank_text
from inforce.index.rerank import Reranker
from inforce.models import Chunk
from inforce.store import SNAPSHOT_DIR, Snapshot

if TYPE_CHECKING:
    from inforce.index.colbert import ColbertScorer

INDEX_CACHE_DIR = Path("data/cache/index")
HASHES = "sha256.json"
_REF = "rbi:ref:"


class MissingContext(ValueError):
    """The ``breadcrumb_llm`` variant was asked for, and not every chunk has a context."""


@dataclass(frozen=True)
class IndexBundle:
    """``texts[i]``, ``reads[i]``, ``codes[i]`` and text ``i`` of ``bm25`` all stand for
    ``chunks[i]``."""

    variant: Variant
    chunks: list[Chunk]
    texts: list[str]  # what was indexed: never shown
    reads: list[str]  # what the cross-encoder reads: never shown either
    bm25: Bm25Index | None  # None in an index read from the web app's files, like the reranker
    idf: dict[str, float]  # float32 values
    codes: np.ndarray
    scales: np.ndarray
    embedder: Embedder
    reranker: Reranker | None  # None in an index read from the web app's files
    colbert: ColbertScorer | None
    refs: dict[str, list[str]]  # canonical reference to the ids of documents and stubs
    cache_hit: bool = False
    # for an index without texts: the chunk that holds the quote of each AMENDS edge, by edge id
    stated_at: dict[str, int] | None = None

    @cached_property
    def doc_chunks(self) -> dict[str, list[int]]:
        """The places in ``chunks`` of each document's chunks, in order."""
        out: dict[str, list[int]] = {}
        for i, c in enumerate(self.chunks):
            out.setdefault(c.doc_id, []).append(i)
        return out


def snapshot_hash(snap: Snapshot, contexts: Mapping[str, str] | None = None) -> str:
    """16 hex digits that change with anything the index files depend on (module docstring)."""
    import onnxruntime

    h = hashlib.sha256()

    def add(value: object) -> None:
        h.update(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8"))
        h.update(b"\0")

    for doc in sorted(snap.docs, key=lambda d: d.doc_id):
        add(doc.to_dict())
    add(dict(contexts or {}))
    here = Path(__file__).resolve().parent
    code = [p for p in sorted(here.iterdir()) if p.suffix in (".py", ".txt")]
    for path in (*code, Path(textnorm.__file__)):
        add([path.name, hashlib.sha256(path.read_bytes()).hexdigest()])
    role = embedder_role()
    add([role, models_lock.load_lock()[role], onnxruntime.__version__])
    return h.hexdigest()[:16]


def ref_map(snap: Snapshot) -> dict[str, list[str]]:
    """Every reference with a year, in its canonical form, to the documents and stubs that carry
    it: documents first, each kind by id. A reference two circulars share names both."""
    out: dict[str, list[str]] = {}

    def add(keys: list[str], node: str) -> None:
        for key in keys:
            nodes = out.setdefault(key, [])
            if node not in nodes:
                nodes.append(node)

    for doc in sorted(snap.docs, key=lambda d: d.doc_id):
        add([k for line in doc.refs for k in ref_keys(line)], doc.doc_id)
    for stub in sorted(snap.stubs, key=lambda s: s.doc_id):
        named = [i.removeprefix(_REF) for i in (stub.doc_id, *stub.aliases) if i.startswith(_REF)]
        add([k for line in (stub.ref or "", *named) for k in ref_keys(line)], stub.doc_id)
    return out


def _contexts(variant: Variant, folder: Path) -> dict[str, str]:
    if variant != "breadcrumb_llm":
        return {}
    path = folder / CONTEXT_FILE
    if not path.exists():
        raise MissingContext(
            f"the breadcrumb_llm index needs a model-written context for each chunk, and {path} "
            "does not exist: `inforce index llm-context` writes it"
        )
    return read_contexts(path)


def _hashes(files: Mapping[str, bytes]) -> dict[str, str]:
    return {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}


def _read(folder: Path) -> tuple[list[Chunk], Bm25Index, np.ndarray, np.ndarray] | None:
    """The files in ``folder``, or None if they are not all there and as they were written."""
    try:
        names = ("chunks.jsonl", "bm25.bin", "bm25-vocab.json", "dense.bin")
        files = {name: (folder / name).read_bytes() for name in names}
        if json.loads((folder / HASHES).read_bytes()) != _hashes(files):
            return None
        lines = files["chunks.jsonl"].decode("utf-8").split("\n")
        chunks = [Chunk.from_dict(json.loads(x)) for x in lines if x]
        bm25 = read_bm25(files["bm25.bin"], files["bm25-vocab.json"])
        codes, scales = read_dense(files["dense.bin"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not len(chunks) == len(bm25.lengths) == len(codes):
        return None
    return chunks, bm25, codes, scales


def _write(folder: Path, files: Mapping[str, bytes]) -> None:
    """Replace ``folder`` with one that holds ``files`` and their hashes."""
    folder.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=folder.parent, prefix=f".{folder.name}."))
    try:
        for name, data in files.items():
            (tmp / name).write_bytes(data)
        (tmp / HASHES).write_text(json.dumps(_hashes(files), indent=1) + "\n", encoding="utf-8")
        shutil.rmtree(folder, ignore_errors=True)
        tmp.replace(folder)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def build_index(
    snap: Snapshot,
    variant: Variant = "breadcrumb",
    *,
    snapshot_dir: str | Path = SNAPSHOT_DIR,
    cache_dir: str | Path = INDEX_CACHE_DIR,
    emb_cache_dir: str | Path = EMB_CACHE_DIR,
    late_interaction: bool = False,
) -> IndexBundle:
    """The index of ``snap``. ``snapshot_dir`` is where ``breadcrumb_llm`` finds its contexts;
    nothing else is read from it. ``late_interaction`` also loads the optional token-level
    scorer, which needs the ``spike`` dependency group (inforce.index.colbert)."""
    scorer = None
    if late_interaction:
        from inforce.index.colbert import ColbertScorer

        scorer = ColbertScorer()  # first, so that a missing package stops the build at once
    contexts = _contexts(variant, Path(snapshot_dir))
    folder = Path(cache_dir) / f"{variant}-{snapshot_hash(snap, contexts)}"
    embedder = Embedder(embedder_role(), cache_dir=emb_cache_dir)

    held = _read(folder)
    chunks = held[0] if held else index_chunks(snap, load_tokenizer())
    without = [c.chunk_id for c in chunks if c.chunk_id not in contexts]
    if variant == "breadcrumb_llm" and without:
        raise MissingContext(
            f"{len(without)} of the {len(chunks)} chunks have no context in "
            f"{Path(snapshot_dir) / CONTEXT_FILE}, the first being {without[0]}: "
            "run `inforce index llm-context` again"
        )
    texts = [index_text(c, variant, contexts) for c in chunks]
    if held:
        _, bm25, codes, scales = held
    else:
        bm25 = build_bm25(texts)
        codes, scales = quantize_int8(embedder.embed_passages(texts))
        rows = "".join(json.dumps(c.to_dict(), ensure_ascii=False) + "\n" for c in chunks)
        _write(folder, {
            "chunks.jsonl": rows.encode("utf-8"), "bm25.bin": postings_bytes(bm25),
            "bm25-vocab.json": vocab_bytes(bm25), "dense.bin": dense_bytes(codes, scales),
        })
    if scorer is not None:
        scorer.build(texts, cache_dir=folder)
    return IndexBundle(
        variant=variant, chunks=chunks, texts=texts,
        reads=[rerank_text(c, variant, contexts) for c in chunks], bm25=bm25,
        idf={w: float(x) for w, x in zip(bm25.vocab, bm25.idf, strict=True)},
        codes=codes, scales=scales, embedder=embedder, reranker=Reranker(), colbert=scorer,
        refs=ref_map(snap), cache_hit=held is not None,
    )
