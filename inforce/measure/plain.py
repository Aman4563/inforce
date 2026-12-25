"""The system that inforce is measured against: a search, six passages, a model and a quote check.

It goes through the same loop as ours (inforce.pipeline.answer): the same number of passages, the same
limit on the prompt, the same check that a quote is in its passage, the same second try. Two things are
its own. Its prompt gives each passage with the title and the date of issue of its document, with the line
that opens its list as ours does, and with nothing that the graph says. And a claim whose quote is found is
kept, whether or not the rule applied.

``graph`` is only asked for the documents: their title, date and paragraphs.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from inforce.pipeline.answer import Answer, ClaimsCheck, VerifiedClaim, answer, each_claim
from inforce.pipeline.in_force import opening_lines
from inforce.pipeline.prompt import Reading, _touched, has_room, turning, write
from inforce.pipeline.prompt_tokens import tokens_at_most
from inforce.pipeline.retrieve import Hit, Query, Result

if TYPE_CHECKING:
    from inforce.graph.status import Graph
    from inforce.models import Chunk

PROMPT_PATH = Path(__file__).resolve().parents[2] / "prompts" / "answer_plain.md"


def answer_plain(
    q: Query, result: Result, llm: Callable[[str], str], chunks: Mapping[str, Chunk], graph: Graph,
) -> Answer:
    """What the plain system answers from ``result``, a search without the graph."""
    return answer(q, result, llm, chunks, graph, sheet=_sheet, check=_check)


def _sheet(q: Query, hits: Sequence[Hit], chunks: Mapping[str, Chunk], graph: Graph, _pages: Any,
           suffix: str = "") -> Reading | None:
    shown = [chunks[h.chunk_id] for h in hits]
    for n in range(len(shown), 0, -1):
        prompt = write(q, [_passage(c, graph) for c in shown[:n]], PROMPT_PATH) + suffix
        if has_room(prompt):
            counts = {"passages": n, "tokens_at_most": tokens_at_most(prompt)}
            return Reading(prompt, {c.chunk_id: c for c in shown[:n]}, {}, {}, [], [], {}, counts)
    return None


def _passage(c: Chunk, graph: Graph) -> dict[str, str]:
    doc = graph.docs[c.doc_id]
    out = {"id": c.chunk_id, "title": doc.title, "issued": doc.issued.isoformat(), "text": c.text}
    if opens := turning(opening_lines(graph, c.doc_id, _touched(c, doc))):
        out["opens"] = "\n".join(p.text for p in opens)
    return out


def _check(raw: str, chunks: Mapping[str, Chunk], graph: Graph, *_: Any) -> ClaimsCheck:
    def keep(claim: dict[str, str], chunk: Chunk, spans: list[tuple[int, int]]) -> VerifiedClaim:
        doc = graph.docs[chunk.doc_id]
        if doc.text[chunk.start : chunk.end] != chunk.text:
            raise ValueError(f"{chunk.chunk_id}: the chunk and the graph are not of the same snapshot")
        start, end = (chunk.start + x for x in spans[0])
        touched = [p for p in doc.paragraphs if p.start < end and start < p.end]
        return VerifiedClaim(
            claim["text"], chunk.chunk_id, chunk.text[slice(*spans[0])], spans[0], doc.doc_id,
            (start, end), [p.para_id for p in touched], (touched[0].start, touched[-1].end), [])

    return each_claim(raw, chunks, keep)


__all__ = ["PROMPT_PATH", "answer_plain"]
