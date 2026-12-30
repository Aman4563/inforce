"""The one model that writes the answers: local, pinned and watched. A small server on this machine
stands in for the real one."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from inforce import llm
from inforce.measure import model as M

PIN = "a" * 64
OPTIONS = {"num_ctx": 6144, "num_predict": 1536, "temperature": 0, "seed": 4563}
SETTINGS = {"backend": "ollama", "model": "maker:3b", "digest": PIN, "options": OPTIONS, "think": None}
GOOD = {"response": '{"claims": []}', "prompt_eval_count": 3000, "eval_count": 40, "done_reason": "stop"}


@pytest.fixture
def server(monkeypatch, nothing_else_runs):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: dict) -> None:
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            self._send(200, {"/api/tags": {"models": srv.held}, "/api/version": {"version": "0.40.17"},
                             "/api/ps": {"models": srv.loaded}}[self.path])

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            srv.posts.append(body)
            self._send(srv.code, srv.reply(body) if callable(srv.reply) else srv.reply)

        def log_message(self, *a) -> None:
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.held, srv.posts, srv.code, srv.reply = [{"name": "maker:3b", "digest": PIN}], [], 200, dict(GOOD)
    srv.loaded = [{"name": "maker:3b", "size": 2_700_000_000}]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    address = f"127.0.0.1:{srv.server_address[1]}"
    nothing_else_runs.add(address)
    monkeypatch.setenv("OLLAMA_HOST", address)
    monkeypatch.setattr(M, "pressure", lambda: 1)
    monkeypatch.setattr(M, "own_bytes", lambda: 300_000_000)  # all the tests together can take more
    yield srv
    srv.shutdown()
    srv.server_close()


def config(tmp_path, **over):
    path = tmp_path / "measure.json"
    path.write_text(json.dumps({**SETTINGS, **over}))
    return path


# ------------------------------------------------------------------ which model


@pytest.mark.parametrize("backend", ["claude", "openai", "", None, "Ollama"])
def test_only_a_local_backend_is_taken(tmp_path, backend):
    with pytest.raises(llm.LLMConfigError, match="this machine"):
        M.load(config(tmp_path, backend=backend))


def test_the_hosted_one_is_not_reached_by_any_other_way(tmp_path):
    """Not by settings made by hand either: nothing is started and nothing is asked."""
    settings = M.Settings("claude", "maker:3b", PIN, OPTIONS, None)
    with pytest.raises(llm.LLMConfigError, match="this machine"):
        M.LocalModel(settings, {})


@pytest.mark.parametrize("host", ["10.0.0.5", "https://models.example.com", "example.com:11434",
                                  "http://127.0.0.1.example.com:1"])
def test_a_server_elsewhere_is_refused(tmp_path, monkeypatch, host):
    monkeypatch.setenv("OLLAMA_HOST", host)
    with pytest.raises(llm.LLMConfigError, match="not on this machine"):
        M.LocalModel(M.load(config(tmp_path)), {})


@pytest.mark.parametrize("over", [{"model": ""}, {"digest": "abc"}, {"options": {"num_ctx": 6144}},
                                  {"extra": 1}])
def test_settings_that_leave_something_open_are_refused(tmp_path, over):
    with pytest.raises(llm.LLMConfigError):
        M.load(config(tmp_path, **over))


def test_another_model_under_the_same_name_is_refused(server, tmp_path):
    server.held = [{"name": "maker:3b", "digest": "b" * 64}]
    with pytest.raises(llm.LLMConfigError, match="pins"):
        M.LocalModel(M.load(config(tmp_path)), {})
    assert server.posts == []


@pytest.mark.parametrize("sign", ["remote_host", "remote_model"])
def test_a_model_that_the_server_only_passes_on_is_refused(server, tmp_path, sign):
    """The server is on this machine, the model is not."""
    server.held = [{"name": "maker:3b", "digest": PIN, sign: "elsewhere"}]
    with pytest.raises(llm.LLMConfigError, match="not on this machine"):
        M.LocalModel(M.load(config(tmp_path)), {})
    assert server.posts == []


def test_the_file_in_the_repository_names_a_local_model_with_its_digest():
    s = M.load()
    assert s.backend in llm.LOCAL and len(s.digest) == 64
    assert s.options["temperature"] == 0 and s.options["seed"] == 4563
    pinned = llm.load_config()
    assert (s.model, s.digest) in {(pinned[b]["model"], pinned[b]["digest"]) for b in llm.LOCAL}


def test_the_other_candidate_is_asked_in_the_same_way():
    """Until the choice is made, and with nothing different but the model and that it is not to think first."""
    one, other = M.load(), M.load(M.CONFIG_PATH.with_name("measure-other.json"))
    assert one.options == other.options and one.digest != other.digest
    pinned = llm.load_config()
    assert {(s.backend, s.model, s.digest, s.think) for s in (one, other)} == {
        (b, pinned[b]["model"], pinned[b]["digest"], pinned[b].get("think")) for b in llm.LOCAL}


PROXIES = ("http_proxy", "https_proxy", "all_proxy", "no_proxy")


@pytest.mark.parametrize("name", [n for low in PROXIES[:3] for n in (low, low.upper())])
def test_no_prompt_goes_to_a_proxy_that_the_environment_names(server, tmp_path, monkeypatch, name):
    """A prompt holds RBI's text, and a proxy can be anywhere. Both modules that ask the server are tried."""
    seen = []

    class Proxy(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append(self.path)
            self.send_response(502)
            self.send_header("content-length", "0")
            self.end_headers()

        do_POST = do_GET

        def log_message(self, *a) -> None:
            pass

    proxy = ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    for low in PROXIES:
        monkeypatch.delenv(low, raising=False)
        monkeypatch.delenv(low.upper(), raising=False)
    monkeypatch.setenv(name, f"http://127.0.0.1:{proxy.server_address[1]}")
    try:
        m = M.LocalModel(M.load(config(tmp_path)), {})
        m.ask("from the measurement")
        m.unload()
        llm.default_runner("ollama", "maker:3b", "from the project", settings={})
    finally:
        proxy.shutdown()
        proxy.server_close()
    assert seen == []
    assert [p["prompt"] for p in server.posts if "prompt" in p] == ["from the measurement", "from the project"]


# ------------------------------------------------------------------ what it is asked, and what comes back


def test_a_prompt_is_sent_whole_with_the_settings_and_the_form(server, tmp_path):
    schema = {"type": "object"}
    m = M.LocalModel(M.load(config(tmp_path, think=False)), schema)
    assert m.version == "0.40.17"
    text, call = m.ask("What?")
    assert text == GOOD["response"] and (call.tokens_in, call.tokens_out) == (3000, 40)
    assert call.seconds >= 0
    (sent,) = server.posts
    assert sent["prompt"] == "What?" and sent["options"] == OPTIONS and sent["format"] == schema
    assert sent["truncate"] is False and sent["think"] is False


def test_a_reply_that_was_cut_comes_back_as_it_is(server, tmp_path):
    """It then counts as one that was not in the form asked for."""
    server.reply = {**GOOD, "response": '{"claims": [{"te', "eval_count": 1536, "done_reason": "length"}
    text, _ = M.LocalModel(M.load(config(tmp_path)), {}).ask("What?")
    assert text == '{"claims": [{"te'


@pytest.mark.parametrize("code, reply", [
    (500, {"error": "out of memory"}), (400, {"error": "the prompt is too long"}), (200, {"nothing": 1}),
])
def test_a_server_that_fails_stops_the_run(server, tmp_path, code, reply):
    server.code, server.reply = code, reply
    with pytest.raises(M.Stopped, match="the model server"):
        M.LocalModel(M.load(config(tmp_path)), {}).ask("What?")


def test_a_server_that_is_gone_stops_the_run(server, tmp_path, monkeypatch):
    m = M.LocalModel(M.load(config(tmp_path)), {})
    server.shutdown()
    server.server_close()
    with pytest.raises(M.Stopped, match="the model server"):
        m.ask("What?")


def test_a_prompt_that_leaves_no_room_for_the_longest_reply_stops_the_run(server, tmp_path):
    server.reply = {**GOOD, "prompt_eval_count": 6144 - 1536 + 1}
    with pytest.raises(M.Stopped, match="num_ctx"):
        M.LocalModel(M.load(config(tmp_path)), {}).ask("What?")
    server.reply = {**GOOD, "prompt_eval_count": 6144 - 1536}
    M.LocalModel(M.load(config(tmp_path)), {}).ask("What?")


# ------------------------------------------------------------------ memory


def test_the_model_and_this_program_together_may_take_so_much_and_no_more(server, tmp_path, monkeypatch):
    m = M.LocalModel(M.load(config(tmp_path)), {})
    m.ask("What?")
    assert m.memory == 2_700_000_000
    monkeypatch.setattr(M, "own_bytes", lambda: M.BYTES_MAX - 2_700_000_000)
    M.LocalModel(M.load(config(tmp_path)), {}).ask("What?")
    monkeypatch.setattr(M, "own_bytes", lambda: M.BYTES_MAX - 2_700_000_000 + 1)
    with pytest.raises(M.Stopped, match="GB"):
        M.LocalModel(M.load(config(tmp_path)), {}).ask("What?")
    assert server.posts[-1]["keep_alive"] == 0  # and it is no longer in memory


def test_what_this_program_takes_is_looked_at_again_later(server, tmp_path, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(M, "clock", lambda: now[0])
    m = M.LocalModel(M.load(config(tmp_path)), {})
    m.ask("one")
    monkeypatch.setattr(M, "own_bytes", lambda: 1_400_000_000)
    now[0] = 61
    with pytest.raises(M.Stopped, match="GB"):
        m.ask("two")
    assert [p["prompt"] for p in server.posts if "prompt" in p] == ["one"]


def test_the_run_stops_when_memory_is_short_twice_in_a_row(server, tmp_path, monkeypatch):
    now, level = [0.0], [2]
    monkeypatch.setattr(M, "pressure", lambda: level[0])
    monkeypatch.setattr(M, "clock", lambda: now[0])
    m = M.LocalModel(M.load(config(tmp_path)), {})
    m.ask("one")
    now[0] = 30
    m.ask("two")  # not yet a minute
    now[0], level[0] = 70, 1
    m.ask("three")  # better again
    now[0], level[0] = 140, 2
    m.ask("four")
    now[0] = 210
    with pytest.raises(M.Stopped, match="short of memory"):
        m.ask("five")
    assert [p["prompt"] for p in server.posts if "prompt" in p] == ["one", "two", "three", "four"]
    assert server.posts[-1]["keep_alive"] == 0


def test_what_the_machine_says_of_itself_is_read():
    assert 10_000_000 < M.own_bytes() < 100_000_000_000
    assert M.pressure() in (1, 2, 4)
