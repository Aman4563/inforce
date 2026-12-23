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
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from inforce import llm
from inforce.eval import gold
from inforce.eval.gold import Citation, GoldItem, make_id
from inforce.graph.status import edge_date, qualifies

if TYPE_CHECKING:
    from inforce.graph.status import Graph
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
    import re
    return re.sub(r"^(?:Q\.?\s*)?\d+\.\s*", "", text).strip()


def fetch_faq(client, raw_dir: str | Path, *, url: str = FAQ_URL) -> Path:
    """One polite GET of the FAQ page, with Task 4's challenge check, saved to ``raw_dir``.

    Raises ``inforce.ingest.http.Blocked`` on a challenge or a blocking status, and ``ValueError``
    if the page is not served as HTML. **Never call this against the live site without the owner's
    approval** — it spends the capped download budget; tests drive it with a mocked transport.
    """
    from inforce.ingest.http import Blocked, is_challenge

    result = client.get(url, expect="html")
    if result.status == "blocked":
        raise Blocked(url)
    if result.status != "ok" or result.body is None:
        raise ValueError(f"FAQ page not served as HTML ({result.status}): {url}")
    if is_challenge(result.body, "html"):  # belt and suspenders: get() already classifies this
        raise Blocked(url)
    out_dir = Path(raw_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / FAQ_RAW_NAME
    path.write_bytes(result.body)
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


def _pick_quote(snap: Snapshot, doc_id: str, prefer: list[str] | None = None) -> str | None:
    """A paragraph text of ``doc_id`` that passes the shared quote check (``gold.quote_ok``):
    found once within one paragraph and at most 400 characters. Paragraphs in ``prefer`` (e.g. a
    chunk's own) are tried first, then rule paragraphs, so the quote comes from the passage the
    model saw when one there is usable. ``None`` if the document holds no usable paragraph."""
    try:
        doc = snap.doc(doc_id)
    except KeyError:
        return None
    preferred = set(prefer or ())
    ordered = ([p for p in doc.paragraphs if p.para_id in preferred]
               + [p for p in doc.paragraphs if p.para_id not in preferred and p.kind != "heading"]
               + [p for p in doc.paragraphs if p.para_id not in preferred and p.kind == "heading"])
    for p in ordered:
        if p.text.strip() and gold.quote_ok(p.text, doc):
            return p.text
    return None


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


def from_faq(html: str, snap: Snapshot, backend: str, *, retriever=None,
             runner: llm.Runner | None = None, config: dict | None = None,
             cache_dir: str | Path = LLM_CACHE_DIR,
             run_date: str | None = None) -> list[Candidate]:
    """Draft one ``single_fact`` candidate per FAQ question. The model proposes the in-force
    answer and a verbatim quote from a held page; the page's own answer is kept in ``source_ref``
    for the owner but is never the gold answer. ``retriever(question) -> list[{doc_id, text}]``
    supplies the passages shown per question; the default is a compact one-quote-per-document
    context (the full corpus is too large to put in every prompt). Raises ``ValueError`` if the
    page yields no questions, so ``inforce gold propose --source faq`` fails loudly."""
    pairs = faq_items(html)
    if not pairs:
        raise ValueError("no questions parsed from the FAQ page; check the page or the parser")

    def context(question: str) -> list[dict]:
        if retriever is not None:
            return retriever(question)
        out = []
        for d in snap.docs:
            quote = _pick_quote(snap, d.doc_id)
            if quote is not None:
                out.append({"doc_id": d.doc_id, "title": d.title, "text": quote})
        return out

    items = [{"id": str(i), "type": "faq", "question": p["question"], "page_answer": p["answer"],
              "context": context(p["question"])} for i, p in enumerate(pairs)]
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
        cites = [Citation(doc_id, quote)] if doc_id and quote else []
        as_of = gold._parse_date(o.get("as_of"))
        prov = _provenance("rbi_faq", f"FAQ question: {p['question']} | page answer: {p['answer']}",
                           _generator(backend, r))
        out.append(Candidate(cand_id=cand_id("faq", q, as_of), id=make_id(q), question=q,
                             type="single_fact", as_of=as_of, entity=o.get("entity"),
                             answer=o.get("answer"), citations=cites, provenance=prov))
    return out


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


def _batch(items: list[dict], backend, snap, graph, seed, runner, config, cache_dir, run_date):
    return llm.run_batch(GEN_TASK, GEN_VERSION, items, _render_gen, backend,
                         cache_dir=cache_dir, runner=runner, config=config, run_date=run_date)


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


def _trap(chunks, n, *, backend, snap, graph, seed, runner, config, cache_dir, run_date):
    usable: list[tuple[Chunk, date, str, str, str]] = []  # chunk, as_of, succ, trap_quote, cite
    for c in _stratified(chunks, seed):
        try:
            last = graph.status_on(c.doc_id, date.max)
        except KeyError:
            continue
        if last.status not in _GONE or last.since is None:
            continue
        succ = graph.successors(c.doc_id, last.since)
        trap_quote = _pick_quote(snap, c.doc_id, prefer=c.para_ids)
        cite = _pick_quote(snap, succ[0]) if succ else None
        if not succ or trap_quote is None or cite is None:
            continue  # a withdrawn passage with no successor (or no usable quote): skip it
        if not _para_in_force(graph, snap, succ[0], cite, last.since, _entity_of(snap, succ[0])):
            continue  # the successor's cited paragraph must be in force on the trap's date
        usable.append((c, last.since, succ[0], trap_quote, cite))
        if len(usable) >= n:
            break
    items = [{"id": str(i), "type": "trap",
              "source": {"doc_id": c.doc_id, "text": c.text},
              "successor": {"doc_id": succ, "text": cite}}
             for i, (c, _, succ, _tq, cite) in enumerate(usable)]
    results = _batch(items, backend, snap, graph, seed, runner, config, cache_dir, run_date)
    out: list[Candidate] = []
    for (c, when, succ, trap_quote, cite), r in zip(usable, results, strict=True):
        o = r.output
        if not isinstance(o, dict) or o.get("skip") or not o.get("question"):
            continue
        q = str(o["question"])
        prov = _provenance("llm", f"superseded passage {c.chunk_id} -> successor {succ}",
                           _generator(backend, r))
        out.append(Candidate(
            cand_id=cand_id("trap", q, when), id=make_id(q), question=q, type="trap", as_of=when,
            entity=_entity_of(snap, succ), answer=o.get("answer"),
            citations=[Citation(succ, cite)],
            trap_source=Citation(c.doc_id, trap_quote), provenance=prov))
    return out


def _temporal_sites(snap, graph, seed):
    """Clean before/after sites on AMENDS or WITHDRAWN_BY edges. Each is a source document (the
    rule asked about) with a ``before`` and an ``after`` ``(doc_id, quote, date)``: the before
    citation is in force on the day before the change, the after one on the change date.

    AMENDS sites come from ``graph.amendments()`` (only edges the held wording does not already
    have, with the amended paragraph), so the before citation is the amended paragraph itself —
    which ``status_on`` shows in force before and superseded on/after (H9). The after citation is
    what replaced it. WITHDRAWN_BY sites cite the withdrawn document before and the withdrawing
    document after (``successors()`` does not follow WITHDRAWN_BY)."""
    docset = {d.doc_id for d in snap.docs}
    sites = []
    for para_id, e, when, _ended in graph.amendments():
        if e.audience is not None:
            continue
        before_day, after_day = when - timedelta(days=1), when
        src_doc = graph.doc_of(para_id)
        before_q = _pick_quote(snap, src_doc, prefer=[para_id])
        succ = graph.successors(para_id, after_day)
        after_q = _pick_quote(snap, succ[0]) if succ else None
        if before_q is None or not succ or after_q is None:
            continue
        if not _para_in_force(graph, snap, src_doc, before_q, before_day, _entity_of(snap, src_doc)):
            continue
        if not _para_in_force(graph, snap, succ[0], after_q, after_day, _entity_of(snap, succ[0])):
            continue
        sites.append((f"{e.type} {e.edge_id} @ {para_id}", src_doc,
                      (src_doc, before_q, before_day), (succ[0], after_q, after_day)))
    for e in snap.edges:
        if e.type != "WITHDRAWN_BY" or not qualifies(e) or e.audience is not None:
            continue
        when = edge_date(e)
        before_day, after_day = when - timedelta(days=1), when
        dst, src = graph.resolve(e.dst), graph.resolve(e.src)
        if dst not in docset or src not in docset:
            continue
        before_q, after_q = _pick_quote(snap, dst), _pick_quote(snap, src)
        if before_q is None or after_q is None:
            continue
        if not _para_in_force(graph, snap, dst, before_q, before_day, _entity_of(snap, dst)):
            continue
        if not _para_in_force(graph, snap, src, after_q, after_day, _entity_of(snap, src)):
            continue
        sites.append((f"WITHDRAWN_BY {e.edge_id}", dst,
                      (dst, before_q, before_day), (src, after_q, after_day)))
    random.Random(seed).shuffle(sites)
    return sites


def _temporal(chunks, n, *, backend, snap, graph, seed, runner, config, cache_dir, run_date):
    sites = _temporal_sites(snap, graph, seed)[:n]
    items = [{"id": str(i), "type": "in_force_temporal", "rule": {"doc_id": b[0], "text": b[1]},
              "changed_on": b[2].isoformat()}
             for i, (_ref, _src, b, _a) in enumerate(sites)]
    results = _batch(items, backend, snap, graph, seed, runner, config, cache_dir, run_date)
    out: list[Candidate] = []
    for (ref, _src, before, after), r in zip(sites, results, strict=True):
        o = r.output
        if not isinstance(o, dict) or o.get("skip") or not o.get("question"):
            continue
        base = str(o["question"])
        prov = _provenance("llm", ref, _generator(backend, r))
        for (doc_id, quote, day), ans_key in ((before, "answer_before"), (after, "answer_after")):
            q = f"{base} (as of {day.isoformat()})"
            out.append(Candidate(
                cand_id=cand_id("temporal", q, day), id=make_id(q), question=q,
                type="in_force_temporal", as_of=day, entity=_entity_of(snap, doc_id),
                answer=o.get(ans_key) or o.get("answer"),
                citations=[Citation(doc_id, quote)], provenance=prov))
    return out


def _unanswerable(chunks, n, *, as_of, backend, snap, graph, seed, runner, config, cache_dir,
                  run_date):
    sample = _stratified(chunks, seed, max(n, 5))
    context = [{"doc_id": c.doc_id, "text": c.text} for c in sample]
    # each item names a different covered passage to stand near, so the drafts differ
    items = [{"id": str(i), "type": "unanswerable", "entity": "nbfc", "context": context,
              "near": sample[i % len(sample)].doc_id if sample else None}
             for i in range(n)]
    results = _batch(items, backend, snap, graph, seed, runner, config, cache_dir, run_date)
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


def _generic(chunks, type, n, *, as_of, backend, snap, graph, seed, runner, config, cache_dir,
             run_date):
    day = as_of or _reference_date(snap)
    sample: list[tuple[Chunk, str]] = []
    for c in _stratified(chunks, seed):
        quote = _pick_quote(snap, c.doc_id, prefer=c.para_ids)
        if quote is not None and _para_in_force(graph, snap, c.doc_id, quote, day,
                                                _entity_of(snap, c.doc_id)):
            sample.append((c, quote))
        if len(sample) >= n:
            break
    items = [{"id": str(i), "type": type, "source": {"doc_id": c.doc_id, "text": c.text}}
             for i, (c, _q) in enumerate(sample)]
    results = _batch(items, backend, snap, graph, seed, runner, config, cache_dir, run_date)
    out: list[Candidate] = []
    for (c, quote), r in zip(sample, results, strict=True):
        o = r.output
        if not isinstance(o, dict) or o.get("skip") or not o.get("question"):
            continue
        q = str(o["question"])
        prov = _provenance("llm", f"passage {c.chunk_id}", _generator(backend, r))
        out.append(Candidate(
            cand_id=cand_id(type, q, day), id=make_id(q), question=q, type=type, as_of=day,
            entity=_entity_of(snap, c.doc_id), answer=o.get("answer"),
            citations=[Citation(c.doc_id, quote)], provenance=prov))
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
