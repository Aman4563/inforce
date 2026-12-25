"""The files that hold the drafts and the owner's answers: whole or untouched, changed one record at
a time, and open in one session at a time."""

from __future__ import annotations

import errno
import json
import os
import signal
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from inforce.eval import files as F

ROOT = Path(__file__).resolve().parents[2]


def other(code: str, *args: str) -> subprocess.Popen:
    """Another process that runs ``code``, with ``args`` in ``sys.argv``."""
    return subprocess.Popen([sys.executable, "-c", code, *args], cwd=ROOT, text=True,
                            stdout=subprocess.PIPE)


# ------------------------------------------------------------------ writing


def test_a_failed_write_leaves_the_old_file_and_nothing_else(tmp_path, monkeypatch):
    path = tmp_path / "items.jsonl"
    F.write_records(path, [{"id": "a"}])
    during = []

    def full(fd):
        during.append(path.read_text())  # written in place, the old text would be gone by now
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(F, "_to_disk", full)
    with pytest.raises(OSError, match="No space"):
        F.write_records(path, [{"id": "a"}, {"id": "b"}])
    assert during == ['{"id": "a"}\n'] and path.read_text() == '{"id": "a"}\n'
    assert [p.name for p in tmp_path.iterdir()] == ["items.jsonl"]


def test_the_new_file_is_on_the_disk_before_it_replaces_the_old(tmp_path, monkeypatch):
    path, steps = tmp_path / "items.jsonl", []
    swap = os.replace

    def flush(fd):
        at = os.fstat(fd)
        steps.append("folder" if stat.S_ISDIR(at.st_mode) else at.st_size)

    monkeypatch.setattr(F, "_to_disk", flush)
    monkeypatch.setattr(F.os, "replace", lambda a, b: (steps.append("swap"), swap(a, b)))
    F.write_records(path, [{"id": "a"}])
    # all of it, then the swap, and the swap itself: a power cut after that loses nothing
    assert steps == [len('{"id": "a"}\n'), "swap", "folder"]


@pytest.mark.parametrize("mark", ["\u2028", "\u2029", "\x85", "\x0b", "\x0c", "\x1e", "\r", "\n",
                                  "\ud83d"])  # the last is half of an emoji
def test_a_record_with_an_odd_character_comes_back_as_it_was(tmp_path, mark):
    path = tmp_path / "items.jsonl"
    records = [{"id": "a", "question": f"one{mark}two"}, {"id": "b"}]
    F.write_records(path, records)
    assert F.read_records(path) == records
    assert len(path.read_text(encoding="utf-8").splitlines()) == 2  # for any other reader too


def test_a_line_that_is_not_json_is_named(tmp_path):
    path = tmp_path / "items.jsonl"
    path.write_text('{"id": "a"}\n{"id": \n')
    with pytest.raises(F.BadFile, match="items.jsonl, line 2"):
        F.read_records(path)


# ------------------------------------------------------------------ changing one record


def test_an_update_starts_from_the_file_as_it_is_now(tmp_path):
    path = tmp_path / "gold" / "drafts.jsonl"
    F.update(path, lambda held: [*held, {"id": "a"}])  # the folder is made on the way
    F.update(path, lambda held: None)  # nothing to change
    F.update(path, lambda held: [*held, {"id": "b"}])
    assert F.read_records(path) == [{"id": "a"}, {"id": "b"}]


def test_updates_from_several_processes_are_all_kept(tmp_path):
    path = tmp_path / "drafts.jsonl"
    code = ("import sys; from inforce.eval.files import update\n"
            "for n in range(20): update(sys.argv[1], lambda r: [*r, {'id': sys.argv[2] + str(n)}])")
    workers = [other(code, str(path), name) for name in "abcd"]
    assert [w.wait(60) for w in workers] == [0] * 4
    assert {r["id"] for r in F.read_records(path)} == {f"{w}{n}" for w in "abcd" for n in range(20)}


# ------------------------------------------------------------------ one session at a time


def test_a_second_session_is_refused_and_told_who_has_it(tmp_path):
    items = tmp_path / "gold" / "items.jsonl"
    with F.session(items, "gold review"), \
            pytest.raises(F.Busy, match=rf"gold review, .*{os.getpid()}"), \
            F.session(items, "gold recheck"):
        pass
    with F.session(items, "gold recheck"):
        pass


def test_a_lock_left_by_a_crash_keeps_nobody_out(tmp_path):
    items = tmp_path / "items.jsonl"
    p = other("import sys, time; from inforce.eval.files import session\n"
              "with session(sys.argv[1], 'gold review'): print('held', flush=True); time.sleep(60)",
              str(items))
    assert p.stdout.readline() == "held\n"
    with pytest.raises(F.Busy), F.session(items, "gold recheck"):
        pass
    p.send_signal(signal.SIGKILL)
    p.wait(10)
    with F.session(items, "gold recheck"):
        pass


def test_a_program_started_in_a_session_does_not_hold_it(tmp_path):
    items = tmp_path / "items.jsonl"
    with F.session(items, "gold review"):  # an editor, say, still open when the session is over
        editor = other("import time; print('open', flush=True); time.sleep(60)")
        editor.stdout.readline()
    try:
        with F.session(items, "gold recheck"):
            pass
    finally:
        editor.kill()
        editor.wait(10)


# ------------------------------------------------------------------ the second copy


OWN = {"accepted.jsonl": "{}\n", "rejected.jsonl": '{"id": "r"}\n', "candidates.jsonl": "drafts\n",
       "drafts.jsonl": "the log\n", "edit-0a1b.json": "half an edit"}


def answers(tmp_path) -> Path:
    """A folder as a review leaves it, with the lock and half a file from a crash."""
    folder = tmp_path / "gold"
    folder.mkdir()
    for name, text in {**OWN, F.LOCK_NAME: "gold review", "accepted.jsonl.tmp": '{"id'}.items():
        (folder / name).write_text(text)
    return folder


def held(place: Path) -> dict[str, str]:
    return {p.name: p.read_text() for p in place.iterdir()}


def test_a_second_copy_holds_the_whole_folder_and_is_private(tmp_path):
    to = tmp_path / "home" / "copies"
    place = F.second_copy(answers(tmp_path), to, "2026-06-01-101500")
    assert place == to / "2026-06-01-101500" and held(place) == OWN
    assert [p.name for p in to.iterdir()] == [place.name]
    assert {stat.S_IMODE(p.stat().st_mode) for p in (to, place)} == {0o700}


def test_an_earlier_copy_is_never_replaced(tmp_path):
    folder, to = answers(tmp_path), tmp_path / "copies"
    first = F.second_copy(folder, to, "2026-06-01-101500")
    (first / ".DS_Store").write_text("the Finder was here")
    # nothing new: the copy that is there is enough
    assert F.second_copy(folder, to, "2026-06-01-111500") == first
    (folder / "accepted.jsonl").write_text("damaged since")
    second = F.second_copy(folder, to, "2026-06-01-101500")  # in the same second
    (first / ".DS_Store").unlink()
    assert held(first) == OWN and held(second)["accepted.jsonl"] == "damaged since"
    # back to what the first one holds: the latest is what counts, so there is a third
    (folder / "accepted.jsonl").write_text(OWN["accepted.jsonl"])
    third = F.second_copy(folder, to, "2026-06-01-121500")
    assert held(third) == OWN and sorted(p.name for p in to.iterdir()) == [
        "2026-06-01-101500", "2026-06-01-101500-2", "2026-06-01-121500"]


@pytest.mark.parametrize("n", range(len(OWN) + 1))
def test_a_copy_that_fails_leaves_nothing_behind(tmp_path, monkeypatch, n):
    folder, to, done = answers(tmp_path), tmp_path / "copies", []

    def full(fd):
        if len(done) == n:
            raise OSError(errno.ENOSPC, "No space left on device")
        done.append(fd)

    monkeypatch.setattr(F, "_to_disk", full)
    with pytest.raises(OSError, match="No space"):
        F.second_copy(folder, to, "2026-06-01-101500")
    assert list(to.iterdir()) == [] and held(folder).keys() > OWN.keys()


def test_a_copy_has_its_name_only_once_it_is_on_the_disk(tmp_path, monkeypatch):
    folder, to, steps = answers(tmp_path), tmp_path / "copies", []
    name = os.rename

    def flush(fd):
        at = os.fstat(fd)
        steps.append(at.st_ino if stat.S_ISDIR(at.st_mode) else "file")
        assert not [p for p in to.glob("2026*")] or "named" in steps

    monkeypatch.setattr(F, "_to_disk", flush)
    monkeypatch.setattr(F.os, "rename", lambda a, b: (steps.append("named"), name(a, b)))
    place = F.second_copy(folder, to, "2026-06-01-101500")
    assert steps == ["file"] * len(OWN) + [place.stat().st_ino, "named", to.stat().st_ino]


def test_a_copy_killed_half_way_is_not_taken_for_one(tmp_path):
    folder, to = answers(tmp_path), tmp_path / "copies"
    half = other("import sys, time; from inforce.eval import files as F\n"
                 "n = []\n"
                 "def stop(fd):\n"
                 "    n.append(fd)\n"
                 "    if len(n) == 2: print('half', flush=True); time.sleep(60)\n"
                 "F._to_disk = stop; F.second_copy(sys.argv[1], sys.argv[2], '2026-06-01-101500')",
                 str(folder), str(to))
    assert half.stdout.readline() == "half\n"
    half.kill()
    half.wait()
    assert [p.name[0] for p in to.iterdir()] == ["."]
    place = F.second_copy(folder, to, "2026-06-01-101500")
    assert place.name == "2026-06-01-101500" and held(place) == OWN


def test_an_empty_folder_needs_no_copy(tmp_path):
    (tmp_path / "gold").mkdir()
    assert F.second_copy(tmp_path / "gold", tmp_path / "copies", "2026-06-01-101500") is None
    assert not (tmp_path / "copies").exists()


# ------------------------------------------------------------------


def test_records_are_plain_json_lines(tmp_path):
    path = tmp_path / "items.jsonl"
    F.write_records(path, [{"b": "₹5 crore", "a": 1}])
    assert path.read_text(encoding="utf-8") == '{"a": 1, "b": "₹5 crore"}\n'
    assert json.loads(path.read_text(encoding="utf-8")) == {"a": 1, "b": "₹5 crore"}
