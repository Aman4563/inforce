"""For every test in this folder: no process is started and no model server but a test's own is asked."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import httpx
import pytest
import ranx  # noqa: F401 - on Linux its first import starts a process, so it comes before the guard

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests" / p) for p in ("measure", "eval", "graph")]


@pytest.fixture(autouse=True)
def nothing_else_runs(monkeypatch):
    """A test that wants a server names it (``allowed``); any other call fails the test."""
    allowed: set[str] = set()
    ran, asked = subprocess.Popen.__init__, httpx.Client.send

    def start(self, args, *more, **kw):
        assert args and Path(args[0]).name in ("git", "sysctl", "uname"), f"a process was started: {args}"
        return ran(self, args, *more, **kw)

    def send(self, request, **kw):
        assert request.url.netloc.decode() in allowed, f"a server was asked: {request.url}"
        return asked(self, request, **kw)

    monkeypatch.setattr(subprocess.Popen, "__init__", start)
    monkeypatch.setattr(httpx.Client, "send", send)
    return allowed
