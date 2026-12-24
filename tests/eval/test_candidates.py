"""Gold candidates (M6): FAQ parsing, generation by type, the code and two-model pre-checks.

No real model is ever called: every generator and pre-check takes a fake runner, and every call
passes ``cache_dir=tmp_path`` so the real ``data/cache/llm`` is never written (an autouse guard
below fails any test that touches it). No real network request is ever made: the FAQ fetch is
driven through a mocked transport, and ``fetch_faq`` records under a temp corpus.lock.
"""

from __future__ import annotations

import dataclasses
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


def build_doc(doc_id: str, blocks: list[str], effective: date, version: date | None = None) -> Doc:
    paras, at = [], 0
    for ordinal, text in enumerate(blocks, 1):
        paras.append(para(doc_id, ordinal, text, at))
        at += len(text) + 1
    version = version or effective
    return Doc(doc_id=doc_id, kind="md", rbi_id=int(doc_id.rsplit(":", 1)[1]), refs=[],
               title=f"Test Direction {doc_id}", issued=version, effective=effective,
               version_date=version, entity_types=["nbfc"], listed_status="current",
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
                 [("1. A covered entity shall complete the processing of an application within "
                  "thirty calendar days.")],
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


def amends_edge(src: str, dst: str, quote: str, effective: date) -> Edge:
    return Edge(edge_id=edge_id("AMENDS", src, dst, None), type="AMENDS", src=src, dst=dst,
                effective=effective, observed=effective, audience=None, provenance="explicit",
                evidence=Evidence(src, quote), extractor="test", verified=True, review="none")


# A document (ASRC) whose paragraph 5 is substituted by an amending document (ANEW): a paragraph
# amended away while its document stays in force. The effect is driven explicitly through the Graph
# constructor so the test does not lean on the clause parser — "replaced" supersedes the paragraph
# (AGRAPH), while an "amended" (partial) change leaves it in force (APART_GRAPH, caveat a).
AMEND_DATE = date(2027, 1, 1)
ASRC = build_doc("rbi:md:6100",
                 ["1. Short title and commencement of these directions.",
                  "5. Every covered entity shall keep a reserve of five units of capital."],
                 date(2026, 1, 1))
ANEW = build_doc("rbi:nt:6200",
                 ["1. These Amendment Directions are issued under the Act.",
                  "(1) Para 5 shall be substituted by the following, namely:",
                  "5. Every covered entity shall keep a reserve of nine units of capital."],
                 AMEND_DATE)
AMENDS_EDGE = amends_edge("rbi:nt:6200", "rbi:md:6100/0002",
                          "(1) Para 5 shall be substituted by the following, namely:", AMEND_DATE)
ASNAP = Snapshot(docs=[ASRC, ANEW], edges=[AMENDS_EDGE])
AGRAPH = Graph(ASNAP, effects={AMENDS_EDGE.edge_id: {"rbi:md:6100/0002": "replaced"}})

# A PARTIAL amendment (caveat a): the amended document comes into force on 2026-06-01 but was
# drafted (version_date) 2026-01-01, and the amendment takes effect 2026-03-01 — between the two.
# Para 5 stays IN FORCE (the change is "amended", not "replaced"), and its own "since" is the
# document's 2026-06-01 start, by which the amendment is already effective, so _new_rule_citation
# returns a citation at that date. Only the _GONE status filter keeps this in-force paragraph out
# of the traps.
PA_DATE = date(2026, 3, 1)
PA_SRC = build_doc("rbi:md:6400",
                   ["1. Short title and commencement of these directions.",
                    "5. Every covered entity shall keep a reserve of five units of capital."],
                   date(2026, 6, 1), version=date(2026, 1, 1))
PA_AM = build_doc("rbi:nt:6500",
                  ["1. These Amendment Directions are issued under the Act.",
                   "(1) Para 5 shall be substituted by the following, namely:",
                   "5. Every covered entity shall keep a reserve of nine units of capital."],
                  PA_DATE)
PA_EDGE = amends_edge("rbi:nt:6500", "rbi:md:6400/0002",
                      "(1) Para 5 shall be substituted by the following, namely:", PA_DATE)
PA_SNAP = Snapshot(docs=[PA_SRC, PA_AM], edges=[PA_EDGE])
PA_GRAPH = Graph(PA_SNAP, effects={})  # effects={} -> the amendment is partial; para 5 stays in force

# An amending document whose commencement clause ("3. … shall come into effect …") shares the
# number of the amended paragraph. The new wording must be read from AFTER the amending clause, so
# the commencement clause is never mistaken for it (Round-2 #3).
CSRC = build_doc("rbi:md:7100",
                 ["1. Short title and commencement of these directions.",
                  "3. The older cap on a single-party exposure is five percent of owned funds."],
                 date(2026, 1, 1))
CNEW = build_doc("rbi:nt:7200",
                 ["1. These Amendment Directions are issued under the Act.",
                  "3. The Amendment Directions shall come into effect from January 01, 2027.",
                  "(1) Para 3 shall be substituted by the following, namely:",
                  ("3. The revised cap on a single-party exposure shall be nine percent of owned "
                  "funds.")],
                 AMEND_DATE)
CEDGE = amends_edge("rbi:nt:7200", "rbi:md:7100/0002",
                    "(1) Para 3 shall be substituted by the following, namely:", AMEND_DATE)
CSNAP = Snapshot(docs=[CSRC, CNEW], edges=[CEDGE])
CGRAPH = Graph(CSNAP, effects={CEDGE.edge_id: {"rbi:md:7100/0002": "replaced"}})

# Two documents joined by a cross-reference (REFERS_TO): a clause of one cites a clause of the
# other, so they make a real multi_hop pair.
RDOC_A = build_doc("rbi:md:8100",
                   ["1. Short title and commencement of these directions.",
                    "4. A covered entity shall classify an exposure as specified in the risk norms."],
                   date(2025, 1, 1))
RDOC_B = build_doc("rbi:md:8200",
                   ["1. Short title and commencement of these directions.",
                    "7. The risk norms set the standard-asset provision at point four percent."],
                   date(2025, 1, 1))
REFERS = Edge(edge_id=edge_id("REFERS_TO", "rbi:md:8100/0002", "rbi:md:8200/0002", None),
              type="REFERS_TO", src="rbi:md:8100/0002", dst="rbi:md:8200/0002",
              effective=date(2025, 1, 1), observed=date(2025, 1, 1), audience=None,
              provenance="explicit", evidence=Evidence("rbi:md:8100", "the risk norms"),
              extractor="test", verified=True, review="none")
RSNAP = Snapshot(docs=[RDOC_A, RDOC_B], edges=[REFERS])
RGRAPH = Graph(RSNAP)
# The same two documents with NO cross-reference between them: both in force, but unrelated, so
# they must not be paired into a multi_hop item.
RSNAP_NOREF = Snapshot(docs=[RDOC_A, RDOC_B], edges=[])
RGRAPH_NOREF = Graph(RSNAP_NOREF)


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


def test_trap_uses_amended_paragraph_as_source(tmp_path):
    # The sound trap: a paragraph amended away is the trap_source, and the answer cites the wording
    # that substituted it in the amending document.
    runner = fake_runner({"question": "Does the old five-unit reserve still apply?",
                          "answer": "No, it was substituted; nine units now apply."})
    cands = from_paragraphs([chunk_of(ASRC)], "trap", 1, "claude", snap=ASNAP, graph=AGRAPH,
                            runner=runner, config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert len(cands) == 1
    c = cands[0]
    assert c.type == "trap"
    assert c.trap_source is not None and c.trap_source.doc_id == "rbi:md:6100"  # the amended page
    assert c.trap_source.quote.startswith("5.")
    assert [cit.doc_id for cit in c.citations] == ["rbi:nt:6200"]  # answer from the new wording
    assert c.as_of == AMEND_DATE
    assert code_precheck(c, ASNAP, AGRAPH) == []  # trap_source not in force, citation in force


def test_trap_supersession_cites_the_corresponding_successor_passage(tmp_path):
    # Round-3 #2 (supersession): a document superseded by a held successor yields a trap whose
    # answer is the closest corresponding passage in the SUCCESSOR document (highest normalised
    # word overlap), not the successor's letterhead. md:100's five-unit rule corresponds to
    # md:200's nine-unit rule. (The corpus holds no such case; this is the synthetic cover.)
    cit = C._corresponding_passage(SNAP, GRAPH, "rbi:md:100/0001", "rbi:md:200", EDGE_DATE)
    assert cit is not None and cit.doc_id == "rbi:md:200" and "nine units" in cit.quote
    runner = fake_runner({"question": "Is the old five-unit reserve still correct?",
                          "answer": "No; nine units now apply under the new framework."})
    cands = from_paragraphs([chunk_of(OLD)], "trap", 1, "claude", snap=SNAP, graph=GRAPH,
                            runner=runner, config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert len(cands) == 1
    c = cands[0]
    assert c.trap_source.doc_id == "rbi:md:100" and "five units" in c.trap_source.quote
    assert c.citations[0].doc_id == "rbi:md:200" and "nine units" in c.citations[0].quote
    assert code_precheck(c, SNAP, GRAPH) == []


def test_corresponding_passage_is_not_the_successors_letterhead():
    # Fail-first (Round-3 #2): the correspondence must be chosen by content overlap, not by taking
    # the first substantive paragraph of the successor. A successor whose first rule is unrelated
    # and whose later rule corresponds must yield the later rule.
    old = build_doc("rbi:md:910", ["5. Every covered entity shall keep a reserve of five units."],
                    date(2024, 1, 1))
    new = build_doc("rbi:md:920",
                    ["1. This direction shall apply to every covered entity from the stated date.",
                     "9. Every covered entity shall keep a reserve of nine units henceforth."],
                    date(2025, 1, 1))
    sup = Edge(edge_id=edge_id("SUPERSEDES", "rbi:md:920", "rbi:md:910", None), type="SUPERSEDES",
               src="rbi:md:920", dst="rbi:md:910", effective=date(2025, 1, 1),
               observed=date(2025, 1, 1), audience=None, provenance="explicit",
               evidence=Evidence("rbi:md:920", "nine units"), extractor="test", verified=True,
               review="none")
    snap = Snapshot(docs=[old, new], edges=[sup])
    graph = Graph(snap)
    cit = C._corresponding_passage(snap, graph, "rbi:md:910/0001", "rbi:md:920", date(2025, 1, 1))
    assert cit is not None and "nine units" in cit.quote  # the corresponding rule, not para 1


def test_trap_samples_a_superseded_paragraph_of_an_in_force_document(tmp_path):
    # H9 / Important 8: the document stays in force while one paragraph is amended away. A trap must
    # still be sampled from that paragraph — paragraph status, not document status.
    runner = fake_runner({"question": "Is the old five-unit reserve still current?",
                          "answer": "No; nine units now apply."})
    cands = from_paragraphs([chunk_of(ASRC)], "trap", 1, "claude", snap=ASNAP, graph=AGRAPH,
                            runner=runner, config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert len(cands) == 1
    c = cands[0]
    assert c.trap_source.doc_id == "rbi:md:6100"
    assert cited_para(c.trap_source, ASNAP).number == "5"  # the superseded paragraph itself
    assert AGRAPH.status_on("rbi:md:6100", c.as_of, None).status == "in_force"  # its document is not
    assert code_precheck(c, ASNAP, AGRAPH) == []


def test_trap_never_samples_an_in_force_paragraph(tmp_path):
    # Strengthen: the superseded/withdrawn filter removed. ASRC/0001 is in force, so no trap may
    # cite it as a trap_source; only the superseded /0002 may be a trap_source.
    runner = fake_runner({"question": "q?", "answer": "a"})
    cands = from_paragraphs([chunk_of(ASRC)], "trap", 5, "claude", snap=ASNAP, graph=AGRAPH,
                            runner=runner, config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    sources = {c.trap_source.quote for c in cands}
    assert all("reserve" in s for s in sources)  # the superseded /0002 only
    assert not any("Short title" in s for s in sources)  # never the in-force /0001


def test_trap_drops_when_successor_wording_not_held(tmp_path):
    # Strengthen: the successor check removed. The paragraph is amended away, but the substituted
    # wording is not held in the amending document (only the amending clause is). There is no sound
    # in-force answer, so the trap is dropped — not cited to an unrelated clause.
    amend = build_doc("rbi:nt:6300",
                      ["1. These Amendment Directions are issued under the Act.",
                       "(1) Para 5 shall be substituted by the following, namely:"], AMEND_DATE)
    edge = amends_edge("rbi:nt:6300", "rbi:md:6100/0002",
                       "(1) Para 5 shall be substituted by the following, namely:", AMEND_DATE)
    snap = Snapshot(docs=[ASRC, amend], edges=[edge])
    graph = Graph(snap, effects={edge.edge_id: {"rbi:md:6100/0002": "replaced"}})
    runner = fake_runner({"question": "q?", "answer": "a"})
    cands = from_paragraphs([chunk_of(ASRC)], "trap", 3, "claude", snap=snap, graph=graph,
                            runner=runner, config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert cands == []  # amended away, but nothing citable now applies in its place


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


def _amends_edge_for(snap, para_id):
    return next(e for e in snap.edges if e.type == "AMENDS" and e.dst == para_id)


def test_new_rule_citation_finds_the_substituted_paragraph():
    # The amendment substitutes para 27 of md:12951; its new wording is held in nt:13755 as a
    # paragraph beginning "27." — that exact paragraph is the after-citation (Critical 1/2).
    snap = _fixture_snapshot()
    graph = Graph(snap)
    edge = _amends_edge_for(snap, "rbi:md:12951/0012")
    cit = C._new_rule_citation(snap, graph, "rbi:md:12951/0012", edge, date(2027, 4, 1))
    assert cit is not None and cit.doc_id == "rbi:nt:13755"
    assert cit.quote.lstrip('"').startswith("27.")


def test_new_rule_citation_none_when_new_wording_not_held():
    # Para 26's substituted wording is not held in the fixture (the next clause follows directly),
    # so there is nothing to cite and the site is dropped rather than mis-cited.
    snap = _fixture_snapshot()
    graph = Graph(snap)
    edge = _amends_edge_for(snap, "rbi:md:12951/0010")
    assert C._new_rule_citation(snap, graph, "rbi:md:12951/0010", edge, date(2027, 4, 1)) is None


def test_new_rule_citation_skips_commencement_clause():
    # Round-2 #3: the amended paragraph is numbered 3, and the amending document also has a
    # commencement clause numbered 3 ("3. … shall come into effect …"). The new wording must be
    # read from AFTER the amending clause, so the commencement clause is never cited.
    cit = C._new_rule_citation(CSNAP, CGRAPH, "rbi:md:7100/0002", CEDGE, AMEND_DATE)
    assert cit is not None and cit.doc_id == "rbi:nt:7200"
    assert cit.quote.startswith("3. The revised")
    assert "come into effect" not in cit.quote


# ------------------------------------------------------------- Round-2 structural coverage


def test_span_takes_a_verbatim_sentence_when_the_paragraph_is_too_long():
    # Round-2 #2: a paragraph longer than MAX_QUOTE_CHARS still yields a usable quote — the longest
    # leading run of whole sentences that fits — not nothing. The span is verbatim and in the text.
    snap = _fixture_snapshot()
    doc = snap.doc("rbi:md:12951")
    para27 = next(p for p in doc.paragraphs if p.para_id == "rbi:md:12951/0012")
    assert len(para27.text) > 400 and not quote_ok(para27.text, doc)  # the whole thing is too long
    span = C._span(para27.text, doc)
    assert span is not None and span in para27.text and quote_ok(span, doc)
    assert span.startswith("27.")


def test_temporal_amendment_pair_restored_on_the_fixture():
    # Round-2 #2 / caveat b: the fixture's AMENDS amendment (para 27, whose old wording is 459
    # chars) yields a before/after pair again, because the before side is taken as a sentence span.
    snap = _fixture_snapshot()
    graph = Graph(snap)
    chunks = _fixture_chunks(snap)
    sites = C._temporal_sites(snap, graph, 4563, chunks)
    amends = [s for s in sites if s[0].startswith("AMENDS")]
    assert amends, "expected at least one AMENDS temporal site on the fixture"
    _ref, before, after = next(s for s in amends if "rbi:md:12951/0012" in s[0])
    assert before[0] == "rbi:md:12951" and before[2] < date(2027, 4, 1)  # old rule, before the date
    assert after[0] == "rbi:nt:13755" and after[2] == date(2027, 4, 1)   # new rule, on the date
    assert len(before[1]) <= 400 and len(after[1]) <= 400


def test_amendment_temporal_pair_exists_and_before_precedes_change(tmp_path):
    # Caveat b, on a snapshot with no WITHDRAWN_BY edge, so the pair can only come from the AMENDS
    # branch: deleting that branch would leave no pair, and dating the "before" on the change date
    # (instead of the day before) would make it cite a superseded paragraph and fail code_precheck.
    runner = vary_runner({"answer_before": "Five units.", "answer_after": "Nine units."})
    cands = from_paragraphs([chunk_of(ASRC)], "in_force_temporal", 2, "claude", snap=ASNAP,
                            graph=AGRAPH, runner=runner, config=CONFIG, cache_dir=tmp_path,
                            run_date=RUN_DATE)
    assert len(cands) == 2  # one before/after pair from the amendment
    asofs = sorted(c.as_of for c in cands)
    assert asofs[0] < AMEND_DATE <= asofs[1]  # the "before" strictly precedes the change date
    for c in cands:
        assert code_precheck(c, ASNAP, AGRAPH) == []


def test_gone_filter_keeps_in_force_partial_amendment_out_of_traps(tmp_path):
    # Caveat a: para 5 is PARTIALLY amended, so it stays IN FORCE, yet it still has an AMENDS
    # successor whose edge is already effective by the paragraph's own "since" date — so
    # _successor_citation returns a citation. The _GONE status filter is the only thing keeping this
    # in-force paragraph out of the traps; without it, it becomes a trap on a rule still in force.
    pid = "rbi:md:6400/0002"
    last = PA_GRAPH.status_on(pid, date.max, None)
    assert last.status == "in_force" and last.since is not None
    assert C._new_rule_citation(PA_SNAP, PA_GRAPH, pid, PA_EDGE, last.since) is not None  # answerable
    runner = fake_runner({"question": "q?", "answer": "a"})
    cands = from_paragraphs([chunk_of(PA_SRC)], "trap", 5, "claude", snap=PA_SNAP, graph=PA_GRAPH,
                            runner=runner, config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert cands == []  # para 5 is in force: the _GONE filter excludes it (remove it and it traps)


def test_multi_hop_pairs_cross_referenced_documents(tmp_path):
    # Round-2: multi_hop pairs two documents actually connected by a REFERS_TO edge and cites both,
    # rather than two unrelated passages.
    runner = fake_runner({"question": "How do the two provisions combine?",
                          "answer": "Classify per the risk norms, which set the provision."})
    cands = from_paragraphs([], "multi_hop", 3, "claude", snap=RSNAP, graph=RGRAPH, runner=runner,
                            config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert len(cands) == 1
    c = cands[0]
    assert {cit.doc_id for cit in c.citations} == {"rbi:md:8100", "rbi:md:8200"}
    assert code_precheck(c, RSNAP, RGRAPH) == []


def test_multi_hop_needs_a_cross_reference(tmp_path):
    # Strengthen: two unrelated documents are not a multi_hop. RDOC_A and RDOC_B are both in force
    # but joined by no cross-reference, so no multi_hop pair may be drawn (the old distinct-document
    # pairing would have paired them).
    runner = fake_runner({"question": "q?", "answer": "a"})
    cands = from_paragraphs([chunk_of(RDOC_A), chunk_of(RDOC_B)], "multi_hop", 3, "claude",
                            snap=RSNAP_NOREF, graph=RGRAPH_NOREF, runner=runner, config=CONFIG,
                            cache_dir=tmp_path, run_date=RUN_DATE)
    assert cands == []


def test_withdrawal_after_cites_the_withdrawing_clause(tmp_path):
    # STRUCTURAL #1 for a withdrawal: the "after" side cites the clause of the withdrawing document
    # that effects the withdrawal (its evidence paragraph), and the "before" side a sampled rule of
    # the withdrawn document — neither is the document's letterhead.
    sites = C._temporal_sites(WSNAP, WGRAPH, 4563, [chunk_of(OLD2)])
    assert len(sites) == 1
    _ref, before, after = sites[0]
    assert before[0] == "rbi:md:300" and "thirty calendar days" in before[1]
    assert after[0] == "rbi:md:400" and "This master direction" in after[1]


def test_default_as_of_is_today(monkeypatch, tmp_path):
    # Round-2: a timeless draft is dated today, not the latest effective date in the snapshot.
    fixed = date(2026, 12, 24)
    monkeypatch.setattr(C, "_today", lambda: fixed)
    snap = _fixture_snapshot()
    graph = Graph(snap)
    chunks = _fixture_chunks(snap)
    runner = vary_runner({"answer": "An answer."})
    cands = from_paragraphs(chunks, "single_fact", 3, "claude", snap=snap, graph=graph,
                            runner=runner, config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert cands and all(c.as_of == fixed for c in cands)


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
    for c in single:  # every citation is a numbered clause, never letterhead/heading/boilerplate
        p = cited_para(c.citations[0], snap)
        assert p is not None and p.kind != "heading" and p.number is not None
        assert not p.text.startswith("RBI/")
        assert not C._is_boilerplate(p)  # never a short-title/commencement clause
        assert code_precheck(c, snap, graph) == []

    tables = run("table_lookup", 5)
    assert tables
    for c in tables:  # Important 7: a table_lookup citation is a table row
        assert cited_para(c.citations[0], snap).kind == "table_row"
        assert code_precheck(c, snap, graph) == []

    # multi_hop needs a REFERS_TO edge; the fixture has none, so it draws nothing here (the
    # mechanism is covered by the REFERS_TO snapshot tests above).
    assert run("multi_hop", 3) == []

    # The fixture's only amended paragraphs are para 26 (whose substituted wording is not held, so
    # no answer) and para 27 (a non-binding "recommended, though not mandatory" statement the rule
    # predicate declines as a trap source), and it has no withdrawn/repealed/superseded document
    # with a held successor — so it draws no trap. Trap coverage by kind is in the synthetic tests
    # (amendment, withdrawal, repeal, supersession) and the corpus dry-run (see task-17-report.md).
    assert run("trap", 5) == []

    temporal = run("in_force_temporal", 5)
    assert len(temporal) >= 2  # at least one before/after pair on a real edge
    # the fixture's AMENDS amendment (para 27 of md:12951) must be among the sites, not only
    # withdrawals (caveat b): at least one pair cites the amending notification nt:13755.
    assert any(cit.doc_id == "rbi:nt:13755" for c in temporal for cit in c.citations)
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


def _reasons(cands, tmp_path):
    runner = fake_runner({"supports": "yes", "answer_correct": "yes", "issue": ""})
    out = precheck(cands, SNAP, GRAPH, backends=("claude", "ollama"), runner=runner,
                   config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    return out[0].provenance["prechecks"]["code"]["reasons"]


def test_precheck_flags_duplicate_id_only(tmp_path):
    # Strengthen: the id-uniqueness check removed. Two drafts share an id but not a question — the
    # id check fires, the question check does not.
    a = single_fact(question="How much reserve under rule A?", id="shared-id")
    b = single_fact(question="How much reserve under rule B?", id="shared-id")
    reasons = _reasons([a, b], tmp_path)
    assert any("id shared-id is not unique" in r for r in reasons), reasons
    assert not any("question is not unique" in r for r in reasons), reasons


def test_precheck_flags_duplicate_question_only(tmp_path):
    # Strengthen: the question-uniqueness check removed. Two drafts share a question but not an id —
    # the question check fires, the id check does not.
    q = "How much reserve must a covered entity keep?"
    a = single_fact(question=q, id="id-a")
    b = single_fact(question=q, id="id-b")
    reasons = _reasons([a, b], tmp_path)
    assert any("question is not unique" in r for r in reasons), reasons
    assert not any("is not unique among candidates" in r and r.startswith("id ") for r in reasons)


def test_trap_dedupes_the_same_source_passage(tmp_path):
    # Strengthen: the trap `seen` dedupe removed. The same amended paragraph, reached through two
    # chunks, must yield only one trap.
    runner = fake_runner({"question": "Does the old reserve still apply?", "answer": "No."})
    cands = from_paragraphs([chunk_of(ASRC), chunk_of(ASRC)], "trap", 5, "claude", snap=ASNAP,
                            graph=AGRAPH, runner=runner, config=CONFIG, cache_dir=tmp_path,
                            run_date=RUN_DATE)
    assert len(cands) == 1


def test_temporal_pair_dropped_when_both_questions_are_identical(tmp_path):
    # Strengthen: the before==after guard removed. If the model returns one question for both
    # sides, the pair would collide on a single id, so the whole site is dropped.
    runner = runner_for(lambda it: {"question_before": "Is the rule the same?",
                                    "question_after": "Is the rule the same?",
                                    "answer_before": "x", "answer_after": "y"})
    cands = from_paragraphs([chunk_of(ASRC)], "in_force_temporal", 2, "claude", snap=ASNAP,
                            graph=AGRAPH, runner=runner, config=CONFIG, cache_dir=tmp_path,
                            run_date=RUN_DATE)
    assert cands == []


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
    seen, prompts = [], []
    passages = [{"doc_id": "rbi:md:200", "para_ids": ["rbi:md:200/0002"],
                 "text": "a passage about reserves"},
                {"doc_id": "rbi:md:200", "para_ids": ["rbi:md:200/0003", "rbi:md:200/0004"],
                 "text": "a passage about processing windows"}]

    def retriever(cand):
        seen.append(cand.question)
        return passages

    answer = fake_runner({"answerable_from_these": "no"})

    def runner(backend, model, prompt):
        prompts.append(prompt)
        return answer(backend, model, prompt)

    out = precheck([ua, single_fact()], SNAP, GRAPH, backends=("claude", "ollama"), runner=runner,
                   config=CONFIG, retriever=retriever, cache_dir=tmp_path, run_date=RUN_DATE)
    pre = out[0].provenance["prechecks"]
    assert seen == [q]  # one search, and both checkers read what it found
    assert sum(all(p["text"] in prompt for p in passages) for prompt in prompts) == 2
    assert pre["model_a"]["answerable_from_these"] == "no"
    assert "supports" not in pre["model_a"]
    # the owner is shown the same passages, so the draft says which they were, and not their text
    assert pre["found"] == [{"doc_id": p["doc_id"], "para_ids": p["para_ids"]} for p in passages]
    assert "found" not in out[1].provenance["prechecks"]


# ------------------------------------------------------------------ writing the candidate file


def test_new_drafts_are_added_to_the_file_as_it_is_now(tmp_path):
    a, b, late = (single_fact(question=f"Question {i} about reserves?", cand_id=f"c-{i}")
                  for i in range(3))
    path = tmp_path / "gold" / "candidates.jsonl"
    assert C.add_candidates([a], path) == 1
    write_candidates([a, late], path)  # another program, while the model was drafting
    assert C.add_candidates([a, b], path) == 1  # the one already there is not added again
    assert read_candidates(path) == [a, late, b]


def test_verdicts_go_only_to_the_drafts_the_models_read(tmp_path):
    a, b, late = (single_fact(question=f"Question {i} about reserves?", cand_id=f"c-{i}")
                  for i in range(3))
    path = tmp_path / "candidates.jsonl"
    write_candidates([a, b], path)
    runner = fake_runner({"supports": "yes", "answer_correct": "yes", "issue": ""})
    read = precheck(read_candidates(path), SNAP, GRAPH, backends=("claude", "ollama"),
                    runner=runner, config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    # meanwhile the owner skipped the first draft, edited the second, and a third was added
    edited = dataclasses.replace(b, answer="Another answer.",
                                 provenance={**b.provenance, "edited": True})
    write_candidates([edited, late, a], path)
    assert C.save_prechecks(read, path) == 1
    held = read_candidates(path)
    assert held[:2] == [edited, late] and held[2].question == a.question
    assert held[2].provenance["prechecks"]["model_b"]["supports"] == "yes"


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
                                   "--items", str(tmp_path / "items.jsonl"),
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
    res = CliRunner().invoke(app, ["gold", "add", "--candidates", str(path),
                                   "--items", str(tmp_path / "items.jsonl")],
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
                                   "--items", str(tmp_path / "items.jsonl"),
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


def test_from_faq_drops_citation_whose_paragraph_not_in_force(tmp_path):
    # Round-2: the FAQ in-force check is load-bearing. The quote is verbatim and on the page, but
    # the paragraph it sits in has been amended away by the drafted as_of — the draft is dropped.
    # The control (a date before the amendment) keeps it, so the check, not the quote, is what cuts.
    html = (FIX / "faq_nbfc.html").read_text(encoding="utf-8")
    quote = "5. Every covered entity shall keep a reserve of five units of capital."

    def retriever(question):
        return [{"doc_id": "rbi:md:6100", "text": quote}]

    def run(as_of, sub):
        # a fresh cache dir per call: the as_of lives in the model's OUTPUT, not the cache key, so
        # the two drafts would otherwise share one cached result.
        runner = fake_runner({"question": "What reserve must a covered entity keep?", "answer": "x",
                              "doc_id": "rbi:md:6100", "quote": quote, "entity": "nbfc",
                              "as_of": as_of})
        return from_faq(html, ASNAP, "claude", retriever=retriever, graph=AGRAPH, runner=runner,
                        config=CONFIG, cache_dir=tmp_path / sub, run_date=RUN_DATE)

    assert run(AMEND_DATE.isoformat(), "gone") == []        # para 5 is superseded by then: dropped
    assert run((AMEND_DATE - timedelta(days=1)).isoformat(), "live")  # the day before: in force


# ------------------------------------------------------------- Round-3 coverage (M6 re-review)


def test_trap_withdrawal_answers_from_the_withdrawing_clause(tmp_path):
    # Round-3 #1/#2: a withdrawn document yields a trap whose source is a substantive rule of the
    # withdrawn document and whose answer is the clause of the withdrawing document that effects the
    # withdrawal (the edge's evidence) — the old rule "no longer applies". Dropping all non-AMENDS
    # traps (the round-2 over-correction) lost exactly this; restoring it is the point of round 3.
    runner = fake_runner({"question": "Must processing still finish within thirty calendar days?",
                          "answer": "No; that circular was withdrawn by the master direction."})
    cands = from_paragraphs([chunk_of(OLD2)], "trap", 1, "claude", snap=WSNAP, graph=WGRAPH,
                            runner=runner, config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert len(cands) == 1
    c = cands[0]
    assert c.trap_source.doc_id == "rbi:md:300" and "thirty calendar days" in c.trap_source.quote
    assert c.citations[0].doc_id == "rbi:md:400"  # the withdrawing clause, not a successor passage
    assert "This master direction" in c.citations[0].quote
    assert code_precheck(c, WSNAP, WGRAPH) == []  # source not in force on as_of, clause in force


# A document (REP_OLD) repealed by a held, in-force direction (REP_NEW).
REP_OLD = build_doc("rbi:nt:500",
                    ["1. A covered entity shall file the prescribed return on a quarterly basis."],
                    date(2022, 1, 1))
REP_NEW = build_doc("rbi:md:600",
                    [("1. This master direction repeals the earlier quarterly-return circular with "
                     "effect from the stated date.")], date(2025, 1, 1))
REPEALS_EDGE = Edge(edge_id=edge_id("REPEALS", "rbi:md:600", "rbi:nt:500", None), type="REPEALS",
                    src="rbi:md:600", dst="rbi:nt:500", effective=EDGE_DATE, observed=EDGE_DATE,
                    audience=None, provenance="explicit",
                    evidence=Evidence("rbi:md:600", "This master direction repeals"),
                    extractor="test", verified=True, review="none")
REPSNAP = Snapshot(docs=[REP_OLD, REP_NEW], edges=[REPEALS_EDGE])
REPGRAPH = Graph(REPSNAP)


def test_trap_repeal_answers_from_the_repealing_clause(tmp_path):
    # Round-3 #1/#2 (repeal shares the withdrawal evidence path): a repealed document's trap answer
    # is the repealing clause.
    if REPGRAPH.status_on("rbi:nt:500", date.max, None).status not in C._GONE:
        pytest.skip("graph does not mark this synthetic repeal target as gone")
    runner = fake_runner({"question": "Is the quarterly return still required?",
                          "answer": "No; that requirement was repealed."})
    cands = from_paragraphs([chunk_of(REP_OLD)], "trap", 1, "claude", snap=REPSNAP, graph=REPGRAPH,
                            runner=runner, config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert len(cands) == 1
    assert cands[0].citations[0].doc_id == "rbi:md:600"
    assert "repeals" in cands[0].citations[0].quote
    assert code_precheck(cands[0], REPSNAP, REPGRAPH) == []


# A single document whose paragraph 4 cites its own paragraph 7 (an intra-document REFERS_TO).
IDOC = build_doc("rbi:md:8300",
                 ["1. Short title and commencement of these directions.",
                  ("4. A covered entity shall classify an exposure as specified in paragraph 7 of "
                  "these directions."),
                  ("7. The standard-asset provision under these directions shall be point four "
                  "percent.")], date(2025, 1, 1))
IREF = Edge(edge_id=edge_id("REFERS_TO", "rbi:md:8300/0002", "rbi:md:8300/0003", None),
            type="REFERS_TO", src="rbi:md:8300/0002", dst="rbi:md:8300/0003",
            effective=date(2025, 1, 1), observed=date(2025, 1, 1), audience=None,
            provenance="explicit", evidence=Evidence("rbi:md:8300", "paragraph 7"),
            extractor="test", verified=True, review="none")
ISNAP = Snapshot(docs=[IDOC], edges=[IREF])
IGRAPH = Graph(ISNAP)


def test_multi_hop_pairs_within_one_document(tmp_path):
    # Round-3 #2: nothing requires a cross-DOCUMENT reference — two distinct paragraphs of the SAME
    # document joined by a REFERS_TO edge make a multi_hop pair. (Fail-first: re-adding the old
    # ``sdoc == ddoc`` skip to _reference_pairs drops this pair, so multi_hop returns [].)
    runner = fake_runner({"question": "How do paragraphs 4 and 7 combine?",
                          "answer": "Classify per paragraph 7, which sets the provision at 0.4%."})
    cands = from_paragraphs([], "multi_hop", 3, "claude", snap=ISNAP, graph=IGRAPH, runner=runner,
                            config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert len(cands) == 1
    c = cands[0]
    assert {cit.doc_id for cit in c.citations} == {"rbi:md:8300"}  # both sides in one document
    assert len(c.citations) == 2 and c.citations[0].quote != c.citations[1].quote
    assert code_precheck(c, ISNAP, IGRAPH) == []


def _ref_snapshot(specs, edge_pairs, doc_id="rbi:md:8400"):
    """A one-document snapshot for multi_hop hop tests. ``specs`` is a list of ``(text, kind)``;
    ``edge_pairs`` a list of ``(src_ordinal, dst_ordinal)`` 1-based REFERS_TO edges."""
    import dataclasses
    base = build_doc(doc_id, [t for t, _ in specs], date(2025, 1, 1))
    paras = [dataclasses.replace(p, kind=k) for p, (_t, k) in zip(base.paragraphs, specs)]
    doc = dataclasses.replace(base, paragraphs=paras)

    def ref(s, d):
        src, dst = f"{doc_id}/{s:04d}", f"{doc_id}/{d:04d}"
        return Edge(edge_id=edge_id("REFERS_TO", src, dst, None), type="REFERS_TO", src=src,
                    dst=dst, effective=date(2025, 1, 1), observed=date(2025, 1, 1), audience=None,
                    provenance="explicit", evidence=Evidence(doc_id, "paragraph"),
                    extractor="test", verified=True, review="none")
    snap = Snapshot(docs=[doc], edges=[ref(s, d) for s, d in edge_pairs])
    return snap, Graph(snap)


_GOOD_A = "1. A covered entity shall classify an exposure as specified in paragraph 6 of these rules."
_GOOD_B = "6. A covered entity classifies an exposure using the standardised risk weights."


def test_multi_hop_rejects_heading_and_lead_in_hops(tmp_path):
    # Round-3 re-review #2: a reference whose hop is a bare heading ("2. Escrow Accounts") or a
    # lead-in ending in a colon is not a usable multi_hop pair, on EITHER side. Only the pair whose
    # both hops are substantive survives. (Fail-first on 92bc91a kept this green already; it stays.)
    snap, graph = _ref_snapshot(
        [(_GOOD_A, "text"), ("2. Escrow Accounts", "heading"),
         ("3. A covered entity may undertake the following activities:", "text"),
         (_GOOD_B, "text")],
        [(1, 2), (1, 3), (4, 1)])  # heading target, colon target, then a good pair
    runner = fake_runner({"question": "How do the two provisions combine?",
                          "answer": "Classify the exposure using the standardised risk weights."})
    cands = from_paragraphs([], "multi_hop", 5, "claude", snap=snap, graph=graph, runner=runner,
                            config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert len(cands) == 1  # only the substantive-substantive pair
    quotes = [cit.quote for c in cands for cit in c.citations]
    assert not any(q.rstrip().endswith(":") for q in quotes)      # no colon lead-in hop
    assert not any("Escrow Accounts" in q for q in quotes)        # no heading hop
    assert code_precheck(cands[0], snap, graph) == []


def test_multi_hop_rejects_a_numbered_title_hop(tmp_path):
    # Round-3 re-review #2 follow-up (a): a numbered TITLE stored with kind "text" (no sentence-end
    # punctuation) is not a citable hop. (Fail-first on 92bc91a: the old check only looked at
    # headings and colons, so this title passed and a pair was drawn.)
    snap, graph = _ref_snapshot(
        [(_GOOD_A, "text"),
         ("2. Due diligence requirements with respect to service providers", "text"),  # a title
         (_GOOD_B, "text")],
        [(1, 2), (3, 1)])  # title target (reject), then a good pair
    runner = fake_runner({"question": "q?", "answer": "a"})
    cands = from_paragraphs([], "multi_hop", 5, "claude", snap=snap, graph=graph, runner=runner,
                            config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert len(cands) == 1
    assert not any("Due diligence requirements" in cit.quote for c in cands for cit in c.citations)


def test_multi_hop_rejects_a_comma_lead_in_hop(tmp_path):
    # Round-3 re-review #2 follow-up (b): a hop ending in a COMMA is a lead-in, not a citable hop.
    # (Fail-first on 92bc91a: a comma ending was not caught.)
    snap, graph = _ref_snapshot(
        [(_GOOD_A, "text"),
         ("2. In these rules, unless the context otherwise requires,", "text"),  # comma lead-in
         (_GOOD_B, "text")],
        [(1, 2), (3, 1)])  # comma target (reject), then a good pair
    runner = fake_runner({"question": "q?", "answer": "a"})
    cands = from_paragraphs([], "multi_hop", 5, "claude", snap=snap, graph=graph, runner=runner,
                            config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert len(cands) == 1
    assert not any(cit.quote.rstrip().endswith(",") for c in cands for cit in c.citations)


def test_multi_hop_rejects_a_bad_source_hop(tmp_path):
    # Round-3 re-review #2 follow-up (c): the predicate guards the SOURCE hop too, not only the
    # target. The only edge points FROM a comma lead-in TO a good rule; it must be dropped. (Fail-
    # first on 92bc91a: a comma source was not caught; and removing the source-side check in
    # _reference_pairs leaves this green while the intent is "either side".)
    snap, graph = _ref_snapshot(
        [("1. In these rules, unless the context otherwise requires,", "text"),  # bad SOURCE
         (_GOOD_B, "text")],
        [(1, 2)])  # comma source -> good target
    runner = fake_runner({"question": "q?", "answer": "a"})
    cands = from_paragraphs([], "multi_hop", 5, "claude", snap=snap, graph=graph, runner=runner,
                            config=CONFIG, cache_dir=tmp_path, run_date=RUN_DATE)
    assert cands == []  # the bad source hop drops the only pair


# One amendment plus many withdrawals that all share a single withdrawing clause.
WMANY_NEW = build_doc("rbi:md:9000",
                      [("1. This master direction withdraws the circulars listed in the annex with "
                       "immediate effect.")], date(2025, 1, 1))
WMANY_OLDS = [build_doc(f"rbi:nt:95{i:02d}",
                        [(f"1. A covered entity shall observe prudential requirement {i} at all "
                         f"times.")], date(2023, 1, 1)) for i in range(8)]
WMANY_EDGES = [Edge(edge_id=edge_id("WITHDRAWN_BY", "rbi:md:9000", o.doc_id, None),
                    type="WITHDRAWN_BY", src="rbi:md:9000", dst=o.doc_id, effective=EDGE_DATE,
                    observed=EDGE_DATE, audience=None, provenance="explicit",
                    evidence=Evidence("rbi:md:9000", "This master direction withdraws the "
                                      "circulars listed in the annex"),
                    extractor="test", verified=True, review="none") for o in WMANY_OLDS]
TSNAP = Snapshot(docs=[ASRC, ANEW, WMANY_NEW, *WMANY_OLDS], edges=[AMENDS_EDGE, *WMANY_EDGES])
TGRAPH = Graph(TSNAP, effects={AMENDS_EDGE.edge_id: {"rbi:md:6100/0002": "replaced"}})


def test_temporal_orders_amendments_first_then_appends_withdrawal_overflow(tmp_path):
    # Round-3 re-review #1: amendment sites are drawn FIRST (so an --n cut-off never drops the few
    # amendments), then the withdrawal sites follow with the overflow of a repeated "after" clause
    # APPENDED, not dropped — so the quota (and Task 18's larger draw) can fill. The fixture has one
    # amendment plus EIGHT withdrawals that share a single withdrawing clause (> the cap of 3).
    # (Fail-first: ordering withdrawals first makes the amendment-first assertion red; dropping the
    # overflow instead of appending it makes the no-drop assertion red.)
    chunks = [chunk_of(ASRC)] + [chunk_of(o) for o in WMANY_OLDS]
    sites = C._temporal_sites(TSNAP, TGRAPH, 4563, chunks)
    refs = [s[0] for s in sites]
    amends = [r for r in refs if r.startswith("AMENDS")]
    withdrawn = [r for r in refs if r.startswith("WITHDRAWN")]
    assert amends, "the amendment site must be present"
    assert refs[:len(amends)] == amends, "amendment sites must come first"
    assert len(withdrawn) == len(WMANY_OLDS), "every withdrawal site is kept (overflow appended)"
    assert len(withdrawn) > C._WITHDRAWAL_CLAUSE_CAP, "the overflow beyond the cap is not dropped"
    # the amendment pair is still drawn (cites nt:6200), and so are more than the cap of withdrawals
    runner = vary_runner({"answer_before": "x", "answer_after": "y"})
    cands = from_paragraphs(chunks, "in_force_temporal", len(sites), "claude", snap=TSNAP,
                            graph=TGRAPH, runner=runner, config=CONFIG, cache_dir=tmp_path,
                            run_date=RUN_DATE)
    assert any(cit.doc_id == "rbi:nt:6200" for c in cands for cit in c.citations)
    assert len(cands) == 2 * len(sites)  # a before/after pair per site; none dropped


# A withdrawn document whose first paragraph is a lead-in; the substantive rule follows.
LEAD_OLD = build_doc("rbi:md:9100",
                     ["1. Following the Board's periodic review, the committee resolved that:",
                      "2. A covered entity shall submit the statement within fifteen days."],
                     date(2023, 1, 1))
LEAD_NEW = build_doc("rbi:md:9200",
                     [("1. This master direction supersedes the earlier review circular from the "
                      "stated date.")], date(2025, 1, 1))
LEAD_WD = Edge(edge_id=edge_id("WITHDRAWN_BY", "rbi:md:9200", "rbi:md:9100", None),
               type="WITHDRAWN_BY", src="rbi:md:9200", dst="rbi:md:9100", effective=EDGE_DATE,
               observed=EDGE_DATE, audience=None, provenance="explicit",
               evidence=Evidence("rbi:md:9200", "This master direction"), extractor="test",
               verified=True, review="none")
LSNAP = Snapshot(docs=[LEAD_OLD, LEAD_NEW], edges=[LEAD_WD])
LGRAPH = Graph(LSNAP)


def test_withdrawal_before_skips_a_lead_in_for_a_substantive_rule():
    # Round-3 #4: the withdrawal "before" citation must be a substantive rule, not a lead-in /
    # fragment / address list. Para 1 ("…the committee resolved that:") is a colon lead-in; the
    # before side must take para 2 instead. (Fail-first: the old _is_substantive-only test picks
    # para 1.)
    sites = C._temporal_sites(LSNAP, LGRAPH, 4563, [chunk_of(LEAD_OLD)])
    assert len(sites) == 1
    _ref, before, _after = sites[0]
    assert "fifteen days" in before[1] and "committee resolved" not in before[1]


def test_new_rule_citation_none_for_a_deletion():
    # Round-3 #5: a deletion ("(1) Para 3 shall be deleted.") has no substituted wording, so no new
    # rule is cited — even though the amending document holds its own clause numbered 3. (Fail-first:
    # without the deletion gate the unrelated "3. A regulated entity shall report…" is mis-cited.)
    src = build_doc("rbi:md:9300",
                    ["1. Short title and commencement of these directions.",
                     "3. A covered entity shall maintain the old register in the prescribed form."],
                    date(2026, 1, 1))
    amd = build_doc("rbi:nt:9400",
                    ["1. These Amendment Directions are issued under the Act.",
                     "(1) Para 3 shall be deleted.",
                     "3. A regulated entity shall report incidents to the Reserve Bank promptly."],
                    AMEND_DATE)
    edge = amends_edge("rbi:nt:9400", "rbi:md:9300/0002", "(1) Para 3 shall be deleted.", AMEND_DATE)
    snap = Snapshot(docs=[src, amd], edges=[edge])
    graph = Graph(snap, effects={edge.edge_id: {"rbi:md:9300/0002": "replaced"}})
    assert C._new_rule_citation(snap, graph, "rbi:md:9300/0002", edge, AMEND_DATE) is None


def test_sentence_ends_skips_abbreviations_and_initials():
    # Round-3 #6: "viz.", "e.g." and single initials ("A.", "B.") are not sentence ends, so a span
    # does not stop mid-sentence at them. (Fail-first: the plain "." boundary splits at each.)
    text = ("A covered entity shall hold instruments, viz. bonds and debentures. "
            "It shall value them, e.g. daily, as A. B. Rao directs. The rule ends here.")
    ends = C._sentence_ends(text)
    tails = [text[:e].rstrip() for e in ends]
    assert all(not t.endswith(("viz.", "e.g.", "A.", "B.")) for t in tails)
    assert any(t.endswith("debentures.") for t in tails)  # a real boundary is still found
    assert any(t.endswith("directs.") for t in tails)     # not cut at the "A. B." initials


def test_span_does_not_cut_a_long_sentence_at_viz():
    # Round-3 #6 (integration): a single sentence longer than MAX_QUOTE_CHARS containing "viz."
    # must not be truncated at "viz." to a lead-in. (Fail-first: the old boundary returned the
    # text up to "viz." as the span.)
    enum = ", ".join(f"approved instrument category number {i}" for i in range(1, 30))
    text = (f"5. A covered entity shall hold several eligible instruments, viz. {enum}, "
            f"and shall value each of them at the close of every business day.")
    assert len(text) > 400
    doc = build_doc("rbi:md:9600", [text], date(2025, 1, 1))
    span = C._span(text, doc)
    assert span is None or "viz." not in span  # never a span ending at "viz."


def test_quote_is_rule_accepts_rules_and_rejects_lead_ins():
    # Round-3 #1/#4/#7: the shared quote-level predicate.
    assert C._quote_is_rule("A covered entity shall maintain a reserve of nine units of capital.")
    assert C._quote_is_rule('"public deposit" means an amount accepted from the public.')
    assert C._quote_is_rule("A covered entity may hold the surplus in any approved instrument.")
    # a lead-in to an enumeration (para 92), a fragment, an address-list item, an amendment
    # instruction, and a date with the month "May" — none is a self-contained rule.
    assert not C._quote_is_rule("An SPD shall compute the charge as per the following method.")
    assert not C._quote_is_rule("2. Following the Board's periodic review, the committee resolved that")
    assert not C._quote_is_rule("i. All Commercial Banks,")
    assert not C._quote_is_rule("In paragraph 3, for clause (d) the words shall be substituted.")
    assert not C._quote_is_rule("The circular dated May 7, 2015 was issued by the Reserve Bank.")
