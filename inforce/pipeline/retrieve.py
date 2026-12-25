"""The passages that answer a question on a date, best first, each with its document's status.

``retrieve`` does this, in order (``q.text`` is normalised first, like every indexed text):

1. **References.** Each document or stub whose reference the question names is *pinned*: it comes
   first in its list, in the order named, whatever its scores, and whatever ``q.entity`` is,
   since it was asked for by number. A pinned document shows its best passage by keyword for the
   rest of the question (by vector if keyword search is off), else its first; one no longer in
   force only if it has no other. A stub has no text, so its hit has no passage.
2. **Status**, if ``graph`` is on. Each document's status on ``q.as_of``, for ``q.entity`` as the
   audience, puts its passages in one of three lists: ``in_force``, ``upcoming``
   (``not_yet_effective``), or ``superseded`` for anything else. With ``graph`` off, everything
   is in the in-force list, whatever its status. ``issued_by`` then leaves out each document that
   was issued after ``q.as_of``, before a ranking is cut: the least that a search without a graph
   can do for a date (inforce.measure).

   A paragraph can go before its document does (inforce.graph.changes). A passage of a document
   in force whose rule paragraphs have **all** been replaced or deleted by ``q.as_of`` is in
   ``superseded``, with the status of the first of them. If one still holds, the passage stays,
   and ``Hit.paragraphs`` names those that do not. It also names a paragraph changed in part,
   which stays in force, and one whose change is still to come.

   ``superseded`` is the name of a list, not a status. It also holds withdrawn and repealed
   documents, and those of **unknown** status, which may be live. ``Hit.status`` is always the
   real status, and is what must be shown.
3. **Search and fusion**, list by list. Rules in force take the keyword top ``bm25_k`` and the
   dense top ``dense_k`` among themselves, so no other rule uses up their places. The other two
   lists hold only what is in those tops among all rules: such a rule is worth showing if it
   fits the question as well as the best, and a search of these lists alone would always find
   something. Each list is then fused by reciprocal rank within itself (``rrf``), and
   ``superseded`` keeps its best ``superseded_k``.
4. **Kind of firm.** With ``q.entity`` set, a passage is dropped if its document names kinds of
   firm and that is not one of them. With None, nothing is dropped.
5. **Reranking**, of the in-force list and then of the upcoming one, every limit a list's own.
   Late interaction, if on, keeps the best ``li_k`` of the list's first ``LI_DEPTH``. The
   cross-encoder then scores its first ``rerank_depth`` and re-orders them; the rest keep their
   order after them. Pinned documents are scored but not moved. ``ranked`` is the top
   ``eval_k`` passages in force and ``ranked_upcoming`` the same of the upcoming list; of each,
   the first ``final_k`` hits are shown.
6. **Links**, if ``graph`` is on:

   - ``amended_by``: for each amendment in effect on ``q.as_of`` of a paragraph in the hit that
     the held wording does not have yet, the passage where the amendment says so. The amended
     text itself may be in the next passage. An amendment whose paragraphs we could not tell is
     an edge to the whole document. It is not attached to a passage: every hit of the document
     carries it in ``Hit.amendments``, before its date too;
   - ``replaced_by``: for a hit in ``superseded``, each document that replaced it and is in force
     on ``q.as_of``, with its best passage for the question, as in step 1;
   - ``refers_to``: the first reference made in the top hit of the in-force list, and in that of
     the upcoming one, to one document. That document may be one no longer in force.

   Each link has the status on ``q.as_of`` of what it names: the document, or the paragraph if
   ``refers_to`` names one that has been replaced or deleted.
7. **Highlight** (inforce.pipeline.highlight). It is never in a paragraph that has been replaced
   or deleted, nor in a heading over such paragraphs only, unless the whole passage has gone.
8. ``out_of_scope``: the best cross-encoder score of both lists is below ``thresholds["oos"]``.
   Never set without that threshold, or if nothing was scored.

Equal scores always go by the lower chunk index.

``Hit.score`` is what placed the hit: its cross-encoder score, or if it has none its
late-interaction or fused score. So scores compare only within one of these groups.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any, Literal

from inforce import models_lock
from inforce.graph.changes import Effect, ParagraphChange, is_rule
from inforce.graph.status import DocumentAmendment, Graph, Status, StatusResult
from inforce.index.bm25 import bm25_search
from inforce.index.dense import dense_search
from inforce.index.passages import Variant
from inforce.index.tokenize import query_terms
from inforce.models import Edge, Paragraph
from inforce.pipeline.highlight import highlight
from inforce.pipeline.router import Route, query_refs, route
from inforce.pipeline.trace import Trace
from inforce.textnorm import normalize

if TYPE_CHECKING:
    from inforce.browser_config import BrowserConfig
    from inforce.index.build import IndexBundle

LI_DEPTH = 50  # how many of a list late interaction reads
Entity = Literal["nbfc", "payments"]


@dataclass(frozen=True)
class RetrievalConfig:
    bm25: bool
    dense: bool
    fusion: bool
    late_interaction: bool
    rerank_depth: int | None  # None: no cross-encoder
    variant: Variant
    graph: bool
    bm25_k: int = 50
    dense_k: int = 50
    rrf_k: int = 60
    li_k: int = 20
    final_k: int = 8
    eval_k: int = 10
    superseded_k: int = 3
    issued_by: bool = False  # without the graph: leave out what was issued after the date


def browser_retrieval_config(cfg: BrowserConfig) -> RetrievalConfig:
    """The search the browser spike chose (config/browser.json). Its cross-encoder reads the
    passages, which the web app does not have: see ``web_retrieval_config``."""
    return RetrievalConfig(
        bm25=True, dense=True, fusion=True, late_interaction=cfg.late_interaction != "offline",
        rerank_depth=cfg.reranker_depth, variant="breadcrumb", graph=True,
    )


def web_retrieval_config() -> RetrievalConfig:
    """What the web app runs. Its data files hold no text (inforce.index.bundle), so nothing
    there can read a passage, and no counts of a passage's words, from which it could be put
    together again. So the search is by vector alone, with no cross-encoder, late interaction,
    highlight or out-of-scope mark."""
    return RetrievalConfig(
        bm25=False, dense=True, fusion=False, late_interaction=False, rerank_depth=None,
        variant="breadcrumb", graph=True,
    )


# Everything on: late interaction 50 to 20, then all 20 reranked, then 8 shown. The variant is
# the one that exists; no context has been written for "breadcrumb_llm".
FULL_CONFIG = RetrievalConfig(
    bm25=True, dense=True, fusion=True, late_interaction=True, rerank_depth=20,
    variant="breadcrumb", graph=True,
)


@dataclass(frozen=True)
class Query:
    text: str
    as_of: date
    entity: Entity | None = None


@dataclass(frozen=True)
class Attachment:
    """``chunk_id`` is None if we hold no fitting passage of ``doc_id``. ``status`` is that of
    the document or paragraph named, which may no longer be in force."""

    kind: Literal["amended_by", "replaced_by", "refers_to"]
    doc_id: str
    chunk_id: str | None
    edge_id: str
    status: StatusResult

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "doc_id": self.doc_id, "chunk_id": self.chunk_id,
                "edge_id": self.edge_id, "status": self.status.to_dict()}


@dataclass(frozen=True)
class ParagraphStatus:
    """A paragraph of a passage that ``by``, an amending document, changes from ``effective``.

    Until that date the change is only to come, and ``status`` is the document's. From then on
    a paragraph ``replaced`` or ``deleted`` has a status of its own and no longer holds. One
    ``amended`` keeps the document's: a part of it has changed, or the amendment does not say
    clearly that all of it has. If ``by`` was itself withdrawn later, either is ``unknown`` from
    then on. ``para_id`` is then the numbered paragraph, which may begin in
    the passage before."""

    para_id: str
    status: Status
    change: Effect
    by: str
    effective: date
    edge_id: str

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "effective": self.effective.isoformat()}


@dataclass(frozen=True)
class Hit:
    """``chunk_id`` is None for a pinned document we hold no text of. ``status`` is the
    document's, or the passage's own if no rule in it holds any more. ``highlight`` is a slice
    of the chunk's own text. ``paragraphs`` names each paragraph with a change of its own, in
    the order of the text; it is empty for most hits. ``amendments`` warns of changes to the
    document whose paragraphs are not known; every hit of the document has them."""

    doc_id: str
    chunk_id: str | None
    score: float
    status: StatusResult
    highlight: tuple[int, int] | None
    attached: list[Attachment] = field(default_factory=list)
    paragraphs: list[ParagraphStatus] = field(default_factory=list)
    amendments: list[DocumentAmendment] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "doc_id": self.doc_id, "chunk_id": self.chunk_id, "score": self.score,
            "status": self.status.to_dict(),
            "highlight": list(self.highlight) if self.highlight is not None else None,
            "attached": [a.to_dict() for a in self.attached],
            "paragraphs": [p.to_dict() for p in self.paragraphs],
            "amendments": [a.to_dict() for a in self.amendments],
        }


@dataclass(frozen=True)
class Result:
    """``ranked`` is the one list every measure uses: chunk ids of rules in force, best first.
    ``ranked_upcoming`` is the same for rules not yet in force, such as one asked for by number."""

    route: Route
    out_of_scope: bool
    ref_matches: list[str]
    ranked: list[str]
    ranked_upcoming: list[str]
    in_force: list[Hit]
    upcoming: list[Hit]
    superseded: list[Hit]
    trace: Trace

    def to_dict(self, ms: bool = True) -> dict[str, Any]:
        return {
            "route": self.route, "out_of_scope": self.out_of_scope,
            "ref_matches": list(self.ref_matches), "ranked": list(self.ranked),
            "ranked_upcoming": list(self.ranked_upcoming),
            **{name: [h.to_dict() for h in getattr(self, name)]
               for name in ("in_force", "upcoming", "superseded")},
            "trace": self.trace.to_dict(ms=ms),
        }


def rrf(rankings: list[list[int]], k: int = 60) -> list[tuple[int, float]]:
    """Reciprocal rank fusion: an item scores the sum of 1 / (k + rank) over the rankings that
    hold it, ranks from 1, added in float64 in the order of ``rankings``. Best first, ties to
    the lower item."""
    total: dict[int, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, 1):
            total[item] = total.get(item, 0.0) + 1 / (k + rank)
    return _best_first(list(total.items()))


_LIST = {"in_force": "in_force", "not_yet_effective": "upcoming"}  # others: "superseded"


def _best_first(scored: list[tuple[int, float]]) -> list[tuple[int, float]]:
    return sorted(scored, key=lambda x: (-x[1], x[0]))


@dataclass
class _Item:
    """A passage, or a document with none, on its way to being a Hit."""

    doc_id: str
    at: int | None  # its place in idx.chunks
    score: float
    pinned: bool = False


def _check(cfg: RetrievalConfig, idx: IndexBundle) -> None:
    if cfg.fusion != (cfg.bm25 and cfg.dense) or not (cfg.bm25 or cfg.dense):
        raise ValueError("fusion joins two rankings: turn it on with both bm25 and dense, and "
                         "off with exactly one of them")
    if cfg.issued_by and cfg.graph:
        raise ValueError("issued_by is for a search without the graph, which knows more than the "
                         "date of issue")
    if cfg.bm25 and idx.bm25 is None:
        raise ValueError("the configuration asks for keyword search, and this index has no counts")
    if cfg.variant != idx.variant:
        raise ValueError(f"this is the {idx.variant} index, and the configuration asks for "
                         f"{cfg.variant}")
    if cfg.late_interaction and idx.colbert is None:
        raise ValueError("the configuration asks for late interaction, and the index was built "
                         "without it: build_index(..., late_interaction=True)")


class _Search:
    """One question against one index and graph."""

    def __init__(self, q: Query, cfg: RetrievalConfig, idx: IndexBundle, graph: Graph) -> None:
        self.q, self.cfg, self.idx, self.graph = q, cfg, idx, graph
        self.text = normalize(q.text)
        self.terms = query_terms(self.text)
        self.refs = query_refs(self.text)
        self._status: dict[str, StatusResult] = {}
        self._best: dict[int, float] | None = None
        self._dense: dict[str, list[tuple[int, float]]] = {}
        # the few passages with a paragraph that changes, and of them those that no longer hold
        self.changes: dict[int, list[ParagraphChange]] = {}
        for doc_id in dict.fromkeys(graph.doc_of(p) for p in graph.paragraph_changes):
            for at in idx.doc_chunks.get(doc_id, ()):
                found = [c for p in idx.chunks[at].para_ids
                         for c in graph.paragraph_changes.get(p, ())]
                if found:
                    self.changes[at] = found
        self.gone = {at for at in self.changes if self._all_gone(at)}

    def ends(self, c: ParagraphChange) -> bool:
        """True if the paragraph no longer holds on the date asked about."""
        return c.effect != "amended" and c.effective <= self.q.as_of

    def unclear(self, c: ParagraphChange) -> bool:
        return c.by_ended is not None and max(c.by_ended, c.effective) <= self.q.as_of

    def _all_gone(self, at: int) -> bool:
        ended = {c.para_id for c in self.changes[at] if self.ends(c)}
        held = set(self.idx.chunks[at].para_ids)
        return bool(ended) and all(
            p.para_id in ended for p in self.graph.docs[self.idx.chunks[at].doc_id].paragraphs
            if p.para_id in held and is_rule(p))

    def status(self, doc_id: str) -> StatusResult:
        if doc_id not in self._status:
            self._status[doc_id] = self.graph.status_on(doc_id, self.q.as_of, self.q.entity)
        return self._status[doc_id]

    def paragraph_status(self, para_id: str) -> StatusResult:
        """The paragraph's own status if it no longer holds, else its document's. The first is
        unknown if the amendment that ended it has itself ended since (``Graph.status_on``)."""
        for c in self.graph.paragraph_changes.get(para_id, ()):
            if self.ends(c):
                return self.status(para_id)
        return self.status(self.graph.doc_of(para_id))

    def passage_status(self, doc_id: str, at: int | None) -> StatusResult:
        if at in self.gone:
            return self.paragraph_status(next(c for c in self.changes[at] if self.ends(c)).para_id)
        return self.status(doc_id)

    def first_choice(self, scored: Iterable[tuple[int, float]]) -> int | None:
        """The best of a document's passages: one that holds, if there is one."""
        return min(scored, key=lambda x: (x[0] in self.gone, -x[1], x[0]), default=(None, 0.0))[0]

    def best_chunk(self, doc_id: str) -> int | None:
        """The document's best passage for the question without its references (one no longer in
        force only if there is no other). By keyword if that search is on, and then None if none
        holds a word of it; else by vector, and None if nothing is left of the question."""
        if self._best is None:
            rest, end = "", 0
            for a, b, _ in self.refs:
                rest, end = f"{rest}{self.text[end:a]} ", b
            rest = rest + self.text[end:]
            terms = query_terms(rest)
            if self.cfg.bm25:
                self._best = dict(bm25_search(self.idx.bm25, terms, k=len(self.idx.chunks)))
            else:
                self._best = dict(self.by_vector(normalize(rest))) if terms else {}
        return self.first_choice((i, self._best[i]) for i in self.idx.doc_chunks.get(doc_id, ())
                                 if i in self._best)

    def by_vector(self, text: str) -> list[tuple[int, float]]:
        """Every passage, by its vector against that of ``text``."""
        if text not in self._dense:
            self._dense[text] = dense_search(self.idx.embedder.embed_query(text), self.idx.codes,
                                             self.idx.scales, len(self.idx.chunks))
        return self._dense[text]

    def chunk_at(self, doc_id: str, offset: int) -> int | None:
        """The chunk of ``doc_id`` that holds the character at ``offset`` of its text."""
        return next((i for i in self.idx.doc_chunks.get(doc_id, ())
                     if self.idx.chunks[i].start <= offset < self.idx.chunks[i].end), None)

    def chunk_id(self, at: int | None) -> str | None:
        return self.idx.chunks[at].chunk_id if at is not None else None

    def pins(self) -> list[_Item]:
        nodes = [self.graph.doc_of(i) for _, _, ref in self.refs for i in self.idx.refs.get(ref, ())]
        out = []
        for doc_id in dict.fromkeys(nodes):
            at = self.best_chunk(doc_id)
            if at is None or at in self.gone:
                first = self.first_choice((i, 0.0) for i in self.idx.doc_chunks.get(doc_id, ()))
                at = first if at is None or first not in self.gone else at
            out.append(_Item(doc_id, at, 0.0, pinned=True))
        return out

    def list_of(self, doc_id: str, at: int | None = None) -> str:
        """The name of the list a document's passages belong to, or its passage ``at``."""
        return _LIST.get(self.passage_status(doc_id, at).status, "superseded")

    def issued_later(self, doc_id: str) -> bool:
        """Whether a document or stub was issued after the date asked about, as far as is known."""
        doc, stub = self.graph.docs.get(doc_id), self.graph.stubs.get(doc_id)
        issued = doc.issued if doc is not None else stub.date if stub is not None else None
        return issued is not None and issued > self.q.as_of

    def for_entity(self, doc_id: str) -> bool:
        kinds = self.graph.docs[doc_id].entity_types
        return self.q.entity is None or not kinds or self.q.entity in kinds

    def rerank(self, items: list[_Item], cfg: RetrievalConfig) -> tuple[list[_Item], list[_Item]]:
        """One list in its final order, and those of it the cross-encoder scored."""
        first = [c for c in items if c.pinned]
        rest = [c for c in items if not c.pinned]
        if cfg.late_interaction and rest:
            by_place = {c.at: c for c in rest[:LI_DEPTH]}
            rest = []
            for at, x in self.idx.colbert.rescore(self.text, list(by_place), cfg.li_k):
                by_place[at].score = x
                rest.append(by_place[at])
        scored = [c for c in (*first, *rest) if c.at is not None][: cfg.rerank_depth or 0]
        if scored:
            marks = self.idx.reranker.score(self.text, [self.idx.reads[c.at] for c in scored])
            for c, x in zip(scored, marks, strict=True):
                c.score = float(x)
            moved = [c for c in scored if not c.pinned]
            rest = sorted(moved, key=lambda c: (-c.score, c.at)) + rest[len(moved):]
        return first + rest, scored

    def ids(self, items: list[_Item], k: int) -> list[str]:
        return [self.idx.chunks[c.at].chunk_id for c in items if c.at is not None][:k]

    # ---- links

    def stated_at(self, e: Edge) -> int | None:
        """The chunk that holds the start of the quote of ``e``."""
        if self.idx.stated_at is not None:
            return self.idx.stated_at.get(e.edge_id)
        doc = self.graph.docs.get(e.evidence.doc_id)
        start = doc.text.find(e.evidence.quote) if doc is not None else -1
        return self.chunk_at(doc.doc_id, start) if start >= 0 else None

    def amended_by(self, at: int) -> list[Attachment]:
        out: dict[str, Attachment] = {}
        for named in dict.fromkeys(c.named for c in self.changes.get(at, ())):
            for e in self.graph.successor_edges(named, self.q.as_of):
                if e.type != "AMENDS":
                    continue
                where = self.stated_at(e)
                new = self.graph.doc_of(e.src)
                out.setdefault(e.edge_id, Attachment(
                    "amended_by", new, self.chunk_id(where), e.edge_id, self.status(new)))
        return list(out.values())

    def replaced_by(self, doc_id: str) -> list[Attachment]:
        out: dict[str, Attachment] = {}
        for e in self.graph.successor_edges(doc_id, self.q.as_of):
            new = self.graph.doc_of(e.src)
            out.setdefault(new, Attachment(
                "replaced_by", new, self.chunk_id(self.best_chunk(new)), e.edge_id,
                self.status(new)))
        return list(out.values())

    def refers_to(self, at: int) -> list[Attachment]:
        for para_id in self.idx.chunks[at].para_ids:
            for e in self.graph.references(para_id):
                node = self.graph.resolve(e.dst)
                doc_id = self.graph.doc_of(e.dst)
                if node == doc_id:
                    where, status = self.best_chunk(doc_id), self.status(doc_id)
                else:
                    status = self.paragraph_status(node)
                    para = next(p for p in self.graph.docs[doc_id].paragraphs if p.para_id == node)
                    where = self.chunk_at(doc_id, para.start)
                if where != at:  # not a reference to the passage itself
                    return [Attachment(
                        "refers_to", doc_id, self.chunk_id(where), e.edge_id, status)]
        return []

    def hit(self, item: _Item, attached: list[Attachment]) -> Hit:
        span = None
        if item.at is not None:
            span = highlight(self.idx.chunks[item.at].text, self.terms, self.idx.idf,
                             self.dead_text(item.at))
        return Hit(item.doc_id, self.chunk_id(item.at), item.score,
                   self.passage_status(item.doc_id, item.at), span, attached,
                   self.paragraphs(item.at), self.graph.document_amendments(item.doc_id, self.q.as_of))

    def dead_text(self, at: int) -> list[tuple[int, int]]:
        """Where a passage that still holds has paragraphs that do not, and headings with no
        other rule under them, as offsets in it."""
        if at in self.gone or not any(self.ends(c) for c in self.changes.get(at, ())):
            return []
        c = self.idx.chunks[at]
        out: list[Paragraph] = []
        heading: Paragraph | None = None
        under: list[bool] = []  # whether each rule under that heading has ended
        for p in self.graph.docs[c.doc_id].paragraphs:
            if p.kind == "heading":
                if under and all(under):
                    out.append(heading)
                heading, under = p, []
            elif is_rule(p):
                ended = any(self.ends(x) for x in self.graph.paragraph_changes.get(p.para_id, ()))
                under.append(ended and heading is not None)
                if ended:
                    out.append(p)
        if under and all(under):
            out.append(heading)
        return [(p.start - c.start, p.end - c.start) for p in out]

    def paragraphs(self, at: int | None) -> list[ParagraphStatus]:
        out: dict[tuple[str, str], ParagraphStatus] = {}
        for c in self.changes.get(at, ()):
            para_id = c.named if c.effect == "amended" else c.para_id
            status = self.paragraph_status(para_id).status
            if c.effect == "amended" and status == "in_force" and self.unclear(c):
                status = "unknown"
            out.setdefault((para_id, c.edge_id), ParagraphStatus(
                para_id, status, c.effect, c.by, c.effective, c.edge_id))
        return list(out.values())


def retrieve(
    q: Query, cfg: RetrievalConfig, idx: IndexBundle, graph: Graph, thresholds: dict[str, float]
) -> Result:
    """See the module docstring. ``graph`` must be of the snapshot ``idx`` was built from."""
    _check(cfg, idx)
    trace = Trace()
    lock = models_lock.load_lock()

    with trace.span("route") as span:
        s = _Search(q, cfg, idx, graph)
        kind = route(s.text)
        pins = s.pins()
        span.counts.update(refs=len(s.refs), matched=len(pins))

    with trace.span("retrieve", lock[idx.embedder.role]["repo"] if cfg.dense else None) as span:
        every = len(idx.chunks)
        whole: list[tuple[list[tuple[int, float]], int]] = []  # each ranking, and its cut
        if cfg.bm25:
            whole.append((bm25_search(idx.bm25, s.terms, every), cfg.bm25_k))
            span.counts["bm25"] = len(whole[-1][0])
        if cfg.dense:
            whole.append((s.by_vector(s.text), cfg.dense_k))
            span.counts["dense"] = len(whole[-1][0])
        span.cache_hit = idx.cache_hit

    with trace.span("fuse") as span:
        def name_of(doc_id: str, at: int | None) -> str:
            if cfg.graph:
                return s.list_of(doc_id, at)
            return "none" if cfg.issued_by and s.issued_later(doc_id) else "in_force"

        of_doc = {d: name_of(d, None) for d in idx.doc_chunks}
        list_at = [name_of(c.doc_id, i) if i in s.gone else of_doc[c.doc_id]
                   for i, c in enumerate(idx.chunks)]
        taken = {p.at for p in pins}
        found: dict[str, list[_Item]] = {}
        for name in ("in_force", "upcoming", "superseded"):
            rankings = [
                [(i, x) for i, x in (ranking if name == "in_force" else ranking[:k])
                 if list_at[i] == name][:k]
                for ranking, k in whole]
            fused = (rrf([[i for i, _ in r] for r in rankings], cfg.rrf_k) if cfg.fusion
                     else rankings[0])
            scores = dict(fused)
            first = [p for p in pins if name_of(p.doc_id, p.at) == name]
            for p in first:
                p.score = scores.get(p.at, 0.0)
            rest = [_Item(idx.chunks[i].doc_id, i, x) for i, x in fused if i not in taken]
            found[name] = [*first, *(c for c in rest if s.for_entity(c.doc_id))]
            span.counts[name] = len(found[name])
        now, later, old = found["in_force"], found["upcoming"], found["superseded"]
        pinned_old = [c for c in old if c.pinned]
        room = max(0, cfg.superseded_k - len(pinned_old))
        old_shown = pinned_old + [c for c in old if not c.pinned][:room]

    reads = cfg.rerank_depth is not None
    with trace.span("rerank", lock[idx.reranker.role]["repo"] if reads else None) as span:
        if cfg.late_interaction:
            span.counts["late_interaction"] = sum(
                min(LI_DEPTH, sum(not c.pinned for c in group)) for group in (now, later))
        now, scored = s.rerank(now, cfg)
        later, scored_later = s.rerank(later, cfg)
        top = max((c.score for c in (*scored, *scored_later)), default=None)
        span.counts.update(scored=len(scored), scored_upcoming=len(scored_later))

    with trace.span("graph") as span:
        lists: dict[str, list[Hit]] = {"in_force": [], "upcoming": [], "superseded": []}
        for name, group in (("in_force", now), ("upcoming", later)):
            for n, c in enumerate(group[: cfg.final_k]):
                links: list[Attachment] = []
                if cfg.graph and c.at is not None:
                    links = s.amended_by(c.at) + (s.refers_to(c.at) if n == 0 else [])
                lists[name].append(s.hit(c, links))
        for c in old_shown:
            links = s.amended_by(c.at) if c.at is not None else []
            lists["superseded"].append(s.hit(c, links + s.replaced_by(c.doc_id)))
        hits = [h for group in lists.values() for h in group]
        span.counts.update(hits=len(hits), links=sum(len(h.attached) for h in hits))

    limit = thresholds.get("oos")
    return Result(
        route=kind,
        out_of_scope=limit is not None and top is not None and top < limit,
        ref_matches=[p.doc_id for p in pins],
        ranked=s.ids(now, cfg.eval_k), ranked_upcoming=s.ids(later, cfg.eval_k),
        in_force=lists["in_force"], upcoming=lists["upcoming"], superseded=lists["superseded"],
        trace=trace,
    )
