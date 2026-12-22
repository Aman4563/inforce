"""What the search index holds: which chunks, and which text stands for each.

``index_chunks`` is the only way chunks get into an index. It chunks every document of a
snapshot except the pages with no rule on them (``opening_only``), which are listed with their
status and never quoted. A page the parser read no text from is not a document at all
(``Snapshot.unread``), so it gives no chunk either.

``index_text`` is the text a variant indexes for a chunk. The breadcrumb and the model-written
context help retrieval only: neither is ever shown, or becomes part of ``Chunk.text``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Literal, get_args

from inforce.index.chunker import chunk_doc
from inforce.models import Chunk, Doc

if TYPE_CHECKING:
    from tokenizers import Tokenizer

    from inforce.store import Snapshot

Variant = Literal["text", "breadcrumb", "breadcrumb_llm"]
VARIANTS: tuple[Variant, ...] = get_args(Variant)

# The paragraph that issues a Direction, whose text is to follow: "... hereby issues ... the
# Directions hereinafter specified."
_ENACTING = re.compile(r"\bhereby,? issues?\b.*\bhereinafter specified\.?", re.DOTALL)


def opening_only(doc: Doc) -> bool:
    """True if the page stops where its Direction should start: after the title there is one
    paragraph, and it issues the Directions "hereinafter specified". Notes that start with "*" do
    not count. The Direction itself is then in a PDF we do not hold, so nothing here can be
    quoted as a rule. Any other paragraph, however short the page, makes it quotable."""
    title = next((i for i, p in enumerate(doc.paragraphs) if p.kind == "heading"), None)
    if title is None:
        return False
    body = [p.text for p in doc.paragraphs[title + 1 :] if not p.text.startswith("*")]
    if len(body) != 1:
        return False
    m = _ENACTING.search(body[0])
    return m is not None and m.end() == len(body[0])


def index_chunks(snap: Snapshot, tok: Tokenizer) -> list[Chunk]:
    """The chunks to index, by document id and then position."""
    return [
        chunk
        for doc in sorted(snap.docs, key=lambda d: d.doc_id)
        if not opening_only(doc)
        for chunk in chunk_doc(doc, tok)
    ]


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
