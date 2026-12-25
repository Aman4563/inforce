"""What two models that only read say about each draft. Every model here is a fake one."""

from __future__ import annotations

import dataclasses
import json
import re
from datetime import date

import pytest
from gold_fixtures import CONFIG, GOOD, GRAPH, LIST, SNAP, TODAY, doc
from typer.testing import CliRunner

from inforce import llm
from inforce.cli import app
from inforce.eval import drafting as G
from inforce.eval import readers as R
from inforce.eval.candidates import Candidate, read_candidates, write_candidates
from inforce.eval.gold import Citation, make_id
from inforce.graph.status import Graph
from inforce.store import Snapshot, write_graph, write_snapshot

DATE = "2026-06-02"
YES = {"supports": "yes", "answer_correct": "yes", "issue": ""}
NO_ANSWER = {"answerable_from_these": "no", "issue": ""}
FOUND = [{"doc_id": "rbi:md:200", "para_ids": ["rbi:md:200/0009"]},
         {"doc_id": "rbi:md:200", "para_ids": ["rbi:md:200/0001", "rbi:md:200/0002"]}]


@pytest.fixture
def drafts(tmp_path) -> dict[str, Candidate]:
    """A sound draft of each type, as ``gold draft`` leaves them, by type."""
    path = tmp_path / "sources.json"
    path.write_text(json.dumps(LIST), encoding="utf-8")
    sources = G.load(SNAP, GRAPH, path)
    answers = [{"id": s.id, "question": GOOD[s.type][0], "answer": GOOD[s.type][1]} for s in sources]
    return {d.source.type: d.candidate
            for d in G.answered(sources, answers, "model-one", SNAP, GRAPH, run_date="2026-06-01")}


def with_found(c: Candidate) -> Candidate:
    prov = {**c.provenance, "prechecks": {**c.provenance["prechecks"], "found": FOUND}}
    return dataclasses.replace(c, provenance=prov)


@pytest.fixture
def searched(drafts) -> list[Candidate]:
    return [with_found(c) if t == "unanswerable" else c for t, c in drafts.items()]


def given(cands, say=None, reader="model_a") -> list[dict]:
    """What a reader that agrees with every draft would send back."""
    return [{"id": R.task(c, reader, SNAP, GRAPH)["id"], **(
        (say or {}).get(c.type) or (NO_ANSWER if c.type == "unanswerable" else YES))} for c in cands]


# ------------------------------------------------------------------ what a reader gets


def test_a_reader_gets_what_the_owner_sees(searched):
    items = {c.type: R.item(c, SNAP, GRAPH) for c in searched}
    trap = items["trap"]
    assert trap["question"] == GOOD["trap"][0] and trap["answer"] == "₹500."
    assert trap["old_passage"].endswith("Rs. 300.")
    assert trap["passages"][0]["passage"].endswith("shall be ₹500.")
    assert trap["passages"][0]["document"] == "Harbour Directions, 2024"
    table = items["table_lookup"]["passages"][0]
    assert table["row"]["Deposit (₹)"] == "4,000"
    assert table["before"] == ["2. The deposit for a mooring shall be as follows:", "Up to 10 m | 2,000 | 15"]
    assert len(items["multi_hop"]["passages"]) == 2
    assert items["in_force_temporal"]["date"] == "3 May 2015"
    none = items["unanswerable"]
    assert [p["passage"].count("\n") for p in none["passages"]] == [0, 1]  # each whole, closest first
    assert "answer" not in none and "Inland Vessels" in none["passages"][0]["passage"]


def test_a_reader_is_not_told_who_wrote_the_draft_or_where_it_stands(searched):
    (task,) = R.tasks(searched, "model_a", SNAP, GRAPH)
    assert "model-one" not in task and not re.search(r"\b(?:md|nt):\d", task)
    assert not re.search(r"trap|multi_hop|single_fact|table_lookup|temporal", task)
    assert task.endswith(llm.INSTRUCTION)


def test_a_proviso_is_shown_with_its_passage():
    rules = doc("rbi:md:400", ["1. The fee of a mooring shall be ₹500.", "Provided that,",
                               "a rowing boat shall pay nothing.", "2. A ferry shall have a bell."],
                date(2024, 1, 1), "Fees")
    q = "What does the mooring of a boat cost?"
    c = Candidate("c", make_id(q), q, "single_fact", TODAY, "nbfc", "₹500.",
                  [Citation("rbi:md:400", rules.paragraphs[0].text)])
    snap = Snapshot(docs=[rules])
    passage = R.item(c, snap, Graph(snap))["passages"][0]
    assert passage["after"] == ["Provided that,", "a rowing boat shall pay nothing."]


def test_a_reader_sees_the_exception_that_a_question_leaves_out(searched):
    c = next(c for c in searched if c.type == "single_fact")
    plain = R.item(c, SNAP, GRAPH)
    c = dataclasses.replace(c, provenance={**c.provenance, "beside": ["rbi:md:200/0012"]})
    shown = R.item(c, SNAP, GRAPH)
    rule, other = shown["passages"]
    assert [rule] == plain["passages"] and shown["id"] != plain["id"]
    assert other["passage"] == "8. A boat owner shall keep the mooring tidy."
    assert other["status"] == "in force on 1 June 2026" and set(other) <= set(rule) | {"section"}
    assert "beside" not in json.dumps(shown)  # it is a passage like the others


def test_a_reader_is_told_when_each_passage_applied(searched):
    items = {c.type: R.item(c, SNAP, GRAPH) for c in searched}
    now, then = (items[t]["passages"][0] for t in ("trap", "in_force_temporal"))
    assert (now["issued"], now["updated"]) == ("1 January 2024", "1 May 2026")
    assert now["status"] == "in force on 1 June 2026"
    assert (then["issued"], then["status"]) == ("1 January 2011", "in force on 3 May 2015")
    assert "updated" not in then
    late = dataclasses.replace(next(c for c in searched if c.type == "in_force_temporal"), as_of=TODAY)
    assert R.item(late, SNAP, GRAPH)["passages"][0]["status"] == "not in force on 1 June 2026"


def test_the_id_changes_with_what_is_judged(searched):
    c = searched[0]
    assert R.item(c, SNAP, GRAPH)["id"] == R.item(c, SNAP, GRAPH)["id"]
    edited = dataclasses.replace(c, answer="₹501.")
    assert R.item(edited, SNAP, GRAPH)["id"] != R.item(c, SNAP, GRAPH)["id"]


# ------------------------------------------------------------------ the search


def test_the_search_runs_once_for_the_questions_that_should_have_no_answer(drafts):
    asked = []

    def find(c):
        asked.append(c.type)
        return [{**f, "text": "not kept"} for f in FOUND]

    new = R.search(list(drafts.values()), SNAP, GRAPH, find)
    assert asked == ["unanswerable"]
    assert new == {drafts["unanswerable"].cand_id: {"found": FOUND}}
    assert R.search([with_found(drafts["unanswerable"])], SNAP, GRAPH, find) == {}


def test_a_search_of_another_snapshot_is_refused(drafts):
    other = [{"doc_id": "rbi:md:200", "para_ids": ["rbi:md:200/0001", "rbi:md:200/9999"]}]
    with pytest.raises(ValueError, match="rbi:md:200/9999 is not in this snapshot"):
        R.search(list(drafts.values()), SNAP, GRAPH, lambda c: other)


# ------------------------------------------------------------------ the verdicts


def test_the_verdicts_of_a_reader_elsewhere(searched):
    new = R.answered(searched, given(searched), "model-two", "model_a", SNAP, GRAPH, run_date=DATE)
    assert set(new) == {c.cand_id for c in searched}
    for c in searched:
        assert new[c.cand_id] == {"model_a": {
            "model": "model-two", "backend": "answers", "date": DATE, "same_as_generator": False,
            "item": R.item(c, SNAP, GRAPH)["id"],
            **(NO_ANSWER if c.type == "unanswerable" else YES)}}
    own = R.answered(searched, given(searched, reader="model_b"), "model-one", "model_b", SNAP, GRAPH)
    assert all(v["model_b"]["same_as_generator"] for v in own.values())


@pytest.mark.parametrize("wrong", [
    {"supports": "maybe", "answer_correct": "yes", "issue": ""},
    {"supports": ["yes"], "answer_correct": "yes"},
    {"answer_correct": "yes", "issue": ""},
])
def test_a_verdict_in_other_words_is_an_error(searched, wrong):
    new = R.answered(searched, given(searched, {"trap": wrong}), "m", "model_a", SNAP, GRAPH)
    trap = next(c for c in searched if c.type == "trap")
    assert "supports" in new[trap.cand_id]["model_a"]["error"]


def test_a_verdict_on_a_draft_that_was_edited_since_is_refused(searched):
    answers = given(searched)
    edited = [dataclasses.replace(searched[0], answer="₹501."), *searched[1:]]
    with pytest.raises(ValueError, match="edited or removed"):
        R.answered(edited, answers, "m", "model_a", SNAP, GRAPH)


def test_the_answers_of_one_reader_are_not_taken_for_the_others(searched):
    a, b = (R.tasks(searched, reader, SNAP, GRAPH)[0] for reader in R.READERS)
    ids = [[i["id"] for i in given(searched, reader=reader)] for reader in R.READERS]
    assert all(i in a for i in ids[0]) and all(i in b for i in ids[1])
    for mine, other in zip(*ids, strict=True):  # nothing else tells the two files apart
        a = a.replace(mine, other)
    assert _less_marks(a) == _less_marks(b)
    with pytest.raises(ValueError, match="was the draft edited or removed .* or are they the other"):
        R.answered(searched, given(searched), "model-three", "model_b", SNAP, GRAPH)


def _less_marks(task: str) -> str:
    return re.sub(r"\b[0-9a-f]{12}\b", "", task)  # the marks around the items are made from them


def test_one_model_is_not_two_readers(searched):
    def read_by(model: str) -> list[Candidate]:
        new = R.answered(searched[:2], given(searched[:2]), model, "model_a", SNAP, GRAPH)
        return [dataclasses.replace(c, provenance={**c.provenance, "prechecks": {
            **c.provenance["prechecks"], **new.get(c.cand_id, {})}}) for c in searched]

    said = given(searched, reader="model_b")
    assert R.answered(read_by("model-two"), said, "model-three", "model_b", SNAP, GRAPH)
    with pytest.raises(ValueError, match="model-two read 2 of these drafts as the other reader"):
        R.answered(read_by("model-two"), said, "model-two", "model_b", SNAP, GRAPH)
    # what it said of an earlier text of a draft is no verdict on this one
    old = [dataclasses.replace(c, answer="₹501.") for c in read_by("model-two")[:2]]
    assert R.answered(old, given(old, reader="model_b"), "model-two", "model_b", SNAP, GRAPH)


def test_a_local_model_reads_the_same_items(searched, tmp_path):
    prompts = []

    def run(backend, model, prompt):
        prompts.append(prompt)
        one = json.loads(re.search(r"<<<ITEMS \w+>>>\n(.*?)\n<<<END", prompt, re.DOTALL)[1])[0]
        say = NO_ANSWER if one["type"] == "unanswerable" else YES
        return json.dumps({"response": json.dumps(say), "model": model, "prompt_eval_count": 1,
                           "eval_count": 1, "done_reason": "stop"})

    seen = []
    new = R.read_by(searched, "ollama_b", "model_b", SNAP, GRAPH, on_verdict=lambda i, v: seen.append(i),
                    runner=run, config=CONFIG, cache_dir=tmp_path / "llm", run_date=DATE)
    assert len(prompts) == len(searched) and seen == list(new)
    assert {v["model_b"]["model"] for v in new.values()} == {"two:4b"}
    assert {v["model_b"]["backend"] for v in new.values()} == {"ollama_b"}
    same = R.answered(searched, given(searched, reader="model_b"), "two:4b", "model_b", SNAP, GRAPH,
                      run_date=DATE)
    for i, v in new.items():
        assert {**v["model_b"], "backend": "answers"} == same[i]["model_b"]


def test_a_hosted_model_reads_only_when_it_is_named(searched, tmp_path):
    with pytest.raises(llm.LLMConfigError, match="--allow-hosted claude"):
        R.read_by(searched, "claude", "model_a", SNAP, GRAPH, config=CONFIG, cache_dir=tmp_path)


def test_a_verdict_counts_only_for_what_the_reader_was_shown(searched, monkeypatch):
    def read(cands, key="model_a"):
        return [c for c in cands if c not in R.unread(cands, key, SNAP, GRAPH)]

    new = R.answered(searched, given(searched), "model-two", "model_a", SNAP, GRAPH)
    held = [dataclasses.replace(c, provenance={**c.provenance, "prechecks": {
        **c.provenance["prechecks"], **new[c.cand_id]}}) for c in searched]
    assert read(searched) == [] and read(held) == held and read(held, "model_b") == []
    edited = dataclasses.replace(held[0], answer="₹501.")
    assert read([edited, *held[1:]]) == held[1:]
    monkeypatch.setattr(R, "VERSION", "v99")  # and none counts once the readers are asked otherwise
    assert read(held) == []


# ------------------------------------------------------------------ the check in code


def test_two_drafts_of_one_question_are_both_named(drafts):
    a = drafts["trap"]
    b = dataclasses.replace(a, cand_id="c-other")
    new = R.check([a, b, drafts["single_fact"]], SNAP, GRAPH)
    assert all(any("not unique" in r for r in new[i]["code"]["reasons"]) for i in (a.cand_id, "c-other"))
    assert new[drafts["single_fact"].cand_id] == {"code": {"ok": True, "reasons": []}}


# ------------------------------------------------------------------ writing them down


def test_each_reader_adds_its_own_verdicts_to_the_file(searched, tmp_path):
    path = tmp_path / "candidates.jsonl"
    write_candidates(searched, path)
    a = R.answered(searched, given(searched), "model-two", "model_a", SNAP, GRAPH)
    b = R.answered(searched, given(searched, reader="model_b"), "model-three", "model_b", SNAP, GRAPH)
    assert R.save(searched, a, path) == len(searched) == R.save(searched, b, path)
    for c in read_candidates(path):
        checks = c.provenance["prechecks"]
        assert (checks["model_a"]["model"], checks["model_b"]["model"]) == ("model-two", "model-three")
        assert ("found" in checks) is (c.type == "unanswerable")


def test_verdicts_go_only_to_the_drafts_that_were_read(searched, tmp_path):
    a, b, *_ = searched
    path = tmp_path / "candidates.jsonl"
    new = R.answered([a, b], given([a, b]), "model-two", "model_a", SNAP, GRAPH)
    # meanwhile the owner skipped the first draft, edited the second, and a third was added
    late = dataclasses.replace(a, cand_id="c-late")
    edited = dataclasses.replace(b, answer="Another answer.")
    write_candidates([edited, late, a], path)
    assert R.save([a, b], new, path) == 1
    held = read_candidates(path)
    assert held[:2] == [edited, late] and held[2].provenance["prechecks"]["model_a"]["supports"]


def remarked(searched, path, say=None) -> list[Candidate]:
    """The drafts in the file at ``path``, each read by one reader, who has a remark on the first."""
    write_candidates(searched, path)
    say = {searched[0].type: say or {**YES, "issue": "a doubt"}}
    R.save(searched, R.answered(searched, given(searched, say), "model-two", "model_a", SNAP, GRAPH),
           path)
    return read_candidates(path)


def test_the_reason_why_a_draft_stays_as_it_is_is_kept_with_the_remark(searched, tmp_path):
    path = tmp_path / "candidates.jsonl"
    held = remarked(searched, path)
    new = R.explained(held, [{"id": held[0].id, "reader": "a", "why": " it changes\nnothing "}],
                      "model-one", SNAP, GRAPH, run_date=DATE)
    assert R.save(held, new, path) == 1
    after = read_candidates(path)
    before, now = (x[0].provenance["prechecks"]["model_a"] for x in (held, after))
    assert now == {**before, "reason": {"why": "it changes nothing", "by": "model-one", "date": DATE}}
    assert after[1:] == held[1:]
    assert R.unread(after, "model_a", SNAP, GRAPH) == [] and R.supported(now)
    # a new verdict of this reader takes the place of the remark, and of the reason with it
    R.save(after, R.answered(after, given(after), "model-two", "model_a", SNAP, GRAPH), path)
    assert "reason" not in read_candidates(path)[0].provenance["prechecks"]["model_a"]


def test_both_readers_can_have_a_remark_on_one_draft(searched, tmp_path):
    path = tmp_path / "candidates.jsonl"
    held = remarked(searched, path)
    say = {held[0].type: {**YES, "issue": "another doubt"}}
    R.save(held, R.answered(held, given(held, say, "model_b"), "model-three", "model_b", SNAP, GRAPH),
           path)
    held = read_candidates(path)
    why = {"a": "it changes nothing", "b": "nor does this"}
    new = R.explained(held, [{"id": held[0].id, "reader": r, "why": w} for r, w in why.items()],
                      "model-one", SNAP, GRAPH)
    R.save(held, new, path)
    checks = read_candidates(path)[0].provenance["prechecks"]
    assert {r: checks[f"model_{r}"]["reason"]["why"] for r in why} == why


@pytest.mark.parametrize(("over", "said"), [
    ({"id": "g-none"}, "reason 2 is for the draft 'g-none', which is not there"),
    ({"id": ["g-none"]}, "which is not there"),
    ({"reader": "c"}, "reason 2 is for reader 'c', not a or b"),
    ({"why": " "}, "reason 2 says nothing"),
    ({"why": None}, "reason 2 says nothing"),
    ({"reader": "b"}, "reader b has no remark on"),  # who has not read it at all
    ({"n": 1}, "reader a has no remark on"),  # who found nothing wrong
])
def test_a_reason_for_nothing_is_refused(searched, tmp_path, over, said):
    held = remarked(searched, tmp_path / "candidates.jsonl")
    good = {"id": held[0].id, "reader": "a", "why": "it changes nothing"}
    bad = {**good, "id": held[over.get("n", 0)].id, **over}
    with pytest.raises(ValueError, match=re.escape(said)):
        R.explained(held, [good, bad], "model-one", SNAP, GRAPH)
    with pytest.raises(ValueError, match="reason 1"):
        R.explained(held, ["no object"], "model-one", SNAP, GRAPH)


def test_a_reason_is_for_the_draft_as_the_reader_saw_it(searched, tmp_path):
    held = remarked(searched, tmp_path / "candidates.jsonl")
    edited = dataclasses.replace(held[0], answer="Another answer.")
    with pytest.raises(ValueError, match="reader a has no remark on .* as it is now"):
        R.explained([edited], [{"id": edited.id, "reader": "a", "why": "w"}], "model-one", SNAP, GRAPH)


@pytest.mark.parametrize("no", [{"supports": "partial"}, {"answer_correct": "no"}])
def test_a_doubt_is_not_argued_away(searched, tmp_path, no):
    """Such a draft is corrected and read again, or turned down."""
    held = remarked(searched, tmp_path / "candidates.jsonl", {**YES, **no, "issue": "it is wrong"})
    with pytest.raises(ValueError, match="reader a does not accept .*: correct the draft or turn it"):
        R.explained(held, [{"id": held[0].id, "reader": "a", "why": "w"}], "model-one", SNAP, GRAPH)


# ------------------------------------------------------------------ the command


@pytest.fixture
def command(drafts, tmp_path, monkeypatch):
    """Runs ``gold precheck`` on the drafts, with a fake search and fake local models."""
    write_snapshot(SNAP, tmp_path / "snap")
    write_graph(SNAP, tmp_path / "snap")
    path = tmp_path / "gold" / "candidates.jsonl"
    write_candidates(list(drafts.values()), path)
    monkeypatch.setattr(R, "full_search", lambda *a, **k: lambda c: FOUND)
    monkeypatch.setattr(llm, "check_local_model", lambda model, digest: None)

    def answer(backend, model, prompt, **_):
        one = json.loads(re.search(r"<<<ITEMS \w+>>>\n(.*?)\n<<<END", prompt, re.DOTALL)[1])[0]
        say = NO_ANSWER if one["type"] == "unanswerable" else YES
        return json.dumps({"response": json.dumps(say), "model": model, "prompt_eval_count": 1,
                           "eval_count": 1, "done_reason": "stop"})

    monkeypatch.setattr(llm, "default_runner", answer)

    def run_it(*args: str):
        res = CliRunner().invoke(app, ["gold", "precheck", "--snapshot", str(tmp_path / "snap"),
                                       "--cache-dir", str(tmp_path / "llm"), "--candidates",
                                       str(path), *args])
        return res, read_candidates(path)

    return run_it


def test_the_command_exports_a_file_for_each_reader_and_takes_their_answers(command, tmp_path):
    answers, (a, b) = tmp_path / "said.json", (tmp_path / f"read-{x}.md" for x in "ab")

    def take(said: list, *args: str):
        answers.write_text(json.dumps(said), "utf-8")
        return command("--answers", str(answers), *args)

    res, held = command("--export-tasks", str(tmp_path / "read.md"))
    assert res.exit_code == 0, res.output
    assert f"6 drafts for reader a in {a}\n6 drafts for reader b in {b}\n" in res.output
    for path, reader in ((a, "model_a"), (b, "model_b")):
        assert path.read_text(encoding="utf-8") == R.tasks(held, reader, SNAP, GRAPH)[0] + "\n"
    assert next(c for c in held if c.type == "unanswerable").provenance["prechecks"]["found"] == FOUND

    said = given(held, {"trap": {**YES, "supports": "partial"}})
    res, held = take(said, "--model", "model-two", "--reader", "a")
    assert res.exit_code == 0, res.output
    assert "model-two supports 5 of 6 drafts" in res.output
    assert {c.provenance["prechecks"]["model_a"]["model"] for c in held} == {"model-two"}
    for model in ("model-two", "model-three"):  # the same file again, for the other reader
        res, held = take(said, "--model", model, "--reader", "b")
        assert res.exit_code == 1 and "which no task has now" in res.output
        assert all("model_b" not in c.provenance["prechecks"] for c in held)

    res, held = take(given(held, reader="model_b")[1:], "--model", "model-three", "--reader", "b")
    assert "1 draft has no verdict from this reader yet" in res.output
    for path in (a, b):
        path.unlink()
    res, held = command("--export-tasks", str(tmp_path / "read.md"))
    assert f"1 draft for reader b in {b}\n" in res.output  # only what a reader has still to read
    assert "reader a" not in res.output and not a.exists()
    take(given(held[:1], reader="model_b"), "--model", "model-three", "--reader", "b")
    res, held = command("--export-tasks", str(tmp_path / "read.md"))
    assert "both readers have read every draft: nothing to export" in res.output


def test_the_command_takes_the_reasons_beside_the_remarks(command, tmp_path):
    said = tmp_path / "said.json"

    def take(what: list, *args: str):
        said.write_text(json.dumps(what), "utf-8")
        return command(*args, str(said))

    held = command("--export-tasks", str(tmp_path / "read.md"))[1]
    say = {held[0].type: {**YES, "issue": "a doubt"}}
    _, held = take(given(held, say), "--model", "model-two", "--reader", "a", "--answers")
    reason = {"id": held[0].id, "reader": "a", "why": "it changes nothing"}

    res, after = take([reason, {**reason, "reader": "b"}], "--model", "model-one", "--reasons")
    assert res.exit_code == 1 and "stopped: reason 2: reader b has no remark on" in res.output
    assert after == held
    res, after = take([reason], "--model", "model-one", "--reasons")
    assert res.exit_code == 0 and "1 reason of model-one kept beside a reader's remark" in res.output
    kept = after[0].provenance["prechecks"]["model_a"]["reason"]
    assert (kept["why"], kept["by"]) == ("it changes nothing", "model-one")


def test_the_command_can_leave_the_search_for_later(command, tmp_path):
    res, held = command("--export-tasks", str(tmp_path / "read.md"), "--no-search")
    assert "5 drafts for reader a in" in res.output and "1 waits for the search" in res.output
    assert all("found" not in c.provenance["prechecks"] for c in held)


def test_the_command_reads_with_two_local_models(command):
    res, held = command()
    assert res.exit_code == 0, res.output
    for c in held:
        checks = c.provenance["prechecks"]
        assert [checks[k]["model"] for k in R.READERS] == [
            llm.load_config()[b]["model"] for b in llm.LOCAL]
        assert checks["code"]["ok"] is True


@pytest.mark.parametrize(("args", "said"), [
    (("--answers", "nowhere.json"), "--model"),
    (("--answers", "nowhere.json", "--model", "m"), "--reader"),
    (("--answers", "nowhere.json", "--model", "m", "--reader", "c"), "--reader"),
    (("--answers", "nowhere.json", "--model", "m", "--reader", "a"), "nowhere.json"),
    (("--reasons", "nowhere.json"), "--model"),
    (("--reasons", "nowhere.json", "--model", "m"), "nowhere.json"),
    (("--answers", "x", "--export-tasks", "y"), "one of --export-tasks, --answers and --reasons"),
    (("--answers", "x", "--reasons", "y"), "one of --export-tasks, --answers and --reasons"),
    (("--backend-a", "claude"), "--allow-hosted claude"),
])
def test_the_command_refuses(command, tmp_path, args, said):
    before = command("--no-search", "--export-tasks", str(tmp_path / "read.md"))[1]
    res, held = command(*args)
    assert res.exit_code == 1 and said in res.output
    assert held == before
