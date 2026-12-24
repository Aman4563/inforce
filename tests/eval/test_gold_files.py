"""The files that hold the drafts and the owner's answers: whole or untouched, changed one record at
a time, and open in one session at a time."""

from __future__ import annotations

import errno
import json
import os
import signal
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
    monkeypatch.setattr(F, "_to_disk", lambda fd: steps.append(os.fstat(fd).st_size))
    monkeypatch.setattr(F.os, "replace", lambda a, b: (steps.append("swap"), swap(a, b)))
    F.write_records(path, [{"id": "a"}])
    assert steps[:2] == [len('{"id": "a"}\n'), "swap"]  # all of it, and then the swap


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


def test_the_files_a_session_leaves_are_ignored_by_git():
    left = ["eval/gold/.session.lock", "eval/gold/items.jsonl.tmp", "eval/gold/rejected.jsonl.tmp"]
    out = subprocess.run(["git", "check-ignore", *left], cwd=ROOT, capture_output=True, text=True,
                         check=False)
    assert out.stdout.split() == left


def test_records_are_plain_json_lines(tmp_path):
    path = tmp_path / "items.jsonl"
    F.write_records(path, [{"b": "₹5 crore", "a": 1}])
    assert path.read_text(encoding="utf-8") == '{"a": 1, "b": "₹5 crore"}\n'
    assert json.loads(path.read_text(encoding="utf-8")) == {"a": 1, "b": "₹5 crore"}
