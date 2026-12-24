"""Retrieval and answer metrics, and the bootstrap intervals.

The documents and chunk texts here are invented, not RBI text. The graph in the as-of test is the
one built from the committed fixture pages (``tests/graph/graph_fixtures.py``).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "graph"))

from graph_fixtures import ALL, DL, build, numbered, parse

from inforce.eval.gold import Citation, GoldItem
from inforce.eval.metrics import (
    answer_metrics,
    bootstrap_ci,
    paired_bootstrap,
    qrels_for,
    retrieval_metrics,
)
from inforce.graph.status import Graph
from inforce.models import Chunk, Doc, Paragraph
from inforce.store import Snapshot

AS_OF = date(2025, 1, 1)

ALPHA = "Every test lender must keep a ledger of blue tokens at all times."
BETA = "A test lender may close the ledger after ninety days of no use."


# ------------------------------------------------------------------ fixtures


def doc(doc_id: str, *blocks: str) -> Doc:
    paras, at = [], 0
    for n, text in enumerate(blocks, 1):
        paras.append(Paragraph(
            para_id=f"{doc_id}/{n:04d}", doc_id=doc_id, ordinal=n, number=None, chapter=None,
            section=None, kind="text", text=text, start=at, end=at + len(text)))
        at += len(text) + 1
    day = date(2024, 1, 1)
    return Doc(doc_id=doc_id, kind="md", rbi_id=int(doc_id.rsplit(":", 1)[1]), refs=[],
               title=f"Invented Direction {doc_id}", issued=day, effective=day, version_date=day,
               entity_types=["nbfc"], listed_status="current", parent_ids=[], paragraphs=paras)


def chunk(doc_id: str, n: int, text: str, start: int = 0) -> Chunk:
    return Chunk(chunk_id=f"{doc_id}#{n:04d}", doc_id=doc_id, n=n, para_ids=[], text=text,
                 start=start, end=start + len(text), tokens=10, breadcrumb="")


D1 = doc("rbi:md:1", ALPHA, BETA)
A = chunk("rbi:md:1", 1, ALPHA)
B = chunk("rbi:md:1", 2, BETA, len(ALPHA) + 1)
CHUNKS = {c.chunk_id: c for c in (A, B)}


def graph() -> Graph:
    return Graph(Snapshot(docs=[D1]))


def item(id: str, *quotes: str, as_of: date = AS_OF, doc_id: str = "rbi:md:1") -> GoldItem:
    return GoldItem(id=id, question=id, type="single_fact" if quotes else "unanswerable",
                    as_of=as_of, entity=None, answer="-",
                    citations=[Citation(doc_id, q) for q in quotes])


@dataclass
class Claim:
    chunk_id: str
    span: tuple[int, int]


@dataclass
class Answer:
    claims: list = field(default_factory=list)
    refused: bool = False
    passages: list = field(default_factory=list)
    dropped: int = 0
    not_in_force: int = 0


def cite(c: Chunk) -> Claim:
    return Claim(c.chunk_id, (0, len(c.text)))


def hit(c: Chunk, highlight, status: str = "in_force"):
    return SimpleNamespace(chunk_id=c.chunk_id, highlight=highlight,
                           status=SimpleNamespace(status=status))


# ------------------------------------------------------------------ retrieval


def test_known_values():
    got = retrieval_metrics({"q": ["x", "y", "rel"]}, {"q": ["rel"]})
    assert got["n"] == 1
    assert got["mean"] == got["per_item"]["q"]
    assert got["mean"]["mrr"] == pytest.approx(1 / 3)
    assert got["mean"]["ndcg@10"] == pytest.approx(0.5)
    assert got["mean"]["recall@5"] == 1.0
    assert got["mean"]["recall@10"] == 1.0


def test_unanswerable_excluded_from_retrieval():
    runs = {"yes": ["rel"], "no": ["a", "b"], "empty": ["a"]}
    got = retrieval_metrics(runs, {"yes": ["rel"], "empty": []})
    assert set(got["per_item"]) == {"yes"}
    assert got["n"] == 1
    assert got["mean"]["mrr"] == 1.0


def test_answerable_item_that_retrieved_nothing_scores_zero():
    got = retrieval_metrics({"a": ["rel"], "b": []}, {"a": ["rel"], "b": ["rel"], "c": ["rel"]})
    assert got["n"] == 3
    assert got["per_item"]["b"]["mrr"] == 0.0
    assert got["per_item"]["c"]["recall@10"] == 0.0
    assert got["mean"]["mrr"] == pytest.approx(1 / 3)


def test_no_answerable_item_is_undefined():
    got = retrieval_metrics({"a": ["x"]}, {})
    assert got["n"] == 0
    assert set(got["mean"].values()) == {None}


def test_a_chunk_ranked_twice_is_an_error():
    with pytest.raises(ValueError, match="twice"):
        retrieval_metrics({"q": ["x", "x"]}, {"q": ["x"]})


def test_qrels_for_uses_relevant_chunks_of_answerable_items():
    got = qrels_for([item("q", ALPHA), item("u")], graph(), CHUNKS)
    assert got == {"q": [A.chunk_id]}


def test_qrels_for_will_not_drop_an_answerable_item():
    with pytest.raises(ValueError, match="no relevant chunk"):
        qrels_for([item("q", ALPHA)], graph(), {B.chunk_id: B})


# ------------------------------------------------------------------ answers


def test_citations_and_verification_rate():
    items = [item("q", ALPHA, BETA)]
    answers = {"q": Answer(claims=[cite(A), cite(A)], dropped=2)}
    got = answer_metrics(answers, items, graph(), CHUNKS)
    assert got["citation_precision"] == {"value": 1.0, "num": 1, "den": 1}
    assert got["citation_recall"] == {"value": 0.5, "num": 1, "den": 2}
    assert got["quote_verification_rate"] == {"value": 0.5, "num": 2, "den": 4}


def test_a_claim_dropped_as_out_of_date_is_counted_apart():
    answers = {"q": Answer(claims=[cite(A)], dropped=1, not_in_force=2)}
    got = answer_metrics(answers, [item("q", ALPHA)], graph(), CHUNKS)
    assert got["quote_verification_rate"] == {"value": 0.75, "num": 3, "den": 4}
    assert got["not_in_force_rate"] == {"value": 0.5, "num": 2, "den": 4}


def test_an_irrelevant_citation_lowers_precision():
    got = answer_metrics({"q": Answer(claims=[cite(A), cite(B)])}, [item("q", ALPHA)], graph(),
                         CHUNKS)
    assert got["citation_precision"] == {"value": 0.5, "num": 1, "den": 2}


def test_refusal_pr():
    items = [item("u1"), item("u2"), item("a1", ALPHA), item("a2", BETA)]
    answers = {"u1": Answer(refused=True), "u2": Answer(claims=[cite(A)]),
               "a1": Answer(refused=True), "a2": Answer(claims=[cite(B)])}
    got = answer_metrics(answers, items, graph(), CHUNKS)
    assert got["refusal_precision"] == {"value": 0.5, "num": 1, "den": 2}
    assert got["refusal_recall"] == {"value": 0.5, "num": 1, "den": 2}
    assert got["per_item"]["u2"]["citation_recall"] is None


def test_undefined_ratios_are_none_with_their_counts():
    got = answer_metrics({"q": Answer()}, [item("q", ALPHA)], graph(), CHUNKS)
    nothing = {"value": None, "num": 0, "den": 0}
    for name in ("citation_precision", "quote_verification_rate", "in_force_correctness",
                 "not_in_force_rate",
                 "refusal_precision", "refusal_recall"):
        assert got[name] == nothing, name
    assert got["citation_recall"] == {"value": 0.0, "num": 0, "den": 1}
    assert got["per_item"]["q"]["citation_precision"] is None


def test_in_force_correctness_uses_as_of():
    snap, edges = build(*ALL)
    snap.edges = edges
    c = chunk(DL, 1, "An invented sentence standing in for the Digital Lending text.")
    for day, want in ((date(2025, 11, 27), 1.0), (date(2025, 11, 28), 0.0)):
        got = answer_metrics({"u": Answer(claims=[cite(c)])}, [item("u", as_of=day)],
                             Graph(snap), {c.chunk_id: c})
        assert got["in_force_correctness"]["value"] == want, day


def test_in_force_correctness_follows_the_paragraph():
    snap, edges = build(*ALL)
    snap.edges = edges
    para = numbered(parse("md12951"), "26")
    text = "An invented sentence standing in for the paragraph."
    c = Chunk(chunk_id=f"{para.doc_id}#0001", doc_id=para.doc_id, n=1, para_ids=[para.para_id],
              text=text, start=para.start, end=para.start + len(text), tokens=10, breadcrumb="")
    for day, want in ((date(2027, 3, 31), 1.0), (date(2027, 4, 1), 0.0)):
        got = answer_metrics({"u": Answer(claims=[cite(c)])}, [item("u", as_of=day)],
                             Graph(snap), {c.chunk_id: c})
        assert got["in_force_correctness"]["value"] == want, day


def test_highlight_hit_reads_the_top_in_force_hit():
    items = [item("on", BETA), item("off", BETA), item("none", BETA), item("u")]
    upcoming = hit(B, (0, len(BETA)), "not_yet_effective")
    answers = {
        "on": Answer(passages=[upcoming, hit(B, (0, 10))]),
        "off": Answer(passages=[hit(A, (0, len(ALPHA))), hit(B, (0, 10))]),
        "none": Answer(passages=[hit(B, None)]),
        "u": Answer(passages=[hit(A, (0, 5))], refused=True),
    }
    got = answer_metrics(answers, items, graph(), CHUNKS)
    assert got["highlight_hit"] == {"value": pytest.approx(1 / 3), "num": 1, "den": 3}
    assert got["per_item"]["on"]["highlight_hit"] == 1.0


def test_answers_and_items_must_match():
    with pytest.raises(ValueError, match="answers"):
        answer_metrics({}, [item("q", ALPHA)], graph(), CHUNKS)


# ------------------------------------------------------------------ bootstrap


def test_bootstrap_deterministic():
    x = np.array([0.0, 1.0, 1.0, 0.5, 0.0, 1.0])
    first = bootstrap_ci(x)
    assert first == bootstrap_ci(x)
    assert first["mean"] == pytest.approx(x.mean())
    assert first["lo"] <= first["mean"] <= first["hi"]
    flat = bootstrap_ci(np.full(7, 0.3))
    assert flat["lo"] == flat["hi"] == pytest.approx(0.3)


def test_paired_bootstrap_is_a_minus_b():
    a, b = np.array([1.0, 1.0, 0.5, 1.0]), np.array([0.5, 0.0, 0.5, 0.0])
    got = paired_bootstrap(a, b)
    assert got == paired_bootstrap(a, b)
    assert got["delta"] == pytest.approx(0.625)
    assert got["lo"] >= 0.0
    assert got["hi"] <= 1.0
    with pytest.raises(ValueError):
        paired_bootstrap(a, b[:3])


def test_bootstrap_of_nothing_is_undefined():
    assert bootstrap_ci(np.array([])) == {"mean": None, "lo": None, "hi": None}
    with pytest.raises(ValueError):
        bootstrap_ci(np.array([1.0, float("nan")]))


def test_each_item_keeps_its_own_score_whatever_the_order():
    qrels = {"c2": ["r"], "a": ["r"], "c10": ["r"], "b": ["r"]}
    runs = {"a": ["r"], "b": ["z", "r"], "c10": ["y", "z", "r"], "c2": ["z"]}
    got = retrieval_metrics(runs, qrels)["per_item"]
    assert {i: row["mrr"] for i, row in got.items()} == pytest.approx(
        {"a": 1.0, "b": 0.5, "c10": 1 / 3, "c2": 0.0})
