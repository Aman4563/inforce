"""How well retrieval and the answers did, against the gold set.

**Retrieval** (``retrieval_metrics``) is measured on answerable items only, by ranx, over each
``Result.ranked``. The relevant chunks of an item come from ``qrels_for``.

**Answers** (``answer_metrics``): every ratio is ``{"value", "num", "den"}``. With nothing to
divide by, ``value`` is None: it is undefined, not 0 or 1. The counts are totals over all items, so
a ratio is pooled over claims or citations, not a mean of items. ``per_item`` holds each item's own
value (None where undefined) and ``counts`` its ``(num, den)``, for the intervals. "All claims"
below are those whose quote was found or failed the check: kept + not_in_force + dropped.

- ``citation_precision``: cited chunks that are relevant / cited chunks. A chunk cited twice in
  one answer counts once. A chunk cited for an unanswerable question is never relevant.
- ``citation_recall``: gold quotes that some cited chunk covers / gold quotes.
- ``quote_verification_rate``: (kept + not_in_force) / all claims: a claim dropped as out of date
  had a good quote.
- ``not_in_force_rate``: claims dropped because what they quote was not in force / all claims.
- ``noted_rate``: claims kept with a note (the wording of the date not held, or changed in part or
  by an amendment that names no paragraph) / all claims.
- ``in_force_correctness``: of the answers that were not refused and cite something, those where
  everything cited is in force on the item's ``as_of`` for its ``entity``, by the same
  ``quote_in_force`` the answer drops claims by (inforce.pipeline.in_force). On what ``answer()``
  returns it is therefore only a consistency check: it falls below 1 only if the two differ, or if
  the answers were made some other way. ``not_in_force_rate`` and ``noted_rate`` are the figures
  that say something of an answer.
- ``refusal_precision``: refused unanswerable items / refused items.
- ``refusal_recall``: refused unanswerable items / unanswerable items.
- ``highlight_hit``: of the answerable items, those where the highlight of the first in-force
  passage overlaps a gold quote.

``bad_replies`` is ``{"replies", "items"}``: replies that were not the JSON asked for, and the
items that had one. An item refused for that reason counts as refused above.

**Intervals** are 95% percentile bootstrap intervals that resample items. ``ratio_ci`` and
``paired_ratio_ci`` are for the answer ratios: they recompute the pooled ratio of each resample, so
the interval is of the number reported. ``bootstrap_ci`` and ``paired_bootstrap`` are for a mean of
per-item values, such as the retrieval measures.
"""

from __future__ import annotations

from collections import ChainMap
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
    "noted_rate", "in_force_correctness",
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
    chunks = ChainMap(answer.exceptions, chunks)  # a claim may quote an exception to a passage
    cited = [chunks[i] for i in dict.fromkeys(c.chunk_id for c in answer.claims)]
    answered = bool(answer.claims) and not answer.refused
    # asked of the graph again, not read off the claim
    held = [quote_in_force(graph, chunks[c.chunk_id], c.span, item.as_of, item.entity)
            for c in answer.claims]
    good = answered and all(
        s.reason is None for s in held)
    found = len(answer.claims) + answer.not_in_force  # the claims whose quote was found
    refused = bool(answer.refused)
    return {
        "citation_precision": (sum(relevant(c, spans) for c in cited), len(cited)),
        "citation_recall": (sum(any(relevant(c, [s]) for c in cited) for s in spans), len(spans)),
        "quote_verification_rate": (found, found + answer.dropped),
        "not_in_force_rate": (answer.not_in_force, found + answer.dropped),
        "noted_rate": (sum(bool(s.notes) for s in held), found + answer.dropped),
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
    ``span`` in that chunk's text), ``refused``, ``dropped``, ``not_in_force``, ``bad_replies`` and
    ``passages`` (hits). There must be exactly one for every item, so that a missing answer cannot
    flatter a ratio. ``chunks`` holds every passage they name, and an answer's ``exceptions`` the
    other pieces; a gold quote and a chunk meet by their offsets in the document.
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
    bad = [answers[i].bad_replies for i in ids]
    out["bad_replies"] = {"replies": sum(bad), "items": sum(map(bool, bad))}
    out["counts"] = rows
    out["per_item"] = {
        i: {name: num / den if den else None for name, (num, den) in row.items()}
        for i, row in rows.items()
    }
    return out


# ------------------------------------------------------------------ intervals


def _values(x: Any) -> np.ndarray:
    out = np.asarray(x, dtype=float)  # None becomes NaN
    if out.ndim != 1 or np.isinf(out).any():
        raise ValueError("expected a flat list of numbers")
    return out


def _picks(size: int, n: int, seed: int) -> np.ndarray:
    """``n`` resamples of ``size`` items, as rows of their indices."""
    return np.random.default_rng(seed).integers(0, size, size=(n, size))


def _percentiles(values: np.ndarray) -> tuple[float | None, float | None]:
    if not len(values):
        return None, None
    lo, hi = np.percentile(values, [2.5, 97.5])
    return float(lo), float(hi)


def bootstrap_ci(x: np.ndarray, n: int = 10_000, seed: int = 4563) -> dict[str, float | None]:
    """``{mean, lo, hi}``: the mean of ``x`` with its 95% interval. All None if ``x`` is empty.
    Leave undefined values out."""
    values = _values(x)
    if np.isnan(values).any():
        raise ValueError("leave undefined values out")
    if not len(values):
        return {"mean": None, "lo": None, "hi": None}
    lo, hi = _percentiles(values[_picks(len(values), n, seed)].mean(axis=1))
    return {"mean": float(values.mean()), "lo": lo, "hi": hi}


def paired_bootstrap(
    a: np.ndarray, b: np.ndarray, n: int = 10_000, seed: int = 4563
) -> dict[str, float | int | None]:
    """``{delta, lo, hi, n}``: the mean of ``a - b``, so above 0 where ``a`` is higher, with its
    95% interval. ``a[i]`` and ``b[i]`` are two systems' values for one item, and are resampled
    together. An item undefined (None or NaN) in either is dropped from both; ``n`` are left."""
    left, right = _values(a), _values(b)
    if left.shape != right.shape:
        raise ValueError("a and b must hold one value each for the same items")
    diff = (left - right)[~(np.isnan(left) | np.isnan(right))]
    if not len(diff):
        return {"delta": None, "lo": None, "hi": None, "n": 0}
    lo, hi = _percentiles(diff[_picks(len(diff), n, seed)].mean(axis=1))
    return {"delta": float(diff.mean()), "lo": lo, "hi": hi, "n": len(diff)}


def _pooled(counts: Sequence[tuple[int, int]], picks: np.ndarray) -> np.ndarray:
    """The pooled ratio of each resample; NaN where it has nothing to divide by."""
    num, den = np.asarray(counts, dtype=float).T
    top, bottom = num[picks].sum(axis=1), den[picks].sum(axis=1)
    return np.divide(top, bottom, out=np.full(len(picks), np.nan), where=bottom > 0)


def _ratio(counts: Sequence[tuple[int, int]]) -> float | None:
    num, den = (sum(x) for x in zip(*counts, strict=True)) if counts else (0, 0)
    return num / den if den else None


def ratio_ci(
    counts: Sequence[tuple[int, int]], n: int = 10_000, seed: int = 4563
) -> dict[str, float | int | None]:
    """``{value, lo, hi, undefined}`` for a ratio of ``answer_metrics``, from each item's
    ``(num, den)`` (its ``counts``). ``undefined`` of the ``n`` resamples had nothing to divide by
    and are left out."""
    value = _ratio(counts)
    if value is None:
        return {"value": None, "lo": None, "hi": None, "undefined": 0}
    got = _pooled(counts, _picks(len(counts), n, seed))
    lo, hi = _percentiles(got[~np.isnan(got)])
    return {"value": value, "lo": lo, "hi": hi, "undefined": int(np.isnan(got).sum())}


def paired_ratio_ci(
    a: Sequence[tuple[int, int]], b: Sequence[tuple[int, int]], n: int = 10_000, seed: int = 4563
) -> dict[str, float | int | None]:
    """``{delta, lo, hi, undefined}``: the pooled ratio of ``a`` less that of ``b``. ``a[i]`` and
    ``b[i]`` are two systems' counts for one item, and are resampled together; a resample where
    either ratio is undefined is left out and counted."""
    if len(a) != len(b):
        raise ValueError("a and b must hold one count each for the same items")
    left, right = _ratio(a), _ratio(b)
    if left is None or right is None:
        return {"delta": None, "lo": None, "hi": None, "undefined": 0}
    picks = _picks(len(a), n, seed)
    got = _pooled(a, picks) - _pooled(b, picks)
    lo, hi = _percentiles(got[~np.isnan(got)])
    return {"delta": left - right, "lo": lo, "hi": hi, "undefined": int(np.isnan(got).sum())}
