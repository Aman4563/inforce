"""The search table of docs/evaluation.md: six searches, each with one stage more.

Rows 1 to 5 leave the graph out, so every passage takes part whatever its status. Row 5 leaves out only
the documents issued after the date asked about, and the plain system answers from it. The last row is the
search that our answers come from.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from inforce.eval.gold import relevant
from inforce.eval.metrics import _spans, qrels_for, retrieval_metrics
from inforce.measure.count import DID_NOT_APPLY
from inforce.pipeline.in_force import lines_in_force
from inforce.pipeline.retrieve import (
    Query,
    Result,
    RetrievalConfig,
    browser_retrieval_config,
    retrieve,
)

if TYPE_CHECKING:
    from inforce.browser_config import BrowserConfig
    from inforce.eval.gold import GoldItem
    from inforce.graph.status import Graph
    from inforce.index.build import IndexBundle
    from inforce.models import Chunk

ROWS = ("keywords", "vectors", "both", "reranker", "issued_by", "in_force")
SIDE_ROW = {"plain": "issued_by", "ours": "in_force"}  # which search each side answers from
FIGURES = ("all_at_5", "all_at_10", "first", "ndcg", "old_at_5", "old_whole_at_5")


def row_configs(cfg: BrowserConfig) -> dict[str, RetrievalConfig]:
    """The search of each row, with the depths of ``cfg``."""
    full = browser_retrieval_config(cfg)
    reranker = replace(full, graph=False)
    both = replace(reranker, rerank_depth=None)
    return {
        "keywords": replace(both, dense=False, fusion=False),
        "vectors": replace(both, bm25=False, fusion=False),
        "both": both, "reranker": reranker, "issued_by": replace(reranker, issued_by=True),
        "in_force": full,
    }


def search(item: GoldItem, configs: Mapping[str, RetrievalConfig], idx: IndexBundle,
           graph: Graph) -> dict[str, Result]:
    """What each row finds for ``item``. There is no threshold for "out of scope" on any side."""
    q = query(item)
    return {name: retrieve(q, cfg, idx, graph, {}) for name, cfg in configs.items()}


def query(item: GoldItem) -> Query:
    return Query(item.question, item.as_of, item.entity)


def figures(items: Sequence[GoldItem], ranked: Mapping[str, Sequence[str]], graph: Graph,
            chunks: Mapping[str, Chunk]) -> dict[str, dict[str, Any]]:
    """What one row counts for, for each of ``items`` that has an answer, by its id. ``ranked`` are the
    ids of the first ten passages, best first."""
    asked = [it for it in items if it.type != "unanswerable"]
    scores = retrieval_metrics({it.id: ranked[it.id] for it in asked},
                               qrels_for(asked, graph, chunks))["per_item"]
    out = {}
    for it in asked:
        found, spans = [chunks[c] for c in ranked[it.id]], _spans(it, graph)

        def all_in(k: int, found: list[Chunk] = found, spans: list = spans) -> int:
            return int(all(any(relevant(c, [s]) for c in found[:k]) for s in spans))

        old = [_old(c, it, graph) for c in found[:5]]
        out[it.id] = {
            "all_at_5": all_in(5), "all_at_10": all_in(10),
            "first": scores[it.id]["mrr"], "ndcg": scores[it.id]["ndcg@10"],
            "old_at_5": int(any(some for some, _ in old)),
            "old_whole_at_5": int(any(whole for _, whole in old)),
        }
    return out


def _old(c: Chunk, item: GoldItem, graph: Graph) -> tuple[bool, bool]:
    """Whether some of the rules in ``c`` did not apply on the date, and whether none did."""
    lines = [i for i, p in enumerate(graph.docs[c.doc_id].paragraphs)
             if p.start < c.end and c.start < p.end and p.kind != "heading"]
    old = [lines_in_force(graph, c.doc_id, [i], item.as_of, item.entity).reason in DID_NOT_APPLY
           for i in lines]
    return any(old), bool(old) and all(old)


__all__ = ["FIGURES", "ROWS", "SIDE_ROW", "figures", "query", "row_configs", "search"]
