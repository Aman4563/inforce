"""Made-up systems on the invented pages: one that is always right, one that always answers with a rule
that did not apply, and one that says nothing. No model runs, and each passage is one paragraph."""

from __future__ import annotations

import numpy as np
from small import REFUSE, claim, reply, result

from inforce.eval.gold import GoldItem
from inforce.index.bm25 import build_bm25
from inforce.index.build import IndexBundle
from inforce.measure import invented
from inforce.measure.given import Call
from inforce.measure.material import Material
from inforce.measure.model import Settings
from inforce.measure.search import ROWS
from inforce.models import Chunk

PIN = "a" * 64


def paragraphs(snap) -> list[Chunk]:
    return [Chunk(chunk_id=p.para_id.replace("/", "#"), doc_id=d.doc_id, n=p.ordinal, para_ids=[p.para_id],
                  text=p.text, start=p.start, end=p.end, tokens=30, breadcrumb=d.title)
            for d in snap.docs for p in d.paragraphs]


def index(chunks: list[Chunk]) -> IndexBundle:
    texts = [c.text for c in chunks]
    return IndexBundle(variant="breadcrumb", chunks=chunks, texts=texts, reads=texts,
                       bm25=build_bm25(texts), idf={}, codes=np.zeros((len(chunks), 4), dtype=np.int8),
                       scales=np.ones(len(chunks), dtype=np.float32), embedder=None, reranker=None,
                       colbert=None, refs={})


def material(items: list[GoldItem]) -> Material:
    snap = invented.snapshot()
    return Material("invented", items, snap, invented.graph(), index(paragraphs(snap)))


def dead(it: GoldItem) -> str:
    """The passage with a rule that did not apply on the date of ``it``: how much cover a ferry needed
    in the other book, or for a trap the rule that misleads."""
    if it.trap_source:
        return it.trap_source.para_id.replace("/", "#")
    book = "rbi:md:100" if it.as_of < invented.NEW_FROM else "rbi:nt:300"
    doc = invented.graph().docs[book]
    return next(p.para_id for p in doc.paragraphs if p.text.startswith("10. ")).replace("/", "#")


def mark(it: GoldItem, row: str) -> str:
    """A passage that only ``row`` of the search finds: the first heading of a book that was in force on
    the date of ``it``, for each row another book."""
    first = 100 if it.as_of >= invented.NEW_FROM else 300
    return f"rbi:{'md' if first == 100 else 'nt'}:{first + ROWS.index(row)}#0001"


def found(it: GoldItem, *_) -> dict:
    """A search that finds what is needed first, and behind it a rule that did not apply. No two rows
    find the same."""
    needed = [c.para_id.replace("/", "#") for c in it.citations]
    return {row: result(*needed, dead(it), mark(it, row)) if row != "in_force" else
            result(*(needed or ["rbi:md:100#0002"]), mark(it, row)) for row in ROWS}


class System:
    """Answers as ``does`` says, by side: "right", "dead" or "silent". Which question it is and which
    side asks can be read off the prompt. ``stop_after`` ends the run at that call."""

    def __init__(self, items: list[GoldItem], plain: str = "right", ours: str = "right",
                 stop_after: int | None = None) -> None:
        self.items, self.does, self.stop_after = items, {"plain": plain, "ours": ours}, stop_after
        self.settings = Settings("ollama", "maker:3b", PIN, {"num_ctx": 6144, "num_predict": 1536}, None)
        self.version, self.schema, self.memory = "0.0.1", {"type": "object"}, 2_700_000_000
        self.asked: list[tuple[str, str]] = []
        self.rows: set[tuple[str, str]] = set()  # each side, and the rows whose passages it was shown

    def ask(self, prompt: str) -> tuple[str, Call]:
        from inforce.measure.model import Stopped

        if self.stop_after is not None and len(self.asked) >= self.stop_after:
            raise Stopped("the model server failed (a test)")
        (it,) = [i for i in self.items if i.question in prompt]
        side = "plain" if '"issued"' in prompt else "ours"
        self.asked.append((it.id, side))
        self.rows |= {(side, row) for row in ROWS if f'"{mark(it, row)}"' in prompt}
        return self._reply(it, self.does[side]), Call(3000, 60, 20.0)

    def unload(self) -> None:
        pass

    @staticmethod
    def _reply(it: GoldItem, does: str) -> str:
        if does == "silent" or (does == "right" and not it.citations):
            return REFUSE
        if does == "right":
            return reply(*(claim(c.para_id.replace("/", "#"), c.quote, "So it is, unless an exception applies.")
                           for c in it.citations))
        name = dead(it)
        text = next(p.text for d in invented.snapshot().docs for p in d.paragraphs
                    if p.para_id.replace("/", "#") == name)
        return reply(claim(name, text.split(". ")[1]))  # its first sentence, without the number
