"""corpus.lock: a JSON Lines record of what was fetched, one entry per document."""

from __future__ import annotations

import dataclasses
import json
import os
import tempfile
from pathlib import Path
from typing import Literal

from inforce.models import LockEntry

DEFAULT_RAW_DIR = Path("data/raw")

UpsertState = Literal["new", "changed", "unchanged"]


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class Lock:
    def __init__(self, path: Path, raw_dir: Path, entries: dict[str, LockEntry]) -> None:
        self.path = path
        self.raw_dir = raw_dir
        self.entries = entries

    @classmethod
    def load(cls, path: str | Path, raw_dir: str | Path = DEFAULT_RAW_DIR) -> Lock:
        path = Path(path)
        entries: dict[str, LockEntry] = {}
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    entry = LockEntry.from_dict(json.loads(line))
                    entries[entry.doc_key] = entry
        return cls(path, Path(raw_dir), entries)

    def raw_path(self, doc_key: str) -> Path:
        return self.raw_dir / (doc_key.replace(":", "_") + ".html")

    def upsert(self, entry: LockEntry, body: bytes | None = None) -> UpsertState:
        """Record a fetch. Only an ``ok`` entry replaces hashes and the raw file.

        Any other status (blocked, not_modified, gone, not_html) keeps the last good
        hashes, validators and raw file, and updates only status and fetched_on.
        """
        old = self.entries.get(entry.doc_key)
        if entry.status != "ok":
            if old is None:
                self.entries[entry.doc_key] = entry
                return "new"
            self.entries[entry.doc_key] = dataclasses.replace(
                old, status=entry.status, fetched_on=entry.fetched_on
            )
            return "unchanged"

        if body is not None:
            _atomic_write(self.raw_path(entry.doc_key), body)
        entry = dataclasses.replace(entry, first_seen=old.first_seen if old else entry.first_seen)
        self.entries[entry.doc_key] = entry
        if old is None or old.content_sha256 is None:
            return "new"
        return "unchanged" if old.content_sha256 == entry.content_sha256 else "changed"

    def save(self) -> None:
        lines = [
            json.dumps(self.entries[key].to_dict(), sort_keys=True, ensure_ascii=False)
            for key in sorted(self.entries)
        ]
        _atomic_write(self.path, ("\n".join(lines) + "\n" if lines else "").encode("utf-8"))
