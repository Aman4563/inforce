"""What the search index holds: which chunks, and which text stands for each.

``index_chunks`` is the only way chunks get into an index. It chunks every document of a
snapshot except the pages with no rule on them (``opening_only``), which are listed with their
status and never quoted. Each such page has to have been read (``REVIEWED_OPENING_ONLY``): if
the rule matches any other, ``index_chunks`` raises, since the page's text would otherwise go
missing without a word. A page the parser read no text from is not a document at all
(``Snapshot.unread``), so it gives no chunk either.

``index_text`` is the text a variant indexes for a chunk, and ``rerank_text`` what the
cross-encoder reads. The breadcrumb and the model-written context help retrieval only: neither is
ever shown, or becomes part of ``Chunk.text``.

They differ in one thing. RBI's pages set footnote marks against the word, so the text reads
"Layer2" for "Layer" and mark 2, and a search for "layer" would miss it. ``index_text`` puts a
space there (inforce.index.chunker.space_marks). ``Chunk.text`` keeps RBI's characters, so what is
shown, quoted and highlighted, and every offset into it, is unchanged; and ``rerank_text`` uses
that same text, so the web app can build it from the files it has.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Literal, get_args

from inforce.index.chunker import chunk_doc, space_marks
from inforce.models import Chunk, Doc, Paragraph

if TYPE_CHECKING:
    from tokenizers import Tokenizer

    from inforce.store import Snapshot

Variant = Literal["text", "breadcrumb", "breadcrumb_llm"]
VARIANTS: tuple[Variant, ...] = get_args(Variant)

# The pages that were read and found to hold no rule, by a language model: nobody has confirmed it yet.
# Read a page before adding it here.
REVIEWED_OPENING_ONLY = frozenset({"rbi:nt:12030", "rbi:nt:12550"})

# The paragraph that issues a Direction, whose text is to follow: "... hereby issues ... the
# Directions hereinafter specified."
_ENACTING = re.compile(r"\bhereby,? issues?\b.*\bhereinafter specified\.?", re.DOTALL)


# Lines that may stand above the title. Anything else there may be a rule, and keeps the page.
_DATE_LINE = re.compile(
    r"[A-Z][a-z]+ \d{1,2} ?, \d{4}(?: ?\(updated as on [^()]*\))*", re.IGNORECASE)
_SALUTATION = re.compile(r"(?:(?:dear|madam|sirs?)\b[\s/,]*)+", re.IGNORECASE)
_ADDRESSEE = re.compile(
    r"To,?|(?:To,? )?(?:All\b|The (?:Chair\w*|Managing|Chief|President|Principal)\b).*", re.DOTALL)
# words an address has no use for: it reads as a sentence
_SENTENCE = re.compile(
    r"\b(?:shall|should|must|may|might|can|cannot|will|would|is|are|was|were|be|been|has|have|had"
    r"|do|does|not|need|needs)\b|[.;:]$", re.IGNORECASE)
_DUTY = re.compile(r"\b(?:shall|must|should|may)\b", re.IGNORECASE)


def _letters(s: str) -> str:
    return re.sub(r"[\W_]+", "", s).casefold()


def _above_title(p: Paragraph, doc: Doc) -> bool:
    """True if ``p`` is plainly a reference, date, address or salutation line."""
    if p.number is not None or p.kind != "text":
        return False
    if _letters(p.text) == _letters("".join(doc.refs)):
        return True
    if _DATE_LINE.fullmatch(p.text) or _SALUTATION.fullmatch(p.text):
        return True
    return _ADDRESSEE.fullmatch(p.text) is not None and _SENTENCE.search(p.text) is None


def opening_only(doc: Doc) -> bool:
    """True if the page stops where its Direction should start: after the title there is one
    paragraph, and it issues the Directions "hereinafter specified". The Direction itself is then
    in a PDF we do not hold, so nothing here can be quoted as a rule.

    When in doubt the page is kept, since leaving one out hides its text:

    - the first heading must be the page's title;
    - above it only reference, date, address and salutation lines may stand;
    - below it only a heading that starts with "*" and lays down no duty may join the paragraph.
    """
    paras = doc.paragraphs
    at = next((i for i, p in enumerate(paras) if p.kind == "heading"), None)
    if at is None:
        return False
    title = _letters(paras[at].text)
    if not title or not _letters(doc.title).startswith(title):
        return False
    if not all(_above_title(p, doc) for p in paras[:at]):
        return False
    body = [
        p.text
        for p in paras[at + 1 :]
        if not (p.kind == "heading" and p.text.startswith("*") and not _DUTY.search(p.text))
    ]
    if len(body) != 1:
        return False
    m = _ENACTING.search(body[0])
    return m is not None and m.end() == len(body[0])


class UnreviewedPage(ValueError):
    """``opening_only`` matches a page that is not in ``REVIEWED_OPENING_ONLY``."""


def index_chunks(snap: Snapshot, tok: Tokenizer) -> list[Chunk]:
    """The chunks to index, by document id and then position. Raises UnreviewedPage if a page
    would be left out that nobody has reviewed."""
    left_out = {d.doc_id for d in snap.docs if opening_only(d)}
    unreviewed = sorted(left_out - REVIEWED_OPENING_ONLY)
    if unreviewed:
        raise UnreviewedPage(
            f"these pages look as if they hold no rule, and nobody has checked: "
            f"{', '.join(unreviewed)}. Read each one. If it holds no rule, add it to "
            f"REVIEWED_OPENING_ONLY; if it does, correct opening_only (inforce/index/passages.py)"
        )
    return [
        chunk
        for doc in sorted(snap.docs, key=lambda d: d.doc_id)
        if doc.doc_id not in left_out
        for chunk in chunk_doc(doc, tok)
    ]


def index_text(chunk: Chunk, variant: Variant, llm_ctx: Mapping[str, str] | None = None) -> str:
    """The text ``variant`` indexes for ``chunk``. ``llm_ctx`` maps chunk ids to contexts;
    ``breadcrumb_llm`` raises KeyError for a chunk that has none."""
    return _in_context(chunk, space_marks(chunk.text, chunk.marks), variant, llm_ctx)


def rerank_text(chunk: Chunk, variant: Variant, llm_ctx: Mapping[str, str] | None = None) -> str:
    """What the cross-encoder reads for ``chunk``: as ``index_text``, with RBI's own text."""
    return _in_context(chunk, chunk.text, variant, llm_ctx)


def _in_context(
    chunk: Chunk, body: str, variant: Variant, llm_ctx: Mapping[str, str] | None
) -> str:
    if variant == "text":
        return body
    if variant == "breadcrumb":
        return f"{chunk.breadcrumb}\n{body}"
    if variant == "breadcrumb_llm":
        if chunk.chunk_id not in (llm_ctx or {}):
            raise KeyError(f"no context for {chunk.chunk_id}: run `inforce index llm-context`")
        return f"{chunk.breadcrumb}\n{llm_ctx[chunk.chunk_id]}\n{body}"
    raise ValueError(f"unknown variant {variant!r}")
