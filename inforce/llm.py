"""Cached, batched offline LLM runner.

`run_batch` sends items to a model in batches of at most BATCH_SIZE, one call per batch, and
returns one `LLMResult` per item. Everything is meant to be auditable and repeatable:

- The cache key is sha256(task|prompt_version|backend|model|canonical JSON of the batch), so a
  changed prompt version, model or item set never reuses an old answer. Only parsed, successful
  batches are cached.
- Every model call (including a retry) appends a line to `<cache_dir>/runs.jsonl` with the task,
  model, CLI version, date, cost and token counts.
- Output that is not valid JSON gets one retry; after that every item in the batch carries an error.
- An item the model left out of its answer gets the error "missing in output".

Backends: `claude` runs `claude -p --output-format json --model <m>` with the prompt on stdin;
`ollama` posts to the local server's /api/generate. Models and the CLI version come from
config/llm.json. A runner is any callable `(backend, model, prompt) -> str` returning the raw
stdout (claude) or response body (ollama); tests pass a fake one.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import httpx

BATCH_SIZE = 25
OLLAMA_URL = "http://localhost:11434/api/generate"
CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "llm.json"

Backend = Literal["claude", "ollama"]
Runner = Callable[[str, str, str], str]

INSTRUCTION = (
    "Reply with only a JSON array and nothing else. It must hold exactly one object for each "
    'item above, and each object must carry that item\'s "id" unchanged.'
)


class LLMConfigError(RuntimeError):
    """The chosen backend is not configured."""


@dataclass
class LLMResult:
    item_id: str
    output: dict | None
    error: str | None
    model: str | None
    cli_version: str | None
    date: str
    cost_usd: float | None
    tokens_in: int | None
    tokens_out: int | None
    cached: bool


@dataclass
class _Call:
    text: str
    model: str | None
    cost_usd: float | None
    tokens_in: int | None
    tokens_out: int | None


def load_config(path: Path = CONFIG_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _backend_settings(backend: str, config: dict) -> tuple[str, str | None]:
    """Return (model, cli_version) for the backend, or raise if it is not configured."""
    if backend == "claude":
        c = config["claude"]
        return c["model"], c["cli_version"]
    if backend == "ollama":
        model = config["ollama"].get("model")
        if not model:
            raise LLMConfigError(
                "ollama is not configured: set ollama.model and ollama.digest in config/llm.json"
            )
        return model, None
    raise ValueError(f"unknown backend {backend!r}")


def _today_ist() -> str:
    return datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def cache_key(task: str, prompt_version: str, backend: str, model: str, batch: list[dict]) -> str:
    raw = "|".join([task, prompt_version, backend, model, canonical_json(batch)])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def default_runner(backend: str, model: str, prompt: str) -> str:
    if backend == "claude":
        # The CLI refuses to nest inside another agent session; drop those markers.
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "CLAUDE_CODE", "AI_AGENT")}
        p = subprocess.run(
            ["claude", "-p", "--output-format", "json", "--model", model],
            input=prompt, capture_output=True, text=True, env=env, check=False,
        )
        if p.returncode != 0:
            raise RuntimeError(f"claude exited {p.returncode}: {p.stderr.strip()[:300]}")
        return p.stdout
    if backend == "ollama":
        r = httpx.post(
            OLLAMA_URL,
            json={"model": model, "prompt": prompt, "format": "json", "stream": False},
            timeout=600,
        )
        r.raise_for_status()
        return r.text
    raise ValueError(f"unknown backend {backend!r}")


def _parse_claude(stdout: str) -> _Call:
    data = json.loads(stdout)
    if isinstance(data, list):  # the CLI may print the event list; the result event is last
        events = [e for e in data if isinstance(e, dict) and e.get("type") == "result"]
        if not events:
            raise ValueError("no result event in claude output")
        data = events[-1]
    if data.get("is_error"):
        raise RuntimeError(f"claude reported an error: {str(data.get('result'))[:300]}")
    usage = data.get("usage") or {}
    tin = sum(
        usage.get(k) or 0
        for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    )
    models = list((data.get("modelUsage") or {}).keys())
    return _Call(
        text=data["result"],
        model=models[0] if len(models) == 1 else None,
        cost_usd=data.get("total_cost_usd"),
        tokens_in=tin if usage else None,
        tokens_out=usage.get("output_tokens") if usage else None,
    )


def _parse_ollama(body: str) -> _Call:
    data = json.loads(body)
    return _Call(
        text=data["response"],
        model=data.get("model"),
        cost_usd=None,
        tokens_in=data.get("prompt_eval_count"),
        tokens_out=data.get("eval_count"),
    )


def _entries(text: str) -> list[dict]:
    """Parse the model's answer into a list of objects. Raises ValueError if it is not one."""
    data = json.loads(text)
    if isinstance(data, dict):  # JSON mode may wrap the array in a single-key object
        lists = [v for v in data.values() if isinstance(v, list)]
        if len(lists) == 1:
            data = lists[0]
    if not isinstance(data, list) or not all(isinstance(e, dict) for e in data):
        raise ValueError("expected a JSON array of objects")
    return data


def _append_run(cache_dir: Path, rec: dict) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    with (cache_dir / "runs.jsonl").open("a", encoding="utf-8") as f:
        f.write(canonical_json(rec) + "\n")


def _results(batch, entries, meta, cached) -> list[LLMResult]:
    by_id = {str(e["id"]): e for e in entries if "id" in e}
    out = []
    for item in batch:
        e = by_id.get(str(item["id"]))
        out.append(
            LLMResult(
                item_id=item["id"],
                output=e,
                error=None if e is not None else "missing in output",
                cached=cached,
                **meta,
            )
        )
    return out


def run_batch(
    task: str,
    prompt_version: str,
    items: list[dict],
    render: Callable[[list[dict]], str],
    backend: Backend,
    *,
    cache_dir: Path = Path("data/cache/llm"),
    runner: Runner | None = None,
    config: dict | None = None,
    run_date: str | None = None,
) -> list[LLMResult]:
    cache_dir = Path(cache_dir)
    runner = runner or default_runner
    model, cli_version = _backend_settings(backend, config or load_config())
    date = run_date or _today_ist()
    results: list[LLMResult] = []

    for start in range(0, len(items), BATCH_SIZE):
        batch = items[start : start + BATCH_SIZE]
        key = cache_key(task, prompt_version, backend, model, batch)
        path = cache_dir / f"{key}.json"
        if path.exists():
            hit = json.loads(path.read_text(encoding="utf-8"))
            results += _results(batch, hit["entries"], hit["meta"], cached=True)
            continue

        prompt = f"{render(batch)}\n\n{INSTRUCTION}"
        parse = _parse_claude if backend == "claude" else _parse_ollama
        entries, call, error = None, None, None
        for _attempt in range(2):
            try:
                call = parse(runner(backend, model, prompt))
            except Exception as e:  # noqa: BLE001 - any runner or envelope failure becomes an item error
                call, error = None, f"call failed: {e}"
                break
            _append_run(
                cache_dir,
                {
                    "task": task,
                    "model": call.model or model,
                    "cli_version": cli_version,
                    "date": date,
                    "cost_usd": call.cost_usd,
                    "tokens_in": call.tokens_in,
                    "tokens_out": call.tokens_out,
                },
            )
            try:
                entries = _entries(call.text)
                error = None
                break
            except ValueError as e:  # json.JSONDecodeError is a ValueError
                error = f"invalid JSON: {e}"

        meta = {
            "model": (call.model if call else None) or model,
            "cli_version": cli_version,
            "date": date,
            "cost_usd": call.cost_usd if call else None,
            "tokens_in": call.tokens_in if call else None,
            "tokens_out": call.tokens_out if call else None,
        }
        if entries is None:
            results += [
                LLMResult(item_id=i["id"], output=None, error=error, cached=False, **meta)
                for i in batch
            ]
            continue
        cache_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(canonical_json({"entries": entries, "meta": meta}), encoding="utf-8")
        results += _results(batch, entries, meta, cached=False)
    return results


def result_dict(r: LLMResult) -> dict:
    return asdict(r)
