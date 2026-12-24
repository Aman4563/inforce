"""For every test in this folder: the real gold set, the owner's own files and the second copies of
them stay as they are."""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FOLDERS = (ROOT / "eval" / "gold", ROOT / "data" / "gold")
COPIES = Path.home() / "inforce-answers"  # read before a test can say that home is elsewhere


@pytest.fixture(autouse=True)
def _never_touch_the_gold_set():
    def now() -> dict[Path, bytes | None]:
        copies = COPIES.iterdir() if COPIES.exists() else ()
        return {f: f.read_bytes() for d in FOLDERS for f in d.glob("*.json*")} | dict.fromkeys(copies)

    before = now()
    yield
    assert now() == before, "a test changed the real gold set or the owner's own files"
