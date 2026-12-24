"""How well retrieval and the answers did, against the gold set.

**Retrieval** (``retrieval_metrics``) is measured on answerable items only, by ranx, over each
``Result.ranked``. The relevant chunks of an item come from ``qrels_for``.

**Answers** (``answer_metrics``): every ratio is ``{"value", "num", "den"}``. With nothing to
divide by, ``value`` is None: it is undefined, not 0 or 1. The counts are totals over all items;
``per_item`` holds each item's own value, again None where undefined, for the intervals.

- ``citation_precision``: cited chunks that are relevant / cited chunks. A chunk cited twice in
  one answer counts once. A chunk cited for an unanswerable question is never relevant.
- ``citation_recall``: gold quotes that some cited chunk covers / gold quotes.
- ``quote_verification_rate``: claims that passed the verifier / all claims produced, that is,
  (kept + not_in_force) / (kept + not_in_force + dropped): a claim dropped as out of date had a
  good quote.
- ``not_in_force_rate``: claims dropped because what they quote was not in force / the same
  denominator. The answer drops these, so ``in_force_correctness`` cannot see them.
- ``in_force_correctness``: of the answers that were not refused and cite something, those where
  everything cited is in force on the item's ``as_of`` for its ``entity``, by the same
  ``quote_in_force`` the answer drops claims by (inforce.pipeline.in_force). The status is asked
  of the graph, not read off the retrieved hit.
- ``refusal_precision``: refused unanswerable items / refused items.
- ``refusal_recall``: refused unanswerable items / unanswerable items.
- ``highlight_hit``: of the answerable items, those where the highlight of the first in-force
  passage overlaps a gold quote.

**Intervals** (``bootstrap_ci``, ``paired_bootstrap``) are 95% percentile bootstrap intervals of a
mean over items. Leave undefined (None) values out before calling them.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import numpy as np

from inforce.eval.gold import GoldItem, quote_span, relevant
from inforce.pipeline.in_force import quote_in_force

if TYPE_CHECKING:
    from inforce.graph.status import Graph
    from inforce.models import Chunk

RETRIEVAL_METRICS = ("recall@5", "recall@10", "ndcg@10", "mrr")
ANSWER_METRICS = (
    "citation_precision", "citation_recall", "quote_verification_rate", "not_in_force_rate",
    "in_force_correctness",
    "refusal_precision", "refusal_recall", "highlight_hit",
)
_NOTHING = "\0nothing"  # stands for an empty result list, which ranx cannot read; never relevant


def _answerable(item: GoldItem) -> bool:
    return item.type != "unanswerable"


def _spans(item: GoldItem, graph: Graph) -> list[tuple[str, int, int]]:
    held = SimpleNamespace(docs=graph.docs.values())  # all that quote_span reads of a snapshot
    return [quote_span(c, held) for c in item.citations or []]


# ------------------------------------------------------------------ retrieval


def qrels_for(
    items: Sequence[GoldItem], graph: Graph, chunks: Mapping[str, Chunk]
) -> dict[str, list[str]]:
    """The relevant chunk ids of each answerable item. ``chunks`` is every chunk searched.
    Raises ``ValueError`` for an answerable item with none, rather than leave it out of the
    measures."""
    out: dict[str, list[str]] = {}
    for item in items:
        if not _answerable(item):
            continue
        spans = _spans(item, graph)
        found = [cid for cid, c in chunks.items() if relevant(c, spans)]
        if not found:
            raise ValueError(f"{item.id}: no relevant chunk for an answerable item")
        out[item.id] = found
    return out


def retrieval_metrics(
    runs: Mapping[str, Sequence[str]], qrels: Mapping[str, Sequence[str]]
) -> dict[str, Any]:
    """``{"per_item": {id: {metric: value}}, "mean": {metric: value}, "n": items}``.

    The items measured are those with a relevant chunk in ``qrels``; other ``runs`` are left out.
    An item measured that has no run, or an empty one, scores 0. ``runs`` lists are best first.
    """
    from ranx import Qrels, Run, evaluate  # a dev dependency, slow to import; only used here

    ids = [i for i, relevant_ids in qrels.items() if relevant_ids]
    if not ids:
        return {"per_item": {}, "mean": dict.fromkeys(RETRIEVAL_METRICS), "n": 0}
    ranked: dict[str, dict[str, float]] = {}
    for i in ids:
        run = list(runs.get(i, ())) or [_NOTHING]
        if len(set(run)) != len(run):
            raise ValueError(f"{i}: a chunk is ranked twice")
        ranked[i] = {cid: float(len(run) - rank) for rank, cid in enumerate(run)}
    truth = Qrels({i: dict.fromkeys(qrels[i], 1) for i in ids})
    scores = evaluate(truth, Run(ranked), list(RETRIEVAL_METRICS), return_mean=False)
    # ranx answers in the order of the sorted query ids
    per_item = {i: {m: float(scores[m][n]) for m in RETRIEVAL_METRICS}
                for n, i in enumerate(sorted(ids))}
    mean = {m: float(np.mean([row[m] for row in per_item.values()])) for m in RETRIEVAL_METRICS}
    return {"per_item": per_item, "mean": mean, "n": len(ids)}


# ------------------------------------------------------------------ answers


def _highlight_hit(answer: Any, spans: list, chunks: Mapping[str, Chunk]) -> bool:
    top = next((h for h in answer.passages if h.status.status == "in_force"), None)
    if top is None or top.chunk_id is None or top.highlight is None:
        return False
    chunk = chunks[top.chunk_id]
    a, b = (chunk.start + x for x in top.highlight)
    return any(doc_id == chunk.doc_id and a < end and start < b for doc_id, start, end in spans)


def _counts(
    item: GoldItem, answer: Any, graph: Graph, chunks: Mapping[str, Chunk]
) -> dict[str, tuple[int, int]]:
    """``(num, den)`` of each answer metric for one item."""
    answerable = _answerable(item)
    spans = _spans(item, graph) if answerable else []
    cited = [chunks[i] for i in dict.fromkeys(c.chunk_id for c in answer.claims)]
    answered = bool(answer.claims) and not answer.refused
    good = answered and all(
        quote_in_force(graph, chunks[c.chunk_id], c.span, item.as_of, item.entity)[1]
        for c in answer.claims)
    found = len(answer.claims) + answer.not_in_force  # the claims whose quote was found
    refused = bool(answer.refused)
    return {
        "citation_precision": (sum(relevant(c, spans) for c in cited), len(cited)),
        "citation_recall": (sum(any(relevant(c, [s]) for c in cited) for s in spans), len(spans)),
        "quote_verification_rate": (found, found + answer.dropped),
        "not_in_force_rate": (answer.not_in_force, found + answer.dropped),
        "in_force_correctness": (int(good), int(answered)),
        "refusal_precision": (int(refused and not answerable), int(refused)),
        "refusal_recall": (int(refused and not answerable), int(not answerable)),
        "highlight_hit": (int(answerable and _highlight_hit(answer, spans, chunks)),
                          int(answerable)),
    }


def answer_metrics(
    answers: Mapping[str, Any], items: Sequence[GoldItem], graph: Graph,
    chunks: Mapping[str, Chunk],
) -> dict[str, Any]:
    """The measures in the module docstring, and ``per_item``.

    ``answers`` maps each item's id to its answer: ``claims`` (each with a ``chunk_id`` and a
    ``span`` in that chunk's text), ``refused``, ``dropped``, ``not_in_force`` and ``passages`` (hits). There must be
    exactly one for every item, so that a missing answer cannot flatter a ratio. ``chunks`` holds
    every chunk they name; a gold quote and a chunk meet by their offsets in the document.
    """
    ids = [item.id for item in items]
    if len(set(ids)) != len(ids) or set(ids) != set(answers):
        raise ValueError("answers and items must match one to one, by item id")
    rows = {item.id: _counts(item, answers[item.id], graph, chunks) for item in items}
    out: dict[str, Any] = {}
    for name in ANSWER_METRICS:
        num = sum(row[name][0] for row in rows.values())
        den = sum(row[name][1] for row in rows.values())
        out[name] = {"value": num / den if den else None, "num": num, "den": den}
    out["per_item"] = {
        i: {name: num / den if den else None for name, (num, den) in row.items()}
        for i, row in rows.items()
    }
    return out


# ------------------------------------------------------------------ intervals


def _values(x: Any) -> np.ndarray:
    out = np.asarray(x, dtype=float)
    if out.ndim != 1 or not np.isfinite(out).all():
        raise ValueError("expected a flat list of numbers: leave undefined values out")
    return out


def _interval(x: np.ndarray, n: int, seed: int) -> tuple[float | None, ...]:
    """The mean of ``x`` and the 2.5th and 97.5th percentiles of the means of ``n`` resamples."""
    if not len(x):
        return None, None, None
    picks = np.random.default_rng(seed).integers(0, len(x), size=(n, len(x)))
    lo, hi = np.percentile(x[picks].mean(axis=1), [2.5, 97.5])
    return float(x.mean()), float(lo), float(hi)


def bootstrap_ci(x: np.ndarray, n: int = 10_000, seed: int = 4563) -> dict[str, float | None]:
    """``{mean, lo, hi}``: the mean of ``x`` with its 95% interval. All None if ``x`` is empty."""
    mean, lo, hi = _interval(_values(x), n, seed)
    return {"mean": mean, "lo": lo, "hi": hi}


def paired_bootstrap(
    a: np.ndarray, b: np.ndarray, n: int = 10_000, seed: int = 4563
) -> dict[str, float | None]:
    """``{delta, lo, hi}``: the mean of ``a - b``, so above 0 where ``a`` is higher, with its 95%
    interval. ``a[i]`` and ``b[i]`` are two systems' values for one item, and are resampled
    together."""
    left, right = _values(a), _values(b)
    if left.shape != right.shape:
        raise ValueError("a and b must hold one value each for the same items")
    delta, lo, hi = _interval(left - right, n, seed)
    return {"delta": delta, "lo": lo, "hi": hi}
