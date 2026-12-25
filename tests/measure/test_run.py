"""A run from the questions to the result file, with made-up systems in the place of the model."""

from __future__ import annotations

import dataclasses
import json
import subprocess

import pytest
from fakes import System, dead, found, material

from inforce.eval import public
from inforce.eval.files import Busy, session
from inforce.graph.status import Graph
from inforce.measure import invented
from inforce.measure import run as R
from inforce.measure.compare import MAIN_TYPES
from inforce.measure.model import Stopped
from inforce.store import Snapshot


@pytest.fixture(scope="module")
def everything(tmp_path_factory):
    paths = invented.write(tmp_path_factory.mktemp("set"))
    items, _ = public.read_public(paths["items"], invented.snapshot())
    return material(sorted(items, key=lambda it: it.id))


@pytest.fixture(autouse=True)
def by_hand(monkeypatch):
    monkeypatch.setattr(R, "search", found)
    monkeypatch.setattr(R, "commit", lambda: "c" * 40)


def go(m, system, tmp_path, part="test", **kw):
    said = []
    path = R.run(m, system, part, kept_dir=tmp_path / "kept", out_dir=tmp_path / "out", say=said.append, **kw)
    return json.loads(path.read_text()), said


def shares(got, table, side):
    return {k: v["value"] for k, v in got["tables"][table]["answers"][side].items()}


# ------------------------------------------------------------------ three made-up systems


def test_a_system_that_is_always_right_gets_full_marks(everything, tmp_path):
    got, _ = go(everything, System(everything.items), tmp_path)
    for side in ("plain", "ours"):
        assert shares(got, "past_and_traps", side) == {
            "did_not_apply": 0, "old_told": 0, "quotes_old": 0, "unknown": 0, "trap": 0, "cites": 1, "cites_all": 1,
            "leaves_out": 0, "refuses_rightly": None, "refuses_wrongly": 0}
        assert shares(got, "others", side) == {
            "did_not_apply": 0, "old_told": 0, "quotes_old": 0, "unknown": 0, "trap": None, "cites": 1, "cites_all": 1,
            "leaves_out": 0, "refuses_rightly": 1, "refuses_wrongly": 0}
        sums = got["tables"]["others"]["sums"][side]
        assert sums["dropped"] == sums["bad_replies"] == sums["not_in_force"] == 0 < sums["claims"]
    assert got["main"]["verdict"] == "not_shown" and (got["main"]["plain"], got["main"]["ours"]) == (0, 0)


def test_one_that_always_answers_with_a_dead_rule_gets_the_worst(everything, tmp_path):
    got, _ = go(everything, System(everything.items, plain="dead"), tmp_path)
    for table, trap in (("past_and_traps", 1), ("others", None)):
        assert shares(got, table, "plain") == {
            "did_not_apply": 1, "old_told": 0, "quotes_old": 1, "unknown": 0, "trap": trap, "cites": 0, "cites_all": 0,
            "leaves_out": 0, "refuses_rightly": None if trap else 0, "refuses_wrongly": 0}
    main = got["main"]
    assert (main["n"], main["groups"], main["plain"], main["ours"]) == (12, 12, 12, 0)
    assert main["verdict"] == "plain_worse" and main["p"] == pytest.approx(2 / 2**12)
    assert main["difference"]["value"] == 1


def test_ours_throws_the_dead_rule_away_and_then_refuses(everything, tmp_path):
    got, _ = go(everything, System(everything.items, ours="dead"), tmp_path)
    ours = shares(got, "past_and_traps", "ours")
    assert (ours["did_not_apply"], ours["quotes_old"], ours["refuses_wrongly"]) == (0, 0, 1)
    assert got["tables"]["past_and_traps"]["sums"]["ours"]["dropped"] == 24  # the passage was not shown


@pytest.mark.parametrize("silent", ["plain", "ours"])
def test_one_that_refuses_everything_is_shown_as_such(everything, tmp_path, silent):
    does = {"plain": "dead", "ours": "right", silent: "silent"}
    got, _ = go(everything, System(everything.items, **does), tmp_path)
    assert got["main"]["verdict"] == "refused_everything"
    assert got["main"]["refused_everything"] == [silent]
    assert shares(got, "others", silent)["refuses_rightly"] == 1
    assert shares(got, "others", silent)["refuses_wrongly"] == 1


# ------------------------------------------------------------------ the parts


def test_a_run_asks_the_questions_of_its_part_only(everything, tmp_path):
    system = System(everything.items)
    got, _ = go(everything, system, tmp_path, part="dev")
    dev = {it.id for it in everything.items if it.split == "dev"}
    assert {i for i, _ in system.asked} == dev == set(got["counts"])
    assert got["part"] == "dev"
    assert got["main"] is None and got["examples"] is None  # both are of the test questions


def test_both_sides_answer_every_question_once(everything, tmp_path):
    system = System(everything.items)
    go(everything, system, tmp_path)
    test = [it.id for it in everything.items if it.split == "test"]
    assert sorted(system.asked) == sorted((i, s) for i in test for s in ("plain", "ours"))


def test_the_result_says_how_often_the_test_was_answered_before(everything, tmp_path, monkeypatch):
    assert go(everything, System(everything.items), tmp_path)[0]["test_runs_before"] == 0
    monkeypatch.setattr(R, "commit", lambda: "d" * 40)
    go(everything, System(everything.items), tmp_path, part="dev")
    assert go(everything, System(everything.items), tmp_path)[0]["test_runs_before"] == 1
    monkeypatch.setattr(R, "commit", lambda: "e" * 40)
    with pytest.raises(Stopped):
        go(everything, System(everything.items, stop_after=1), tmp_path)  # one answer is enough
    monkeypatch.setattr(R, "commit", lambda: "f" * 40)
    assert go(everything, System(everything.items), tmp_path)[0]["test_runs_before"] == 3


# ------------------------------------------------------------------ stopped, and gone on


def files(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*"))
            if p.is_file() and p.name != ".session.lock"}


@pytest.mark.parametrize("stops", [[1], [5, 6], [0, 23, 1]])
def test_a_run_that_was_stopped_ends_with_the_same_files(everything, tmp_path, stops):
    whole, pieces = tmp_path / "whole", tmp_path / "pieces"
    system = System(everything.items, plain="dead")
    want, _ = go(everything, system, whole)
    asked = []
    for n in stops:
        part = System(everything.items, plain="dead", stop_after=n)
        with pytest.raises(Stopped):
            go(everything, part, pieces)
        assert not (pieces / "out").exists()  # no figure before the end
        asked += part.asked
    last = System(everything.items, plain="dead")
    got, _ = go(everything, last, pieces)
    assert got == want and files(pieces) == files(whole)
    assert asked + last.asked == system.asked  # nothing twice, and in the same order


def test_a_line_that_was_cut_is_answered_again(everything, tmp_path):
    want, _ = go(everything, System(everything.items), tmp_path)
    (path,) = (tmp_path / "kept").rglob("answers.jsonl")
    whole = path.read_bytes()
    path.write_bytes(whole[:-20])
    last = System(everything.items)
    got, _ = go(everything, last, tmp_path)
    assert len(last.asked) == 1 and got == want and path.read_bytes() == whole


def test_a_finished_run_is_not_answered_again(everything, tmp_path):
    want, _ = go(everything, System(everything.items), tmp_path)
    again = System(everything.items)
    assert go(everything, again, tmp_path)[0] == want and again.asked == []


def test_what_the_model_weighed_is_known_after_a_sitting_without_a_question(everything, tmp_path):
    """The server is asked for it after the first call. A last sitting may have none."""
    want, _ = go(everything, System(everything.items), tmp_path)
    again = System(everything.items)
    again.memory = 0
    assert go(everything, again, tmp_path)[0]["memory"] == want["memory"] == 2_700_000_000


def test_a_damaged_state_is_refused(everything, tmp_path):
    go(everything, System(everything.items), tmp_path)
    (path,) = (tmp_path / "kept").rglob("state.json")
    path.write_bytes(path.read_bytes()[:50])
    with pytest.raises(R.OtherState, match="state.json"):
        go(everything, System(everything.items), tmp_path)


def test_a_run_ends_when_its_time_is_over(everything, tmp_path, monkeypatch):
    now = [0.0]
    system = System(everything.items)
    ask = system.ask

    def slow(prompt):
        now[0] += 20
        return ask(prompt)

    system.ask = slow
    monkeypatch.setattr(R, "clock", lambda: now[0])
    with pytest.raises(Stopped, match="time"):
        go(everything, system, tmp_path, minutes=5)
    # 40 s a question: after seven of them, 280 s, another would end after five minutes
    assert len(system.asked) == 14 and now[0] == 280


def test_only_one_run_at_a_time(everything, tmp_path):
    with session(tmp_path / "kept" / "invented" / "x", "another run"), pytest.raises(Busy):
        go(everything, System(everything.items), tmp_path)


# ------------------------------------------------------------------ the state


def states(m, system=None):
    return R.state_of(m, system or System(m.items))


def test_the_state_changes_with_each_thing_a_result_is_made_from(everything, monkeypatch, tmp_path):
    m, base = everything, states(everything)
    assert set(base) == {"commit", "server", "index", "graph", "questions", "prompt_plain", "prompt_ours",
                         "model", "model_digest", "model_settings"}

    def only(changed: dict, *names: str) -> None:
        assert {k for k in base if base[k] != changed[k]} == set(names)
        assert R.key_of(changed) != R.key_of(base)

    chunk = dataclasses.replace(m.idx.chunks[0], text="Other words.")
    only(states(dataclasses.replace(m, idx=dataclasses.replace(m.idx, chunks=[chunk, *m.idx.chunks[1:]]))),
         "index")
    codes = m.idx.codes.copy()
    codes[3, 1] = 1
    only(states(dataclasses.replace(m, idx=dataclasses.replace(m.idx, codes=codes))), "index")
    fewer = Snapshot(docs=m.snap.docs, edges=m.snap.edges[1:])
    only(states(dataclasses.replace(m, snap=fewer)), "graph")
    only(states(dataclasses.replace(m, graph=Graph(m.snap))), "graph")  # without what the clauses do
    items = [dataclasses.replace(m.items[0], split="test" if m.items[0].split == "dev" else "dev"), *m.items[1:]]
    only(states(dataclasses.replace(m, items=items)), "questions")
    system = System(m.items)
    system.settings = dataclasses.replace(system.settings, options={**system.settings.options, "seed": 1})
    only(states(m, system), "model_settings")
    system = System(m.items)
    system.schema = {"type": "array"}
    only(states(m, system), "model_settings")
    system = System(m.items)
    system.version = "0.0.2"
    only(states(m, system), "server")
    other = tmp_path / "answer_plain.md"
    other.write_text("Answer.")
    monkeypatch.setattr(R, "PLAIN_PROMPT", other)
    only(states(m), "prompt_plain")


def test_a_new_state_starts_afresh(everything, tmp_path, monkeypatch):
    go(everything, System(everything.items), tmp_path)
    monkeypatch.setattr(R, "commit", lambda: "d" * 40)
    again = System(everything.items)
    go(everything, again, tmp_path)
    assert len(again.asked) == 80
    assert len(list((tmp_path / "out").iterdir())) == 2


@pytest.mark.parametrize("name", ["answers.jsonl", "search.jsonl", "state.json"])
def test_what_another_state_left_is_refused(everything, tmp_path, monkeypatch, name):
    go(everything, System(everything.items, plain="dead"), tmp_path)
    (old,) = (tmp_path / "kept").rglob(name)
    data = old.read_bytes()
    monkeypatch.setattr(R, "commit", lambda: "d" * 40)
    with pytest.raises(Stopped):
        go(everything, System(everything.items, stop_after=0), tmp_path)
    (new,) = [p for p in (tmp_path / "kept" / "invented").iterdir()
              if p.is_dir() and p != old.parent]
    (new / name).write_bytes(data)
    with pytest.raises(R.OtherState):
        go(everything, System(everything.items), tmp_path)


def test_a_record_twice_and_a_line_that_is_none_are_refused(everything, tmp_path):
    go(everything, System(everything.items), tmp_path)
    (path,) = (tmp_path / "kept").rglob("answers.jsonl")
    lines = path.read_bytes().split(b"\n")
    path.write_bytes(b"\n".join([lines[0], *lines]))
    with pytest.raises(R.OtherState, match="twice"):
        go(everything, System(everything.items), tmp_path)
    path.write_bytes(b"\n".join([b"{", *lines]))
    with pytest.raises(R.OtherState, match="line 1"):
        go(everything, System(everything.items), tmp_path)


def test_a_search_that_finds_something_else_than_before_stops_the_run(everything, tmp_path, monkeypatch):
    with pytest.raises(Stopped):
        go(everything, System(everything.items, stop_after=1), tmp_path)
    monkeypatch.setattr(R, "search", lambda it, *a: {**found(it), "keywords": found(everything.items[0])["in_force"]})
    with pytest.raises(R.OtherState, match="search"):
        go(everything, System(everything.items), tmp_path)


def test_changes_that_are_not_committed_stop_a_run(tmp_path, monkeypatch):
    monkeypatch.undo()

    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=A", "-c", "user.email=a@example.com",
                        "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / "code.py").write_text("a = 1\n")
    git("add", "code.py")
    git("commit", "-qm", "one")
    assert len(R.commit(tmp_path)) == 40
    (tmp_path / "code.py").write_text("a = 2\n")
    with pytest.raises(Stopped, match="not committed"):
        R.commit(tmp_path)
    git("commit", "-qam", "two")
    (tmp_path / "new.py").write_text("")
    with pytest.raises(Stopped, match="not committed"):
        R.commit(tmp_path)


# ------------------------------------------------------------------ what may leave the machine


def strings(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)
    elif isinstance(value, str):
        yield value


def test_a_result_holds_no_words_of_a_page_a_question_or_an_answer(everything, tmp_path):
    got, _ = go(everything, System(everything.items, plain="dead"), tmp_path)
    assert all(" " not in s and len(s) <= 64 for s in strings(got))
    text = json.dumps(got, ensure_ascii=False).lower()
    for word in ("harbour", "holder", "licence", "exception applies", "₹"):
        assert word not in text


def one(got):
    return next(iter(got["counts"].values()))


@pytest.mark.parametrize("plant", [
    lambda r: one(r)["plain"].update(text="The fee shall be five hundred."),
    lambda r: one(r)["plain"].update(refused="withdrawn"),
    lambda r: r["counts"].update({"The fee shall be five hundred": 1}),
    lambda r: r["state"].update(model="The fee shall be"),
    lambda r: r["state"].update(commit="fee"),
    lambda r: r.update(examples=["the-fee-shall-be"]),
])
def test_words_in_a_result_are_refused(everything, tmp_path, plant):
    got, _ = go(everything, System(everything.items), tmp_path)
    R.only_figures(got)
    plant(got)
    with pytest.raises(ValueError, match="ids, counts and figures") as err:
        R.write_result(tmp_path / "planted.json", got)
    assert "fee" not in str(err.value).lower()
    assert not (tmp_path / "planted.json").exists()


def test_the_log_shows_progress_and_no_score(everything, tmp_path):
    system = System(everything.items, plain="dead")
    _, said = go(everything, system, tmp_path)
    assert len(said) == 41
    _, other = go(everything, System(everything.items), tmp_path / "b")
    # a perfect system and one that is always wrong read the same, but for the name of the folder
    assert [s.replace(str(tmp_path / "b"), "") for s in other] == [s.replace(str(tmp_path), "") for s in said]
    assert "40 of 40" in said[-2]


# ------------------------------------------------------------------ the examples


def test_the_examples_are_picked_by_the_hash_of_their_id(everything, tmp_path):
    import hashlib

    got, _ = go(everything, System(everything.items, plain="dead"), tmp_path)
    main = [it.id for it in everything.items if it.split == "test" and it.type in MAIN_TYPES]
    first = min(main, key=lambda i: hashlib.sha256(f"4563:{i}".encode()).hexdigest())
    assert got["examples"] == {"only_plain": first, "ours_worse": None, "neither": None}
    got, _ = go(everything, System(everything.items, ours="silent"), tmp_path / "b")
    assert got["examples"] == {"only_plain": None, "ours_worse": first, "neither": None}
    got, _ = go(everything, System(everything.items), tmp_path / "c")
    assert got["examples"] == {"only_plain": None, "ours_worse": None, "neither": first}


def test_the_dead_passage_is_one_that_did_not_apply(everything):
    from inforce.measure.count import DID_NOT_APPLY
    from inforce.pipeline.in_force import lines_in_force

    for it in everything.items:
        doc, n = dead(it).split("#")
        assert lines_in_force(everything.graph, doc, [int(n) - 1], it.as_of, None).reason in DID_NOT_APPLY
