"""The JSONL files that hold the drafts and the owner's answers.

More than one program may have them open: a review in one window, a drafting run in another. Four
rules keep an answer from being lost or written twice.

- A file is written whole beside the old one and flushed to the disk before it takes its place, so
  a failure, a closed window or a power cut leaves the old file or the new one, never a mix.
- ``update`` reads the file as it is at that moment, changes what it was asked to and swaps the
  result in, and holds the folder meanwhile. No one writes back a copy read earlier.
- ``session`` lets one review, recheck, reopen or add run at a time. The lock is the operating
  system's and ends with the process that holds it, so a crash leaves nothing to clear by hand.
- ``second_copy`` leaves the folder a second time in another place, whole or not at all, and never
  in place of an earlier copy.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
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
        _names_to_disk(p.parent)


def _names_to_disk(folder: str | Path) -> None:
    """``_to_disk`` for the names in ``folder``: which files it has, not what is in them."""
    fd = os.open(folder, os.O_RDONLY)
    try:
        _to_disk(fd)
    finally:
        os.close(fd)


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


def second_copy(folder: str | Path, to: str | Path, name: str) -> Path | None:
    """Copy the JSON files of ``folder`` into a new folder ``name`` in ``to``, and return it. When
    the latest copy there, by name, holds the same, that one is returned; when there is nothing to
    copy, None. A copy gets its name once all of it is on the disk, so whatever has a name is whole.
    A name that is taken gets a number."""
    def files(of: Path) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in of.glob("*.json*") if p.suffix != ".tmp"}

    held = files(Path(folder))
    if not held:
        return None
    to = Path(to).expanduser().absolute()
    to.mkdir(mode=0o700, parents=True, exist_ok=True)
    copies = sorted(p for p in to.iterdir() if p.is_dir() and not p.name.startswith("."))
    if copies and files(copies[-1]) == held:
        return copies[-1]
    half = Path(tempfile.mkdtemp(prefix=".unfinished-", dir=to))
    try:
        for file, data in held.items():
            with (half / file).open("xb") as f:
                f.write(data)
                f.flush()
                _to_disk(f.fileno())
        _names_to_disk(half)
        place, n = to / name, 1
        while place.exists():
            place, n = to / f"{name}-{n + 1}", n + 1
        os.rename(half, place)
    except BaseException:
        shutil.rmtree(half, ignore_errors=True)
        raise
    with suppress(OSError):  # its name; what is in it is on the disk already
        _names_to_disk(to)
    return place
