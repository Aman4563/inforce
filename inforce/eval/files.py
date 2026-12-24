"""The JSONL files that hold the drafts and the owner's answers.

More than one program may have them open: a review in one window, a drafting run in another. Three
rules keep an answer from being lost or written twice.

- A file is written whole beside the old one and flushed to the disk before it takes its place, so
  a failure, a closed window or a power cut leaves the old file or the new one, never a mix.
- ``update`` reads the file as it is at that moment, changes what it was asked to and swaps the
  result in, and holds the folder meanwhile. No one writes back a copy read earlier.
- ``session`` lets one review, recheck, reopen or add run at a time. The lock is the operating
  system's and ends with the process that holds it, so a crash leaves nothing to clear by hand.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from datetime import datetime
from pathlib import Path
from typing import Any

Record = dict[str, Any]
LOCK_NAME = ".session.lock"
# Written as escapes: some readers end a line at the first three, and half of a pair is no text.
_ESCAPED = {c: f"\\u{c:04x}" for c in (0x85, 0x2028, 0x2029, *range(0xD800, 0xE000))}


class Busy(RuntimeError):
    """Another session has the question set open."""


class BadFile(ValueError):
    """A line of the file is not a JSON record."""


def read_records(path: str | Path) -> list[Record]:
    """The records of a JSONL file, none when there is no file. ``BadFile`` names a bad line."""
    p = Path(path)
    if not p.exists():
        return []
    out = []
    for n, line in enumerate(p.read_text(encoding="utf-8").split("\n"), 1):
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError as exc:
                raise BadFile(f"{p}, line {n} is not JSON: {exc}") from None
    return out


def write_records(path: str | Path, records: Iterable[Record]) -> None:
    """Write a JSONL file whole, or leave the one there as it was."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    try:
        with tmp.open("w", encoding="utf-8") as f:
            for r in records:
                f.write(json.dumps(r, ensure_ascii=False, sort_keys=True).translate(_ESCAPED)
                        + "\n")
            f.flush()
            _to_disk(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    with suppress(OSError):  # the swap itself; the answer is in one file or the other by now
        folder = os.open(p.parent, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)


def _to_disk(fd: int) -> None:
    """Return once what was written to ``fd`` is on the disk, not in a cache of the drive."""
    if sys.platform == "darwin":  # where fsync stops at the drive's cache
        import fcntl

        with suppress(OSError):
            fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
            return
    os.fsync(fd)


def update(path: str | Path, change: Callable[[list[Record]], list[Record] | None]) -> None:
    """Replace the records of ``path`` with what ``change`` makes of those there now; None leaves
    the file alone. ``change`` must not call ``update`` on a file of the same folder."""
    import fcntl

    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    folder = os.open(p.parent, os.O_RDONLY)
    try:
        fcntl.flock(folder, fcntl.LOCK_EX)
        records = change(read_records(p))
        if records is not None:
            write_records(p, records)
    finally:
        os.close(folder)  # and with it the lock


@contextmanager
def session(items_path: str | Path, name: str) -> Iterator[None]:
    """Hold the question set of ``items_path`` for the command ``name``. ``Busy`` says who has it."""
    import fcntl

    lock = Path(items_path).parent / LOCK_NAME
    lock.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            who = os.read(fd, 200).decode(errors="replace").strip() or "just started"
            raise Busy(f"the question set is open in another window ({who}); "
                       "finish there or close it first") from None
        os.ftruncate(fd, 0)
        os.pwrite(fd, f"{name}, since {datetime.now():%H:%M}, process {os.getpid()}".encode(), 0)
        yield
    finally:
        os.close(fd)
