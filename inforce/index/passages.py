"""What the search index holds: which chunks, and which text stands for each.

``index_chunks`` is the only way chunks get into an index. It chunks every document of a
snapshot except the title-only pages, which are listed with their status and never quoted. A
page the parser read no text from is not a document at all (``Snapshot.unread``), so it gives
no chunk either. ``TITLE_ONLY`` names the pages the parser does read but that hold no rule.

``index_text`` is the text a variant indexes for a chunk. The breadcrumb and the model-written
context help retrieval only: neither is ever shown, or becomes part of ``Chunk.text``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Literal, get_args

from inforce.index.chunker import chunk_doc
from inforce.models import Chunk

if TYPE_CHECKING:
    from tokenizers import Tokenizer

    from inforce.store import Snapshot

Variant = Literal["text", "breadcrumb", "breadcrumb_llm"]
VARIANTS: tuple[Variant, ...] = get_args(Variant)

# Each page and why (docs/decisions/0002-corpus.md).
TITLE_ONLY: Mapping[str, str] = {
    "rbi:nt:12550": "the page holds the title, dates and opening paragraph; the Direction "
    "itself is in a PDF we do not hold",
}
# A page with this many words carries its Direction's text (gate G2's rule, 0002-corpus.md).
SERVED_WORDS = 500


def index_chunks(
    snap: Snapshot, tok: Tokenizer, *, title_only: Mapping[str, str] = TITLE_ONLY
) -> list[Chunk]:
    """The chunks to index, by document id and then position. Raises ValueError if a page in
    ``title_only`` now has text of its own, so that a rule is never left out unnoticed."""
    out: list[Chunk] = []
    for doc in sorted(snap.docs, key=lambda d: d.doc_id):
        if doc.doc_id in title_only:
            if len(doc.text.split()) >= SERVED_WORDS:
                raise ValueError(
                    f"{doc.doc_id} is listed as title-only but has at least {SERVED_WORDS} words: "
                    "take it off TITLE_ONLY"
                )
            continue
        out.extend(chunk_doc(doc, tok))
    return out


def index_text(chunk: Chunk, variant: Variant, llm_ctx: Mapping[str, str] | None = None) -> str:
    """The text ``variant`` indexes for ``chunk``. ``llm_ctx`` maps chunk ids to contexts;
    ``breadcrumb_llm`` raises KeyError for a chunk that has none."""
    if variant == "text":
        return chunk.text
    if variant == "breadcrumb":
        return f"{chunk.breadcrumb}\n{chunk.text}"
    if variant == "breadcrumb_llm":
        if chunk.chunk_id not in (llm_ctx or {}):
            raise KeyError(f"no context for {chunk.chunk_id}: run `inforce index llm-context`")
        return f"{chunk.breadcrumb}\n{llm_ctx[chunk.chunk_id]}\n{chunk.text}"
    raise ValueError(f"unknown variant {variant!r}")
