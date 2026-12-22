"""Shared inputs for the index tests: chunks of the committed golden documents and pages."""

from __future__ import annotations

import json
import sys
from functools import cache
from pathlib import Path

from inforce.index.chunker import chunk_doc, load_tokenizer
from inforce.models import Chunk, Doc

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "tests" / "golden"
sys.path.insert(0, str(ROOT / "tests" / "graph"))


@cache
def golden_docs() -> tuple[Doc, ...]:
    return tuple(
        Doc.from_dict(json.loads(p.read_text(encoding="utf-8")))
        for p in sorted(GOLDEN.glob("*.json"))
    )


def golden(doc_id: str) -> Doc:
    return next(d for d in golden_docs() if d.doc_id == doc_id)


@cache
def golden_chunks() -> tuple[Chunk, ...]:
    tok = load_tokenizer()
    return tuple(c for d in golden_docs() for c in chunk_doc(d, tok))


@cache
def fixture_chunks() -> tuple[Chunk, ...]:
    """The golden chunks, then those of the other fixture pages the graph tests parse."""
    from graph_fixtures import ALL, EXTRA, parse

    tok = load_tokenizer()
    have = {d.doc_id for d in golden_docs()}
    out = list(golden_chunks())
    for name in (*ALL, *EXTRA):
        doc = parse(name)
        if doc.doc_id not in have:
            have.add(doc.doc_id)
            out.extend(chunk_doc(doc, tok))
    return tuple(out)
