"""The local-model side of inforce.llm, against a small fake server on a real port.

The fake answers the two endpoints the runner uses (/api/tags and /api/generate) and records what
it was sent. No model runs here.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from inforce import llm

A, B = "a" * 64, "b" * 64
OPTIONS = {"num_ctx": 4096, "temperature": 0, "seed": 7, "num_predict": 300}
CONFIG = {
    "claude": {"model": "hosted", "cli_version": "9.9.9 (test)"},
    "ollama": {"model": "maker-a:8b", "digest": A, "think": False, "batch_size": 1,
               "options": OPTIONS},
    "ollama_b": {"model": "maker-b:8b", "digest": B, "batch_size": 1, "options": OPTIONS},
}
SCHEMA = {"type": "object", "properties": {"question": {"type": "string"}},
          "required": ["question"]}


def render(batch):
    return "Items: " + json.dumps(batch)


@pytest.fixture
def server(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code, body):
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            srv.gets.append(self.path)
            self._send(200, {"models": srv.models})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            srv.posts.append((self.path, body))
            code, answer = srv.answer(body)
            self._send(code, answer)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.gets, srv.posts = [], []
    srv.models = [{"name": "maker-a:8b", "digest": A}, {"name": "maker-b:8b", "digest": B}]
    srv.reply = {}
    srv.answer = lambda body: (200, {
        "model": body["model"], "response": json.dumps({"question": "What?"}),
        "done_reason": "stop", "prompt_eval_count": 50, "eval_count": 9, **srv.reply})
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("OLLAMA_HOST", f"127.0.0.1:{srv.server_address[1]}")
    yield srv
    srv.shutdown()
    srv.server_close()


def run(items, tmp_path, backend="ollama", config=CONFIG, **kw):
    return llm.run_batch("t", "v1", items, render, backend, cache_dir=tmp_path, config=config,
                         run_date="2026-01-02", **kw)


@pytest.mark.parametrize("value, url", [
    (None, "http://127.0.0.1:11434"),
    ("", "http://127.0.0.1:11434"),
    ("127.0.0.1:11535", "http://127.0.0.1:11535"),
    ("localhost", "http://localhost:11434"),
    ("http://127.0.0.1:9000/", "http://127.0.0.1:9000"),
    ("https://box.local", "https://box.local"),
    ("0.0.0.0:11535", "http://127.0.0.1:11535"),
])
def test_server_address_follows_ollama_host(monkeypatch, value, url):
    if value is None:
        monkeypatch.delenv("OLLAMA_HOST", raising=False)
    else:
        monkeypatch.setenv("OLLAMA_HOST", value)
    assert llm.ollama_url() == url


def test_one_item_per_call_with_the_pinned_settings(server, tmp_path):
    res = run([{"id": "x"}, {"id": "y"}], tmp_path, schema=SCHEMA)
    assert [r.output for r in res] == [{"id": "x", "question": "What?"},
                                       {"id": "y", "question": "What?"}]
    assert all(r.error is None and r.model == "maker-a:8b" and r.cost_usd is None for r in res)
    assert (res[0].tokens_in, res[0].tokens_out) == (50, 9)
    assert [p for p, _ in server.posts] == ["/api/generate"] * 2
    body = server.posts[0][1]
    assert body["model"] == "maker-a:8b" and body["stream"] is False
    assert body["options"] == OPTIONS
    assert body["think"] is False
    assert body["format"] == SCHEMA
    assert body["truncate"] is False  # a prompt that does not fit is an error, never cut silently
    # one item: the model is asked for one object, not for an array it would have to number
    assert "JSON array" not in body["prompt"] and "one JSON object" in body["prompt"]


def test_think_is_left_out_unless_set(server, tmp_path):
    run([{"id": "x"}], tmp_path, "ollama_b")
    body = server.posts[0][1]
    assert body["model"] == "maker-b:8b" and "think" not in body
    assert body["format"] == "json"  # no schema given


def test_the_answers_own_list_field_is_not_taken_for_the_list_of_answers(server, tmp_path):
    server.reply = {"response": json.dumps({"quotes": [{"text": "a"}], "question": "Q?"})}
    (res,) = run([{"id": "x"}], tmp_path)
    assert res.output == {"id": "x", "quotes": [{"text": "a"}], "question": "Q?"}


def test_a_wrong_id_from_a_single_answer_is_corrected(server, tmp_path):
    # one item was asked, so there is nothing the answer could belong to but that item
    server.reply = {"response": json.dumps({"id": "0", "question": "Q?"})}
    (res,) = run([{"id": "x"}], tmp_path)
    assert res.error is None and res.output == {"id": "x", "question": "Q?"}


def test_another_digest_is_refused_before_any_call(server, tmp_path):
    server.models = [{"name": "maker-a:8b", "digest": "c" * 64}]
    with pytest.raises(llm.LLMConfigError, match="maker-a:8b.*cccccccccccc.*aaaaaaaaaaaa"):
        run([{"id": "x"}], tmp_path)
    assert server.posts == [] and not list(tmp_path.iterdir())


def test_a_model_that_is_not_pulled_is_named(server, tmp_path):
    server.models = []
    with pytest.raises(llm.LLMConfigError, match="ollama pull maker-a:8b"):
        run([{"id": "x"}], tmp_path)
    assert server.posts == []


def test_a_server_that_does_not_answer_is_named(monkeypatch, tmp_path):
    monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:1")  # nothing listens there
    with pytest.raises(llm.LLMConfigError, match="http://127.0.0.1:1.*ollama serve"):
        run([{"id": "x"}], tmp_path)
    assert not list(tmp_path.iterdir())


def test_the_digest_is_checked_once_and_not_for_cached_answers(server, tmp_path):
    run([{"id": "x"}, {"id": "y"}], tmp_path)
    assert server.gets == ["/api/tags"]
    again = run([{"id": "x"}, {"id": "y"}], tmp_path)
    assert all(r.cached for r in again) and server.gets == ["/api/tags"]


def test_options_schema_and_digest_are_part_of_the_cache_identity(server, tmp_path):
    run([{"id": "x"}], tmp_path, schema=SCHEMA)
    run([{"id": "x"}], tmp_path, schema=SCHEMA)
    assert len(server.posts) == 1
    other = {**CONFIG, "ollama": {**CONFIG["ollama"], "options": {**OPTIONS, "seed": 8}}}
    run([{"id": "x"}], tmp_path, schema=SCHEMA, config=other)
    assert len(server.posts) == 2
    run([{"id": "x"}], tmp_path, schema={**SCHEMA, "required": []})
    assert len(server.posts) == 3
    run([{"id": "x"}], tmp_path, "ollama_b", schema=SCHEMA)
    assert len(server.posts) == 4


@pytest.mark.parametrize("reply, words", [
    ({"prompt_eval_count": 4096}, "4096 tokens"),  # the prompt filled the whole context
    ({"done_reason": "length"}, "cut off"),  # num_predict ran out in the middle of the answer
])
def test_a_prompt_or_answer_that_did_not_fit_is_an_error(server, tmp_path, reply, words):
    server.reply = reply
    (res,) = run([{"id": "x"}], tmp_path)
    assert res.output is None and words in res.error
    assert not list(tmp_path.glob("*.json"))  # and never cached


def test_the_servers_own_error_text_is_kept(server, tmp_path):
    server.answer = lambda body: (400, {"error": "the input length exceeds the context length"})
    (res,) = run([{"id": "x"}], tmp_path)
    assert "exceeds the context length" in res.error


def test_each_answer_is_reported_as_it_arrives(server, tmp_path):
    seen = []

    def on_result(r):
        seen.append((r.item_id, len(server.posts)))

    run([{"id": "x"}, {"id": "y"}], tmp_path, on_result=on_result)
    assert seen == [("x", 1), ("y", 2)]  # x is handed over before y is asked


def test_hosted_backends_are_named():
    assert llm.HOSTED == {"claude"}
    assert not llm.HOSTED & set(llm.LOCAL)
    assert set(llm.LOCAL) == {"ollama", "ollama_b"}


def test_an_unset_second_backend_is_named(tmp_path):
    config = {"claude": CONFIG["claude"], "ollama": CONFIG["ollama"]}
    with pytest.raises(llm.LLMConfigError, match="ollama_b is not configured"):
        run([{"id": "x"}], tmp_path, "ollama_b", config=config)
