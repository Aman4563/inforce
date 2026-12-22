"""The owner's review of inferred edges, and the precision it measures.

``review_session`` walks the verified edges marked ``proposed``, in edge-id order. Most are
the model's inferred proposals; it shows each: the old document's title and its status on
the review date, the newer Direction's title and the heading its evidence anchor points at,
the quoted clause highlighted in its paragraph with one paragraph either side, and the
model's rationale (from ``proposals.jsonl``). The others are asserted edges that a rebuild
sent back to ``proposed`` because their date or evidence changed (inforce.graph.refresh);
each is shown with its ends, dates and evidence. The owner answers ``y`` (confirm), ``n``
(reject), ``s`` (skip) or ``q`` (quit). A decision sets the edge's review (and for an
inferred edge its ``observed`` date, to the review date; an asserted edge's ``observed`` is
the extractor's), is written to ``edges.jsonl`` at once, and is appended to
``review_log.jsonl`` with ``reviewed_on``; so quitting, or a crash, loses nothing decided.

With ``sample_explicit=n`` the session then shows a sample of n edges that the extractors
asserted (provenance ``explicit`` or ``withdrawn_no_successor``), drawn with
``random.Random(seed)`` from those edges in edge-id order, for a yes-or-no check of the
extractors. Each verdict is appended to ``edge_sample.jsonl``; an edge already judged is not
asked again. The sample changes no edge: an edge found wrong is dropped with
``inforce edges drop``.

``precision_report`` counts the model's proposals (extractor ``infer_successor``; hand-made
and re-pointed edges are not the model's) and how the owner judged them: precision is
confirmed / reviewed, or None before anything is reviewed.
"""

from __future__ import annotations

import dataclasses
import json
import random
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.text import Text

from inforce.graph.infer import EXTRACTOR, read_proposals
from inforce.graph.owner import append_log
from inforce.graph.status import Graph
from inforce.models import Doc, Edge
from inforce.store import read_snapshot, write_edges
from inforce.textnorm import find_normalized

SAMPLE = "edge_sample.jsonl"
SEED = 4563
_ASSERTED = ("explicit", "withdrawn_no_successor")
_PROMPT = "[y]es / [n]o / [s]kip / [q]uit: "


@dataclass
class ReviewStats:
    shown: int = 0
    confirmed: int = 0
    rejected: int = 0
    skipped: int = 0
    quit: bool = False
    sample_checked: int = 0
    sample_correct: int = 0


def read_sample(snapshot_dir: str | Path) -> list[dict[str, Any]]:
    path = Path(snapshot_dir) / SAMPLE
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _append_sample(snapshot_dir: str | Path, record: dict[str, Any]) -> None:
    with (Path(snapshot_dir) / SAMPLE).open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n")


def _ask(input: Callable[[str], str], console: Console) -> str:
    while True:
        key = input(_PROMPT).strip().lower()
        if key in ("y", "n", "s", "q"):
            return key
        console.print("Answer y, n, s or q.")


class _View:
    """What the session prints about nodes and passages."""

    def __init__(self, snap, graph: Graph, console: Console) -> None:
        self.graph = graph
        self.console = console
        self.docs: dict[str, Doc] = {d.doc_id: d for d in snap.docs}
        self.paras = {p.para_id: (d, i) for d in snap.docs for i, p in enumerate(d.paragraphs)}

    def title(self, node: str) -> str:
        nid = self.graph.resolve(node) or node
        if nid in self.paras:
            doc, i = self.paras[nid]
            return f"{doc.title} (paragraph {doc.paragraphs[i].para_id})"
        if nid in self.docs:
            return self.docs[nid].title
        stub = self.graph.stubs.get(nid)
        if stub is not None:
            return stub.title or "(no title)"
        return "(list or unknown node)"

    def line(self, label: str, value: str, style: str = "") -> None:
        t = Text(f"{label:<10}", style="bold")
        t.append(value, style=style)
        self.console.print(t)

    def passage(self, para_id: str, quote: str) -> None:
        """The paragraph with ``quote`` highlighted, and one paragraph either side."""
        if para_id not in self.paras:
            self.line("Quote:", quote, "bold")
            return
        doc, i = self.paras[para_id]
        for j in range(max(0, i - 1), min(len(doc.paragraphs), i + 2)):
            p = doc.paragraphs[j]
            t = Text("  " + p.text, style="" if j == i else "dim")
            if j == i:
                for a, b in find_normalized(quote, p.text):
                    t.stylize("bold reverse", a + 2, b + 2)
            self.console.print(t)


def _show_inferred(view: _View, e: Edge, n: int, total: int, on: date,
                   rationale: str | None) -> None:
    g = view.graph
    view.console.rule(Text(f"{n}/{total}  {e.type} (inferred, {e.review})  edge {e.edge_id}"))
    st = g.status_on(e.dst, on)
    since = f" since {st.since.isoformat()}" if st.since is not None else ""
    view.line("Old:", f"{e.dst}  {view.title(e.dst)}")
    view.line("", f"{st.status}{since} (on {on.isoformat()})")
    new = g.doc_of(e.src)
    view.line("New:", f"{new}  {view.title(new)}")
    anchor = e.evidence.anchor
    if anchor is not None and anchor in view.paras:
        doc, i = view.paras[anchor]
        view.line("Heading:", doc.paragraphs[i].text)
    view.line("Clause:", "")
    view.passage(e.src, e.evidence.quote)
    view.line("Why:", rationale or "(no rationale recorded)")


def _show_asserted(view: _View, e: Edge, n: int, total: int, *, label: str = "sample",
                   question: str = "Is this edge right?") -> None:
    g = view.graph
    view.console.rule(Text(f"{label} {n}/{total}  {e.type} ({e.provenance})  edge {e.edge_id}"))
    view.line("From:", f"{e.src}  {view.title(e.src)}")
    view.line("To:", f"{e.dst}  {view.title(e.dst)}")
    eff = e.effective.isoformat() if e.effective is not None else "not stated"
    view.line("Date:", f"{eff} (observed {e.observed.isoformat()})")
    view.line("Evidence:", e.evidence.doc_id)
    src = g.resolve(e.src)
    if src in view.paras:
        view.passage(src, e.evidence.quote)
    else:
        hit = next((p.para_id for p in view.docs[e.evidence.doc_id].paragraphs
                    if find_normalized(e.evidence.quote, p.text)), None) \
            if e.evidence.doc_id in view.docs else None
        if hit is not None:
            view.passage(hit, e.evidence.quote)
        else:
            view.line("Quote:", e.evidence.quote, "bold")
    view.console.print(question)


def review_session(path: str | Path, *, input: Callable[[str], str] = input,
                   console: Console | None = None, on: date, sample_explicit: int = 0,
                   seed: int = SEED) -> ReviewStats:
    """Review the proposed inferred edges in the snapshot folder ``path``, then a sample
    of asserted edges (see the module docstring). ``on`` is the review date."""
    console = console or Console()
    snap = read_snapshot(path)
    graph = Graph(snap)
    view = _View(snap, graph, console)
    rationale = {r["edge_id"]: r.get("rationale") for r in read_proposals(path)
                 if r.get("edge_id")}
    edges = {e.edge_id: e for e in snap.edges}
    queue = sorted((e for e in snap.edges if e.review == "proposed" and e.verified),
                   key=lambda e: e.edge_id)
    stats = ReviewStats()
    for n, e in enumerate(queue, 1):
        stats.shown += 1
        if e.provenance == "inferred":
            _show_inferred(view, e, n, len(queue), on, rationale.get(e.edge_id))
        else:
            _show_asserted(view, e, n, len(queue), label="re-review",
                           question="Its date or evidence changed on rebuild. Still right?")
        key = _ask(input, console)
        if key == "q":
            stats.quit = True
            return stats
        if key == "s":
            stats.skipped += 1
            continue
        review = "confirmed" if key == "y" else "rejected"
        observed = on if e.provenance == "inferred" else e.observed
        edges[e.edge_id] = dataclasses.replace(e, review=review, observed=observed)
        write_edges(edges.values(), path)
        append_log(path, {"action": "confirm" if key == "y" else "reject",
                          "date": on.isoformat(), "reviewed_on": on.isoformat(),
                          "edge_id": e.edge_id, "type": e.type, "src": e.src, "dst": e.dst})
        if key == "y":
            stats.confirmed += 1
        else:
            stats.rejected += 1

    if sample_explicit > 0:
        _sample(view, list(edges.values()), path, input, on, sample_explicit, seed, stats)
    return stats


def _sample(view: _View, edges: list[Edge], path, input, on: date, n: int, seed: int,
            stats: ReviewStats) -> None:
    pool = sorted((e for e in edges if e.provenance in _ASSERTED and e.verified
                   and e.review != "rejected"), key=lambda e: e.edge_id)
    picked = random.Random(seed).sample(pool, min(n, len(pool)))
    judged = {r["edge_id"] for r in read_sample(path)}
    todo = [e for e in picked if e.edge_id not in judged]
    for i, e in enumerate(todo, 1):
        _show_asserted(view, e, i, len(todo))
        key = _ask(input, view.console)
        if key == "q":
            stats.quit = True
            return
        if key == "s":
            continue
        verdict = "correct" if key == "y" else "wrong"
        _append_sample(path, {"edge_id": e.edge_id, "type": e.type,
                              "provenance": e.provenance, "extractor": e.extractor,
                              "verdict": verdict, "reviewed_on": on.isoformat(), "seed": seed})
        stats.sample_checked += 1
        stats.sample_correct += verdict == "correct"


def precision_report(edges: Iterable[Edge], proposals: Iterable[dict] = (),
                     sample: Iterable[dict] = ()) -> dict[str, Any]:
    """How the model's proposals fared in review, and how the sample of asserted edges
    fared (see the module docstring)."""
    model = [e for e in edges if e.provenance == "inferred" and e.extractor == EXTRACTOR]
    confirmed = sum(e.review == "confirmed" for e in model)
    rejected = sum(e.review == "rejected" for e in model)
    reviewed = confirmed + rejected
    verdicts = [s["verdict"] for s in sample]
    correct = verdicts.count("correct")
    return {
        "proposed": len(model),
        "dropped_unverifiable": sum(r.get("status") == "dropped_unverifiable"
                                    for r in proposals),
        "reviewed": reviewed,
        "confirmed": confirmed,
        "rejected": rejected,
        "precision": confirmed / reviewed if reviewed else None,
        "explicit_sample": {"n": len(verdicts), "correct": correct,
                            "precision": correct / len(verdicts) if verdicts else None},
    }
