"""Whether a quote holds on a date, judged at the paragraphs it touches, and what to say with it.

The answer drops a claim by this, the prompt marks its passages by it, and the answer's score
counts by it, so they agree. A paragraph can go before its document does (docs/decisions/0006),
or come after it (inforce.graph.endnotes).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any
from weakref import WeakKeyDictionary

from inforce.graph.outline import _read, rule_number

if TYPE_CHECKING:
    from inforce.graph.status import Graph
    from inforce.models import Chunk, Paragraph

# why a quote is not in force
NOT_IN_FORCE = frozenset({
    "replaced", "deleted", "withdrawn", "repealed", "not_yet_in_force", "added_later",
    "status_unknown",
})
# of these, the ones that leave open what stood there on the date: the page has later or earlier
# words, or nothing tells the status
UNSURE = frozenset({"added_later", "replaced", "status_unknown"})


@dataclass(frozen=True)
class Note:
    """Something a reader must know of a quote that stands. ``node_id`` is the paragraph it is
    about, or the document."""

    node_id: str
    text: str


@dataclass(frozen=True)
class QuoteStatus:
    """``paragraphs`` are those of the document that the quote touches, whole, in order; none if
    the document is not held. ``openers`` are the other lines that open the lists any of them
    belongs to, in the page's order, so outermost first. ``reason`` is None if the document and every one of all these is
    in force, else one of ``NOT_IN_FORCE``, for the first that is not."""

    paragraphs: list[Paragraph]
    openers: list[Paragraph]
    reason: str | None
    notes: list[Note]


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
    """The quote at ``chunk.text[span[0]:span[1]]`` on ``as_of`` for ``entity``."""
    start, end = (chunk.start + x for x in span)
    doc = graph.docs.get(chunk.doc_id)
    held = doc.paragraphs if doc else []
    touched = [i for i, p in enumerate(held) if p.start < end and start < p.end]
    return lines_in_force(graph, chunk.doc_id, touched, as_of, entity)


def lines_in_force(
    graph: Graph, doc_id: str, places: list[int], as_of: date, entity: str | None
) -> QuoteStatus:
    """The paragraphs of ``doc_id`` at ``places`` on ``as_of`` for ``entity``.

    The notes are the graph's own on the document and on each paragraph (the wording of the date
    not held, a paragraph changed in part), and each amendment in effect that does not say which
    paragraphs it changes.
    """
    doc = graph.docs.get(doc_id)
    held = doc.paragraphs if doc else []
    paragraphs = [held[i] for i in places]
    opening = opening_lines(graph, doc_id, places)
    reason, of_document = _once(_document, graph, doc_id, as_of, entity)
    notes, said = list(of_document), {n.text for n in of_document}
    for node in (p.para_id for p in (*opening, *paragraphs)):
        result = graph.status_on(node, as_of, entity)
        if result.status != "in_force" and reason is None:
            reason = _reason(graph, node, result.status, as_of)
        notes += [Note(node, t) for t in dict.fromkeys(result.notes) if t not in said]
    return QuoteStatus(paragraphs, opening, reason, notes)


def opening_lines(graph: Graph, doc_id: str, places: list[int]) -> list[Paragraph]:
    """The other lines that open the lists any of the lines at ``places`` belongs to, in the page's
    order, so outermost first. The page alone tells them, whatever its status."""
    opened = {q.ordinal: q for i in places for q in _once(_openers, graph, doc_id)[i]}
    own = {graph.docs[doc_id].paragraphs[i].ordinal for i in places}
    return [q for n, q in sorted(opened.items()) if n not in own]


# A prompt asks about many lines of a few pages. What is the same for all lines of a page is worked
# out once, and kept as long as the graph.
_KEPT: WeakKeyDictionary[Graph, dict[tuple[Any, ...], Any]] = WeakKeyDictionary()


def _once(make: Callable[..., Any], graph: Graph, *args: Any) -> Any:
    kept = _KEPT.setdefault(graph, {})
    if (make, *args) not in kept:
        kept[make, *args] = make(graph, *args)
    return kept[make, *args]


def _document(
    graph: Graph, doc_id: str, as_of: date, entity: str | None
) -> tuple[str | None, list[Note]]:
    """Why the document is not in force, or None, and the notes on it."""
    result = graph.status_on(doc_id, as_of, entity)
    amended = [a.note for a in graph.document_amendments(doc_id, as_of) if a.in_effect]
    reason = None if result.status == "in_force" else _reason(graph, doc_id, result.status, as_of)
    return reason, [Note(doc_id, t) for t in dict.fromkeys([*result.notes, *amended])]


def _openers(graph: Graph, doc_id: str) -> list[list[Paragraph]]:
    """For each line of a held document the lines that ``outline.openers`` gives, but with each rule
    read once and not again for every line."""
    lines = graph.docs[doc_id].paragraphs
    tops = [i for i, p in enumerate(lines) if i == 0 or rule_number(p) is not None]
    return [[lines[top + i] for i in own] if p.kind == "text" else []
            for top, end in zip(tops, [*tops[1:], len(lines)])
            for p, (_, own) in zip(lines[top:end], _read(lines[top:end]))]
