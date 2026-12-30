"""Make tests/shared/pipeline_cases.json and bm25_top10.json from tests/fixtures/snapshot.

``export_shared_fixtures.py`` writes and checks them with the other shared files; this module
holds only what is about search.

The models' outputs differ a little between processors, so the cases carry them: the passage
vectors, each question's vector, and each cross-encoder score used. Everything else follows from
those exactly. ``render(record=False)`` replays the outputs already in the file, so its bytes are
the same on every machine; ``record=True`` runs the models again first. A test checks the held
outputs against the models within a tolerance.
"""

from __future__ import annotations

import base64
import dataclasses
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "tests" / "pipeline")]

from credits import credit
from pipeline_fixtures import SHARED, SNAPSHOT, constructed_edge, graph, index, snapshot

from inforce import browser_config, models_lock
from inforce.graph.status import Graph
from inforce.index.bm25 import bm25_search
from inforce.index.build import IndexBundle
from inforce.index.dense import dense_bytes, dense_search, read_dense
from inforce.index.tokenize import query_terms
from inforce.models import Edge
from inforce.pipeline.retrieve import Query, browser_retrieval_config, retrieve, rrf

CASES_PATH = SHARED / "pipeline_cases.json"
TOP10_PATH = SHARED / "bm25_top10.json"

DESCRIPTION = (
    "Search cases over the small snapshot in 'snapshot' (format: data/snapshot/rbi). "
    "'rrf' has rank lists and their fusion: ranks count from 1, a score is the float64 sum of "
    "1 / (k + rank) in the order of the lists, best first, ties to the lower item. "
    "'chunks' names the indexed chunks in order. 'dense_bin' is dense.bin for their breadcrumb "
    "text, in base64. Each of 'queries' has the question, the configuration changes to 'config', "
    "the thresholds, and what the models gave in Python: 'query_vector' and, for each passage "
    "scored, 'rerank'. 'bm25' and 'dense' are the two rankings, whole: the in-force list "
    "takes its own best 'bm25_k' and 'dense_k' of them, the other two lists only what is in the "
    "first 'bm25_k' and 'dense_k' of all, and ranks count from 1 within a list. "
    "'expected' is the Result without its timings. Given the models' outputs, a port must give every list, status, "
    "link and highlight exactly, and scores as float32. The models themselves are compared by "
    "cosine and within a tolerance, since processors differ in how they run the quantised files. "
    "A question's 'edges' are added to the snapshot's; they are made up, not RBI's. "
    "The snapshot's edge from 12957 to 12848 is test data: no person has confirmed it. 'source' credits RBI's text."
)
TOP10_DESCRIPTION = (
    "The keyword top 10 of each question over the breadcrumb text of the small snapshot's "
    "chunks, with float32 scores. See inforce/index/bm25.py for the formula."
)

# Made-up amendments of 12938, as if 13755 held these clauses, to end every rule in a passage.
ENDED = [("(4) Paragraph 48 shall be deleted.", "rbi:md:12938/0019"),
         ("(5) Paragraph 19 shall be substituted by the following:", "rbi:md:12938/0004")]
HAIRCUT = "formula for adjustment of the haircut for different holding periods"

NOW, LATER = date(2026, 12, 21), date(2027, 4, 1)
TICKET = "minimum ticket size for securitisation notes"
APPS = "What must a digital lending app disclose to borrowers?"
# name, question, date, kind of firm, configuration changes, thresholds
QUERIES: list[tuple[str, str, date, str | None, dict[str, Any], dict[str, float]]] = [
    ("a rule in force, and the amendment to come", TICKET, NOW, "nbfc", {}, {}),
    ("each list has its own cuts", TICKET, NOW, "nbfc",
     {"bm25_k": 2, "dense_k": 2, "rerank_depth": 1, "final_k": 1, "eval_k": 2}, {}),
    ("the amendment in force, and the rule it amends", TICKET, LATER, "nbfc", {}, {}),
    ("the day before that amendment", TICKET, date(2027, 3, 31), "nbfc", {}, {}),
    ("a passage with no rule left in force", HAIRCUT, LATER, None, {}, {}),
    ("the same passage the day before", HAIRCUT, date(2027, 3, 31), None, {}, {}),
    ("a document for other firms is left out", TICKET, NOW, "payments", {}, {}),
    ("a withdrawn document and what replaced it", APPS, NOW, "nbfc", {}, {}),
    ("the same document while it was in force", APPS, date(2025, 6, 1), "nbfc", {}, {}),
    ("no status filter", APPS, NOW, "nbfc", {"graph": False}, {}),
    ("a reference in lower case, and a question",
     "Does rbi/2026-2027/306 require dematerialised notes?", NOW, None, {}, {}),
    ("a reference to a withdrawn circular we hold no text of",
     "DOR.MCS.REC.17/01.01.003/2025-26", NOW, None, {}, {}),
    ("a reference to a circular of unknown status",
     "Is DOS.CO.PPG.SEC.No.8/11.01.005/2024-25 still in force?", NOW, None, {}, {}),
    ("out of scope", "best recipe for mango pickle", NOW, None, {}, {"oos": 0.0}),
]

EDGES = {"a passage with no rule left in force": ENDED, "the same passage the day before": ENDED}

# name, rank lists, the order expected: written out here, not taken from the code
RRF: list[tuple[str, list[list[int]], list[int]]] = [
    ("in both lists beats first in one", [[4, 7, 2], [9, 7, 5]], [7, 4, 9, 2, 5]),
    ("equal scores go to the lower item", [[8, 3], [3, 8]], [3, 8]),
    ("one list keeps its order", [[5, 1, 3]], [5, 1, 3]),
    ("an empty list adds nothing", [[], [2, 0]], [2, 0]),
    ("nothing found", [[], []], []),
    ("three lists", [[1, 2], [2, 3], [3, 2]], [2, 3, 1]),
]


class _Recorded:
    """The embedder and the reranker, answering from a case."""

    def __init__(self, role: str, case: dict[str, Any], ids: dict[str, str]) -> None:
        self.role, self._case, self._ids = role, case, ids

    def embed_query(self, _text: str) -> np.ndarray:
        return np.array(self._case["query_vector"], dtype=np.float32)

    def score(self, _query: str, texts: list[str]) -> np.ndarray:
        return np.array([self._case["rerank"][self._ids[t]] for t in texts], dtype=np.float32)


class _Recording(_Recorded):
    """The real models, writing what they answer into a case."""

    def __init__(self, role, case, ids, model) -> None:
        super().__init__(role, case, ids)
        self._model = model

    def embed_query(self, text: str) -> np.ndarray:
        got = self._model.embed_query(text)
        self._case["query_vector"] = [float(str(x)) for x in got]
        return got

    def score(self, query: str, texts: list[str]) -> np.ndarray:
        got = self._model.score(query, texts)
        # one call for each list
        self._case["rerank"] |= {self._ids[t]: float(x) for t, x in zip(texts, got, strict=True)}
        return got


def _dump(obj: Any) -> bytes:
    return (json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode()


def _compact(data: bytes) -> bytes:
    """The vectors on one line each."""
    text = data.decode()
    start = text.find('"query_vector": [')
    while start >= 0:
        end = text.index("]", start)
        text = text[:start] + " ".join(text[start:end].split()) + text[end:]
        start = text.find('"query_vector": [', start + 1)
    return text.encode()


def _amendment(quote: str, dst: str) -> Edge:
    e = constructed_edge("AMENDS", "rbi:nt:13755", dst, LATER)
    return dataclasses.replace(e, evidence=dataclasses.replace(e.evidence, quote=quote))


def _case(row, idx: IndexBundle, held: dict[str, Any] | None) -> dict[str, Any]:
    name, text, as_of, entity, changes, thresholds = row
    cfg = dataclasses.replace(browser_retrieval_config(browser_config.load()), **changes)
    ids = {t: c.chunk_id for t, c in zip(idx.reads, idx.chunks, strict=True)}
    case: dict[str, Any] = {
        "name": name, "config": changes, "thresholds": thresholds,
        "query": {"text": text, "as_of": as_of.isoformat(), "entity": entity},
        "rerank": {},
    }
    if held is None:
        models = [_Recording(m.role, case, ids, m) for m in (idx.embedder, idx.reranker)]
    else:
        case.update(query_vector=held["query_vector"], rerank=held["rerank"])
        models = [_Recorded(m.role, case, ids) for m in (idx.embedder, idx.reranker)]
    # cache_hit is left at False: whether the index was read from disk is not part of a case
    run = dataclasses.replace(idx, embedder=models[0], reranker=models[1], cache_hit=False)
    case["edges"] = [_amendment(*x).to_dict() for x in EDGES.get(name, ())]
    g = graph()
    if case["edges"]:
        snap = snapshot()
        g = Graph(dataclasses.replace(
            snap, edges=[*snap.edges, *(_amendment(*x) for x in EDGES[name])]))
    case["expected"] = retrieve(Query(text, as_of, entity), cfg, run, g, thresholds
                                ).to_dict(ms=False)

    def named(ranking):
        return [[idx.chunks[i].chunk_id, x] for i, x in ranking]

    vector = np.array(case["query_vector"], dtype=np.float32)
    every = len(idx.chunks)
    case["bm25"] = named(bm25_search(idx.bm25, query_terms(text), every))
    case["dense"] = named(dense_search(vector, idx.codes, idx.scales, every))
    return case


def _config() -> dict:
    """The settings of the search, less ``issued_by``: only the measurement has a search without the
    graph that goes by the date of issue (inforce.measure.search), and the web app none."""
    out = dataclasses.asdict(browser_retrieval_config(browser_config.load()))
    del out["issued_by"]
    return out


def render(record: bool = False) -> dict[Path, bytes]:
    idx = index()
    lock = models_lock.load_lock()
    held: dict[str, Any] = {}
    if not record:
        data = json.loads(CASES_PATH.read_text(encoding="utf-8"))
        held = {c["name"]: c for c in data["queries"]}
        codes, scales = read_dense(base64.b64decode(data["dense_bin"]))
        idx = dataclasses.replace(idx, codes=codes, scales=scales)
    fused = []
    for name, rankings, order in RRF:
        got = rrf(rankings, 60)
        if [i for i, _ in got] != order:
            raise AssertionError(f"{name}: got {got}, expected {order}")
        fused.append({"name": name, "k": 60, "rankings": rankings, "order": order,
                      "expected": [[i, x] for i, x in got]})
    queries = [_case(row, idx, None if record else held[row[0]]) for row in QUERIES]
    top10 = [
        {"query": text, "top10": [[idx.chunks[i].chunk_id, x] for i, x in
                                  bm25_search(idx.bm25, query_terms(text), 10)]}
        for text in dict.fromkeys(row[1] for row in QUERIES)
    ]
    return {
        CASES_PATH: _compact(_dump({
            "description": DESCRIPTION,
            "source": credit(*sorted(d.doc_id for d in snapshot().docs)),
            "snapshot": str(SNAPSHOT.relative_to(ROOT)),
            "models": {role: {k: lock[role][k] for k in ("repo", "revision", "onnx")}
                       for role in (idx.embedder.role, idx.reranker.role)},
            "config": _config(),
            "chunks": [c.chunk_id for c in idx.chunks],
            "dense_bin": base64.b64encode(dense_bytes(idx.codes, idx.scales)).decode("ascii"),
            "rrf": fused,
            "queries": queries,
        })),
        TOP10_PATH: _dump({"description": TOP10_DESCRIPTION, "cases": top10}),
    }
