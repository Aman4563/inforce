"""The one model that writes the answers of a measurement: local, pinned, and watched.

``config/measure.json`` names it with its digest and settings. A backend that is not in
``inforce.llm.LOCAL`` is refused, and so is a server on another machine: nothing here can reach a
hosted model.

``LocalModel.ask`` raises ``Stopped`` when the measurement cannot go on: the server fails, a prompt
leaves no room for the longest reply, the model or this program takes more memory than is allowed, or
the machine is short of memory at two looks in a row, a minute apart. Then the model is unloaded first.
What was answered before is kept (inforce.measure.run). A reply that was cut at ``num_predict`` is no
reason to stop: it comes back as it is and counts as one that was not in the form asked for.
"""

from __future__ import annotations

import ipaddress
import json
import resource
import subprocess
import sys
import time
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from inforce import llm
from inforce.measure.given import Call

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "measure.json"
REPLY_PATH = ROOT / "tests" / "shared" / "claims_schema.json"  # the form that a reply is held to
MODEL_BYTES_MAX = 4 * 10**9  # what the server says that the model takes, with its context
OWN_BYTES_MAX = 2 * 10**9  # this program, with the index and the models that search
LOOK_EVERY_S = 60
NEEDED = ("temperature", "seed", "num_ctx", "num_predict")
clock = time.monotonic


class Stopped(RuntimeError):
    """The measurement cannot go on now. Run again, it goes on where it was."""


@dataclass(frozen=True)
class Settings:
    backend: str
    model: str
    digest: str
    options: dict[str, Any]
    think: bool | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load(path: str | Path = CONFIG_PATH) -> Settings:
    """The settings in ``path``. LLMConfigError unless they name one local model and leave nothing
    open that changes its answers."""
    try:
        s = Settings(**json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError) as exc:
        raise llm.LLMConfigError(f"{path}: {exc}") from None
    _check(s)
    return s


def _check(s: Settings) -> None:
    if s.backend not in llm.LOCAL:
        raise llm.LLMConfigError(f"backend {s.backend!r}: a measurement asks only a model on this machine "
                                 f"({', '.join(llm.LOCAL)})")
    if not s.model or len(s.digest) != 64:
        raise llm.LLMConfigError("the model needs its name and its whole digest")
    if missing := [k for k in NEEDED if k not in (s.options or {})]:
        raise llm.LLMConfigError(f"the model's options do not say: {', '.join(missing)}")


def _local_url() -> str:
    url = llm.ollama_url()
    host = urlsplit(url).hostname or ""
    try:
        here = ipaddress.ip_address(host).is_loopback
    except ValueError:
        here = host == "localhost"
    if not here:
        raise llm.LLMConfigError(f"the model server at {url} is not on this machine")
    return url


def pressure() -> int:
    """How short this machine is of memory, as macOS puts it: 1 is well, 2 and 4 are not. 1 where
    nothing tells."""
    if sys.platform != "darwin":
        return 1
    got = subprocess.run(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"], capture_output=True,
                         text=True, check=False, timeout=30)
    return int(got.stdout.strip() or 1)


def own_bytes() -> int:
    """The most memory that this program has taken so far."""
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


class LocalModel:
    """``ask`` sends a prompt and returns the reply and what it cost. ``version`` is the server's, and
    ``memory`` the most that the server said the model takes, with its context, in bytes."""

    def __init__(self, settings: Settings, schema: dict[str, Any]) -> None:
        _check(settings)
        self.settings, self.schema, self.url = settings, schema, _local_url()
        llm.check_local_model(settings.model, settings.digest, pinned_in="config/measure.json")
        self.version = str(self._get("version")["version"])
        self.memory = 0
        self._looked: float | None = None
        self._short = False

    def ask(self, prompt: str) -> tuple[str, Call]:
        self._look()
        s, start = self.settings, time.monotonic()
        body = {"model": s.model, "prompt": prompt, "format": self.schema, "stream": False,
                "options": s.options, "truncate": False}  # a prompt that does not fit is refused, not cut
        if s.think is not None:
            body["think"] = s.think
        try:
            r = httpx.post(f"{self.url}/api/generate", json=body, timeout=llm.TIMEOUT_S)
            got = r.json()
            if r.status_code != 200:
                raise Stopped(f"the model server answered {r.status_code}: {str(got.get('error'))[:200]}")
            text, call = got["response"], Call(got["prompt_eval_count"], got["eval_count"],
                                               round(time.monotonic() - start, 1))
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise Stopped(f"the model server failed ({type(exc).__name__})") from None
        if call.tokens_in + s.options["num_predict"] > s.options["num_ctx"]:
            raise Stopped(f"a prompt of {call.tokens_in} tokens leaves no room for the longest reply: "
                          "num_ctx is too small")
        if not self.memory:
            self._weigh()
        return text, call

    def unload(self) -> None:
        """Take the model out of memory."""
        with suppress(httpx.HTTPError):
            httpx.post(f"{self.url}/api/generate", timeout=60,
                       json={"model": self.settings.model, "keep_alive": 0})

    def _get(self, what: str) -> dict[str, Any]:
        try:
            return httpx.get(f"{self.url}/api/{what}", timeout=30).json()
        except (httpx.HTTPError, ValueError) as exc:
            raise Stopped(f"the model server failed ({type(exc).__name__})") from None

    def _stop(self, why: str) -> None:
        self.unload()
        raise Stopped(why)

    def _weigh(self) -> None:
        held = [m.get("size") or 0 for m in self._get("ps").get("models") or []
                if m.get("name") == self.settings.model]
        self.memory = max(self.memory, *held, 0)
        if self.memory >= MODEL_BYTES_MAX:
            self._stop(f"{self.settings.model} takes {self.memory / 1e9:.1f} GB with its context, and less "
                       f"than {MODEL_BYTES_MAX / 1e9:.0f} GB is allowed")

    def _look(self) -> None:
        """At most once a minute: whether there is memory enough to go on."""
        if self._looked is not None and clock() - self._looked < LOOK_EVERY_S:
            return
        self._looked = clock()
        if (own := own_bytes()) > OWN_BYTES_MAX:
            self._stop(f"this program takes {own / 1e9:.1f} GB, and at most {OWN_BYTES_MAX / 1e9:.0f} GB "
                       "is allowed")
        short, self._short = self._short, pressure() > 1
        if short and self._short:
            self._stop("the machine has been short of memory for a minute")


__all__ = ["CONFIG_PATH", "LocalModel", "Settings", "Stopped", "load"]
