"""Gold candidates (M6): FAQ parsing, generation by type, the code and two-model pre-checks.

No real model is ever called: every generator and pre-check takes a fake runner, and every call
passes ``cache_dir=tmp_path`` so the real ``data/cache/llm`` is never written (an autouse guard
below fails any test that touches it). No real network request is ever made: the FAQ fetch is
driven through a mocked transport, and ``fetch_faq`` records under a temp corpus.lock.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest

from inforce.eval import candidates as C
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
from inforce.eval.gold import Citation, _quote_para, make_id, quote_ok
from inforce.graph.edges import edge_id
from inforce.graph.status import Graph
from inforce.ingest.http import Blocked, PoliteClient
from inforce.ingest.lock import Lock
from inforce.models import Chunk, Doc, Edge, Evidence, Paragraph
from inforce.store import Snapshot, write_graph, write_snapshot

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "index"))
FIX = Path(__file__).resolve().parents[1] / "fixtures" / "rbi"

CONFIG = {
    "claude": {"model": "sonnet", "cli_version": "2.1.354 (Claude Code)"},
    "ollama": {"model": "test-ollama", "digest": "deadbeef"},
}
RUN_DATE = "2026-06-01"
EDGE_DATE = date(2026, 3, 1)


# ------------------------------------------------------------------ real-cache guard


@pytest.fixture(autouse=True)
def _never_write_real_cache():
    """Fail any test that writes the real model cache (Important 5): tests must pass tmp_path."""
    real = ROOT / C.LLM_CACHE_DIR
    before = set(real.rglob("*")) if real.exists() else set()
    yield
    after = set(real.rglob("*")) if real.exists() else set()
    assert before == after, f"test wrote the real LLM cache: {sorted(str(p) for p in after - before)}"


# ------------------------------------------------------------------ fixtures / helpers


def _num(text: str) -> str | None:
    m = re.match(r'[("\s]*\(?(\d{1,3}[A-Z]?)\)?[.)]', text)
    return m.group(1) if m else None


def para(doc_id: str, ordinal: int, text: str, at: int, kind: str = "text") -> Paragraph:
    return Paragraph(para_id=f"{doc_id}/{ordinal:04d}", doc_id=doc_id, ordinal=ordinal,
                     number=_num(text), chapter=None, section=None, kind=kind, text=text,
                     start=at, end=at + len(text))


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


# A superseded document (OLD) and the one that replaced it (NEW), both held. Rules are numbered,
# as real RBI clauses are, so the generators treat them as substantive (not letterhead).
_OLD_RULE = "1. Under the old framework every covered entity shall keep a reserve of five units."
_NEW_RULE = "1. Under the new framework every covered entity shall keep a reserve of nine units."
OLD = build_doc("rbi:md:100", [_OLD_RULE], date(2024, 1, 1))
NEW = build_doc("rbi:md:200", [_NEW_RULE], EDGE_DATE)
SUPERSEDES = Edge(edge_id=edge_id("SUPERSEDES", "rbi:md:200", "rbi:md:100", None),
                  type="SUPERSEDES", src="rbi:md:200", dst="rbi:md:100", effective=EDGE_DATE,
                  observed=EDGE_DATE, audience=None, provenance="explicit",
                  evidence=Evidence("rbi:md:200", "Under the new framework"), extractor="test",
                  verified=True, review="none")
SNAP = Snapshot(docs=[OLD, NEW], edges=[SUPERSEDES])
GRAPH = Graph(SNAP)

# A document (OLD2) withdrawn by a held, still in-force document (NEW2).
OLD2 = build_doc("rbi:md:300",
                 ["1. The earlier circular set the processing window at thirty calendar days."],
                 date(2023, 1, 1))
NEW2 = build_doc("rbi:md:400",
                 ["1. This master direction governs the processing window for covered entities."],
                 date(2025, 1, 1))
WITHDRAWN = Edge(edge_id=edge_id("WITHDRAWN_BY", "rbi:md:400", "rbi:md:300", None),
                 type="WITHDRAWN_BY", src="rbi:md:400", dst="rbi:md:300", effective=EDGE_DATE,
                 observed=EDGE_DATE, audience=None, provenance="explicit",
                 evidence=Evidence("rbi:md:400", "This master direction"), extractor="test",
                 verified=True, review="none")
WSNAP = Snapshot(docs=[OLD2, NEW2], edges=[WITHDRAWN])
WGRAPH = Graph(WSNAP)

# A document (PDOC) that stays in force while ONE of its paragraphs is superseded (a SUPERSEDES
# edge aimed at the paragraph). This is the paragraph-vs-document distinction H9 is about.
PDOC = build_doc("rbi:md:700",
                 ["1. Preliminary clause of the direction.",
                  "26. The old minimum ticket size is five crore rupees."], date(2024, 1, 1))
PNEW = build_doc("rbi:md:800",
                 ["9. The minimum ticket size is now one crore rupees."], date(2025, 1, 1))
PARA_SUPERSEDES = Edge(edge_id=edge_id("SUPERSEDES", "rbi:md:800", "rbi:md:700/0002", None),
                       type="SUPERSEDES", src="rbi:md:800", dst="rbi:md:700/0002",
                       effective=date(2025, 1, 1), observed=date(2025, 1, 1), audience=None,
                       provenance="explicit", evidence=Evidence("rbi:md:800", "9. The minimum"),
                       extractor="test", verified=True, review="none")
PSNAP = Snapshot(docs=[PDOC, PNEW], edges=[PARA_SUPERSEDES])
PGRAPH = Graph(PSNAP)
PARA_SUP_DATE = date(2025, 1, 1)


def envelope(backend: str, model: str, out: list[dict]) -> str:
    text = json.dumps(out)
    if backend == "claude":
        return json.dumps({"type": "result", "subtype": "success", "is_error": False,
                           "result": text, "total_cost_usd": 0.0,
                           "usage": {"input_tokens": 1, "output_tokens": 1},
                           "modelUsage": {model: {}}})
    return json.dumps({"response": text, "model": model, "prompt_eval_count": 1, "eval_count": 1})


def items_in(prompt: str) -> list[dict]:
    # unanswerable renders two delimited blocks (shared context, then items); take the last.
    blocks = re.findall(r"<<<ITEMS (\w+)>>>\n(.*?)\n<<<END ITEMS \1>>>", prompt, re.DOTALL)
    assert blocks, "no delimited items in the prompt"
    return json.loads(blocks[-1][1])


def runner_for(make_fields):
    """A runner answering each item with ``make_fields(item)`` (merged with its id)."""
    def run(backend, model, prompt):
        out = [{"id": it["id"], **make_fields(it)} for it in items_in(prompt)]
        return envelope(backend, model, out)
    return run


def fake_runner(fields: dict):
    return runner_for(lambda it: dict(fields))


def vary_runner(fields: dict):
    """Each item gets distinct questions, so downstream ids are unique."""
    def make(it):
        return {"question": f"Synthetic draft question {it['id']}?",
                "question_before": f"Synthetic before question {it['id']}?",
                "question_after": f"Synthetic after question {it['id']}?", **fields}
    return runner_for(make)


def generator_prov(backend: str) -> dict:
    return {"source": "llm", "source_ref": "x", "generator": {"backend": backend, "model": "m",
            "cli_version": "v", "date": RUN_DATE}, "prechecks": {}, "recheck": None}


def single_fact(**over) -> Candidate:
    q = over.pop("question", "How large a reserve must a covered entity keep under the new rule?")
    base = {"cand_id": cand_id("single_fact", q), "id": make_id(q), "question": q,
            "type": "single_fact", "as_of": date(2026, 6, 1), "entity": "nbfc",
            "answer": "Nine units.",
            "citations": [Citation("rbi:md:200",
                                   "every covered entity shall keep a reserve of nine units")],
            "trap_source": None, "provenance": generator_prov("claude")}
    base.update(over)
    return Candidate(**base)


def cited_para(cit: Citation, snap: Snapshot) -> Paragraph | None:
    doc = snap.doc(cit.doc_id)
    pid = _quote_para(cit.quote, doc)
    return next((p for p in doc.paragraphs if p.para_id == pid), None)


# ------------------------------------------------------------------ fixture snapshot


def _fixture_snapshot():
    from inforce.store import read_snapshot
    return read_snapshot(ROOT / "tests" / "fixtures" / "snapshot")


def _fixture_chunks(snap):
    from inforce.index.chunker import load_tokenizer
    from inforce.index.passages import index_chunks
    return index_chunks(snap, load_tokenizer())


# ------------------------------------------------------------------ FAQ parsing


def test_faq_questions_parsed():
    html = (FIX / "faq_nbfc.html").read_text(encoding="utf-8")
    questions = faq_questions(html)
    assert len(questions) == 8
    assert questions[0] == "What is a Non-Banking Financial Entity under this synthetic test page?"


def test_faq_limit_caps_at_eight():
    # A page with ten questions is still trimmed to eight (Strengthen: FAQ limit set to 9).
    qs = "".join(f'<p class="faq-question">Synthetic question number {i}?</p>'
                 f"<p>Synthetic answer {i}.</p>" for i in range(1, 11))
    html = f'<html><body><div class="page_title">x</div>{qs}</body></html>'
    assert len(faq_questions(html)) == 8


# ------------------------------------------------------------------ code pre-check


def test_code_precheck_flags_missing_quote():
    bad = single_fact(citations=[Citation("rbi:md:200", "a phrase that is simply not on the page")])
    reasons = code_precheck(bad, SNAP, GRAPH)
    assert any("not found" in r for r in reasons), reasons


def test_code_precheck_clean_candidate_has_no_reasons():
    assert code_precheck(single_fact(), SNAP, GRAPH) == []


# ------------------------------------------------------------------ _pick_quote relevance


def test_pick_quote_rejects_letterhead_and_cites_a_numbered_clause():
    # On a real document the first paragraphs are the "RBI/..." ref line, the date, the addressee
    # and the title. _pick_quote must skip them and return a numbered rule (Critical 1).
    snap = _fixture_snapshot()
    doc = snap.doc("rbi:md:12799")
    first = doc.paragraphs[0].text
    assert first.startswith("RBI/")  # the letterhead ref line
    quote = C._pick_quote(snap, "rbi:md:12799")
    assert quote is not None and quote != first
    p = next(p for p in doc.paragraphs if p.para_id == _quote_para(quote, doc))
    assert p.kind != "heading" and (p.number is not None or p.kind == "table_row")


# ------------------------------------------------------------------ generators (synthetic)


def test_trap_candidate_uses_superseded_source(tmp_path):
    runner = fake_runner({"question": "Does the old five-unit reserve still apply?",
                          "answer": "No, it was superseded; nine units now apply."})
    cands = from_paragraphs([chunk_of(OLD)], "trap", 1, "claude", snap=SNAP, graph=GRAPH,
                            runner=runner, config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert len(cands) == 1
    c = cands[0]
    assert c.type == "trap"
    assert c.trap_source is not None and c.trap_source.doc_id == "rbi:md:100"  # the superseded page
    assert [cit.doc_id for cit in c.citations] == ["rbi:md:200"]  # answer from the successor
    assert c.as_of == EDGE_DATE
    assert code_precheck(c, SNAP, GRAPH) == []  # trap_source not in force, citation in force


def test_trap_samples_a_superseded_paragraph_of_an_in_force_document(tmp_path):
    # H9 on the trap SIDE: the document stays in force but one paragraph is superseded. A trap must
    # still be sampled from it — the generator must use paragraph status, not document status
    # (Strengthen: H9 skipped for trap sources; Important 8).
    runner = fake_runner({"question": "Is the old five-crore minimum ticket size still current?",
                          "answer": "No; one crore now applies."})
    cands = from_paragraphs([chunk_of(PDOC)], "trap", 1, "claude", snap=PSNAP, graph=PGRAPH,
                            runner=runner, config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert len(cands) == 1
    c = cands[0]
    assert c.trap_source.doc_id == "rbi:md:700"
    assert cited_para(c.trap_source, PSNAP).number == "26"  # the superseded paragraph itself
    assert [cit.doc_id for cit in c.citations] == ["rbi:md:800"]
    assert c.as_of == PARA_SUP_DATE
    assert code_precheck(c, PSNAP, PGRAPH) == []


def test_trap_never_samples_an_in_force_paragraph(tmp_path):
    # Strengthen: the superseded/withdrawn filter removed. PDOC/0001 is in force, so no trap may
    # cite it as a trap_source; only the superseded /0002 may be a trap_source.
    runner = fake_runner({"question": "q?", "answer": "a"})
    cands = from_paragraphs([chunk_of(PDOC)], "trap", 5, "claude", snap=PSNAP, graph=PGRAPH,
                            runner=runner, config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    sources = {c.trap_source.quote for c in cands}
    assert all("minimum ticket size" in s for s in sources)  # the superseded /0002 only
    assert not any("Preliminary clause" in s for s in sources)  # never the in-force /0001


def test_trap_drops_when_successor_paragraph_not_in_force(tmp_path):
    # Strengthen: the successor in-force check removed. The replacing document is in force on the
    # trap's date, but the paragraph that would answer the question has itself been superseded by
    # then (paragraph-level). There is no sound in-force answer, so the trap must be dropped — not
    # cited to an out-of-force paragraph.
    old = build_doc("rbi:md:1200", ["1. The original rule about the window."], date(2020, 1, 1))
    succ = build_doc("rbi:md:1300", ["5. The replacement rule about the window."], date(2021, 1, 1))
    newer = build_doc("rbi:md:1400", ["7. The newest rule about the window."], date(2022, 1, 1))
    e1 = Edge(edge_id=edge_id("SUPERSEDES", "rbi:md:1300", "rbi:md:1200", None), type="SUPERSEDES",
              src="rbi:md:1300", dst="rbi:md:1200", effective=date(2023, 1, 1),
              observed=date(2023, 1, 1), audience=None, provenance="explicit",
              evidence=Evidence("rbi:md:1300", "5. The replacement"), extractor="t",
              verified=True, review="none")
    e2 = Edge(edge_id=edge_id("SUPERSEDES", "rbi:md:1400", "rbi:md:1300/0001", None),
              type="SUPERSEDES", src="rbi:md:1400", dst="rbi:md:1300/0001",
              effective=date(2022, 1, 1), observed=date(2022, 1, 1), audience=None,
              provenance="explicit", evidence=Evidence("rbi:md:1400", "7. The newest"),
              extractor="t", verified=True, review="none")
    snap = Snapshot(docs=[old, succ, newer], edges=[e1, e2])
    graph = Graph(snap)
    runner = fake_runner({"question": "q?", "answer": "a"})
    cands = from_paragraphs([chunk_of(old)], "trap", 3, "claude", snap=snap, graph=graph,
                            runner=runner, config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert cands == []  # md:1300 is in force, but its cited paragraph is superseded by the trap date


def test_temporal_candidate_straddles_edge_date(tmp_path):
    runner = vary_runner({"answer_before": "Thirty calendar days.",
                          "answer_after": "See the master direction that now governs it."})
    cands = from_paragraphs([chunk_of(OLD2)], "in_force_temporal", 1, "claude", snap=WSNAP,
                            graph=WGRAPH, runner=runner, config=CONFIG, cache_dir=tmp_path,
                            run_date=RUN_DATE)
    assert len(cands) == 2
    asofs = sorted(c.as_of for c in cands)
    assert asofs[0] < EDGE_DATE <= asofs[1]  # the pair straddles the edge date
    assert len({c.question for c in cands}) == 2  # distinct questions (so distinct ids)
    assert len({c.id for c in cands}) == 2
    for c in cands:
        assert c.type == "in_force_temporal"
        assert "(as of" not in c.question  # no mechanical date suffix (Minor)
        assert code_precheck(c, WSNAP, WGRAPH) == []  # each cites a page in force on its own date


def test_temporal_before_as_of_precedes_the_change(tmp_path):
    # Strengthen: temporal "before" date set to the change date. The before side must be dated
    # strictly before the effective date, or it would no longer test the earlier rule.
    runner = vary_runner({"answer_before": "x", "answer_after": "y"})
    cands = from_paragraphs([chunk_of(OLD2)], "in_force_temporal", 1, "claude", snap=WSNAP,
                            graph=WGRAPH, runner=runner, config=CONFIG, cache_dir=tmp_path,
                            run_date=RUN_DATE)
    assert min(c.as_of for c in cands) < EDGE_DATE


def test_temporal_prompt_shows_both_rules_and_the_effective_date(tmp_path):
    # Critical 2: the model must see the old rule, the new rule, and the effective date.
    seen: list[dict] = []

    def make(it):
        seen.append(it)
        return {"question_before": f"b{it['id']}?", "question_after": f"a{it['id']}?",
                "answer_before": "x", "answer_after": "y"}

    from_paragraphs([chunk_of(OLD2)], "in_force_temporal", 1, "claude", snap=WSNAP, graph=WGRAPH,
                    runner=runner_for(make), config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    item = seen[0]
    assert item["old_rule"]["doc_id"] == "rbi:md:300"
    assert item["new_rule"]["doc_id"] == "rbi:md:400"
    assert item["changed_on"] == EDGE_DATE.isoformat()  # the effective date, not the day before


# ------------------------------------------------------------------ successor-citation helpers


def test_new_rule_citation_finds_the_substituted_paragraph():
    # The amendment substitutes para 27 of md:12951; its new wording is held in nt:13755 as a
    # paragraph beginning "27." — that exact paragraph is the after-citation (Critical 1/2).
    snap = _fixture_snapshot()
    graph = Graph(snap)
    cit = C._new_rule_citation(snap, graph, "rbi:md:12951/0012", "rbi:nt:13755", date(2027, 4, 1))
    assert cit is not None and cit.doc_id == "rbi:nt:13755"
    assert cit.quote.lstrip('"').startswith("27.")


def test_new_rule_citation_none_when_new_wording_not_held():
    # Para 26's substituted wording is not held in the fixture, so there is nothing to cite and the
    # site is dropped rather than mis-cited to an unrelated clause.
    snap = _fixture_snapshot()
    graph = Graph(snap)
    assert C._new_rule_citation(snap, graph, "rbi:md:12951/0010", "rbi:nt:13755",
                                date(2027, 4, 1)) is None


# ------------------------------------------------------------------ generators (fixture corpus)


def test_generators_cite_relevant_paragraphs_on_the_fixture():
    snap = _fixture_snapshot()
    graph = Graph(snap)
    chunks = _fixture_chunks(snap)
    runner = vary_runner({"answer": "An answer grounded in the cited passage.",
                          "answer_before": "The earlier text.", "answer_after": "The new text."})
    import tempfile
    cd = tempfile.mkdtemp()

    def run(t, n):
        return from_paragraphs(chunks, t, n, "claude", snap=snap, graph=graph, runner=runner,
                               config=CONFIG, cache_dir=cd, run_date=RUN_DATE)

    single = run("single_fact", 5)
    assert single
    for c in single:  # every citation is a numbered clause, never letterhead/heading
        p = cited_para(c.citations[0], snap)
        assert p is not None and p.kind != "heading" and p.number is not None
        assert not p.text.startswith("RBI/")
        assert code_precheck(c, snap, graph) == []

    tables = run("table_lookup", 5)
    assert tables
    for c in tables:  # Important 7: a table_lookup citation is a table row
        assert cited_para(c.citations[0], snap).kind == "table_row"
        assert code_precheck(c, snap, graph) == []

    multi = run("multi_hop", 3)
    assert multi
    for c in multi:  # Important 7: multi_hop cites more than one, distinct-document passage
        assert len(c.citations) >= 2
        assert len({cit.doc_id for cit in c.citations}) >= 2
        assert code_precheck(c, snap, graph) == []

    trap = run("trap", 5)
    assert trap
    for c in trap:  # superseded source, in-force successor
        assert c.trap_source is not None
        assert code_precheck(c, snap, graph) == []

    temporal = run("in_force_temporal", 5)
    assert len(temporal) >= 2  # at least one before/after pair on a real edge
    for c in temporal:
        assert code_precheck(c, snap, graph) == []


def test_code_precheck_follows_the_amended_paragraph_h9():
    # H9 on the citation side: an amended-away paragraph is in force before the amendment and
    # superseded on/after it; the code pre-check sees that at the paragraph, not the document.
    snap = _fixture_snapshot()
    graph = Graph(snap)
    checked = 0
    for para_id, _e, when, _ended in graph.amendments():
        doc = snap.doc(graph.doc_of(para_id))
        p = next((x for x in doc.paragraphs if x.para_id == para_id), None)
        if p is None or not quote_ok(p.text, doc):
            continue
        if graph.status_on(para_id, when, None).status == "in_force":
            continue
        before = single_fact(question="h9 before?", as_of=when - timedelta(days=1), entity=None,
                             citations=[Citation(doc.doc_id, p.text)])
        after = single_fact(question="h9 after?", as_of=when, entity=None,
                            citations=[Citation(doc.doc_id, p.text)])
        assert code_precheck(before, snap, graph) == []  # in force the day before
        assert any("in force" in r for r in code_precheck(after, snap, graph))  # superseded on it
        checked += 1
        break
    assert checked == 1, "expected at least one replaced/deleted amended paragraph in the fixture"


def test_code_precheck_trap_source_follows_amended_paragraph_h9():
    # H9 on the trap_source SIDE (coordinator: add a trap-side test). An amended paragraph is a
    # valid trap_source on/after the amendment (not in force) and invalid before it (still in
    # force), judged at the paragraph. All quotes are read from the snapshot at runtime so no RBI
    # text is committed here; the citation is any paragraph in force across both dates.
    snap = _fixture_snapshot()
    graph = Graph(snap)
    checked = 0
    for para_id, _e, when, _ended in graph.amendments():
        doc = snap.doc(graph.doc_of(para_id))
        p = next((x for x in doc.paragraphs if x.para_id == para_id), None)
        if p is None or not quote_ok(p.text, doc):
            continue
        if graph.status_on(para_id, when, None).status == "in_force":
            continue
        answer_cit = C._pick_in_force(snap, graph, "rbi:md:12938", when)
        assert answer_cit is not None  # a stable in-force paragraph to use as the trap's answer
        base = {"type": "trap", "entity": None, "answer": "a", "citations": [answer_cit],
                "trap_source": Citation(doc.doc_id, p.text), "provenance": generator_prov("claude")}
        valid = Candidate(cand_id="t1", id=make_id("t1?"), question="t1?", as_of=when, **base)
        early = Candidate(cand_id="t2", id=make_id("t2?"), question="t2?",
                          as_of=when - timedelta(days=1), **base)
        assert not any("trap_source" in r for r in code_precheck(valid, snap, graph))
        assert any("trap_source" in r and "still in force" in r
                   for r in code_precheck(early, snap, graph))
        checked += 1
        break
    assert checked == 1


# ------------------------------------------------------------------ stratified sampling


def test_stratified_is_deterministic_for_a_seed():
    snap = _fixture_snapshot()
    chunks = _fixture_chunks(snap)
    a = [c.chunk_id for c in C._stratified(chunks, 4563, 12)]
    b = [c.chunk_id for c in C._stratified(chunks, 4563, 12)]
    assert a == b


def test_stratified_differs_by_seed():
    # Strengthen: the random seed ignored.
    snap = _fixture_snapshot()
    chunks = _fixture_chunks(snap)
    a = [c.chunk_id for c in C._stratified(chunks, 4563, 12)]
    b = [c.chunk_id for c in C._stratified(chunks, 777, 12)]
    assert a != b


def test_stratified_round_robins_across_documents():
    # Strengthen: stratification removed. The first pick per document round comes from distinct
    # documents, not all from one.
    snap = _fixture_snapshot()
    chunks = _fixture_chunks(snap)
    docs = {c.doc_id for c in chunks}
    first = [c.doc_id for c in C._stratified(chunks, 4563, len(docs))]
    assert len(set(first)) == len(docs)


# ------------------------------------------------------------------ model pre-checks


def test_precheck_records_both_models(tmp_path):
    runner = fake_runner({"supports": "yes", "answer_correct": "yes", "issue": ""})
    out = precheck([single_fact()], SNAP, GRAPH, backends=("claude", "ollama"), runner=runner,
                   config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    pre = out[0].provenance["prechecks"]
    assert pre["code"]["ok"] is True
    assert pre["model_a"]["model"] == "sonnet"
    assert pre["model_b"]["model"] == "test-ollama"
    assert pre["model_a"]["supports"] == "yes"
    assert pre["model_b"]["answer_correct"] == "yes"


def test_same_backend_flagged(tmp_path):
    cand = single_fact(provenance=generator_prov("claude"))
    runner = fake_runner({"supports": "yes", "answer_correct": "yes", "issue": ""})
    out = precheck([cand], SNAP, GRAPH, backends=("claude", "ollama"), runner=runner,
                   config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    pre = out[0].provenance["prechecks"]
    assert pre["model_a"]["same_as_generator"] is True
    assert pre["model_b"]["same_as_generator"] is False


def test_precheck_flags_duplicate_candidates(tmp_path):
    # Strengthen: candidate uniqueness check removed. Two drafts with one id/question are flagged.
    dup = single_fact()
    runner = fake_runner({"supports": "yes", "answer_correct": "yes", "issue": ""})
    out = precheck([dup, dup], SNAP, GRAPH, backends=("claude", "ollama"), runner=runner,
                   config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    reasons = out[0].provenance["prechecks"]["code"]["reasons"]
    assert any("unique" in r for r in reasons), reasons


def test_precheck_flags_out_of_vocabulary_verdict(tmp_path):
    # Strengthen: the verdict-vocabulary check removed.
    runner = fake_runner({"supports": "maybe", "answer_correct": "yes", "issue": ""})
    out = precheck([single_fact()], SNAP, GRAPH, backends=("claude", "ollama"), runner=runner,
                   config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert "out of vocabulary" in (out[0].provenance["prechecks"]["model_a"].get("error") or "")


def test_precheck_unanswerable_uses_injected_retriever(tmp_path):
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
                   retriever=retriever, cache_dir=tmp_path, run_date=RUN_DATE)
    pre = out[0].provenance["prechecks"]
    assert seen == [q, q]  # both checkers saw the retrieved passages
    assert pre["model_a"]["answerable_from_these"] == "no"
    assert "supports" not in pre["model_a"]


# ------------------------------------------------------------------ unanswerable context sharing


def test_unanswerable_shares_context_once(tmp_path):
    snap = _fixture_snapshot()
    graph = Graph(snap)
    chunks = _fixture_chunks(snap)
    prompts: list[str] = []

    def run(backend, model, prompt):
        prompts.append(prompt)
        out = [{"id": it["id"], "question": f"Unanswerable question {it['id']}?",
                "answer": "Not covered.", "entity": "nbfc"} for it in items_in(prompt)]
        return envelope(backend, model, out)

    cands = from_paragraphs(chunks, "unanswerable", 6, "claude", snap=snap, graph=graph, runner=run,
                            config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert len(cands) == 6
    # the per-item block carries only a digest, not the whole context repeated per item
    assert '"context_digest"' in prompts[0]
    assert '"shared_context"' in prompts[0]
    assert prompts[0].count("shared_context") == 1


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


def _lock(tmp_path) -> Lock:
    return Lock.load(tmp_path / "corpus.lock", raw_dir=tmp_path / "raw")


def test_fetch_faq_saves_mocked(tmp_path):
    body = (FIX / "faq_nbfc.html").read_bytes()

    def handler(request):
        assert str(request.url) == FAQ_URL
        return httpx.Response(200, content=body, headers={"content-type": "text/html"})

    path = fetch_faq(mock_client(handler), _lock(tmp_path), today=date(2026, 6, 1))
    assert path.exists()
    assert path.read_bytes() == body
    assert len(faq_questions(path.read_text(encoding="utf-8"))) == 8


def test_fetch_faq_rejects_challenge(tmp_path):
    body = (FIX / "challenge.html").read_bytes()

    def handler(request):
        return httpx.Response(200, content=body, headers={"content-type": "text/html"})

    with pytest.raises(Blocked):
        fetch_faq(mock_client(handler), _lock(tmp_path), today=date(2026, 6, 1))


def test_fetch_faq_does_not_overwrite_existing_save(tmp_path):
    # Minor: under corpus.lock, a page already saved is never re-fetched or overwritten.
    lock = _lock(tmp_path)
    body = (FIX / "faq_nbfc.html").read_bytes()

    def save_handler(request):
        return httpx.Response(200, content=body, headers={"content-type": "text/html"})

    path = fetch_faq(mock_client(save_handler), lock, today=date(2026, 6, 1))
    assert path.exists()

    def never(request):  # a second fetch must not touch the network
        raise AssertionError("fetch_faq hit the network although the page was already saved")

    again = fetch_faq(mock_client(never), _lock(tmp_path), today=date(2026, 7, 1))
    assert again == path
    assert again.read_bytes() == body


# ------------------------------------------------------------------ gold add CLI (offline)


def test_cli_gold_add_writes_candidate(tmp_path):
    from typer.testing import CliRunner

    from inforce.cli import app

    snap_dir = tmp_path / "snap"
    write_snapshot(SNAP, snap_dir)
    write_graph(SNAP, snap_dir)
    path = tmp_path / "candidates.jsonl"
    answers = "".join(line + "\n" for line in (
        "Must a covered entity keep a nine-unit reserve under the new rule?",
        "single_fact", "nbfc", "Yes, nine units.", "2026-06-01", "rbi:md:200",
        "every covered entity shall keep a reserve of nine units",
    ))
    res = CliRunner().invoke(app, ["gold", "add", "--candidates", str(path),
                                   "--snapshot", str(snap_dir)], input=answers)
    assert res.exit_code == 0, res.output
    cands = read_candidates(path)
    assert len(cands) == 1
    assert cands[0].type == "single_fact"
    assert cands[0].citations[0].doc_id == "rbi:md:200"
    assert cands[0].provenance["source"] == "owner"


def test_cli_gold_add_rejects_unknown_type(tmp_path):
    # Minor: gold add checks the type.
    from typer.testing import CliRunner

    from inforce.cli import app

    path = tmp_path / "candidates.jsonl"
    res = CliRunner().invoke(app, ["gold", "add", "--candidates", str(path)],
                             input="A question?\nnot_a_type\n")
    assert res.exit_code == 1
    assert read_candidates(path) == []


def test_cli_gold_add_runs_the_code_precheck(tmp_path):
    # Minor: gold add runs the code pre-check and surfaces a problem (a quote not on the page).
    from typer.testing import CliRunner

    from inforce.cli import app

    snap_dir = tmp_path / "snap"
    write_snapshot(SNAP, snap_dir)
    write_graph(SNAP, snap_dir)
    path = tmp_path / "candidates.jsonl"
    answers = "".join(line + "\n" for line in (
        "Is a reserve of nine units required?", "single_fact", "nbfc", "Yes.", "2026-06-01",
        "rbi:md:200", "a quote that is not present on the page at all",
    ))
    res = CliRunner().invoke(app, ["gold", "add", "--candidates", str(path),
                                   "--snapshot", str(snap_dir)], input=answers)
    assert res.exit_code == 0, res.output  # still written; the pre-check is advisory
    assert "code pre-check" in res.output and "not found" in res.output


# ------------------------------------------------------------------ from_faq (fake runner)


def test_from_faq_drafts_from_questions(tmp_path):
    html = (FIX / "faq_nbfc.html").read_text(encoding="utf-8")
    quote = "every covered entity shall keep a reserve of nine units"
    runner = fake_runner({"question": "How large a reserve is required under the new rule?",
                          "answer": "Nine units.", "doc_id": "rbi:md:200", "quote": quote,
                          "entity": "nbfc", "as_of": "2026-06-01"})

    def retriever(question):
        return [{"doc_id": "rbi:md:200", "text": quote}]

    cands = from_faq(html, SNAP, "claude", retriever=retriever, graph=GRAPH, runner=runner,
                     config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert len(cands) == 8  # one per FAQ question
    assert all(c.provenance["source"] == "rbi_faq" for c in cands)
    assert all("page answer" in c.provenance["source_ref"] for c in cands)
    assert all(c.citations[0].doc_id == "rbi:md:200" for c in cands)


def test_from_faq_drops_a_quote_not_on_the_page(tmp_path):
    # Critical 3 / Important 6: the kept citation must be a usable in-force quote the model drew on.
    html = (FIX / "faq_nbfc.html").read_text(encoding="utf-8")
    runner = fake_runner({"question": "A grounded question?", "answer": "x",
                          "doc_id": "rbi:md:200", "quote": "not a span that occurs on the page",
                          "entity": "nbfc", "as_of": "2026-06-01"})

    def retriever(question):
        return [{"doc_id": "rbi:md:200", "text": "some passage text"}]

    cands = from_faq(html, SNAP, "claude", retriever=retriever, graph=GRAPH, runner=runner,
                     config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert cands == []  # every draft dropped: the quote is not verifiable


def test_from_faq_empty_page_raises(tmp_path):
    with pytest.raises(ValueError, match="no questions"):
        from_faq("<html><body>no questions here</body></html>", SNAP, "claude", graph=GRAPH,
                 runner=fake_runner({}), config=CONFIG, cache_dir=tmp_path)
