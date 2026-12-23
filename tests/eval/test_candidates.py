"""Gold candidates (M6): FAQ parsing, generation by type, the code and two-model pre-checks.

No real model is ever called: every generator and pre-check takes a fake runner. No real network
request is ever made: the FAQ fetch is driven through a mocked transport.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest

from inforce.eval.candidates import (
    FAQ_URL,
    Candidate,
    cand_id,
    code_precheck,
    faq_questions,
    fetch_faq,
    from_faq,
    from_paragraphs,
    precheck,
    read_candidates,
    write_candidates,
)
from inforce.eval.gold import Citation, make_id, quote_ok
from inforce.graph.edges import edge_id
from inforce.graph.status import Graph
from inforce.ingest.http import Blocked, PoliteClient
from inforce.models import Chunk, Doc, Edge, Evidence, Paragraph
from inforce.store import Snapshot

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "index"))
FIX = Path(__file__).resolve().parents[1] / "fixtures" / "rbi"

CONFIG = {
    "claude": {"model": "sonnet", "cli_version": "2.1.354 (Claude Code)"},
    "ollama": {"model": "test-ollama", "digest": "deadbeef"},
}
RUN_DATE = "2026-06-01"
EDGE_DATE = date(2026, 3, 1)


# ------------------------------------------------------------------ fixtures / helpers


def para(doc_id: str, ordinal: int, text: str, at: int) -> Paragraph:
    return Paragraph(para_id=f"{doc_id}/{ordinal:04d}", doc_id=doc_id, ordinal=ordinal, number=None,
                     chapter=None, section=None, kind="text", text=text, start=at, end=at + len(text))


def build_doc(doc_id: str, blocks: list[str], effective: date) -> Doc:
    paras, at = [], 0
    for ordinal, text in enumerate(blocks, 1):
        paras.append(para(doc_id, ordinal, text, at))
        at += len(text) + 1
    return Doc(doc_id=doc_id, kind="md", rbi_id=int(doc_id.rsplit(":", 1)[1]), refs=[],
               title=f"Test Direction {doc_id}", issued=effective, effective=effective,
               version_date=effective, entity_types=["nbfc"], listed_status="current",
               parent_ids=[], paragraphs=paras)


def chunk_of(doc: Doc, n: int = 1) -> Chunk:
    return Chunk(chunk_id=f"{doc.doc_id}#{n:04d}", doc_id=doc.doc_id, n=n,
                 para_ids=[p.para_id for p in doc.paragraphs], text=doc.text,
                 start=0, end=len(doc.text), tokens=0, breadcrumb="")


# A superseded document (OLD) and the one that replaced it (NEW), both held.
OLD = build_doc("rbi:md:100",
                ["Under the old framework every covered entity shall keep a reserve of five units."],
                date(2024, 1, 1))
NEW = build_doc("rbi:md:200",
                ["Under the new framework every covered entity shall keep a reserve of nine units."],
                EDGE_DATE)
SUPERSEDES = Edge(edge_id=edge_id("SUPERSEDES", "rbi:md:200", "rbi:md:100", None),
                  type="SUPERSEDES", src="rbi:md:200", dst="rbi:md:100", effective=EDGE_DATE,
                  observed=EDGE_DATE, audience=None, provenance="explicit",
                  evidence=Evidence("rbi:md:200", "Under the new framework"), extractor="test",
                  verified=True, review="none")
SNAP = Snapshot(docs=[OLD, NEW], edges=[SUPERSEDES])
GRAPH = Graph(SNAP)

# A document (OLD2) withdrawn by a held, still in-force document (NEW2).
OLD2 = build_doc("rbi:md:300",
                 ["The earlier circular set the processing window at thirty calendar days."],
                 date(2023, 1, 1))
NEW2 = build_doc("rbi:md:400",
                 ["This master direction governs the processing window for covered entities."],
                 date(2025, 1, 1))
WITHDRAWN = Edge(edge_id=edge_id("WITHDRAWN_BY", "rbi:md:400", "rbi:md:300", None),
                 type="WITHDRAWN_BY", src="rbi:md:400", dst="rbi:md:300", effective=EDGE_DATE,
                 observed=EDGE_DATE, audience=None, provenance="explicit",
                 evidence=Evidence("rbi:md:400", "This master direction"), extractor="test",
                 verified=True, review="none")
WSNAP = Snapshot(docs=[OLD2, NEW2], edges=[WITHDRAWN])
WGRAPH = Graph(WSNAP)


def envelope(backend: str, model: str, out: list[dict]) -> str:
    text = json.dumps(out)
    if backend == "claude":
        return json.dumps({"type": "result", "subtype": "success", "is_error": False,
                           "result": text, "total_cost_usd": 0.0,
                           "usage": {"input_tokens": 1, "output_tokens": 1},
                           "modelUsage": {model: {}}})
    return json.dumps({"response": text, "model": model, "prompt_eval_count": 1, "eval_count": 1})


def items_in(prompt: str) -> list[dict]:
    m = re.search(r"^<<<ITEMS (\w+)>>>\n(.*)\n<<<END ITEMS \1>>>$", prompt,
                  re.MULTILINE | re.DOTALL)
    assert m is not None, "no delimited items in the prompt"
    return json.loads(m.group(2))


def fake_runner(fields: dict):
    """A runner that answers every item with ``fields`` (merged with its id)."""

    def run(backend, model, prompt):
        out = [{"id": it["id"], **fields} for it in items_in(prompt)]
        return envelope(backend, model, out)

    return run


def generator_prov(backend: str) -> dict:
    return {"source": "llm", "source_ref": "x", "generator": {"backend": backend, "model": "m",
            "cli_version": "v", "date": RUN_DATE}, "prechecks": {}, "recheck": None}


def single_fact(**over) -> Candidate:
    q = over.pop("question", "How large a reserve must a covered entity keep under the new rule?")
    base = dict(cand_id=cand_id("single_fact", q), id=make_id(q), question=q, type="single_fact",  # noqa: C408
                as_of=date(2026, 6, 1), entity="nbfc", answer="Nine units.",
                citations=[Citation("rbi:md:200",
                                    "every covered entity shall keep a reserve of nine units")],
                trap_source=None, provenance=generator_prov("claude"))
    base.update(over)
    return Candidate(**base)


# ------------------------------------------------------------------ FAQ parsing


def test_faq_questions_parsed():
    html = (FIX / "faq_nbfc.html").read_text(encoding="utf-8")
    questions = faq_questions(html)
    assert len(questions) == 8
    assert questions[0] == "What is a Non-Banking Financial Entity under this synthetic test page?"


# ------------------------------------------------------------------ code pre-check


def test_code_precheck_flags_missing_quote():
    bad = single_fact(citations=[Citation("rbi:md:200", "a phrase that is simply not on the page")])
    reasons = code_precheck(bad, SNAP, GRAPH)
    assert any("not found" in r for r in reasons), reasons


def test_code_precheck_clean_candidate_has_no_reasons():
    assert code_precheck(single_fact(), SNAP, GRAPH) == []


# ------------------------------------------------------------------ generators


def test_trap_candidate_uses_superseded_source():
    runner = fake_runner({"question": "Does the old five-unit reserve still apply?",
                          "answer": "No, it was superseded; nine units now apply."})
    cands = from_paragraphs([chunk_of(OLD)], "trap", 1, "claude", snap=SNAP, graph=GRAPH,
                            runner=runner, config=CONFIG, run_date=RUN_DATE)
    assert len(cands) == 1
    c = cands[0]
    assert c.type == "trap"
    assert c.trap_source is not None and c.trap_source.doc_id == "rbi:md:100"  # the superseded page
    assert [cit.doc_id for cit in c.citations] == ["rbi:md:200"]  # answer from the successor
    assert c.as_of == EDGE_DATE
    assert code_precheck(c, SNAP, GRAPH) == []  # trap_source not in force, citation in force


def test_temporal_candidate_straddles_edge_date():
    runner = fake_runner({"question": "What is the processing window for a covered entity?",
                          "answer_before": "Thirty calendar days.",
                          "answer_after": "See the master direction that now governs it."})
    cands = from_paragraphs([chunk_of(OLD2)], "in_force_temporal", 1, "claude", snap=WSNAP,
                            graph=WGRAPH, runner=runner, config=CONFIG, run_date=RUN_DATE)
    assert len(cands) == 2
    asofs = sorted(c.as_of for c in cands)
    assert asofs[0] < EDGE_DATE <= asofs[1]  # the pair straddles the edge date
    assert len({c.question for c in cands}) == 2  # unique questions (so unique ids)
    assert len({c.id for c in cands}) == 2
    for c in cands:
        assert c.type == "in_force_temporal"
        assert code_precheck(c, WSNAP, WGRAPH) == []  # each cites a page in force on its own date


# ------------------------------------------------------------------ model pre-checks


def test_precheck_records_both_models():
    runner = fake_runner({"supports": "yes", "answer_correct": "yes", "issue": ""})
    out = precheck([single_fact()], SNAP, GRAPH, backends=("claude", "ollama"), runner=runner,
                   config=CONFIG, run_date=RUN_DATE)
    pre = out[0].provenance["prechecks"]
    assert pre["code"]["ok"] is True
    # model ids come from config/llm.json (the test's CONFIG stands in for it)
    assert pre["model_a"]["model"] == "sonnet"
    assert pre["model_b"]["model"] == "test-ollama"
    assert pre["model_a"]["supports"] == "yes"
    assert pre["model_b"]["answer_correct"] == "yes"


def test_same_backend_flagged():
    cand = single_fact(provenance=generator_prov("claude"))
    runner = fake_runner({"supports": "yes", "answer_correct": "yes", "issue": ""})
    out = precheck([cand], SNAP, GRAPH, backends=("claude", "ollama"), runner=runner,
                   config=CONFIG, run_date=RUN_DATE)
    pre = out[0].provenance["prechecks"]
    assert pre["model_a"]["same_as_generator"] is True   # generator and checker a are both claude
    assert pre["model_b"]["same_as_generator"] is False  # checker b is ollama


def test_precheck_unanswerable_uses_injected_retriever():
    q = "What is the capital gains rate on sovereign gold bonds for a covered entity?"
    ua = Candidate(cand_id=cand_id("unanswerable", q), id=make_id(q), question=q,
                   type="unanswerable", as_of=date(2026, 6, 1), entity="nbfc",
                   answer="Not covered by the held RBI pages.", citations=[],
                   provenance=generator_prov("claude"))
    seen: list = []

    def retriever(cand):
        seen.append(cand.question)
        return ["a passage about reserves", "a passage about processing windows"]

    runner = fake_runner({"answerable_from_these": "no"})
    out = precheck([ua], SNAP, GRAPH, backends=("claude", "ollama"), runner=runner, config=CONFIG,
                   retriever=retriever, run_date=RUN_DATE)
    pre = out[0].provenance["prechecks"]
    assert seen == [q, q]  # both checkers saw the retrieved passages
    assert pre["model_a"]["answerable_from_these"] == "no"
    assert "supports" not in pre["model_a"]


# ------------------------------------------------------------------ store round-trip


def test_candidate_round_trips(tmp_path):
    cands = [single_fact(), single_fact(question="A second distinct question about reserves?")]
    path = tmp_path / "gold" / "candidates.jsonl"
    write_candidates(cands, path)
    assert read_candidates(path) == cands
    assert read_candidates(tmp_path / "missing.jsonl") == []


# ------------------------------------------------------------------ fetch faq (mocked network)


def mock_client(handler) -> PoliteClient:
    return PoliteClient(transport=httpx.MockTransport(handler), sleep=lambda s: None)


def test_fetch_faq_saves_mocked(tmp_path):
    body = (FIX / "faq_nbfc.html").read_bytes()

    def handler(request):
        assert str(request.url) == FAQ_URL
        return httpx.Response(200, content=body, headers={"content-type": "text/html"})

    path = fetch_faq(mock_client(handler), tmp_path / "raw")
    assert path.exists()
    assert path.read_bytes() == body
    assert len(faq_questions(path.read_text(encoding="utf-8"))) == 8


def test_fetch_faq_rejects_challenge(tmp_path):
    body = (FIX / "challenge.html").read_bytes()

    def handler(request):
        return httpx.Response(200, content=body, headers={"content-type": "text/html"})

    with pytest.raises(Blocked):
        fetch_faq(mock_client(handler), tmp_path / "raw")
    assert not (tmp_path / "raw").exists() or list((tmp_path / "raw").iterdir()) == []


# ------------------------------------------------------------------ gold add CLI (offline)


def test_cli_gold_add_writes_candidate(tmp_path):
    from typer.testing import CliRunner

    from inforce.cli import app

    path = tmp_path / "candidates.jsonl"
    answers = "".join(line + "\n" for line in (
        "Must a covered entity file an imaginary quarterly return?",  # question
        "single_fact",  # type
        "nbfc",  # entity
        "Yes, every quarter.",  # answer
        "2026-06-01",  # as_of
        "rbi:md:200",  # citation doc_id
        "every covered entity shall keep a reserve of nine units",  # citation quote
    ))
    res = CliRunner().invoke(app, ["gold", "add", "--candidates", str(path)], input=answers)
    assert res.exit_code == 0, res.output
    cands = read_candidates(path)
    assert len(cands) == 1
    assert cands[0].type == "single_fact"
    assert cands[0].citations[0].doc_id == "rbi:md:200"
    assert cands[0].provenance["source"] == "owner"


# ------------------------------------------------------------------ from_faq (fake runner)


def test_from_faq_drafts_from_questions():
    html = (FIX / "faq_nbfc.html").read_text(encoding="utf-8")
    quote = "every covered entity shall keep a reserve of nine units"
    runner = fake_runner({"question": "How large a reserve is required under the new rule?",
                          "answer": "Nine units.", "doc_id": "rbi:md:200", "quote": quote,
                          "entity": "nbfc", "as_of": "2026-06-01"})
    # a retriever supplies the per-question passages (keeps the prompt small)
    def retriever(question):
        return [{"doc_id": "rbi:md:200", "text": quote}]

    cands = from_faq(html, SNAP, "claude", retriever=retriever, runner=runner, config=CONFIG,
                     run_date=RUN_DATE)
    assert len(cands) == 8  # one per FAQ question
    assert all(c.provenance["source"] == "rbi_faq" for c in cands)
    assert all("page answer" in c.provenance["source_ref"] for c in cands)


def test_from_faq_empty_page_raises():
    with pytest.raises(ValueError, match="no questions"):
        from_faq("<html><body>no questions here</body></html>", SNAP, "claude",
                 runner=fake_runner({}), config=CONFIG)


# ------------------------------------------------------------------ real fixture snapshot
# These run the generators on the committed multi-paragraph snapshot (not one-line synthetic docs)
# with a fake runner, and prove the drafted citations pass the code pre-check on real text.


def _fixture_snapshot():
    from inforce.store import read_snapshot
    return read_snapshot(ROOT / "tests" / "fixtures" / "snapshot")


def _fixture_chunks(snap):
    from inforce.index.chunker import load_tokenizer
    from inforce.index.passages import index_chunks
    return index_chunks(snap, load_tokenizer())


def _vary_runner(fields: dict):
    """Like ``fake_runner`` but gives each item a distinct question (unique ids downstream)."""

    def run(backend, model, prompt):
        out = [{"id": it["id"], "question": f"Synthetic draft question number {it['id']}?",
                **fields} for it in items_in(prompt)]
        return envelope(backend, model, out)

    return run


def test_generators_on_fixture_snapshot_pass_code_precheck():
    snap = _fixture_snapshot()
    graph = Graph(snap)
    chunks = _fixture_chunks(snap)
    runner = _vary_runner({"answer": "An answer grounded in the cited passage.",
                           "answer_before": "The earlier text.", "answer_after": "The new text."})

    temporal = from_paragraphs(chunks, "in_force_temporal", 3, "claude", snap=snap, graph=graph,
                               runner=runner, config=CONFIG, run_date=RUN_DATE)
    assert len(temporal) >= 2  # at least one before/after pair on the real AMENDS/WITHDRAWN_BY edge
    for c in temporal:
        assert code_precheck(c, snap, graph) == [], (c.cand_id, code_precheck(c, snap, graph))

    trap = from_paragraphs(chunks, "trap", 3, "claude", snap=snap, graph=graph, runner=runner,
                           config=CONFIG, run_date=RUN_DATE)
    for c in trap:  # every trap drafted must be code-clean (superseded source, in-force successor)
        assert c.trap_source is not None
        assert code_precheck(c, snap, graph) == [], (c.cand_id, code_precheck(c, snap, graph))


def test_code_precheck_follows_the_amended_paragraph_h9():
    # H9: an amended-away paragraph is in force before the amendment and superseded on/after it,
    # and the code pre-check (via validate's shared logic) sees that at the paragraph, not just the
    # document. Quotes are read from the snapshot at runtime so no RBI text is written here.
    snap = _fixture_snapshot()
    graph = Graph(snap)
    checked = 0
    for para_id, e, when, _ended in graph.amendments():
        doc = snap.doc(graph.doc_of(para_id))
        para = next((p for p in doc.paragraphs if p.para_id == para_id), None)
        if para is None or not quote_ok(para.text, doc):
            continue
        if graph.status_on(para_id, when, None).status == "in_force":
            continue  # only paragraphs the amendment actually replaced/deleted
        before = Candidate(cand_id="h9-before", id=make_id("h9?"), question="h9?",
                           type="single_fact", as_of=when - timedelta(days=1),
                           entity=None, answer="a", citations=[Citation(doc.doc_id, para.text)],
                           provenance=generator_prov("claude"))
        after = Candidate(cand_id="h9-after", id=make_id("h9b?"), question="h9b?",
                          type="single_fact", as_of=when, entity=None, answer="a",
                          citations=[Citation(doc.doc_id, para.text)],
                          provenance=generator_prov("claude"))
        assert code_precheck(before, snap, graph) == []  # in force the day before
        assert any("in force" in r for r in code_precheck(after, snap, graph))  # superseded on it
        checked += 1
        break
    assert checked == 1, "expected at least one replaced/deleted amended paragraph in the fixture"
