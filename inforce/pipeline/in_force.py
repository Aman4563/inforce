"""Whether a quote holds on a date, judged at the paragraphs it touches, and what to say with it.

The answer drops a claim by this, the prompt marks its passages by it, and the answer's score
counts by it, so they agree. A paragraph can go before its document does (docs/decisions/0006),
or come after it (inforce.graph.endnotes).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from inforce.graph.status import Graph
    from inforce.models import Chunk, Paragraph

# why a quote is not in force
NOT_IN_FORCE = frozenset({
    "replaced", "deleted", "withdrawn", "repealed", "not_yet_in_force", "added_later",
    "status_unknown",
})


@dataclass(frozen=True)
class Note:
    """Something a reader must know of a quote that stands. ``node_id`` is the paragraph it is
    about, or the document."""

    node_id: str
    text: str


@dataclass(frozen=True)
class QuoteStatus:
    """``paragraphs`` are those of the document that the quote touches, whole, in order; none if
    the document is not held. ``openers`` are the lines that open the lists the first of them
    belongs to, outermost first. ``reason`` is None if the document and every one of all these is
    in force, else one of ``NOT_IN_FORCE``, for the first that is not."""

    paragraphs: list[Paragraph]
    openers: list[Paragraph]
    reason: str | None
    notes: list[Note]


# a list item's marker: "(1)", "(iv)", "(a)", "ii)", "b."
_MARKER = re.compile(r"(\()?\s*(\d{1,3}|[a-z]{1,2}|[ivxl]+|[A-Z]{1,2})\s*(?(1)\)|[.)])(?=\s|$)")
# what a line that introduces a list ends with
_OPENS = re.compile(r"(?:[:\-]|\b(?:namely|following|below|under)\b\W?)\s*$", re.IGNORECASE)


def _bare(p: Paragraph) -> str:
    """``p.text`` with its footnote marks blanked."""
    text = p.text
    for m in p.footnotes:
        text = text[: m.start] + " " * (m.end - m.start) + text[m.end :]
    return text


def _marker(p: Paragraph) -> set[tuple[bool, str]]:
    """What kinds of list item ``p`` may be: none if it is not one. "(i)" may be a numeral or a
    letter."""
    m = _MARKER.match(_bare(p).lstrip(" [\"'"))
    if m is None or p.kind != "text" or (m[1] is None and m[2].isdigit()):
        return set()
    bracketed, label = m[1] is not None, m[2]
    if label.isdigit():
        kinds = ["digit"]
    elif label.isupper():
        kinds = ["upper"]
    elif set(label) <= set("ivxl"):
        kinds = ["roman", "letter"] if len(label) == 1 else ["roman"]
    else:
        kinds = ["letter"]
    return {(bracketed, k) for k in kinds}


def _openers(paragraphs: list[Paragraph], at: int) -> list[Paragraph]:
    """The lines that open the lists ``paragraphs[at]`` is an item of, outermost first. For each
    level, the nearest line above that introduces a list and is not an item of the same kind, or
    else the numbered paragraph the list is in, or else the first line under the heading. Where
    that is in doubt, it is the earlier line."""
    out: list[Paragraph] = []
    while mine := _marker(paragraphs[at]):
        j = at - 1
        while j >= 0:
            p = paragraphs[j]
            kinds = _marker(p)
            if (_OPENS.search(_bare(p).rstrip()) and not kinds & mine) or (
                    not kinds and p.number is not None) or p.kind == "heading":
                break
            j -= 1
        if j < 0 or (paragraphs[j].kind == "heading"
                     and not _OPENS.search(_bare(paragraphs[j]).rstrip())):
            j += 1
            if j < at:
                out.append(paragraphs[j])
            break
        out.append(paragraphs[j])
        at = j
    return out[::-1]


def _reason(graph: Graph, node_id: str, status: str, as_of: date) -> str:
    if graph.added_after(node_id, as_of) is not None:
        return "added_later"
    if status == "not_yet_effective":
        return "not_yet_in_force"
    if status == "unknown":
        return "status_unknown"
    if status == "superseded":
        deleted = any(c.effect == "deleted" and c.effective <= as_of
                      for c in graph.paragraph_changes.get(node_id, ()))
        return "deleted" if deleted else "replaced"
    return status  # withdrawn or repealed


def quote_in_force(
    graph: Graph, chunk: Chunk, span: tuple[int, int], as_of: date, entity: str | None
) -> QuoteStatus:
    """The quote at ``chunk.text[span[0]:span[1]]`` on ``as_of`` for ``entity``.

    The notes are the graph's own on the document and on each paragraph (the wording of the date
    not held, a paragraph changed in part), and each amendment in effect that does not say which
    paragraphs it changes.
    """
    start, end = (chunk.start + x for x in span)
    doc = graph.docs.get(chunk.doc_id)
    held = doc.paragraphs if doc else []
    touched = [i for i, p in enumerate(held) if p.start < end and start < p.end]
    paragraphs = [held[i] for i in touched]
    openers = _openers(held, touched[0]) if touched else []
    reason: str | None = None
    notes: list[Note] = []
    of_document: set[str] = set()  # not said again of each paragraph
    for node in (chunk.doc_id, *(p.para_id for p in (*openers, *paragraphs))):
        result = graph.status_on(node, as_of, entity)
        if result.status != "in_force" and reason is None:
            reason = _reason(graph, node, result.status, as_of)
        texts = list(result.notes)
        if node == chunk.doc_id:
            texts += [a.note for a in graph.document_amendments(node, as_of) if a.in_effect]
            of_document.update(texts)
        else:
            texts = [t for t in texts if t not in of_document]
        notes += [Note(node, t) for t in dict.fromkeys(texts)]
    return QuoteStatus(paragraphs, openers, reason, notes)
