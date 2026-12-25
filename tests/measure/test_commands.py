"""``inforce measure run`` and ``inforce measure report``: what stops them before anything is read, started
or asked, and one whole run on the invented pages with the real search and a stand-in for the model."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from test_model import SETTINGS, server  # noqa: F401 - a fixture
from typer.main import get_command
from typer.testing import CliRunner

from inforce import cli
from inforce.index import build
from inforce.measure import material, run
from inforce.measure.model import Stopped

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def here(tmp_path, monkeypatch):
    """An empty folder with the repository's public question set as it is."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run, "commit", lambda: "c" * 40)
    (tmp_path / "eval" / "gold").mkdir(parents=True)
    shutil.copy(ROOT / "eval" / "gold" / "items.jsonl", tmp_path / "eval" / "gold")
    return tmp_path


def call(*args):
    got = CliRunner().invoke(cli.app, ["measure", *args], catch_exceptions=False)
    return got.exit_code, " ".join(got.output.split())


@pytest.fixture
def nothing_is_read(monkeypatch):
    def fail(*_a, **_k):
        raise AssertionError("something was read")

    for name in ("invented_material", "confirmed_material"):
        monkeypatch.setattr(material, name, fail)


@pytest.mark.parametrize("more", [[], ["--invented"], ["--part", "test"]])
def test_the_hosted_backend_is_refused_before_anything_else(here, nothing_is_read, more):
    path = here / "other.json"
    path.write_text(json.dumps({**SETTINGS, "backend": "claude"}))
    code, said = call("run", "--config", str(path), *more)
    assert code == 1 and "asks only a model on this machine" in said


def test_no_option_takes_a_backend():
    command = get_command(cli.app).commands["measure"].commands["run"]
    options = {name for p in command.params for name in p.opts}
    assert options == {"--part", "--invented", "--minutes", "--config", "--items", "--accepted",
                       "--rejected", "--snapshot"}


def test_without_confirmed_questions_nothing_starts(here):
    """The set in the repository is empty until the owner has confirmed the first."""
    (here / "eval" / "gold" / "items.jsonl").write_text("")
    code, said = call("run")
    assert code == 1 and "there is no confirmed question" in said


def test_public_questions_without_the_owners_answers_are_refused(here):
    (here / "eval" / "gold" / "items.jsonl").write_text('{"id": "g-0123456789"}\n')
    code, said = call("run")
    assert code == 1 and "the owner's answers are not here" in said


def test_changes_that_are_not_committed_stop_it_before_the_pages_are_read(here, nothing_is_read, monkeypatch):
    def changed():
        raise Stopped("there are changes that are not committed")

    monkeypatch.setattr(run, "commit", changed)
    code, said = call("run", "--invented")
    assert code == 1 and "not committed" in said


def test_there_are_two_parts(here, nothing_is_read):
    code, said = call("run", "--part", "both")
    assert code == 1 and "dev or test" in said


def test_a_whole_run_on_the_invented_pages(here, server, monkeypatch):  # noqa: F811
    """The search is the real one. The stand-in quotes the start of the first passage it is shown."""
    config = here / "measure.json"
    config.write_text(json.dumps(SETTINGS))
    made = material.invented_material
    monkeypatch.setattr(material, "invented_material", lambda folder: made(folder, each=2))
    prompts = []

    def reply(body):
        if "prompt" not in body:
            return {}
        prompts.append(body["prompt"])
        passage = body["prompt"][body["prompt"].index('"id": "rbi:') :]
        quote = passage.split('"text": "')[1][:60].rsplit(" ", 1)[0]
        claims = [{"text": "So.", "chunk_id": passage[7:].split('"')[0], "quote": quote}]
        return {"response": json.dumps({"claims": claims, "refuse": False, "need_more": None}),
                "prompt_eval_count": 3000, "eval_count": 40}

    server.reply = reply
    code, said = call("run", "--invented", "--part", "test", "--config", str(config))
    assert code == 0, said
    (path,) = (here / "eval" / "out").iterdir()
    got = json.loads(path.read_text())
    assert got["about"] == "invented" and got["state"]["model"] == "maker:3b"
    assert server.posts[-1]["keep_alive"] == 0  # the model is out of memory again
    plain = [p for p in prompts if '"issued"' in p]
    assert plain and len(plain) < len(prompts)
    assert not any(word in p for p in plain for word in ('"status"', '"under"', '"superseded'))
    rows = [q["search"]["in_force"] for q in got["counts"].values() if q["search"]["in_force"]]
    # a passage that stays can hold one paragraph that was replaced, but not only such ones
    assert rows and not any(r["old_whole_at_5"] for r in rows)
    before = [q["search"]["reranker"] for q in got["counts"].values() if q["search"]["reranker"]]
    assert all(r["old_whole_at_5"] for r in before)  # every trade has an older book that says nearly the same
    code, said = call("report", str(path))
    assert code == 0 and "A rehearsal on invented pages and questions" in said
    asked = len(server.posts)
    code, said = call("run", "--invented", "--part", "test", "--config", str(config))
    assert code == 0 and len([p for p in server.posts[asked:] if "prompt" in p]) == 0  # all is there


def test_a_run_stops_in_one_line(here, server):  # noqa: F811
    config = here / "measure.json"
    config.write_text(json.dumps({**SETTINGS, "digest": "b" * 64}))
    code, said = call("run", "--invented", "--config", str(config))
    assert code == 1 and said.startswith("stopped: ") and "pins" in said


def test_a_report_of_something_else_is_refused(here):
    (here / "x.json").write_text("{}")
    code, said = call("report", "x.json")
    assert code == 1 and "is not the result of a measurement" in said


def test_the_index_of_a_run_is_that_of_the_pages(here):
    m = material.invented_material(here / "a", each=1)
    assert isinstance(m.idx, build.IndexBundle) and {c.doc_id for c in m.idx.chunks} == set(m.graph.docs)
    assert m.about == "invented" and len(m.items) == 6
    assert run.Material is material.Material
