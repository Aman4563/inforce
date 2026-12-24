"""Gold candidates and their pre-checks (M6).

A *candidate* is a draft gold item before the owner has seen it: a ``GoldItem`` without ``split``
or the owner's ``checker``/``checked_on``/``minutes``, plus a ``cand_id``. Candidates are drafted by
a model and pre-checked automatically — by code and by two models — so the owner reviews fewer, and
better, items. Nothing here is the gold set: candidates live in ``data/cache/gold/candidates.jsonl``
(gitignored) and are promoted to ``eval/gold/items.jsonl`` only after the owner checks them.

Generators (``from_faq``, ``from_paragraphs``) and the two model pre-checks all go through
``inforce.llm.run_batch`` (cached, logged, batched, with the web text wrapped as untrusted data).
The backend runner is injectable so tests pass a fake one; no real model is ever called in tests.

``from_faq`` drafts questions from RBI's own "All you wanted to know about NBFCs" FAQ page. That
page is fetched once, by the owner, with ``inforce fetch faq`` (``fetch_faq`` below): a single
polite GET with Task 4's challenge check, saved to ``data/raw/``. The real page is never committed;
``tests/fixtures/rbi/faq_nbfc.html`` is a clearly synthetic stand-in in the same HTML shape.

The ``code`` pre-check is exactly ``validate``'s per-item rules minus the owner fields (it reuses
``inforce.eval.gold._check_item(code=True)`` — there is no second copy). The two model pre-checks
read each draft and its citations and return a verdict; for an ``unanswerable`` draft they instead
see the top-10 passages a full-strength search returns and say whether those answer it. When the
generator and a checker share a backend, that checker's verdict is flagged ``same_as_generator``.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import random
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from inforce import llm
from inforce.eval import gold
from inforce.eval.gold import Citation, GoldItem, make_id
from inforce.graph.status import Graph, edge_date, qualifies

if TYPE_CHECKING:
    from inforce.models import Chunk
    from inforce.store import Snapshot

# ------------------------------------------------------------------ constants

GEN_TASK, GEN_VERSION = "gold_generate", "v1"
PRE_TASK, PRE_VERSION = "gold_precheck", "v1"
_PROMPTS = Path(__file__).resolve().parents[2] / "prompts"
GEN_PROMPT = _PROMPTS / "gold_generate.md"
PRE_PROMPT = _PROMPTS / "gold_precheck.md"

CANDIDATES_PATH = Path("data/cache/gold/candidates.jsonl")
LLM_CACHE_DIR = Path("data/cache/llm")

# The "All you wanted to know about NBFCs" FAQ (dated Nov 11, 2026), as the research FAQ index
# links it: FAQDisplay.aspx?Id=92. The owner confirms it before the one approved fetch; override
# it with --url. Fetching an extra RBI page is owner-gated, so this URL is never requested in tests.
FAQ_URL = "https://www.rbi.org.in/Scripts/FAQDisplay.aspx?Id=92"
FAQ_DOC_KEY = "rbi:faq:nbfc"  # lock key; its raw file is data/raw/rbi_faq_nbfc.html
FAQ_RAW_NAME = "rbi_faq_nbfc.html"
FAQ_LIMIT = 8  # trimmed to the first eight questions

ENTITIES = ("nbfc", "payments")
_GONE = ("superseded", "withdrawn", "repealed")
_SUPPORTS = frozenset({"yes", "no", "partial"})
_CORRECT = frozenset({"yes", "no"})
_ANSWERABLE = frozenset({"yes", "no"})


# ------------------------------------------------------------------ Candidate


@dataclass(frozen=True)
class Candidate:
    """A draft gold item: a ``GoldItem`` minus ``split`` and the owner fields, plus ``cand_id``.

    ``provenance`` carries ``source``, ``source_ref``, ``generator`` and ``prechecks`` (and
    ``recheck``: None here) — everything but the owner's ``checker``/``checked_on``/``minutes``,
    which are added when the item is promoted to the gold set.
    """

    cand_id: str
    id: str
    question: str
    type: str
    as_of: date | None
    entity: str | None
    answer: str | None
    citations: list[Citation] | None = field(default_factory=list)
    trap_source: Citation | None = None
    provenance: dict[str, Any] | None = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "cand_id": self.cand_id,
            "id": self.id,
            "question": self.question,
            "type": self.type,
            "as_of": self.as_of.isoformat() if isinstance(self.as_of, date) else self.as_of,
            "entity": self.entity,
            "answer": self.answer,
            "citations": [c.to_dict() for c in (self.citations or [])],
            "trap_source": self.trap_source.to_dict() if self.trap_source is not None else None,
            "provenance": self.provenance,
        }

    @classmethod
    def from_dict(cls, data: Any) -> Candidate:
        if not isinstance(data, dict):
            data = {}
        cites = data.get("citations")
        trap = data.get("trap_source")
        return cls(
            cand_id=data.get("cand_id"),
            id=data.get("id"),
            question=data.get("question"),
            type=data.get("type"),
            as_of=gold._parse_date(data.get("as_of")),
            entity=data.get("entity"),
            answer=data.get("answer"),
            citations=[Citation.from_dict(c) for c in cites] if isinstance(cites, list) else None,
            trap_source=Citation.from_dict(trap) if trap is not None else None,
            provenance=data.get("provenance", {}),
        )

    def to_gold_item(self) -> GoldItem:
        """The candidate as a ``GoldItem`` with no ``split`` yet, for the shared checks."""
        return GoldItem(
            id=self.id, question=self.question, type=self.type, as_of=self.as_of,
            entity=self.entity, answer=self.answer, citations=self.citations,
            trap_source=self.trap_source, split=None, provenance=self.provenance)


def cand_id(prefix: str, question: str, as_of: date | None = None) -> str:
    """A stable id for a candidate. ``as_of`` is part of it so a temporal pair, which shares most
    of its wording, gets two different ids."""
    stamp = as_of.isoformat() if isinstance(as_of, date) else ""
    digest = hashlib.sha1(f"{prefix}|{stamp}|{question}".encode()).hexdigest()[:10]
    return f"c-{prefix}-{digest}"


def read_candidates(path: str | Path = CANDIDATES_PATH) -> list[Candidate]:
    p = Path(path)
    if not p.exists():
        return []
    return [Candidate.from_dict(json.loads(line))
            for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_candidates(cands: list[Candidate], path: str | Path = CANDIDATES_PATH) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(c.to_dict(), ensure_ascii=False, sort_keys=True) + "\n"
                         for c in cands), encoding="utf-8")


# ------------------------------------------------------------------ FAQ page


def faq_items(html: str) -> list[dict[str, str]]:
    """The FAQ's questions and their page answers, in order, trimmed to the first ``FAQ_LIMIT``.
    Questions are the ``p.faq-question`` nodes; the answer is the text up to the next question."""
    from selectolax.lexbor import LexborHTMLParser

    tree = LexborHTMLParser(html)
    out: list[dict[str, str]] = []
    for node in tree.css("p.faq-question"):
        q = _clean(node.text())
        q = _strip_number(q)
        answer = ""
        sib = node.next
        while sib is not None and not _is_question(sib):
            if sib.tag in ("p", "div") and _clean(sib.text()):
                answer = _clean(sib.text())
                break
            sib = sib.next
        if q:
            out.append({"question": q, "answer": answer})
        if len(out) >= FAQ_LIMIT:
            break
    return out


def faq_questions(html: str) -> list[str]:
    """Just the FAQ questions (see ``faq_items``)."""
    return [it["question"] for it in faq_items(html)]


def _is_question(node: Any) -> bool:
    return node.tag == "p" and "faq-question" in (node.attributes.get("class") or "")


def _clean(text: str | None) -> str:
    return " ".join((text or "").split())


def _strip_number(text: str) -> str:
    return re.sub(r"^(?:Q\.?\s*)?\d+\.\s*", "", text).strip()


def fetch_faq(client, lock, *, url: str = FAQ_URL, today: date) -> Path:
    """One polite GET of the FAQ page, with Task 4's challenge check, recorded in corpus.lock and
    saved to the lock's raw folder (``data/raw/rbi_faq_nbfc.html``).

    The fetch runs under the lock like every other RBI page, so it is recorded and the capped
    download budget is respected. If the lock already holds an ``ok`` entry for the FAQ **and** the
    saved file is present, the page is returned without a GET — an existing save is never
    overwritten and the budget is not spent twice. Raises ``inforce.ingest.http.Blocked`` on a
    challenge or a blocking status, and ``ValueError`` if the page is not served as HTML. **Never
    call this against the live site without the owner's approval**; tests drive it with a mocked
    transport.
    """
    from inforce.ingest.http import Blocked, content_sha256, is_challenge
    from inforce.models import LockEntry

    path = lock.raw_path(FAQ_DOC_KEY)
    held = lock.entries.get(FAQ_DOC_KEY)
    if held is not None and held.status == "ok" and path.exists():
        return path  # already saved under the lock: do not re-fetch or overwrite

    result = client.get(url, expect="html")
    if result.status == "blocked":
        raise Blocked(url)
    if result.status != "ok" or result.body is None:
        raise ValueError(f"FAQ page not served as HTML ({result.status}): {url}")
    if is_challenge(result.body, "html"):  # belt and suspenders: get() already classifies this
        raise Blocked(url)
    try:
        csha = content_sha256(result.body)
    except Exception:  # noqa: BLE001 - a content hash is best-effort for this one page
        csha = None
    entry = LockEntry(doc_key=FAQ_DOC_KEY, url=url, fetched_on=today.isoformat(),
                      first_seen=today.isoformat(),
                      raw_sha256=hashlib.sha256(result.body).hexdigest(), content_sha256=csha,
                      etag=result.etag, last_modified=result.last_modified, status="ok")
    lock.upsert(entry, body=result.body)
    lock.save()
    return path


# ------------------------------------------------------------------ prompt rendering


def _render_gen(items: list[dict]) -> str:
    return f"{GEN_PROMPT.read_text(encoding='utf-8').strip()}\n\n{llm.untrusted_block(items)}"


def _render_pre(items: list[dict]) -> str:
    return f"{PRE_PROMPT.read_text(encoding='utf-8').strip()}\n\n{llm.untrusted_block(items)}"


def _generator(backend: str, r: llm.LLMResult) -> dict[str, Any]:
    return {"backend": backend, "model": r.model, "cli_version": r.cli_version, "date": r.date}


def _provenance(source: str, source_ref: str, generator: dict[str, Any] | None) -> dict[str, Any]:
    return {"source": source, "source_ref": source_ref, "generator": generator,
            "prechecks": {}, "recheck": None}


# ------------------------------------------------------------------ snapshot helpers


def _entity_of(snap: Snapshot, doc_id: str) -> str | None:
    try:
        doc = snap.doc(doc_id)
    except KeyError:
        return None
    for e in ENTITIES:
        if e in (doc.entity_types or []):
            return e
    return None


# A paragraph is a *substantive rule* we may cite only if it is not a heading and is either a
# numbered clause or a table row. On RBI pages the unnumbered text blocks at the top are the
# letterhead (a "RBI/..." ref line), the date, the addressee and salutation, and the title/preamble
# — never the rule — so requiring a number (or a table row) rejects that boilerplate. See the
# coordinator review (Critical 1): the old "first usable paragraph" cited exactly that letterhead.
_LEADING_NUM = re.compile(r'[\s"\u201c\u2018\'\[(]*\(?(\d{1,3}[A-Z]?)\)?[.)]')


def _is_substantive(p) -> bool:
    return p.kind != "heading" and (p.number is not None or p.kind == "table_row")


def _para_by_id(doc, para_id: str):
    return next((p for p in doc.paragraphs if p.para_id == para_id), None)


def _pick_paragraph(snap: Snapshot, doc_id: str, prefer: list[str] | None = None,
                    *, table_only: bool = False):
    """The first substantive rule paragraph of ``doc_id`` (``_is_substantive``) that passes the
    shared quote check (``gold.quote_ok``), as ``(doc, paragraph)``. When ``prefer`` is given only
    those paragraph ids are considered, in that order, so the quote comes from a known anchor (a
    chunk's own paragraphs, or the one paragraph an amendment targets) — there is no document-wide
    fallback to the letterhead. ``(doc, None)`` when none qualifies; ``(None, None)`` if not held."""
    try:
        doc = snap.doc(doc_id)
    except KeyError:
        return None, None
    if prefer is not None:
        order = [p for pid in prefer for p in (_para_by_id(doc, pid),) if p is not None]
    else:
        order = list(doc.paragraphs)
    for p in order:
        if table_only and p.kind != "table_row":
            continue
        if not table_only and not _is_substantive(p):
            continue
        if p.text.strip() and gold.quote_ok(p.text, doc):
            return doc, p
    return doc, None


def _pick_quote(snap: Snapshot, doc_id: str, prefer: list[str] | None = None) -> str | None:
    """The text of the first substantive, usable paragraph of ``doc_id`` (see ``_pick_paragraph``);
    ``None`` when the document holds none."""
    _doc, p = _pick_paragraph(snap, doc_id, prefer)
    return p.text if p is not None else None


def _reference_date(snap: Snapshot) -> date:
    days = [d.effective or d.issued for d in snap.docs if (d.effective or d.issued)]
    return max(days) if days else date.today()


def _stratified(chunks: list[Chunk], seed: int, n: int | None = None) -> list[Chunk]:
    """Chunks sampled stratified by document: a seeded shuffle within each document, then one
    chunk taken from each document in turn (round-robin), up to ``n`` (all when None)."""
    groups: dict[str, list[Chunk]] = defaultdict(list)
    for c in chunks:
        groups[c.doc_id].append(c)
    rng = random.Random(seed)
    doc_ids = sorted(groups)
    for d in doc_ids:
        rng.shuffle(groups[d])
    rng.shuffle(doc_ids)
    out: list[Chunk] = []
    more = True
    while more and (n is None or len(out) < n):
        more = False
        for d in doc_ids:
            if groups[d]:
                out.append(groups[d].pop())
                more = True
                if n is not None and len(out) >= n:
                    break
    return out


# ------------------------------------------------------------------ from_faq


def from_faq(html: str, snap: Snapshot, backend: str, *, retriever=None, graph: Graph | None = None,
             runner: llm.Runner | None = None, config: dict | None = None,
             cache_dir: str | Path = LLM_CACHE_DIR,
             run_date: str | None = None) -> list[Candidate]:
    """Draft one ``single_fact`` candidate per FAQ question. The model proposes the in-force
    answer and a verbatim quote from a held page; the page's own answer is kept in ``source_ref``
    for the owner but is never the gold answer. ``retriever(question) -> list[{doc_id, text}]``
    supplies the in-force passages shown for that question; the default runs the full-strength
    search per question (not a dump of every document's first paragraph — see Critical 3). A
    drafted citation is kept only when its quote passes the shared check and the cited paragraph is
    in force on the drafted ``as_of``; a question the model cannot ground that way is dropped.
    Raises ``ValueError`` if the page yields no questions."""
    pairs = faq_items(html)
    if not pairs:
        raise ValueError("no questions parsed from the FAQ page; check the page or the parser")
    g = graph or Graph(snap)
    find = retriever or _faq_retriever(snap, g, Path(cache_dir))

    items = [{"id": str(i), "type": "faq", "question": p["question"], "page_answer": p["answer"],
              "context": find(p["question"])} for i, p in enumerate(pairs)]
    results = llm.run_batch(GEN_TASK, GEN_VERSION, items, _render_gen, backend,  # type: ignore[arg-type]
                            cache_dir=Path(cache_dir), runner=runner, config=config,
                            run_date=run_date)
    out: list[Candidate] = []
    for p, r in zip(pairs, results, strict=True):
        o = r.output
        if not isinstance(o, dict) or o.get("skip") or not o.get("question"):
            continue
        q = str(o["question"])
        doc_id, quote = o.get("doc_id"), o.get("quote")
        as_of = gold._parse_date(o.get("as_of"))
        entity = o.get("entity")
        # Keep the citation only when it is a usable in-force quote the model actually drew on.
        if not (isinstance(doc_id, str) and isinstance(quote, str)):
            continue
        try:
            doc = snap.doc(doc_id)
        except KeyError:
            continue
        if not gold.quote_ok(quote, doc) or not _para_in_force(g, snap, doc_id, quote, as_of, entity):
            continue
        prov = _provenance("rbi_faq", f"FAQ question: {p['question']} | page answer: {p['answer']}",
                           _generator(backend, r))
        out.append(Candidate(cand_id=cand_id("faq", q, as_of), id=make_id(q), question=q,
                             type="single_fact", as_of=as_of, entity=entity,
                             answer=o.get("answer"), citations=[Citation(doc_id, quote)],
                             provenance=prov))
    return out


def _faq_retriever(snap: Snapshot, graph: Graph, cache_dir: Path):
    """The default FAQ context: the full-strength search's top in-force passages for a question.
    Built lazily (and once); it uses the real models, so tests inject a stub instead."""
    from inforce.index.build import build_index
    from inforce.pipeline.retrieve import FULL_CONFIG, Query, retrieve

    idx = build_index(snap, "breadcrumb", late_interaction=True,
                      cache_dir=Path(cache_dir).parent / "index")
    by_id = {c.chunk_id: c for c in idx.chunks}
    day = _reference_date(snap)

    def find(question: str) -> list[dict]:
        res = retrieve(Query(question, day, None), FULL_CONFIG, idx, graph, {})
        out = []
        for cid in res.ranked[:10]:
            c = by_id.get(cid)
            if c is not None:
                out.append({"doc_id": c.doc_id, "text": c.text})
        return out

    return find


# ------------------------------------------------------------------ from_paragraphs

_GENERIC = frozenset({"single_fact", "table_lookup", "multi_hop"})


def from_paragraphs(chunks: list[Chunk], type: str, n: int, backend: str, *, snap: Snapshot,
                    graph: Graph, seed: int = 4563, as_of: date | None = None,
                    runner: llm.Runner | None = None, config: dict | None = None,
                    cache_dir: str | Path = LLM_CACHE_DIR,
                    run_date: str | None = None) -> list[Candidate]:
    """Draft up to ``n`` candidates of ``type`` from passages sampled stratified by document.

    - ``trap``: from superseded or withdrawn passages that have a successor; the answer comes from
      ``graph.successors()`` and ``trap_source`` cites the old passage.
    - ``in_force_temporal``: built on an AMENDS or WITHDRAWN_BY edge, as a pair with ``as_of`` on
      either side of the edge's date, each citing a passage in force on its own date.
    - ``unanswerable``: an in-lens question the held pages do not answer (no citation).
    - ``single_fact`` / ``table_lookup`` / ``multi_hop``: a question grounded in one sampled
      passage, which it cites.
    """
    kw = {"backend": backend, "snap": snap, "graph": graph, "seed": seed, "runner": runner,
          "config": config, "cache_dir": Path(cache_dir), "run_date": run_date}
    if type == "trap":
        return _trap(chunks, n, **kw)
    if type == "in_force_temporal":
        return _temporal(chunks, n, **kw)
    if type == "unanswerable":
        return _unanswerable(chunks, n, as_of=as_of, **kw)
    if type in _GENERIC:
        return _generic(chunks, type, n, as_of=as_of, **kw)
    raise ValueError(f"from_paragraphs cannot draft {type!r}")


def _batch(items, backend, snap, graph, seed, runner, config, cache_dir, run_date,
           render=_render_gen):
    return llm.run_batch(GEN_TASK, GEN_VERSION, items, render, backend,
                         cache_dir=cache_dir, runner=runner, config=config, run_date=run_date)


def _render_gen_context(context: list[dict]):
    """A generate render that shows one shared context block (as untrusted data) once, before the
    per-item block. Used by ``unanswerable`` so the covered-topics context is not repeated per
    item. Each item still carries a digest of this context, so ``run_batch``'s cache tracks it."""
    def render(items: list[dict]) -> str:
        head = GEN_PROMPT.read_text(encoding="utf-8").strip()
        shared = llm.untrusted_block([{"shared_context": context}])
        return f"{head}\n\nShared context (topics the held pages cover):\n{shared}\n\n" \
               f"{llm.untrusted_block(items)}"
    return render


def _status(graph, node, on, audience=None):
    try:
        return graph.status_on(node, on, audience).status
    except KeyError:
        return None


def _para_in_force(graph, snap, doc_id, quote, on, entity):
    """True if the paragraph holding ``quote`` is in force on ``on`` for ``entity`` (the same
    check the code pre-check makes, so a kept citation passes it)."""
    try:
        doc = snap.doc(doc_id)
    except KeyError:
        return False
    node = gold._quote_para(quote, doc) or doc_id
    return _status(graph, node, on, entity) == "in_force"


def _pick_in_force(snap, graph, doc_id, on, *, table_only=False):
    """``(doc_id, quote)`` of the first substantive, usable paragraph of ``doc_id`` that is in
    force on ``on`` for the document's audience, or ``None``."""
    _doc, p = _pick_paragraph(snap, doc_id, table_only=table_only)
    if p is None:
        return None
    if _para_in_force(graph, snap, doc_id, p.text, on, _entity_of(snap, doc_id)):
        return Citation(doc_id, p.text)
    return None


def _new_rule_citation(snap, graph, amended_para_id, succ_doc, on):
    """The substituted new paragraph in ``succ_doc`` for an amended paragraph: the first paragraph
    whose printed number matches the amended paragraph's, is usable, and is in force on ``on``.
    ``None`` when the new wording is not held (so the site is dropped rather than mis-cited)."""
    src_doc = snap.doc(graph.doc_of(amended_para_id))
    amended = _para_by_id(src_doc, amended_para_id)
    want = str(amended.number).strip("()") if amended and amended.number else None
    if not want:
        return None
    try:
        doc = snap.doc(succ_doc)
    except KeyError:
        return None
    for p in doc.paragraphs:
        m = _LEADING_NUM.match(p.text)
        if m and m.group(1) == want and gold.quote_ok(p.text, doc) and \
                _para_in_force(graph, snap, succ_doc, p.text, on, _entity_of(snap, succ_doc)):
            return Citation(succ_doc, p.text)
    return None


def _successor_citation(snap, graph, node_id, on):
    """What now applies in place of ``node_id`` (a superseded/amended paragraph or document), as a
    usable in-force ``Citation``. When the paragraph was amended, the only sound answer is the
    paragraph that substituted it (``_new_rule_citation``); if its new wording is not held we drop
    the site rather than cite an unrelated clause of the amending page. A paragraph/document
    replaced wholesale (SUPERSEDES/CONSOLIDATES/REPEALS) is answered from the first substantive
    in-force paragraph of a replacing document. ``None`` when nothing citable."""
    edges = graph.successor_edges(node_id, on)
    amends = [e for e in edges if e.type == "AMENDS"]
    if amends:
        for e in amends:
            cit = _new_rule_citation(snap, graph, node_id, graph.doc_of(e.src), on)
            if cit is not None:
                return cit
        return None  # amended, but the substituted wording is not held: no sound answer
    for succ_doc in graph.successors(node_id, on):
        cit = _pick_in_force(snap, graph, succ_doc, on)
        if cit is not None:
            return cit
    return None


def _trap(chunks, n, *, backend, snap, graph, seed, runner, config, cache_dir, run_date):
    # Sample superseded/amended *paragraphs* (H9), not whole documents, so an amended-away clause
    # (the flagship old para 26/27) is reached — a document whose status is still in force can hold
    # a superseded paragraph (Important 8). The trap_source quotes that paragraph's own text; the
    # answer is cited from what replaced it.
    usable = []  # (trap_doc, trap_quote, as_of, successor Citation)
    seen = set()  # (doc_id, quote): dedupe traps on the same old passage (Minor)
    for c in _stratified(chunks, seed):
        try:
            doc = snap.doc(c.doc_id)
        except KeyError:
            continue
        for pid in c.para_ids:
            p = _para_by_id(doc, pid)
            if p is None or not _is_substantive(p) or not gold.quote_ok(p.text, doc):
                continue
            try:
                last = graph.status_on(pid, date.max, None)
            except KeyError:
                continue
            if last.status not in _GONE or last.since is None:
                continue
            key = (c.doc_id, p.text)
            if key in seen:
                continue
            cite = _successor_citation(snap, graph, pid, last.since)
            if cite is None:
                continue  # superseded with no citable in-force successor passage: skip
            seen.add(key)
            usable.append((c.doc_id, p.text, last.since, cite))
            if len(usable) >= n:
                break
        if len(usable) >= n:
            break
    items = [{"id": str(i), "type": "trap",
              "source": {"doc_id": td, "text": tq},
              "successor": {"doc_id": cite.doc_id, "text": cite.quote}}
             for i, (td, tq, _when, cite) in enumerate(usable)]
    results = _batch(items, backend, snap, graph, seed, runner, config, cache_dir, run_date)
    out: list[Candidate] = []
    for (td, tq, when, cite), r in zip(usable, results, strict=True):
        o = r.output
        if not isinstance(o, dict) or o.get("skip") or not o.get("question"):
            continue
        q = str(o["question"])
        prov = _provenance("llm", f"superseded passage of {td} -> successor {cite.doc_id}",
                           _generator(backend, r))
        out.append(Candidate(
            cand_id=cand_id("trap", q, when), id=make_id(q), question=q, type="trap", as_of=when,
            entity=_entity_of(snap, cite.doc_id), answer=o.get("answer"),
            citations=[cite], trap_source=Citation(td, tq), provenance=prov))
    return out


def _temporal_sites(snap, graph, seed):
    """Clean before/after sites on AMENDS or WITHDRAWN_BY edges. Each is a reference string with a
    ``before`` and an ``after`` ``(doc_id, quote, date)``: the before quote is in force on the day
    before the change, the after quote on the change date, so a dated question has one answer each.

    AMENDS sites come from ``graph.amendments()``: the before quote is the amended paragraph itself
    (in force before, superseded on/after — H9), and the after quote is the paragraph that
    substituted it in the amending document (``_new_rule_citation``); a site whose new wording is
    not held is dropped. WITHDRAWN_BY sites cite the withdrawn document before and the withdrawing
    document (the edge's evidence page) after; a list-sourced edge is dropped."""
    docset = {d.doc_id for d in snap.docs}
    sites = []
    for para_id, e, when, _ended in graph.amendments():
        if e.audience is not None:
            continue
        before_day, after_day = when - timedelta(days=1), when
        src_doc = graph.doc_of(para_id)
        _doc, bp = _pick_paragraph(snap, src_doc, prefer=[para_id])
        if bp is None or not _para_in_force(graph, snap, src_doc, bp.text, before_day,
                                            _entity_of(snap, src_doc)):
            continue
        after = _new_rule_citation(snap, graph, para_id, graph.doc_of(e.src), after_day)
        if after is None:
            continue
        sites.append((f"{e.type} {e.edge_id} @ {para_id}",
                      (src_doc, bp.text, before_day), (after.doc_id, after.quote, after_day)))
    for e in snap.edges:
        if e.type != "WITHDRAWN_BY" or not qualifies(e) or e.audience is not None:
            continue
        when = edge_date(e)
        before_day, after_day = when - timedelta(days=1), when
        dst = graph.resolve(e.dst)
        after_doc = e.evidence.doc_id  # the withdrawing page, not successors() (it skips WITHDRAWN_BY)
        if dst not in docset or after_doc not in docset:
            continue  # a list-sourced withdrawal has no held before/after page to cite
        before = _pick_in_force(snap, graph, dst, before_day)
        after = _pick_in_force(snap, graph, after_doc, after_day)
        if before is None or after is None:
            continue
        sites.append((f"WITHDRAWN_BY {e.edge_id}",
                      (dst, before.quote, before_day), (after_doc, after.quote, after_day)))
    random.Random(seed).shuffle(sites)
    return sites


def _temporal(chunks, n, *, backend, snap, graph, seed, runner, config, cache_dir, run_date):
    sites = _temporal_sites(snap, graph, seed)[:n]
    # The model sees BOTH the old and the new rule and the effective date, and writes a distinct
    # question and answer for each side (Critical 2). The two questions keep the pair's ids unique
    # without a mechanical "(as of ...)" suffix on a question the prompt asks to be dateless (Minor).
    items = [{"id": str(i), "type": "in_force_temporal",
              "old_rule": {"doc_id": b[0], "text": b[1]},
              "new_rule": {"doc_id": a[0], "text": a[1]},
              "changed_on": a[2].isoformat()}  # the effective date, on/after which the new rule holds
             for i, (_ref, b, a) in enumerate(sites)]
    results = _batch(items, backend, snap, graph, seed, runner, config, cache_dir, run_date)
    out: list[Candidate] = []
    for (ref, before, after), r in zip(sites, results, strict=True):
        o = r.output
        if not isinstance(o, dict) or o.get("skip"):
            continue
        qb, qa = o.get("question_before"), o.get("question_after")
        if not (isinstance(qb, str) and qb.strip() and isinstance(qa, str) and qa.strip()):
            continue
        for (doc_id, quote, day), q, ans_key in (
                (before, str(qb), "answer_before"), (after, str(qa), "answer_after")):
            prov = _provenance("llm", f"{ref} ({ans_key.split('_')[1]})", _generator(backend, r))
            out.append(Candidate(
                cand_id=cand_id("temporal", q, day), id=make_id(q), question=q,
                type="in_force_temporal", as_of=day, entity=_entity_of(snap, doc_id),
                answer=o.get(ans_key), citations=[Citation(doc_id, quote)], provenance=prov))
    return out


def _unanswerable(chunks, n, *, as_of, backend, snap, graph, seed, runner, config, cache_dir,
                  run_date):
    sample = _stratified(chunks, seed, max(n, 5))
    # One shared context, trimmed and shown once by the render (Important 9), not repeated per item.
    context = [{"doc_id": c.doc_id, "text": c.text[:300]} for c in sample]
    digest = hashlib.sha1(llm.canonical_json(context).encode()).hexdigest()[:12]
    items = [{"id": str(i), "type": "unanswerable", "entity": "nbfc",
              "near": sample[i % len(sample)].doc_id if sample else None,
              "context_digest": digest}  # keeps the shared context in run_batch's cache key
             for i in range(n)]
    results = _batch(items, backend, snap, graph, seed, runner, config, cache_dir, run_date,
                     render=_render_gen_context(context))
    day = as_of or _reference_date(snap)
    out: list[Candidate] = []
    for r in results:
        o = r.output
        if not isinstance(o, dict) or o.get("skip") or not o.get("question"):
            continue
        q = str(o["question"])
        prov = _provenance("llm", "in-lens topic not covered by the held pages",
                           _generator(backend, r))
        out.append(Candidate(
            cand_id=cand_id("unanswerable", q, day), id=make_id(q), question=q,
            type="unanswerable", as_of=day, entity=o.get("entity"),
            answer=o.get("answer") or "Not covered by the held RBI pages.",
            citations=[], provenance=prov))
    return out


def _passages(chunks, seed, snap, graph, day, *, table_only=False):
    """Substantive, usable, in-force ``(doc, paragraph)`` pairs from the sampled chunks, stratified
    by document, deduped. ``table_only`` keeps only table rows (for ``table_lookup``); otherwise
    only numbered clauses (prose rules), so a single-fact passage is not a bare table row."""
    seen = set()
    for c in _stratified(chunks, seed):
        try:
            doc = snap.doc(c.doc_id)
        except KeyError:
            continue
        for pid in c.para_ids:
            if (c.doc_id, pid) in seen:
                continue
            p = _para_by_id(doc, pid)
            if p is None or p.kind == "heading":
                continue
            if table_only and p.kind != "table_row":
                continue
            if not table_only and p.number is None:
                continue
            if not gold.quote_ok(p.text, doc):
                continue
            if not _para_in_force(graph, snap, c.doc_id, p.text, day, _entity_of(snap, c.doc_id)):
                continue
            seen.add((c.doc_id, pid))
            yield doc, p


def _pair_distinct(pool, n):
    """Up to ``n`` pairs of passages from distinct documents, for ``multi_hop`` (each item must
    rest on more than one passage)."""
    pairs, pending = [], None
    for doc, p in pool:
        if pending is None:
            pending = (doc, p)
        elif pending[0].doc_id != doc.doc_id:
            pairs.append((pending, (doc, p)))
            pending = None
            if len(pairs) >= n:
                break
    return pairs


def _generic(chunks, type, n, *, as_of, backend, snap, graph, seed, runner, config, cache_dir,
             run_date):
    day = as_of or _reference_date(snap)
    pool = _passages(chunks, seed, snap, graph, day, table_only=(type == "table_lookup"))
    picks: list[list[Citation]] = []
    items: list[dict] = []
    if type == "multi_hop":
        for i, (a, b) in enumerate(_pair_distinct(pool, n)):
            items.append({"id": str(i), "type": type, "passages": [
                {"doc_id": a[0].doc_id, "text": a[1].text},
                {"doc_id": b[0].doc_id, "text": b[1].text}]})
            picks.append([Citation(a[0].doc_id, a[1].text), Citation(b[0].doc_id, b[1].text)])
    else:
        for i, (doc, p) in enumerate(pool):
            if i >= n:
                break
            items.append({"id": str(i), "type": type,
                          "source": {"doc_id": doc.doc_id, "text": p.text}})
            picks.append([Citation(doc.doc_id, p.text)])
    results = _batch(items, backend, snap, graph, seed, runner, config, cache_dir, run_date)
    out: list[Candidate] = []
    for cites, r in zip(picks, results, strict=True):
        o = r.output
        if not isinstance(o, dict) or o.get("skip") or not o.get("question"):
            continue
        q = str(o["question"])
        refs = ", ".join(dict.fromkeys(c.doc_id for c in cites))
        prov = _provenance("llm", f"passage(s) {refs}", _generator(backend, r))
        out.append(Candidate(
            cand_id=cand_id(type, q, day), id=make_id(q), question=q, type=type, as_of=day,
            entity=_entity_of(snap, cites[0].doc_id), answer=o.get("answer"),
            citations=cites, provenance=prov))
    return out


# ------------------------------------------------------------------ pre-checks


def code_precheck(cand: Candidate, snap: Snapshot, graph: Graph) -> list[str]:
    """``validate``'s per-item rules minus the owner's ``checker``/``minutes`` checks and the
    ``split`` check, by reusing the shared ``gold._check_item(code=True)``."""
    docs = {d.doc_id: d for d in snap.docs}
    errors: list[str] = []
    gold._check_item(cand.to_gold_item(), docs, graph, errors, code=True)
    return errors


def _default_retriever(snap: Snapshot, graph: Graph, cache_dir: str | Path):
    """A retriever that runs the full-strength search and returns a draft's top-10 passage texts.
    Built lazily (and once) only when an unanswerable candidate needs it; the index uses the real
    models, so tests inject a stub instead."""
    from inforce.index.build import build_index
    from inforce.pipeline.retrieve import FULL_CONFIG, Query, retrieve

    idx = build_index(snap, "breadcrumb", late_interaction=True,
                      cache_dir=Path(cache_dir).parent / "index")
    by_id = {c.chunk_id: c for c in idx.chunks}

    def retrieve_top(cand: Candidate) -> list[str]:
        res = retrieve(Query(cand.question, cand.as_of or _reference_date(snap), cand.entity),
                       FULL_CONFIG, idx, graph, {})
        return [by_id[cid].text for cid in res.ranked[:10] if cid in by_id]

    return retrieve_top


def precheck(cands: list[Candidate], snap: Snapshot, graph: Graph,
             backends: tuple[str, str] = ("claude", "ollama"), *, runner: llm.Runner | None = None,
             config: dict | None = None, retriever=None, cache_dir: str | Path = LLM_CACHE_DIR,
             run_date: str | None = None) -> list[Candidate]:
    """Run the code pre-check and two model pre-checks over ``cands`` and return copies whose
    ``provenance.prechecks`` holds ``code``, ``model_a`` and ``model_b``. ``backends`` names the
    two checker backends; a checker that shares the generator's backend is flagged
    ``same_as_generator``. ``retriever`` supplies the top-10 passages for unanswerable drafts."""
    cfg = config or llm.load_config()
    # Confirm both checker backends are configured before any model call, so an unset ollama
    # fails before (not after) running the first backend.
    for b in backends:
        llm._backend_settings(b, cfg)
    ids = Counter(c.id for c in cands if isinstance(c.id, str))
    questions = Counter(c.question for c in cands if isinstance(c.question, str))
    code = []
    for c in cands:
        errs = code_precheck(c, snap, graph)
        # validate's id/question uniqueness, across the candidate set (the owner must not promote
        # two drafts with one id or one question).
        if isinstance(c.id, str) and ids[c.id] > 1:
            errs.append(f"id {c.id} is not unique among candidates ({ids[c.id]})")
        if isinstance(c.question, str) and questions[c.question] > 1:
            errs.append(f"question is not unique among candidates ({questions[c.question]})")
        code.append({"ok": not errs, "reasons": errs})
    if retriever is None and any(c.type == "unanswerable" for c in cands):
        retriever = _default_retriever(snap, graph, cache_dir)
    verdicts = [
        _run_precheck(cands, snap, graph, b, runner, cfg, retriever, Path(cache_dir), run_date)
        for b in backends
    ]
    out: list[Candidate] = []
    for i, c in enumerate(cands):
        prov = {**(c.provenance or {}),
                "prechecks": {"code": code[i], "model_a": verdicts[0][i],
                              "model_b": verdicts[1][i]}}
        out.append(dataclasses.replace(c, provenance=prov))
    return out


def _run_precheck(cands, snap, graph, backend, runner, cfg, retriever, cache_dir, run_date):
    model_id = (cfg.get(backend) or {}).get("model")
    reg_items, reg_idx, ua_items, ua_idx = [], [], [], []
    for i, c in enumerate(cands):
        if c.type == "unanswerable":
            chunks = retriever(c) if retriever is not None else []
            ua_items.append({"id": str(i), "question": c.question, "chunks": chunks})
            ua_idx.append(i)
        else:
            reg_items.append({"id": str(i), "question": c.question, "answer": c.answer,
                              "citations": [cit.to_dict() for cit in (c.citations or [])]})
            reg_idx.append(i)

    verdicts: list[dict | None] = [None] * len(cands)

    def base(i: int) -> dict:
        gen = (cands[i].provenance or {}).get("generator") or {}
        return {"model": model_id, "same_as_generator": gen.get("backend") == backend}

    def run(items, idxs, keys, allowed):
        if not items:
            return
        results = llm.run_batch(PRE_TASK, PRE_VERSION, items, _render_pre, backend,
                                cache_dir=cache_dir, runner=runner, config=cfg, run_date=run_date)
        for i, r in zip(idxs, results, strict=True):
            v = base(i)
            if not isinstance(r.output, dict):
                v["error"] = r.error or "no answer"
            else:
                for k in keys:
                    v[k] = r.output.get(k)
                bad = [k for k, ok in allowed.items() if v.get(k) not in ok]
                if bad:
                    v["error"] = f"verdict out of vocabulary: {', '.join(sorted(bad))}"
            verdicts[i] = v

    run(reg_items, reg_idx, ("supports", "answer_correct", "issue"),
        {"supports": _SUPPORTS, "answer_correct": _CORRECT})
    run(ua_items, ua_idx, ("answerable_from_these",), {"answerable_from_these": _ANSWERABLE})
    return verdicts
