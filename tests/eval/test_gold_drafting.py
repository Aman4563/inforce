"""Drafting gold questions from the list of chosen passages. Every model here is a fake one."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from gold_fixtures import CONFIG, GOOD, GRAPH, HARBOUR, LIST, OLD, REPLACED, SNAP, TODAY, doc
from typer.testing import CliRunner

from inforce import llm
from inforce.cli import app
from inforce.eval import candidates as C
from inforce.eval import drafting as G
from inforce.eval import gold
from inforce.eval.candidates import read_candidates
from inforce.eval.files import read_records, session, write_records
from inforce.graph.status import Graph
from inforce.store import Snapshot, read_snapshot, write_graph, write_snapshot

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def listed(tmp_path):
    """Writes a list of sources and returns its path; keyword arguments replace a type's entries."""
    def write(**changed) -> Path:
        path = tmp_path / "sources.json"
        path.write_text(json.dumps({**LIST, **changed}), encoding="utf-8")
        return path

    return write


@pytest.fixture
def sources(listed) -> dict[str, G.Source]:
    return {s.type: s for s in G.load(SNAP, GRAPH, listed())}


def entry(type: str, **changed) -> dict:
    return {type: [{k: v for k, v in {**LIST[type][0], **changed}.items() if v is not None}]}


# ------------------------------------------------------------------ figures


@pytest.mark.parametrize(("text", "meant"), [
    ("at least eighteen months", {18}),
    ("Rs.1,00,000 or ₹ 1 lakh", {100000}),
    ("₹2.5 lakh & ≤ ₹5 crore", {250000, 50000000}),
    ("twenty-five per cent and 0.40 per cent", {25, 0.4}),
    ("one hundred and eighty days", {180}),
    ("hundred per cent", {100}),
    ("twelve and half per cent, one and a half times", {12.5, 1.5}),
    ("one month, one of them, no one, one or more", {1}),
    ("2tenure of 24 months", {2, 24}),
    ("within 48hours", {48}),
    ("no figure here, not even a second or a tenth", set()),
])
def test_figures_are_read_in_digits_and_in_words(text, meant):
    assert G.values(text) == meant


def test_a_figure_from_a_table_that_gives_its_unit_in_the_heading_is_read():
    assert G._unread("₹5 crore", "NOF (₹ crore) | 5") == []
    assert G._unread("5", "NOF of ₹5 crore") == []
    assert G._unread("₹5 crore", "₹5 lakh") == ["5"]
    assert G._unread("within 45 days", "within 30 days") == ["45"]


# ------------------------------------------------------------------ the list


def test_every_type_is_built_with_its_surroundings(sources):
    assert set(sources) == set(G.TYPES)
    fact = sources["single_fact"]
    assert fact.given["who"] == "ferry operator (ferry company)"
    assert fact.given["document"] == "Harbour Directions, 2024"  # without its "updated" note
    assert fact.citations[0].quote == HARBOUR.paragraphs[0].text
    table = sources["table_lookup"]
    assert table.given["row"] == {"Length of the boat": "Above 10 m and up to 15 m",
                                  "Deposit (₹)": "4,000", "Notice (days)": "30"}
    assert table.given["asked"] == "Deposit (₹)"
    assert (table.cell, table.row) == ("4,000", (10.0, 15.0))
    dated = sources["in_force_temporal"]
    assert (dated.given["date"], dated.as_of) == ("3 May 2015", date(2015, 5, 3))
    trap = sources["trap"]
    assert trap.trap_source.doc_id == "rbi:nt:100"
    assert trap.given["old_passage"].endswith("Rs. 300.")
    assert len(sources["multi_hop"].given["passages"]) == 2
    assert sources["unanswerable"].citations == ()


def test_an_exception_that_stands_elsewhere_is_given_and_cited(listed):
    # the rule about the passenger list, limited by what paragraph 8 says of a boat owner
    path = listed(**entry("single_fact", also=["md:200/0012"]))
    s = next(s for s in G.load(SNAP, GRAPH, path) if s.type == "single_fact")
    assert [c.quote for c in s.citations] == [HARBOUR.paragraphs[i].text for i in (0, 11)]
    assert s.given["limits"] == ["8. A boat owner shall keep the mooring tidy."]
    assert "mooring tidy" in s.shown  # so the answer may take its words and figures from there
    assert s.ref == "single_fact md:200/0001 also md:200/0012"
    plain = next(s for s in G.load(SNAP, GRAPH, listed()) if s.type == "single_fact")
    assert plain.ref == "single_fact md:200/0001" and "limits" not in plain.given
    with pytest.raises(G.BadSources, match="nt:100/0002 was not in force on 2026-06-01"):
        G.load(SNAP, GRAPH, listed(**entry("single_fact", also=["nt:100/0002"])))


def test_an_exception_that_the_question_leaves_out_is_shown_and_not_cited(listed):
    path = listed(**entry("single_fact", beside=["md:200/0012"]))
    s = next(s for s in G.load(SNAP, GRAPH, path) if s.type == "single_fact")
    assert [c.quote for c in s.citations] == [HARBOUR.paragraphs[0].text]
    assert s.given["limits"] == ["8. A boat owner shall keep the mooring tidy."]  # to word it by
    assert "mooring tidy" not in s.shown  # the answer does not rest on it
    assert s.ref == "single_fact md:200/0001 beside md:200/0012"
    q, a = GOOD["single_fact"]
    (d,) = G.answered([s], [{"id": s.id, "question": q, "answer": a}], "m", SNAP, GRAPH)
    assert d.problems == () and d.candidate.provenance["beside"] == ["rbi:md:200/0012"]
    plain = next(s for s in G.load(SNAP, GRAPH, listed()) if s.type == "single_fact")
    (d,) = G.answered([plain], [{"id": plain.id, "question": q, "answer": a}], "m", SNAP, GRAPH)
    assert "beside" not in d.candidate.provenance
    for ref, said in (("nt:100/0002", "was not in force"), ("md:200/0099", "is not held")):
        with pytest.raises(G.BadSources, match=said):
            G.load(SNAP, GRAPH, listed(**entry("single_fact", beside=[ref])))


def test_the_whole_rule_is_given_and_figures_are_still_read_off_the_passage_alone(sources):
    table = sources["table_lookup"]
    assert table.given["before"] == ["2. The deposit for a mooring shall be as follows:",
                                     "Up to 10 m | 2,000 | 15"]
    assert "2,000" not in table.shown and "4,000" in table.shown


def test_part_of_a_long_paragraph_can_be_quoted(listed):
    path = listed(**entry("single_fact", rule=["md:200/0001[0:35]"]))
    quote = next(s for s in G.load(SNAP, GRAPH, path) if s.type == "single_fact").citations[0].quote
    assert quote == "1. A ferry operator shall keep the "


@pytest.mark.parametrize(("changed", "said"), [
    (entry("single_fact", rule=["md:200/0099"]), "single_fact 1: rbi:md:200/0099 is not held"),
    (entry("single_fact", rule=["md:999/0001"]), "rbi:md:999/0001 is not held"),
    (entry("single_fact", rule=["md:200"]), "'md:200' is not a paragraph id"),
    (entry("single_fact", rule=["md:200/0011"]), "its text stands in two places"),
    (entry("single_fact", rule=["nt:100/0002"]), "nt:100/0002 was not in force on 2026-06-01"),
    (entry("in_force_temporal", on="2025-05-03"), "was not in force on 2025-05-03"),
    (entry("table_lookup", rule=["md:200/0003"]), "the row has no header row"),
    (entry("multi_hop", rule=["md:200/0006"]), "two passages are needed"),
    (entry("trap", on="2015-05-03", rule=["nt:100/0002"]), "nt:100/0001 was still in force"),
    (entry("trap", rule=["md:200/0012"]), "the new rule has no figure that the old one lacks"),
    (entry("unanswerable", law="Lighthouse Act, 1927"), "does not name the Lighthouse Act, 1927"),
    ({"single_fact": LIST["single_fact"] * 2}, "single_fact md:200/0001 is listed twice"),
])
def test_a_wrong_entry_stops_the_run_and_is_named(listed, changed, said):
    with pytest.raises(G.BadSources, match=re.escape(said)):
        G.load(SNAP, GRAPH, listed(**changed))


def test_all_wrong_entries_are_named_at_once(listed):
    path = listed(**entry("single_fact", rule=["md:200/0099"]), **entry("trap", old="nt:9/0001"))
    with pytest.raises(G.BadSources) as e:
        G.load(SNAP, GRAPH, path)
    assert "single_fact 1" in str(e.value)
    assert "trap 1" in str(e.value)


def test_a_third_more_than_the_quota_is_drafted_in_the_order_of_the_list(sources):
    many = [replace(s, ref=f"{t} {n}") for n in range(30) for t, s in sources.items()]
    picked = G.first(many)
    assert [s.type for s in picked] == [t for t in G.TYPES for _ in range(gold.QUOTAS[t] * 4 // 3)]
    assert len(picked) == 80
    for t in G.TYPES:
        mine = [s.ref for s in picked if s.type == t]
        assert mine == [f"{t} {n}" for n in range(len(mine))]
    assert [s.ref for s in G.first(many, 1)] == [f"{t} 0" for t in G.TYPES]


def test_the_list_in_the_repository_is_long_enough_and_uses_each_passage_once():
    listed = json.loads(G.SOURCES_PATH.read_text(encoding="utf-8"))
    entries = [e for t in G.TYPES for e in listed[t][: G.DRAFTS[t]]]
    assert len(entries) == sum(G.DRAFTS.values())
    used = [r.split("[")[0] for e in entries for r in (*e.get("rule", ()), e.get("near"), e.get("old")) if r]
    assert sorted(used) == sorted(set(used))
    assert len({r.split("/")[0] for r in used}) >= 45  # documents, the replaced ones included


# ------------------------------------------------------------------ the check in code


@pytest.mark.parametrize("type", G.TYPES)
def test_a_sound_draft_has_no_problem(sources, type):
    question, answer = GOOD[type]
    assert G.problems(sources[type], question, answer or G.outside("Act")) == []


@pytest.mark.parametrize(("type", "question", "answer", "said"), [
    ("single_fact", "", None, "no question"),
    ("single_fact", None, " ", "no answer"),
    ("single_fact", "Tell me how long a ferry operator keeps a passenger list.", None,
     "not one question"),
    ("single_fact", "How long does a ferry operator keep it? And why?", None, "not one question"),
    ("single_fact", "How long, ferry operator?", None, "the question has 4 words"),
    ("single_fact", "Must a ferry operator keep its passenger lists for at least a year?", None,
     "yes or no"),
    ("single_fact", "Under this paragraph, how long must a ferry operator keep a list?", None,
     "leans on the passage: 'this paragraph'"),
    ("single_fact", "What does the passage say a ferry operator must keep, and how long?", None,
     "leans on the passage: 'the passage'"),
    ("single_fact", "For how long must the passenger list of a sailing be kept?", None,
     "does not name the ferry operator"),
    ("single_fact", None, "At least 24 months.", "a figure that is not shown: 24"),
    ("single_fact", None, "Eighteen months, unless weather conditions prevented departure.",
     "most of the answer's words are not in the passage"),
    ("single_fact", None, "At least 18 months, as stated above.", "the answer leans on"),
    ("single_fact", "Which passenger lists must a ferry operator keep for 18 months?", None,
     "holds its own answer"),
    ("table_lookup", None, "₹2,000.", "does not give '4,000'"),
    ("table_lookup", "What deposit is due for mooring a boat of medium length?", None,
     "does not say which row it is about: it lacks 10, 15"),
    ("multi_hop", None, "A ferry every six months.", "does not use both passages"),
    ("in_force_temporal", "Above how many passengers did a ferry need a second crew member?", None,
     "does not name 3 May 2015"),
    ("in_force_temporal", None, "A second crew member.", "gives no figure of the rule"),
    ("trap", None, "₹300.", "gives the old figure"),
    ("trap", None, "A fee for the renewal.", "lacks the figure that changed"),
    ("trap", "Why is the fee for the renewal of a mooring permit Rs. 300?", None,
     "the question holds the old figure"),
    ("trap", "Why is the fee for the renewal of a mooring permit ₹500?", None,
     "holds its own answer"),
    ("unanswerable", "Is there a fine for running a ferry without insurance?", None, "yes or no"),
])
def test_a_faulty_draft_is_caught(sources, type, question, answer, said):
    good_question, good_answer = GOOD[type]
    found = G.problems(sources[type], good_question if question is None else question,
                       good_answer or "An answer." if answer is None else answer)
    assert any(said in p for p in found), found


@pytest.mark.parametrize("named", [
    "under the Harbour Directions, 2024", "under paragraph 14", "under RBI/2025-26/339",
    "under the circular dated July 1, 2013",
])
def test_the_question_does_not_say_where_the_rule_stands(sources, named):
    question = f"For how long must a ferry operator keep the passenger list {named}?"
    found = G.problems(sources["single_fact"], question, GOOD["single_fact"][1])
    assert len(found) == 1 and "where the rule stands" in found[0]


def test_a_draft_uses_its_own_words(sources):
    def wrong(type: str, question: str, answer: str) -> list[str]:
        s = sources[type]
        d, = G.answered([s], [{"id": s.id, "question": question, "answer": answer}], "one", SNAP, GRAPH)
        return [p for p in d.problems if "words in a row" in p]

    question, answer = GOOD["single_fact"]
    seven = "keep the passenger list of a sailing"  # seven of the passage's words in a row are fine
    assert wrong("single_fact", f"How long must a ferry operator {seven}?", answer) == []
    said, = wrong("single_fact", question, "It shall keep the passenger list of a sailing for 18 months.")
    assert "the answer has 8 words in a row" in said
    assert "'shall keep the passenger list of a sailing'" in said
    # "ferry operator" and "keep" do not follow each other in the passage
    assert wrong("single_fact", "How long must the ferry operator keep the passenger list of a sailing?",
                 answer) == []
    old = "What fee for the renewal of a mooring permit shall be paid by a boat owner?"
    said, = wrong("trap", old, "₹500.")
    assert "the question has 8 words in a row" in said


def test_the_answer_to_an_unanswerable_question_can_name_a_law_of_seven_words(listed):
    law = "Inland Vessels (Insurance and Safety) Act, 2003"  # eight with the "the" before it
    page = doc("rbi:md:200", [p.cells or p.text.replace("Inland Vessels Insurance Act, 2003", law)
                              for p in HARBOUR.paragraphs], TODAY, "Harbour Directions, 2026")
    snap = Snapshot(docs=[page])
    s, = G.load(snap, Graph(snap), listed(
        **{**{t: [] for t in G.TYPES}, **entry("unanswerable", law=law)}))
    d, = G.answered([s], [{"id": s.id, "question": GOOD["unanswerable"][0]}], "one", snap, Graph(snap))
    assert d.problems == () and law in d.candidate.answer


def test_a_law_whose_name_is_too_long_to_be_published_is_not_listed(listed):
    law = "Inland Vessels (Insurance, Safety and Crew) Act, 2003"
    page = doc("rbi:md:200", [f"6. Every ferry shall be insured as the {law} requires."], TODAY, "Harbour")
    snap = Snapshot(docs=[page])
    with pytest.raises(G.BadSources, match="unanswerable 1: .* cannot be named"):
        G.load(snap, Graph(snap), listed(**{
            **{t: [] for t in G.TYPES}, **entry("unanswerable", near="md:200/0001", law=law)}))


@pytest.mark.parametrize("written", ["On 3 May 2015,", "On May 3, 2015,", "On the 3rd of May 2015,",
                                     "As of 2015-05-03,"])
def test_the_date_may_be_written_in_any_usual_way(sources, written):
    question = f"{written} above how many passengers did a ferry need a second crew member?"
    assert G.problems(sources["in_force_temporal"], question, "Above twenty passengers.") == []


def test_the_name_may_be_in_the_plural_or_the_other_one(sources):
    for name in ("ferry operators", "a ferry company", "ferry companies", "the Ferry-Operator"):
        question = f"For how long must {name} keep the passenger list of a sailing?"
        assert G.problems(sources["single_fact"], question, "At least 18 months.") == []


def test_what_an_answer_must_hold_can_be_named_in_the_list(sources):
    s = replace(sources["multi_hop"], needs=("six months", "water taxi"))
    question, answer = GOOD["multi_hop"]
    assert G.problems(s, question, answer) == []
    assert "the answer lacks 'water taxi'" in G.problems(s, question, "A ferry every six months.")


def test_columns_that_differ_in_a_date_alone_are_told_apart(listed):
    table = doc("rbi:md:300", [
        "1. The fee of a harbour shall rise as follows:",
        ["Kind of harbour", "By March 31, 2025", "By March 31, 2027"],
        ["River harbour", "₹7 lakh", "₹10 lakh"],
    ], date(2024, 1, 1), "Fees")
    snap = Snapshot(docs=[HARBOUR, OLD, table], edges=[REPLACED])
    path = listed(**entry("table_lookup", rule=["md:300/0003"], who="river harbour"))
    s = next(s for s in G.load(snap, Graph(snap), path) if s.type == "table_lookup")
    assert s.row == (2025.0,)
    found = G.problems(s, "What fee does a river harbour have to pay?", "₹7 lakh.")
    assert any("which row" in p for p in found)


# ------------------------------------------------------------------ drafting


class Model:
    """A fake local model. It answers each source with the sound draft unless told otherwise."""

    def __init__(self, say: dict[str, tuple] | None = None):
        self.say = {**GOOD, **(say or {})}
        self.asked: list[tuple[str, dict]] = []  # the prompt, and the source it holds

    def __call__(self, backend, model, prompt):
        given = json.loads(re.search(r"<<<ITEMS \w+>>>\n(.*?)\n<<<END", prompt, re.DOTALL)[1])[0]
        self.asked.append((prompt, given))
        type = next(t for t in G.TYPES if LIST[t][0]["about"] == given["topic"])
        question, answer = self.say[type]
        out = {"question": question} | ({"answer": answer} if answer is not None else {})
        return json.dumps({"response": json.dumps(out), "model": model, "prompt_eval_count": 9,
                           "eval_count": 9, "done_reason": "stop"})


def run(sources, model, tmp_path, backend="ollama", **more):
    return G.draft(sources.values(), backend, SNAP, GRAPH, runner=model, config=CONFIG,
                   cache_dir=tmp_path / "llm", run_date="2026-06-01", **more)


def test_a_draft_becomes_a_candidate_the_owner_can_check(sources, tmp_path):
    drafts = {d.source.type: d for d in run(sources, Model(), tmp_path)}
    assert {t: d.problems for t, d in drafts.items()} == dict.fromkeys(G.TYPES, ())
    trap = drafts["trap"].candidate
    assert (trap.question, trap.answer, trap.type) == (*GOOD["trap"], "trap")
    assert trap.citations[0].quote == HARBOUR.paragraphs[7].text
    assert trap.trap_source.quote == OLD.paragraphs[0].text
    assert trap.provenance["generator"] == {"backend": "ollama", "model": "one:3b",
                                            "cli_version": None, "date": "2026-06-01"}
    assert trap.provenance["source_ref"].startswith("trap nt:100/0001 > md:200/0008 | topic given")
    assert drafts["in_force_temporal"].candidate.as_of == date(2015, 5, 3)
    assert drafts["single_fact"].candidate.as_of == TODAY
    outside = drafts["unanswerable"].candidate
    assert outside.answer == ("The documents held do not answer this. They point to a text that is "
                              "not among them: Inland Vessels Insurance Act, 2003.")
    assert outside.citations == []


def test_the_model_gets_one_source_and_the_rules_of_its_type(sources, tmp_path):
    model = Model()
    run(sources, model, tmp_path)
    assert len(model.asked) == len(sources)
    trap = next(p for p, given in model.asked if "old_passage" in given)
    assert "Ask what the rule is today" in trap
    assert "`row` is one row of a table" not in trap
    assert "nt:100" not in trap  # no id, which a model would copy into its question


def test_each_draft_is_handed_over_at_once_and_a_stopped_run_goes_on(sources, tmp_path):
    seen: list[str] = []

    class Killed(BaseException):
        pass

    def stop_after_two(d):
        seen.append(d.source.ref)
        if len(seen) == 2:
            raise Killed

    with pytest.raises(Killed):
        run(sources, Model(), tmp_path, on_draft=stop_after_two)
    later = Model()
    assert len(run(sources, later, tmp_path)) == len(sources)
    assert len(later.asked) == len(sources) - 2


def test_an_answer_that_is_no_draft_is_reported_not_raised(sources, tmp_path):
    drafts = run(sources, Model({"trap": ("What is the fee for a mooring permit?", None)}), tmp_path)
    trap = next(d for d in drafts if d.source.type == "trap")
    assert (trap.candidate, trap.problems) == (None, ("no answer",))
    broken = run(sources, lambda *_: json.dumps({"response": "{", "model": "m"}), tmp_path, "ollama_b")
    assert all(d.candidate is None and "invalid JSON" in d.problems[0] for d in broken)


def test_the_shared_check_is_run_on_every_draft(sources, tmp_path):
    late = {"trap": replace(sources["trap"], as_of=date(2015, 5, 3))}
    (d,) = run(late, Model(), tmp_path)
    assert any(p.startswith("code check: ") and "in force" in p for p in d.problems), d.problems


def test_a_hosted_model_is_refused_unless_it_is_named(sources, tmp_path, monkeypatch):
    called: list[str] = []
    monkeypatch.setattr(llm, "run_batch", lambda *a, **k: called.append(a[4]) or [])
    for refused in (None, "ollama"):
        with pytest.raises(llm.LLMConfigError, match="--allow-hosted claude"):
            G.draft(sources.values(), "claude", SNAP, GRAPH, config=CONFIG, allow_hosted=refused)
        with pytest.raises(llm.LLMConfigError, match="--allow-hosted claude"):
            C.from_faq("", SNAP, "claude", allow_hosted=refused)
        with pytest.raises(llm.LLMConfigError, match="--allow-hosted claude"):
            C.from_paragraphs([], "trap", 1, "claude", snap=SNAP, graph=GRAPH, allow_hosted=refused)
    assert called == []
    G.draft(sources.values(), "claude", SNAP, GRAPH, config=CONFIG, allow_hosted="claude")
    assert set(called) == {"claude"}


def test_every_draft_is_kept_and_only_a_sound_one_is_put_forward(sources, tmp_path):
    pool, log = tmp_path / "pool.jsonl", tmp_path / "drafts.jsonl"
    bad = Model({"trap": ("What is the fee for a mooring permit?", "₹300.")})
    for _ in range(2):  # a second run replaces the log's lines and adds nothing to the pool
        run(sources, bad, tmp_path, on_draft=lambda d: G.keep(d, pool, log))
    run(sources, Model(), tmp_path, "ollama_b", on_draft=lambda d: G.keep(d, pool, log))
    kept = read_records(log)
    assert len(kept) == 2 * len(sources)
    trap = next(r for r in kept if r["type"] == "trap" and r["backend"] == "ollama")
    assert trap["question"] == "What is the fee for a mooring permit?"
    assert "the answer gives the old figure" in trap["problems"]
    # the two models worded five of the six alike, and one question is asked once
    assert sorted(c.type for c in read_candidates(pool)) == sorted(G.TYPES)


# ------------------------------------------------------------------ someone else's model


def test_the_exported_tasks_are_what_a_model_would_get(sources):
    (task,) = G.tasks(sources.values())
    items = [G.item(s) for s in sources.values()]
    assert task == f"{G.render(items)}\n\n{llm.INSTRUCTION}"
    held = json.loads(re.search(r"<<<ITEMS \w+>>>\n(.*?)\n<<<END", task, re.DOTALL)[1])
    assert [i["type"] for i in held] == list(G.TYPES)
    assert next(i for i in held if i["type"] == "trap")["old_passage"] == OLD.paragraphs[0].text
    assert not re.search(r"\b(?:md|nt):\d", task)  # no id of a document, which a model might copy
    assert len({i["id"] for i in held}) == len(held)


def test_a_long_list_is_exported_in_calls_of_at_most_25(sources):
    many = [replace(sources["trap"], ref=f"trap {n}") for n in range(60)]
    held = [re.findall(r'"id": "(\w+)"', t) for t in G.tasks(many)]
    assert [len(h) for h in held] == [25, 25, 10]
    assert [i for h in held for i in h] == [s.id for s in many]


def test_the_tasks_can_be_shared_out_between_two_drafters(sources):
    many = [replace(s, ref=f"{t} {n}") for t, s in sources.items() for n in range(7)]
    mine, yours = G.tasks(many, 2)
    ids = [re.findall(r'"id": "(\w+)"', t) for t in (mine, yours)]
    assert [len(i) for i in ids] == [21, 21]
    assert sorted(ids[0] + ids[1]) == sorted(s.id for s in many)
    for t in G.TYPES:  # each gets some of every type
        n = sum(s.id in ids[0] for s in many if s.type == t)
        assert n in (3, 4)


def test_an_answer_belongs_to_the_prompt_that_asked_for_it(sources, monkeypatch):
    answers = given(sources)
    monkeypatch.setattr(G, "VERSION", "d99")
    with pytest.raises(ValueError, match="answer 1 has the id"):
        G.answered(sources.values(), answers, "m", SNAP, GRAPH)


@pytest.mark.parametrize(("type", "old", "new"), [
    ("single_fact", "shall keep the", "shall keep, unless it is asked not to, the"),  # same figures
    ("multi_hop", "4. A water taxi shall have", "4. A water taxi or a raft shall have"),
    ("unanswerable", "Every ferry", "Every ferry and raft"),
    ("trap", "shall be Rs. 300", "shall be Rs. 300 a year"),  # the old rule's page
])
def test_an_answer_belongs_to_the_text_it_was_given_for(sources, listed, type, old, new):
    answer = [{"id": sources[type].id, "question": GOOD[type][0], "answer": GOOD[type][1]}]
    G.answered(sources.values(), answer, "m", SNAP, GRAPH)
    docs = [doc(d.doc_id, [p.cells or p.text.replace(old, new) for p in d.paragraphs], d.issued, d.title,
                d.version_date) for d in SNAP.docs]
    snap = Snapshot(docs=docs, edges=SNAP.edges)
    now = {s.type: s for s in G.load(snap, Graph(snap), listed())}
    with pytest.raises(ValueError, match="which no task has now"):
        G.answered(now.values(), answer, "m", snap, Graph(snap))
    # and the other passages, which say what they said, keep theirs
    assert {t for t in G.TYPES if now[t].id != sources[t].id} == {type}


def given(sources, **say) -> list[dict]:
    """The answers of a model that was handed the exported tasks."""
    said = {**GOOD, **say}
    return [{"id": s.id, "question": said[t][0]} | ({"answer": said[t][1]} if said[t][1] else {})
            for t, s in sources.items()]


def test_answers_from_elsewhere_go_through_the_same_checks(sources, tmp_path):
    bad = ("What fee has to be paid to renew a mooring permit?", "₹300.")
    seen: list[G.Draft] = []
    drafts = {d.source.type: d for d in G.answered(
        sources.values(), given(sources, trap=bad), "some-model-1", SNAP, GRAPH,
        on_draft=seen.append, run_date="2026-06-02")}
    assert list(drafts.values()) == seen
    assert "the answer gives the old figure" in drafts.pop("trap").problems
    assert all(d.problems == () for d in drafts.values())
    same = {d.source.type: d for d in run(sources, Model(), tmp_path)}
    for type, d in drafts.items():
        c = d.candidate
        assert (c.question, c.answer) == (same[type].candidate.question, same[type].candidate.answer)
        assert c.citations == same[type].candidate.citations
        assert c.provenance["generator"] == {"backend": "answers", "model": "some-model-1",
                                             "cli_version": None, "date": "2026-06-02"}


@pytest.mark.parametrize(("spoil", "said"), [
    (lambda a: a.append({"id": "0badc0de", "question": "What?"}), "0badc0de"),
    (lambda a: a.append(dict(a[0])), "twice"),
    (lambda a: a.append({"question": "What?"}), "answer 7 has the id None"),
    (lambda a: a.append("What?"), "answer 7 has the id None"),
])
def test_answers_that_fit_no_task_stop_everything(sources, spoil, said):
    answers, seen = given(sources), []
    spoil(answers)
    with pytest.raises(ValueError, match=said):
        G.answered(sources.values(), answers, "m", SNAP, GRAPH, on_draft=seen.append)
    assert seen == []


def test_a_draft_can_say_how_else_it_was_made(sources):
    note = "wording checked by a second model, ID unknown"
    drafts = G.answered(sources.values(), given(sources), "m", SNAP, GRAPH, note=note)
    assert {d.candidate.provenance["generator"]["note"] for d in drafts} == {note}


def test_a_passage_that_gives_no_good_question_can_be_skipped(sources, tmp_path):
    answers = [a if a["id"] != sources["trap"].id else {"id": a["id"], "skip": "the unit is unclear"}
               for a in given(sources)]
    drafts = G.answered(sources.values(), answers, "m", SNAP, GRAPH)
    trap = next(d for d in drafts if d.source.type == "trap")
    assert trap.candidate is None and trap.problems == ("skipped: the unit is unclear",)
    for d in drafts:
        G.keep(d, tmp_path / "candidates.jsonl", tmp_path / "drafts.jsonl")
    assert "trap" not in {c.type for c in read_candidates(tmp_path / "candidates.jsonl")}
    assert G.settled(tmp_path / "drafts.jsonl") == {s.ref for s in sources.values()}
    for schema in (G.SCHEMA, G.QUESTION_ONLY):  # a local model may skip one as well
        assert ["skip"] in [form["required"] for form in schema["anyOf"]]
    assert '"skip"' in G.render([G.item(sources["trap"])])


# ------------------------------------------------------------------ a draft changed after reading it


@pytest.fixture
def kept(sources, tmp_path):
    """Drafts in their files, as ``gold draft`` leaves them, and how to take further answers. The
    trap was refused by the check, so it is in the log alone."""
    pool, log = tmp_path / "candidates.jsonl", tmp_path / "drafts.jsonl"

    def take(answers, model, day="2026-06-03"):
        held = {**G.earlier(log), **G.earlier(pool)}
        for d in G.answered(sources.values(), answers, model, SNAP, GRAPH, run_date=day, earlier=held):
            G.keep(d, pool, log)
        return {c.type: c for c in read_candidates(pool)}, read_records(log)

    pool_, log_ = take(given(sources, trap=("What fee is paid to renew a mooring permit?", "₹300.")),
                       "drafter", "2026-06-01")
    assert "trap" not in pool_
    return take, pool_, log_


def test_a_corrected_draft_says_who_changed_what_and_why(sources, kept):
    take, before, _ = kept
    old = before["single_fact"]
    why = "the answer left out who has to keep it"
    now, log = take([{"id": sources["single_fact"].id, "question": old.question, "why": why,
                      "answer": "At least 18 months, by the ferry operator.",
                      "instead_of": old.cand_id}], "corrector")
    new = now["single_fact"]
    assert new.answer == "At least 18 months, by the ferry operator." and new.cand_id == old.cand_id
    assert new.provenance["changes"] == [{
        "by": "corrector", "date": "2026-06-03", "why": why, "changed": ["answer"],
        "was": {"cand_id": old.cand_id, "question": old.question, "answer": old.answer,
                "citations": [c.to_dict() for c in old.citations],
                "generator": old.provenance["generator"]}}]
    assert new.provenance["generator"]["model"] == "corrector"
    assert new.provenance["prechecks"] == {}  # what readers said was about the old text
    assert list(now) == list(before)  # it stands where the old one stood
    assert log[-1]["changes"] == new.provenance["changes"]


def test_a_change_says_in_what_role_it_was_made(sources, kept):
    # the same model may draft and correct, and only the note tells the two apart
    _, before, _ = kept
    old = before["single_fact"]
    fix = [{"id": sources["single_fact"].id, "question": old.question, "answer": "For 18 months.",
            "instead_of": old.cand_id, "why": "w"},
           {"id": sources["multi_hop"].id, "skip": "s", "instead_of": before["multi_hop"].cand_id}]
    for d in G.answered(sources.values(), fix, "drafter", SNAP, GRAPH, note="by the builder",
                        earlier={c.cand_id: c.to_dict() for c in before.values()}):
        assert (d.changes[0]["by"], d.changes[0]["note"]) == ("drafter", "by the builder")


def test_a_changed_question_is_named_as_one(sources, kept):
    take, before, _ = kept
    old = before["single_fact"]
    question = "How many months must a ferry operator keep the passenger list of a sailing?"
    now, _ = take([{"id": sources["single_fact"].id, "question": question, "answer": old.answer,
                    "instead_of": old.cand_id, "why": "it could be read as a question about crew"}], "c")
    assert now["single_fact"].provenance["changes"][0]["changed"] == ["question"]
    assert now["single_fact"].cand_id != old.cand_id
    again, _ = take([{"id": sources["single_fact"].id, "question": question, "instead_of":
                      now["single_fact"].cand_id, "answer": "At least 18 months.", "why": "shorter"}], "d")
    assert [c["by"] for c in again["single_fact"].provenance["changes"]] == ["c", "d"]


def test_a_draft_refused_by_the_check_can_be_corrected(sources, kept):
    take, _, log = kept
    refused = next(r for r in log if r["type"] == "trap")
    now, _ = take([{"id": sources["trap"].id, "question": GOOD["trap"][0], "answer": GOOD["trap"][1],
                    "instead_of": refused["cand_id"], "why": "it gave the old fee"}], "corrector")
    assert now["trap"].provenance["changes"][0]["was"]["answer"] == "₹300."
    assert now["trap"].provenance["changes"][0]["changed"] == ["question", "answer"]


@pytest.mark.parametrize("spoil", [
    {"question": GOOD["trap"][0], "answer": GOOD["trap"][1]}, {"skip": "nobody asks this"}])
def test_a_correction_cannot_take_the_place_of_a_draft_from_another_passage(sources, kept, spoil):
    take, before, _ = kept
    old = before["single_fact"]
    with pytest.raises(ValueError, match="a draft from another passage"):
        take([{"id": sources["trap"].id, "instead_of": old.cand_id, "why": "w", **spoil}], "c")
    # nor of one that the check refused, which the log alone has
    now, log = take([], "c")
    refused = next(r for r in log if r["type"] == "trap")
    with pytest.raises(ValueError, match="a draft from another passage"):
        take([{"id": sources["single_fact"].id, "question": old.question, "answer": old.answer,
               "instead_of": refused["cand_id"], "why": "w"}], "c")
    assert now == before


def test_what_an_older_record_does_not_hold_is_not_called_changed(sources):
    old = {"cand_id": "c-1", "question": GOOD["trap"][0], "answer": "₹300."}  # with no citations
    (d,) = G.answered(sources.values(), [{"id": sources["trap"].id, "question": GOOD["trap"][0], "answer":
                      GOOD["trap"][1], "instead_of": "c-1", "why": "w"}], "m", SNAP, GRAPH, earlier={"c-1": old})
    assert d.changes[0]["changed"] == ["answer"] and d.changes[0]["was"]["citations"] is None


def test_a_draft_can_be_turned_down_after_it_was_kept(sources, kept):
    take, before, _ = kept
    old = before["multi_hop"]
    now, log = take([{"id": sources["multi_hop"].id, "skip": "nobody would ask this",
                      "instead_of": old.cand_id}], "corrector")
    assert "multi_hop" not in now and len(now) == len(before) - 1
    (change,) = log[-1]["changes"]
    assert (change["changed"], change["why"]) == (["turned down"], "nobody would ask this")
    assert change["was"]["question"] == old.question


def test_a_correction_that_fails_the_check_changes_nothing(sources, kept):
    take, before, _ = kept
    old = before["single_fact"]
    now, log = take([{"id": sources["single_fact"].id, "question": old.question, "why": "w",
                      "answer": "At least 48 months.", "instead_of": old.cand_id}], "corrector")
    assert now == before
    assert "a figure that is not shown" in log[-1]["problems"][0]


@pytest.mark.parametrize(("spoil", "said"), [
    ({"instead_of": "c-nowhere"}, "c-nowhere, which is no draft"),
    ({"why": " "}, "does not say why"),
    ({"why": None}, "does not say why"),
])
def test_a_correction_must_name_a_draft_and_a_reason(sources, kept, spoil, said):
    take, before, _ = kept
    old = before["single_fact"]
    answer = {"id": sources["single_fact"].id, "question": old.question, "answer": old.answer,
              "instead_of": old.cand_id, "why": "w", **spoil}
    with pytest.raises(ValueError, match=said):
        take([answer], "corrector")


def test_a_task_left_without_an_answer_is_no_draft(sources):
    answers = [a for a in given(sources) if a["id"] != sources["trap"].id]
    assert len(G.answered(sources.values(), answers, "m", SNAP, GRAPH)) == len(sources) - 1


# ------------------------------------------------------------------ the shipped list and prompt


def test_the_prompt_has_rules_for_every_type():
    text = G.render([{"id": t, "type": t} for t in G.TYPES])
    assert [t for t in G.TYPES if f"\n\n## {t}\n" not in text] == []
    assert "never sees the" in text


def test_the_examples_in_the_prompt_keep_its_rules():
    pairs = re.findall(r"^Given:\n(\{.*\})\nYou write:\n(\{.*\})$",
                       G.PROMPT.read_text(encoding="utf-8").replace(" Given:", "\nGiven:"), re.MULTILINE)
    assert len(pairs) == len(G.TYPES)
    for given, written in ((json.loads(a), json.loads(b)) for a, b in pairs):
        passages = [v for k, v in given.items() if k in ("passage", "old_passage", "near")]
        passages += [p["passage"] for p in given.get("passages", ())]
        passages.append(" ".join(f"{k} {v}" for k, v in given.get("row", {}).items()))
        for text in written.values():
            assert not any({*gold.word_runs(text)} & {*gold.word_runs(p)} for p in passages), text
        assert 8 <= len(written["question"].split()) <= 35


def test_the_shipped_list_holds_ids_and_topics_and_no_text_from_the_pages():
    data = json.loads(G.SOURCES_PATH.read_text(encoding="utf-8"))
    allowed = {"rule", "also", "beside", "old", "near", "on", "column", "who", "about", "law", "needs"}
    for type in G.TYPES:
        assert len(data[type]) >= 9, f"{type}: too few passages for its share of the set"
        for e in data[type]:
            assert set(e) <= allowed
            assert len(e["about"]) <= 140
            assert all(G._REF.match(r) for r in [
                *e.get("rule", []), *e.get("also", []), *e.get("beside", []),
                *filter(None, [e.get("old"), e.get("near")])])


SNAPSHOT = ROOT / "data" / "snapshot" / "rbi"


@pytest.mark.skipif(not (SNAPSHOT / "docs.jsonl").exists(), reason="the pages are not in the repo")
def test_the_shipped_list_fits_the_snapshot():
    """One spare passage is refused: some operators have to follow its rule only from 2028 on."""
    snap, refused = read_snapshot(SNAPSHOT), []
    assert len(G.load(snap, Graph(snap), on_refused=refused.append)) >= 60
    assert [r.split(":")[0] for r in refused] == ["single_fact 21"]


# ------------------------------------------------------------------ the command


@pytest.fixture
def command(listed, tmp_path, monkeypatch):
    """Runs ``gold draft`` on the small set of rules, with a fake local model."""
    write_snapshot(SNAP, tmp_path / "snap")
    write_graph(SNAP, tmp_path / "snap")
    path = listed()
    monkeypatch.setattr(G, "load", lambda snap, graph, at=path, _load=G.load, **more: _load(
        snap, graph, at, **more))
    monkeypatch.setattr(llm, "check_local_model", lambda model, digest: None)
    calls: list[str] = []

    def answer(backend, model, prompt, **_):
        calls.append(backend)
        return Model()(backend, model, prompt)

    monkeypatch.setattr(llm, "default_runner", answer)

    def run_it(*args: str):
        out = tmp_path / "out"
        res = CliRunner().invoke(app, [
            "gold", "draft", "--snapshot", str(tmp_path / "snap"), "--cache-dir",
            str(tmp_path / "llm"), "--candidates", str(out / "candidates.jsonl"), "--log",
            str(out / "drafts.jsonl"), "--accepted", str(out / "accepted.jsonl"), "--rejected",
            str(out / "rejected.jsonl"), *args])
        return res, calls, out

    return run_it


def test_the_command_exports_the_tasks_and_takes_the_answers(command, sources, tmp_path):
    tasks, answers = tmp_path / "tasks.md", tmp_path / "answers.json"
    res, calls, out = command("--export-tasks", str(tasks))
    assert res.exit_code == 0, res.output
    assert tasks.read_text(encoding="utf-8") == G.tasks(sources.values())[0] + "\n"
    assert f"6 passages in {tasks}" in res.output and calls == [] and not out.exists()

    bad = ("What fee has to be paid to renew a mooring permit?", "₹300.")
    answers.write_text(json.dumps(given(sources, trap=bad)), encoding="utf-8")
    res, calls, out = command("--answers", str(answers), "--model", "some-model-1", "--note", "by hand")
    assert res.exit_code == 0, res.output
    assert "5 of 6 drafts passed the check in code" in res.output
    assert "the answer gives the old figure" in res.output
    held = read_candidates(out / "candidates.jsonl")
    assert {(c.provenance["generator"]["model"], c.provenance["generator"]["note"]) for c in held} == {
        ("some-model-1", "by hand")}
    assert sorted(c.type for c in held) == sorted(set(G.TYPES) - {"trap"}) and calls == []

    # what has a sound draft, or was skipped, is not asked again
    res, _, _ = command("--export-tasks", str(tasks))
    assert "1 passage in" in res.output and "5 are drafted or skipped already" in res.output
    assert G.item(sources["trap"])["old_passage"] in tasks.read_text(encoding="utf-8")
    skip = [{"id": sources["trap"].id, "skip": "no unit"}]
    answers.write_text(json.dumps(skip), encoding="utf-8")
    assert "no unit" in command("--answers", str(answers), "--model", "m")[0].output
    res, _, _ = command("--export-tasks", str(tasks))
    assert "nothing to export" in res.output


def test_the_command_takes_a_correction_and_a_draft_turned_down(command, sources, tmp_path):
    answers = tmp_path / "answers.json"
    drafts = given(sources)
    answers.write_text(json.dumps(drafts), encoding="utf-8")
    assert command("--answers", str(answers), "--model", "drafter")[0].exit_code == 0
    out = tmp_path / "out" / "candidates.jsonl"
    before = {c.type: c for c in read_candidates(out)}
    fact, multi = before["single_fact"], before["multi_hop"]
    asked = {d["id"]: d for d in drafts}[sources["single_fact"].id]
    answers.write_text(json.dumps([
        {**asked, "answer": asked["answer"].rstrip(".") + ", at least.", "instead_of": fact.cand_id,
         "why": "the rule sets a minimum"},
        {"id": sources["multi_hop"].id, "skip": "no one asks this", "instead_of": multi.cand_id},
    ]), encoding="utf-8")
    res, calls, _ = command("--answers", str(answers), "--model", "corrector", "--note", "the editor")
    assert res.exit_code == 0 and calls == [], res.output
    assert f"in place of {fact.cand_id}" in res.output and "no one asks this" in res.output
    after = {c.type: c for c in read_candidates(out)}
    assert set(before) - set(after) == {"multi_hop"}
    now = after["single_fact"]
    assert now.answer.endswith(", at least.") and now.provenance["generator"]["model"] == "corrector"
    (change,) = now.provenance["changes"]
    assert {k: change[k] for k in ("by", "note", "why", "changed")} == {
        "by": "corrector", "note": "the editor", "why": "the rule sets a minimum",
        "changed": ["answer"]}
    assert change["was"]["answer"] == fact.answer
    assert change["was"]["generator"]["model"] == "drafter"
    assert all(after[t] == before[t] for t in after if t != "single_fact")


@pytest.fixture
def owned(command, sources, tmp_path):
    """The owner's folder with a sound draft of each type, and ``take``, which imports one more
    answer and returns what the command said, less its line breaks, if it changed nothing."""
    path, out = tmp_path / "answers.json", tmp_path / "out"

    def files() -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in out.glob("*.jsonl")}

    def take(*answers: dict, refused: bool = True) -> str:
        path.write_text(json.dumps(answers), encoding="utf-8")
        before = files()
        res = command("--answers", str(path), "--model", "corrector")[0]
        assert (res.exit_code, files() == before) == ((1, True) if refused else (0, False)), res.output
        return " ".join(res.output.split())

    take(*given(sources), refused=False)
    return out, {c.type: c for c in read_candidates(out / "candidates.jsonl")}, take


def fixes(id: str, c) -> list[dict]:
    """A correction of the answer, one of the question, and a draft turned down."""
    asked = {"id": id, "instead_of": c.cand_id, "question": c.question, "answer": c.answer}
    return [{**asked, "answer": "At least 18 months, in all.", "why": "clearer"},
            {**asked, "question": c.question.replace("must", "does"), "why": "clearer"},
            {"id": id, "instead_of": c.cand_id, "skip": "nobody asks this"}]


def test_answers_from_a_file_wait_until_the_review_is_closed(owned, command, sources, tmp_path):
    out, drafts, take = owned
    fix = fixes(sources["single_fact"].id, drafts["single_fact"])[0]
    with session(out / "accepted.jsonl", "gold review"):
        said = take(fix)
        assert "open in another window (gold review, since" in said and "close it first" in said
        # what changes nothing does not wait
        assert command("--export-tasks", str(tmp_path / "tasks.md"))[0].exit_code == 0
    take(fix, refused=False)
    with session(out / "accepted.jsonl", "gold review"):  # and the command has let go of it
        pass


@pytest.mark.parametrize("n", range(3))
@pytest.mark.parametrize("how", ["accepted", "rejected"])
def test_what_the_owner_has_answered_stays(owned, sources, how, n):
    out, drafts, take = owned
    c = drafts["single_fact"]
    record = c.to_dict()
    if how == "accepted":  # where the draft's own id is among the provenance
        record["provenance"] = {**record["provenance"], "cand_id": record.pop("cand_id")}
    write_records(out / f"{how}.jsonl", [record])
    said = take(fixes(sources["single_fact"].id, c)[n], *fixes(sources["trap"].id, drafts["trap"])[2:])
    assert f"{c.id} was {how} by the owner" in said and f"`inforce gold reopen {c.id}`" in said


@pytest.mark.parametrize("n", range(3))
def test_what_the_owner_has_edited_stays(owned, sources, n):
    out, drafts, take = owned
    c, pool = drafts["single_fact"], out / "candidates.jsonl"
    write_records(pool, [{**r, "provenance": {**r["provenance"], "edited": True}}
                         if r["cand_id"] == c.cand_id else r for r in read_records(pool)])
    said = take(fixes(sources["single_fact"].id, c)[n])
    assert f"{c.id} was edited by the owner" in said and "`inforce gold review`" in said


def test_a_passage_does_not_get_a_second_question_by_accident(owned, sources):
    out, drafts, take = owned
    s, c = sources["single_fact"], drafts["single_fact"]
    fix = fixes(s.id, c)[1]
    new = {k: v for k, v in fix.items() if k in ("id", "question", "answer")}  # as if it were new
    said = take(new)
    assert f"a draft from this passage is waiting already: {c.id}" in said
    assert "instead_of" in said and c.cand_id in said
    write_records(out / "accepted.jsonl", [r for r in read_records(out / "candidates.jsonl")
                                           if r["cand_id"] == c.cand_id])
    write_records(out / "candidates.jsonl", [r for r in read_records(out / "candidates.jsonl")
                                             if r["cand_id"] != c.cand_id])
    assert f"{c.id} was accepted by the owner" in take(new)
    (out / "accepted.jsonl").rename(out / "rejected.jsonl")  # but of one that was turned down it can
    take(new, refused=False)


def test_what_the_search_found_stays_as_long_as_the_question_does(owned, sources):
    out, drafts, take = owned
    pool, s, old = out / "candidates.jsonl", sources["unanswerable"], drafts["unanswerable"]
    found = [{"doc_id": "md:200", "para_ids": ["md:200/0001"]}]
    checks = {"code": {"ok": True, "reasons": []}, "found": found, "model_a": {"supports": "no"}}
    # as a draft from before the sentence for such answers was worded anew
    write_records(pool, [{**r, "answer": "The documents held do not say.", "provenance": {
        **r["provenance"], "prechecks": checks}} if r["cand_id"] == old.cand_id else r
        for r in read_records(pool)])

    def now():
        return next(c for c in read_candidates(pool) if c.type == "unanswerable")

    fix = {"id": s.id, "instead_of": old.cand_id, "why": "the new sentence"}
    take({**fix, "question": old.question}, refused=False)
    assert now().answer == old.answer and now().provenance["changes"][0]["changed"] == ["answer"]
    assert now().provenance["prechecks"] == {"found": found}  # and nothing that a reader said
    take({**fix, "question": old.question.replace("What", "Which")}, refused=False)
    assert now().question != old.question and now().provenance["prechecks"] == {}


def test_the_same_correction_is_not_taken_twice(owned, sources):
    out, drafts, take = owned
    for type, n in (("single_fact", 0), ("trap", 1)):
        c = drafts[type]
        fix = {**fixes(sources[type].id, c)[n], "question": c.question.replace("has to", "must")}
        fix["answer"] = fix["answer"] if n == 0 else c.answer
        take(fix, refused=False)
        now = next(x for x in read_candidates(out / "candidates.jsonl") if x.type == type)
        said = take(fix)
        assert (f"{now.id} says the same already" if n == 0 else
                f"{c.cand_id} was corrected already, and is {now.cand_id} now") in said


def test_the_command_shares_the_tasks_out(command, tmp_path):
    res, _, _ = command("--export-tasks", str(tmp_path / "tasks.md"), "--files", "2")
    assert "6 passages in" in res.output
    assert [p.name for p in sorted(tmp_path.glob("tasks*"))] == ["tasks-1.md", "tasks-2.md"]


def test_the_command_drafts_with_a_local_model(command):
    res, calls, out = command("--backend", "ollama")
    assert res.exit_code == 0, res.output
    assert set(calls) == {"ollama"}
    assert len(read_candidates(out / "candidates.jsonl")) == len(G.TYPES)
    assert "6 of 6 drafts passed the check in code" in res.output


def test_the_command_can_draft_a_few_of_one_type(command):
    res, calls, out = command("--type", "trap", "--n", "1", "--backend", "ollama_b")
    assert res.exit_code == 0, res.output
    assert calls == ["ollama_b"]
    assert [c.type for c in read_candidates(out / "candidates.jsonl")] == ["trap"]


@pytest.mark.parametrize(("args", "said"), [
    ((), "--export-tasks, --answers or --backend"),
    (("--backend", "ollama", "--export-tasks", "x"), "--export-tasks, --answers or --backend"),
    (("--answers", "nowhere.json"), "--model"),
    (("--answers", "nowhere.json", "--model", "m"), "nowhere.json"),
    (("--backend", "claude"), "--allow-hosted claude"),
    (("--backend", "claude", "--allow-hosted", "ollama"), "--allow-hosted claude"),
    (("--backend", "someone"), "--backend must be one of"),
    (("--backend", "ollama", "--type", "riddle"), "--type must be one of"),
])
def test_the_command_refuses_and_writes_nothing(command, args, said):
    res, calls, out = command(*args)
    assert res.exit_code == 1
    assert said in res.output
    assert calls == []
    assert not out.exists()


def test_propose_refuses_a_hosted_model_too(tmp_path):
    res = CliRunner().invoke(app, ["gold", "propose", "--backend", "claude", "--candidates",
                                   str(tmp_path / "c.jsonl")])
    assert res.exit_code == 1 and "--allow-hosted claude" in res.output
