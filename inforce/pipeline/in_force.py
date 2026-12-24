"""Whether a quote holds on a date, judged at the paragraphs it touches.

The answer drops a claim by this, and the answer's score counts by it, so the two agree. A
paragraph can go before its document does (docs/decisions/0006).
"""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from inforce.graph.status import Graph
    from inforce.models import Chunk, Paragraph


def quote_in_force(
    graph: Graph, chunk: Chunk, span: tuple[int, int], as_of: date, entity: str | None
) -> tuple[list[Paragraph], bool]:
    """``(paragraphs, in_force)`` for the quote at ``chunk.text[span[0]:span[1]]``.

    ``paragraphs`` are those of the document that the quote touches, whole, in order; none if the
    document is not held. ``in_force`` is true if the document and every one of them is in force
    on ``as_of`` for ``entity``. Not yet effective, replaced and unknown are all not in force.
    """
    start, end = (chunk.start + x for x in span)
    doc = graph.docs.get(chunk.doc_id)
    paragraphs = [p for p in (doc.paragraphs if doc else ()) if p.start < end and start < p.end]
    nodes = [chunk.doc_id, *(p.para_id for p in paragraphs)]
    return paragraphs, all(graph.status_on(n, as_of, entity).status == "in_force" for n in nodes)
