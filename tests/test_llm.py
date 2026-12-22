import json
import os
import subprocess
from pathlib import Path

import pytest

from inforce import llm

FIXTURE = Path(__file__).parent / "fixtures" / "llm" / "claude_result.json"
CONFIG = {
    "claude": {"model": "sonnet", "cli_version": "9.9.9 (test)"},
    "ollama": {"model": None, "digest": None},
}


def render(batch):
    return "Items: " + json.dumps(batch)


def claude_stdout(entries, cost=0.5):
    ev = json.loads(FIXTURE.read_text())[0]
    ev["result"] = json.dumps(entries) if not isinstance(entries, str) else entries
    ev["total_cost_usd"] = cost
    return json.dumps([ev])


class Fake:
    def __init__(self, answer=None):
        self.calls = []
        self.answer = answer or (lambda ids: [{"id": i, "ok": True} for i in ids])

    def __call__(self, backend, model, prompt):
        self.calls.append((backend, model, prompt))
        ids = [x["id"] for x in json.loads(prompt.split("Items: ", 1)[1].split("\n\n")[0])]
        return claude_stdout(self.answer(ids))


def run(items, runner, tmp_path, **kw):
    return llm.run_batch(
        "t", "v1", items, render, "claude",
        cache_dir=tmp_path, runner=runner, config=CONFIG, run_date="2026-01-02", **kw,
    )


def mk(n):
    return [{"id": f"i{k}"} for k in range(n)]


def test_batches_of_25(tmp_path):
    fake = Fake()
    res = run(mk(60), fake, tmp_path)
    sizes = [len(json.loads(c[2].split("Items: ", 1)[1].split("\n\n")[0])) for c in fake.calls]
    assert sizes == [25, 25, 10]
    assert [r.item_id for r in res] == [f"i{k}" for k in range(60)]
    assert all(r.error is None for r in res)


def test_cache_hit_skips_call(tmp_path):
    fake = Fake()
    first = run(mk(3), fake, tmp_path)
    again = run(mk(3), fake, tmp_path)
    assert len(fake.calls) == 1
    assert not any(r.cached for r in first) and all(r.cached for r in again)
    assert [r.output for r in again] == [r.output for r in first]
    # a new prompt version is a different key
    llm.run_batch("t", "v2", mk(3), render, "claude", cache_dir=tmp_path, runner=fake, config=CONFIG)
    assert len(fake.calls) == 2
    # cache hits are not calls, so they add no runs.jsonl line
    assert len((tmp_path / "runs.jsonl").read_text().splitlines()) == 2


def test_cost_and_version_recorded(tmp_path):
    def fixture_runner(backend, model, prompt):
        return FIXTURE.read_text()

    res = run([{"id": "a"}], fixture_runner, tmp_path)
    r = res[0]
    assert r.output == {"id": "a", "ok": True}
    assert r.cost_usd == pytest.approx(0.13081199999999998)
    assert r.tokens_in == 2 + 32662 + 0
    assert r.tokens_out == 16
    assert r.model == "claude-sonnet-5-5"
    assert r.cli_version == "9.9.9 (test)"
    assert r.date == "2026-01-02"
    line = json.loads((tmp_path / "runs.jsonl").read_text().splitlines()[0])
    assert line == {
        "task": "t", "model": "claude-sonnet-5-5", "cli_version": "9.9.9 (test)",
        "date": "2026-01-02", "cost_usd": r.cost_usd, "tokens_in": 32664, "tokens_out": 16,
        "cache_read_tokens": 0, "cache_creation_tokens": 32662,
    }


def test_missing_ids_marked(tmp_path):
    res = run(mk(3), Fake(lambda ids: [{"id": "i0"}, {"id": "i2"}]), tmp_path)
    assert [r.error for r in res] == [None, "missing in output", None]
    assert res[1].output is None


def test_invalid_json_retried_once(tmp_path):
    answers = iter(["not json", [{"id": "i0"}]])
    fake = Fake(lambda ids: next(answers))
    res = run(mk(1), fake, tmp_path)
    assert len(fake.calls) == 2 and res[0].error is None
    assert len((tmp_path / "runs.jsonl").read_text().splitlines()) == 2

    always_bad = Fake(lambda ids: "still not json")
    res = run(mk(1), always_bad, tmp_path / "b")
    assert len(always_bad.calls) == 2
    assert res[0].error.startswith("invalid JSON") and res[0].output is None
    assert not list((tmp_path / "b").glob("*.json"))  # failures are not cached


def test_ollama_unconfigured_raises(tmp_path):
    with pytest.raises(llm.LLMConfigError, match="ollama is not configured"):
        llm.run_batch("t", "v1", mk(1), render, "ollama", cache_dir=tmp_path, config=CONFIG)


def test_ollama_body_parsed(tmp_path):
    cfg = {**CONFIG, "ollama": {"model": "m:1", "digest": "abc"}}
    body = json.dumps(
        {"model": "m:1", "response": json.dumps({"r": [{"id": "x"}]}),
         "prompt_eval_count": 7, "eval_count": 3}
    )
    res = llm.run_batch(
        "t", "v1", [{"id": "x"}], render, "ollama",
        cache_dir=tmp_path, runner=lambda b, m, p: body, config=cfg,
    )
    assert res[0].error is None and res[0].cost_usd is None
    assert (res[0].tokens_in, res[0].tokens_out) == (7, 3)


def test_timeout_is_item_error_and_not_cached(tmp_path):
    def boom(backend, model, prompt):
        raise subprocess.TimeoutExpired("claude", 600)

    res = run(mk(2), boom, tmp_path)
    assert all(r.output is None and "timed out" in r.error for r in res)
    assert not list(tmp_path.glob("*.json"))


def test_partial_batch_not_cached(tmp_path):
    fake = Fake(lambda ids: [{"id": "i0"}])
    first = run(mk(2), fake, tmp_path)
    assert first[0].error is None and first[1].error == "missing in output"
    assert not list(tmp_path.glob("*.json"))
    run(mk(2), fake, tmp_path)
    assert len(fake.calls) == 2


def test_cli_version_is_in_cache_key(tmp_path):
    fake = Fake()
    run(mk(1), fake, tmp_path)
    cfg = {**CONFIG, "claude": {**CONFIG["claude"], "cli_version": "10.0.0 (test)"}}
    llm.run_batch("t", "v1", mk(1), render, "claude", cache_dir=tmp_path, runner=fake, config=cfg)
    assert len(fake.calls) == 2


def test_ollama_digest_in_key_and_required(tmp_path):
    body = json.dumps({"model": "m", "response": '[{"id": "x"}]'})
    calls = []

    def r(b, m, p):
        calls.append(1)
        return body

    for digest in ("d1", "d2"):
        cfg = {**CONFIG, "ollama": {"model": "m", "digest": digest}}
        llm.run_batch("t", "v1", [{"id": "x"}], render, "ollama", cache_dir=tmp_path, runner=r, config=cfg)
    assert len(calls) == 2
    with pytest.raises(llm.LLMConfigError):
        llm.run_batch("t", "v1", mk(1), render, "ollama", cache_dir=tmp_path,
                      config={**CONFIG, "ollama": {"model": "m", "digest": None}})


@pytest.mark.parametrize(
    "patch",
    [{"subtype": "error_max_turns"}, {"is_error": True}, {"subtype": "error_during_execution", "result": None}],
)
def test_error_result_is_named_and_cost_logged(tmp_path, patch):
    ev = json.loads(FIXTURE.read_text())[0] | patch
    res = run([{"id": "a"}], lambda b, m, p: json.dumps([ev]), tmp_path)
    assert res[0].output is None and "subtype" in res[0].error and "call failed: 'result'" not in res[0].error
    assert not list(tmp_path.glob("*.json"))
    line = json.loads((tmp_path / "runs.jsonl").read_text().splitlines()[0])
    assert line["cost_usd"] == pytest.approx(0.13081199999999998)


def test_error_result_without_cost_logs_nothing(tmp_path):
    ev = json.loads(FIXTURE.read_text())[0] | {"subtype": "error_max_turns"}
    del ev["total_cost_usd"]
    res = run([{"id": "a"}], lambda b, m, p: json.dumps([ev]), tmp_path)
    assert res[0].error and not (tmp_path / "runs.jsonl").exists()


def test_key_has_no_separator_collision():
    a = llm.cache_key("a|b", "c", "claude", "m", [])
    b = llm.cache_key("a", "b|c", "claude", "m", [])
    assert a != b


def test_corrupt_cache_is_a_miss_and_write_leaves_no_temp(tmp_path):
    fake = Fake()
    run(mk(1), fake, tmp_path)
    (cache,) = tmp_path.glob("*.json")
    cache.write_text("{broken")
    run(mk(1), fake, tmp_path)
    assert len(fake.calls) == 2
    assert [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")] == []


def test_item_ids_validated_before_any_call(tmp_path):
    fake = Fake()
    for bad in ([{"x": 1}], [{"id": "a"}, {"id": "a"}]):
        with pytest.raises(ValueError):
            run(bad, fake, tmp_path)
    assert fake.calls == []


def test_default_runner_passes_the_timeout(monkeypatch):
    seen = {}

    def fake_run(args, **kwargs):
        seen.update(kwargs, args=args)
        return subprocess.CompletedProcess(args, 0, stdout="out", stderr="")

    monkeypatch.setattr(llm.subprocess, "run", fake_run)
    monkeypatch.setenv("CLAUDECODE", "1")
    assert llm.default_runner("claude", "sonnet", "the prompt") == "out"
    assert seen["timeout"] == 600 == llm.TIMEOUT_S
    assert seen["input"] == "the prompt"
    assert seen["args"][:6] == ["claude", "-p", "--output-format", "json", "--model", "sonnet"]
    assert "CLAUDECODE" not in seen["env"]


def test_default_runner_gives_the_cli_nothing_to_act_with(monkeypatch):
    # The prompt carries text from web pages: the CLI gets no tool, no MCP server, no
    # skill, no settings file that could add one, no customisation, and an empty directory.
    seen = {}

    def fake_run(args, **kwargs):
        seen.update(kwargs, args=args)
        seen["cwd_entries"] = os.listdir(kwargs["cwd"])
        return subprocess.CompletedProcess(args, 0, stdout="out", stderr="")

    monkeypatch.setattr(llm.subprocess, "run", fake_run)
    llm.default_runner("claude", "sonnet", "the prompt")
    args = seen["args"]

    def value(flag):
        return args[args.index(flag) + 1]

    assert value("--tools") == "" and value("--setting-sources") == ""
    for flag in ("--strict-mcp-config", "--no-chrome", "--disable-slash-commands",
                 "--safe-mode", "--no-session-persistence"):
        assert flag in args, flag
    assert "--mcp-config" not in args and "--allowedTools" not in args
    assert "--dangerously-skip-permissions" not in args
    assert args[6:] == list(llm.CLAUDE_FLAGS)
    # run from a fresh, empty directory that is removed afterwards
    assert seen["cwd_entries"] == [] and not os.path.exists(seen["cwd"])
    assert Path(seen["cwd"]).resolve() != Path.cwd().resolve()


def test_cli_flags_are_part_of_the_cache_identity(tmp_path, monkeypatch):
    fake = Fake()
    run(mk(1), fake, tmp_path)
    monkeypatch.setattr(llm, "FLAGS_DIGEST", "000000000000")
    run(mk(1), fake, tmp_path)
    assert len(fake.calls) == 2  # other flags, other cache entry
    _, cli_version, tag = llm._backend_settings("claude", CONFIG)
    assert tag == f"{cli_version}+000000000000"


@pytest.mark.parametrize(
    "bad", [[{"id": ["a"]}], [{"id": {"a": 1}}], [{"id": None}], [{"id": True}], [{"id": 1.5}]]
)
def test_item_id_must_be_str_or_int(tmp_path, bad):
    fake = Fake()
    with pytest.raises(ValueError, match="string or an integer"):
        run(bad, fake, tmp_path)
    assert fake.calls == []


def test_ids_that_collide_as_text_are_rejected(tmp_path):
    fake = Fake()
    with pytest.raises(ValueError, match="duplicate"):
        run([{"id": 1}, {"id": "1"}], fake, tmp_path)
    assert fake.calls == []


def test_first_attempt_cost_kept_when_the_retry_times_out(tmp_path):
    answers = iter([claude_stdout("not json", cost=0.25)])

    def runner(backend, model, prompt):
        try:
            return next(answers)
        except StopIteration:
            raise subprocess.TimeoutExpired("claude", 600) from None

    (res,) = run(mk(1), runner, tmp_path)
    assert res.output is None and res.error == "call timed out after 600 s"
    assert res.cost_usd == pytest.approx(0.25)


def test_cost_is_summed_over_a_retry(tmp_path):
    answers = iter([claude_stdout("not json", cost=0.25), claude_stdout([{"id": "i0"}], cost=0.5)])
    (res,) = run(mk(1), lambda b, m, p: next(answers), tmp_path)
    assert res.error is None and res.cost_usd == pytest.approx(0.75)
    costs = [json.loads(x)["cost_usd"] for x in (tmp_path / "runs.jsonl").read_text().splitlines()]
    assert costs == [0.25, 0.5]


def test_httpx_timeout_is_named_without_a_duration(tmp_path):
    import httpx

    cfg = {**CONFIG, "ollama": {"model": "m", "digest": "d"}}

    def slow(backend, model, prompt):
        raise httpx.ReadTimeout("timed out")

    (res,) = llm.run_batch("t", "v1", mk(1), render, "ollama", cache_dir=tmp_path,
                           runner=slow, config=cfg)
    assert res.error == "call timed out (ReadTimeout)"
    assert "600" not in res.error


# ------------------------------------------------------------------ the installed CLI's version


def _cli(monkeypatch, version: str, calls: list, code: int = 0):
    def run(args, **kw):
        calls.append(args)
        if args[1] == "--version":
            return subprocess.CompletedProcess(args, code, stdout=version + "\n", stderr="")
        raise AssertionError("the model was called")

    monkeypatch.setattr(llm.subprocess, "run", run)


def test_a_run_on_another_cli_version_is_refused_before_any_call(tmp_path, monkeypatch):
    calls: list = []
    _cli(monkeypatch, "0.0.1 (other)", calls)
    with pytest.raises(llm.LLMConfigError, match="installed claude CLI is '0.0.1 "):
        llm.run_batch("t", "v1", [{"id": "a"}], str, "claude", cache_dir=tmp_path,
                  config={"claude": {"model": "m", "cli_version": "9.9.9 (test)"}})
    assert calls == [["claude", "--version"]]
    assert not list(tmp_path.iterdir())


def test_the_configured_cli_version_is_accepted(monkeypatch):
    calls: list = []
    _cli(monkeypatch, "9.9.9 (test)", calls)
    llm.check_cli_version("9.9.9 (test)")
    _cli(monkeypatch, "", calls, code=1)
    with pytest.raises(llm.LLMConfigError, match="exited 1"):
        llm.check_cli_version("9.9.9 (test)")
