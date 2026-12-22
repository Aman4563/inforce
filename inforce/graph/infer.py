"""Inferred SUPERSEDES proposals: which withdrawn instruction a repeal clause carried forward.

Many Directions of November 28, 2025 end with a clause that repeals "the existing
Directions, instructions, and guidelines relating to <subject>" without naming them
(inforce.graph.clauses.repeal_clauses), while RBI's lists withdraw the old instructions
without naming what replaced them. Pairing the two is a judgement, so a model proposes the
links and the owner confirms them (inforce.graph.review). Until confirmed, a proposal shows
as "possible" and never changes a status.

``candidates`` pairs each clause with each node that

- is withdrawn or superseded (its status with every dated edge applied),
- was replaced by no document (no qualifying SUPERSEDES, CONSOLIDATES or REPEALS whose src
  is a held document or one of its paragraphs),
- is in the lens (its title names NBFCs or payments; inforce.ingest.scope.title_entities),
- is dated on or before the clause's Direction, and
- shares with the clause either at least two content words of its title and the clause's
  subject, or an entity type.

``propose`` asks the model about each candidate (prompt ``prompts/infer_successor.md``,
version PROMPT_VERSION, through inforce.llm.run_batch, cached and logged) and turns each
"related" answer into an edge:

- type SUPERSEDES (the content is carried forward, so never REPEALS), src the clause's
  paragraph, dst the old node, provenance "inferred", review "proposed", extractor
  "infer_successor";
- evidence: the model's quote, which must lie inside the clause sentence, in the newer
  Direction; the model's heading, if it is one of the Direction's headings, as the
  evidence ``anchor`` (a pointer the verifier does not read);
- ``effective`` the Direction's effective date, else its issue date; ``observed`` the run
  date (the review date replaces it once the owner decides).

An edge that does not verify (inforce.graph.verify) is dropped and counted. A candidate
whose old node is named ``rbi:ref:<key>`` is refused before the model sees it (see
inforce.graph.owner). Every candidate gets a record (``proposals.jsonl`` in the snapshot
folder): the model's answer, the edge id or why there is none, and the model, CLI version,
date and prompt version.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from inforce import llm
from inforce.graph.clauses import repeal_clauses
from inforce.graph.edges import make_edge
from inforce.graph.owner import ref_end_refusal
from inforce.graph.status import Graph, qualifies
from inforce.graph.verify import Verifier
from inforce.ingest.scope import title_entities
from inforce.models import Edge, Evidence
from inforce.textnorm import find_normalized, normalize

TASK = "infer_successor"
PROMPT_VERSION = "v2"
PROMPT_PATH = Path(__file__).resolve().parent.parent.parent / "prompts" / f"{TASK}.md"
EXTRACTOR = TASK
PROPOSALS = "proposals.jsonl"
_REPLACING = ("SUPERSEDES", "CONSOLIDATES", "REPEALS")

# Words that say nothing about a subject: every Direction and every lens title has them.
# ("regulation" and "framework" stay: they name subjects, as in "scale based regulation".)
_STOP_WORDS = (
    "a an and as at by for from in into of on or the to with under via vide its their "
    "reserve bank india rbi direction directions master circular circulars guideline "
    "guidelines instruction instructions notification notifications updated amendment "
    "amendments existing relating applicable issue issued "
    "non banking financial company companies nbfc nbfcs"
)
_STOP = frozenset(_STOP_WORDS.split(" "))


def content_words(text: str) -> set[str]:
    """Lower-case words of three letters or more, minus _STOP, a plural "s" dropped."""
    out = set()
    for w in re.findall(r"[a-z]{3,}", text.lower()):
        if w in _STOP:
            continue
        out.add(w[:-1] if w.endswith("s") and not w.endswith("ss") and len(w) > 4 else w)
    return out


@dataclass(frozen=True)
class InferCandidate:
    cand_id: str
    old: str
    new: str
    clause_para: str
    clause_quote: str
    new_title: str
    new_headings: list[str]
    old_title: str
    old_status: str
    shared_words: int = 0
    shared_entities: list[str] = field(default_factory=list)

    def item(self) -> dict[str, Any]:
        """What the model sees."""
        return {"id": self.cand_id, "new": self.new, "new_title": self.new_title,
                "clause": self.clause_quote, "new_headings": list(self.new_headings),
                "old": self.old, "old_title": self.old_title, "old_status": self.old_status}


def cand_id(clause_para: str, old: str) -> str:
    return hashlib.sha1(f"{clause_para}|{old}".encode()).hexdigest()[:16]


def _replaced_by_a_document(graph: Graph, edges: list[Edge]) -> set[str]:
    out = set()
    for e in edges:
        if e.type not in _REPLACING or not qualifies(e) or e.audience is not None:
            continue
        src, dst = graph.resolve(e.src), graph.resolve(e.dst)
        if src is not None and dst is not None and graph.doc_of(src) in graph.docs:
            out.add(dst)
    return out


def candidates(snap, graph: Graph | None = None) -> list[InferCandidate]:
    """Clause and old-node pairs to ask the model about (see the module docstring), ordered
    by clause paragraph, then old node."""
    graph = graph or Graph(snap)
    replaced = _replaced_by_a_document(graph, snap.edges)
    olds = []
    for nid in sorted({*graph.docs, *graph.stubs}):
        if graph.resolve(nid) != nid or nid in replaced:
            continue
        doc, stub = graph.docs.get(nid), graph.stubs.get(nid)
        title = doc.title if doc is not None else (stub.title or "")
        ents = (doc.entity_types if doc is not None and doc.entity_types
                else title_entities(title))
        if not ents:
            continue
        st = graph.status_on(nid, date.max)
        if st.status not in ("withdrawn", "superseded"):
            continue
        start = (doc.effective or doc.issued) if doc is not None else stub.date
        since = f" since {st.since.isoformat()}" if st.since is not None else ""
        olds.append((nid, title, set(ents), start, f"{st.status}{since}"))

    out = []
    for c in repeal_clauses(snap):
        new = graph.docs[c.doc_id]
        new_date = new.effective or new.issued
        new_ents = set(new.entity_types or title_entities(new.title))
        words = content_words(c.subject)
        headings = [p.text for p in new.paragraphs if p.kind == "heading"]
        for nid, title, ents, start, status in olds:
            if nid == c.doc_id or (start is not None and start > new_date):
                continue
            shared = len(words & content_words(title))
            common = sorted(new_ents & ents)
            if shared < 2 and not common:
                continue
            out.append(InferCandidate(
                cand_id=cand_id(c.para_id, nid), old=nid, new=c.doc_id,
                clause_para=c.para_id, clause_quote=c.quote, new_title=new.title,
                new_headings=headings, old_title=title, old_status=status,
                shared_words=shared, shared_entities=common,
            ))
    return out


def render(items: list[dict]) -> str:
    """The prompt, then the items as delimited untrusted data (inforce.llm.untrusted_block):
    the clauses and titles are text taken from RBI's pages."""
    prompt = PROMPT_PATH.read_text(encoding="utf-8").strip()
    return f"{prompt}\n\n{llm.untrusted_block(items)}"


@dataclass
class ProposeResult:
    edges: list[Edge]  # verified proposals
    records: list[dict[str, Any]]  # one per candidate
    counts: dict[str, Any]


def _answer(output: dict) -> tuple[dict | None, str | None]:
    """The model's answer with its types checked, or why it is malformed."""
    related = output.get("related")
    quote = output.get("evidence_quote", "")
    heading = output.get("target_heading")
    rationale = output.get("rationale", "")
    if not isinstance(related, bool):
        return None, "malformed answer: related is not true or false"
    if not isinstance(quote, str) or not isinstance(rationale, str):
        return None, "malformed answer: evidence_quote and rationale must be text"
    if heading is not None and not isinstance(heading, str):
        return None, "malformed answer: target_heading must be text or null"
    return {"related": related, "target_heading": heading, "evidence_quote": quote.strip(),
            "rationale": rationale.strip()}, None


def propose(cands: list[InferCandidate], backend: llm.Backend, *, snap,
            runner: llm.Runner | None = None, cache_dir: Path = Path("data/cache/llm"),
            config: dict | None = None, run_date: str | None = None) -> ProposeResult:
    """Ask the model about ``cands`` and keep the related answers that verify (see the
    module docstring). Raises inforce.llm.LLMConfigError if the backend is not configured."""
    graph = Graph(snap)
    verifier = Verifier(snap)
    records: dict[str, dict[str, Any]] = {}
    send: list[InferCandidate] = []
    for c in cands:
        base = {"cand_id": c.cand_id, "old": c.old, "new": c.new, "clause_para": c.clause_para,
                "edge_id": None, "reasons": [], "notes": [], "prompt_version": PROMPT_VERSION}
        reason = ref_end_refusal(graph, "dst", c.old)
        if reason is not None:
            records[c.cand_id] = {**base, "status": "refused", "reasons": [reason]}
        else:
            records[c.cand_id] = base
            send.append(c)

    results = llm.run_batch(TASK, PROMPT_VERSION, [c.item() for c in send], render, backend,
                            cache_dir=cache_dir, runner=runner, config=config,
                            run_date=run_date) if send else []
    cost = sum(r.cost_usd or 0 for i, r in enumerate(results)
               if i % llm.BATCH_SIZE == 0 and not r.cached)
    edges: list[Edge] = []
    for c, r in zip(send, results, strict=True):
        rec = records[c.cand_id]
        rec.update(model=r.model, cli_version=r.cli_version, date=r.date, cached=r.cached)
        if r.error is not None or r.output is None:
            rec.update(status="error", reasons=[r.error or "no answer"])
            continue
        answer, problem = _answer(r.output)
        if answer is None:
            rec.update(status="error", reasons=[problem])
            continue
        rec.update(answer)
        if not answer["related"]:
            rec["status"] = "unrelated"
            continue
        edge, reasons, notes = _edge(c, answer, verifier, r.date)
        rec["notes"] = notes
        if edge is None:
            rec.update(status="dropped_unverifiable", reasons=reasons)
            continue
        rec.update(status="proposed", edge_id=edge.edge_id, anchor=edge.evidence.anchor)
        edges.append(edge)

    out = [records[c.cand_id] for c in cands]
    counts = {"candidates": len(cands), "sent": len(send), "cost_usd": round(cost, 6)}
    for status in ("refused", "error", "unrelated", "dropped_unverifiable", "proposed"):
        counts["errors" if status == "error" else status] = sum(
            1 for x in out if x.get("status") == status)
    return ProposeResult(edges=edges, records=out, counts=counts)


def _edge(c: InferCandidate, answer: dict, verifier: Verifier,
          run_date: str) -> tuple[Edge | None, list[str], list[str]]:
    """The verified edge for a related answer, or None and why; and any notes."""
    quote = answer["evidence_quote"]
    notes: list[str] = []
    if not quote or not find_normalized(quote, c.clause_quote):
        return None, ["the quote is not part of the clause sentence"], notes
    doc = verifier.docs[c.new]
    anchor = None
    heading = answer["target_heading"]
    if heading:
        hit = next((p.para_id for p in doc.paragraphs
                    if p.kind == "heading" and normalize(p.text) == normalize(heading)), None)
        if hit is None:
            notes.append(f"target heading {heading!r} is not a heading of {c.new}")
        anchor = hit
    edge = make_edge(
        "SUPERSEDES", c.clause_para, c.old, effective=doc.effective or doc.issued,
        observed=date.fromisoformat(run_date), provenance="inferred",
        evidence=Evidence(c.new, quote, anchor), extractor=EXTRACTOR, review="proposed",
    )
    result = verifier.verify(edge)
    if not result.ok:
        return None, result.reasons, notes
    return dataclasses.replace(edge, verified=True), [], notes


# ---- writing proposals into a snapshot


def merge_edges(existing: list[Edge], proposed: list[Edge]) -> tuple[list[Edge], dict[str, int]]:
    """``existing`` with ``proposed`` written in. An edge the owner has already confirmed or
    rejected is kept as it is; any other edge with the same id is replaced."""
    by_id = {e.edge_id: e for e in existing}
    added = kept = replaced = 0
    for e in proposed:
        old = by_id.get(e.edge_id)
        if old is None:
            added += 1
        elif old.review in ("confirmed", "rejected"):
            kept += 1
            continue
        else:
            replaced += 1
        by_id[e.edge_id] = e
    return list(by_id.values()), {"added": added, "replaced": replaced, "kept_reviewed": kept}


def read_proposals(snapshot_dir: str | Path) -> list[dict[str, Any]]:
    path = Path(snapshot_dir) / PROPOSALS
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def write_proposals(snapshot_dir: str | Path, records: list[dict[str, Any]]) -> None:
    """Write ``records`` over the old ones with the same candidate id, keeping the rest. A
    rerun that failed says nothing about the pair, so it does not replace an answer: the old
    record stays, with the failure noted in ``rerun_error``."""
    merged = {r["cand_id"]: r for r in read_proposals(snapshot_dir)}
    for r in records:
        old = merged.get(r["cand_id"])
        if r.get("status") == "error" and old is not None and old.get("status") != "error":
            r = {**old, "rerun_error": {"date": r.get("date"), "reasons": r["reasons"]}}
        merged[r["cand_id"]] = r
    text = "".join(json.dumps(merged[k], sort_keys=True, ensure_ascii=False) + "\n"
                   for k in sorted(merged))
    path = Path(snapshot_dir) / PROPOSALS
    tmp = path.with_suffix(".jsonl.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
