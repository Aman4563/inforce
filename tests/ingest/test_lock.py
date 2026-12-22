import json
import os
from pathlib import Path

import pytest

from inforce.ingest.lock import Lock
from inforce.models import LockEntry


def entry(doc_key="rbi:md:12943", content="c1", raw="r1", status="ok", **kw) -> LockEntry:
    base = {
        "doc_key": doc_key,
        "url": "https://www.rbi.org.in/x",
        "fetched_on": "2026-12-22",
        "first_seen": "2026-12-22",
        "raw_sha256": raw,
        "content_sha256": content,
        "etag": None,
        "last_modified": None,
        "status": status,
    }
    base.update(kw)
    return LockEntry(**base)


def make_lock(tmp_path: Path) -> Lock:
    return Lock.load(tmp_path / "corpus.lock", raw_dir=tmp_path / "raw")


def test_lock_upsert_states(tmp_path):
    lock = make_lock(tmp_path)
    assert lock.upsert(entry(), body=b"one") == "new"
    assert lock.upsert(entry(fetched_on="2026-12-23", raw="r2"), body=b"one!") == "unchanged"
    assert lock.upsert(entry(content="c2", fetched_on="2026-12-24"), body=b"two") == "changed"
    got = lock.entries["rbi:md:12943"]
    assert got.first_seen == "2026-12-22"
    assert got.fetched_on == "2026-12-24"
    assert got.content_sha256 == "c2"


def test_raw_file_written_for_ok(tmp_path):
    lock = make_lock(tmp_path)
    lock.upsert(entry(), body=b"<html>one</html>")
    assert (tmp_path / "raw" / "rbi_md_12943.html").read_bytes() == b"<html>one</html>"


def test_lock_blocked_keeps_last_good(tmp_path):
    lock = make_lock(tmp_path)
    lock.upsert(entry(etag='"e"'), body=b"good")
    raw = tmp_path / "raw" / "rbi_md_12943.html"
    blocked = entry(content=None, raw=None, status="blocked", fetched_on="2026-12-25")
    assert lock.upsert(blocked, body=b"<challenge>") == "unchanged"
    got = lock.entries["rbi:md:12943"]
    assert got.content_sha256 == "c1"
    assert got.raw_sha256 == "r1"
    assert got.etag == '"e"'
    assert got.status == "blocked"
    assert raw.read_bytes() == b"good"


def test_not_modified_keeps_hashes(tmp_path):
    lock = make_lock(tmp_path)
    lock.upsert(entry(), body=b"good")
    nm = entry(content=None, raw=None, status="not_modified", fetched_on="2026-12-26")
    assert lock.upsert(nm) == "unchanged"
    assert lock.entries["rbi:md:12943"].content_sha256 == "c1"


def test_blocked_for_unseen_key_is_new_then_ok_is_new_content(tmp_path):
    lock = make_lock(tmp_path)
    assert lock.upsert(entry(content=None, raw=None, status="blocked")) == "new"
    assert not (tmp_path / "raw").exists()
    assert lock.upsert(entry(), body=b"good") == "new"


def test_lock_save_sorted_atomic(tmp_path):
    lock = make_lock(tmp_path)
    lock.upsert(entry("rbi:nt:2", content="b"), body=b"b")
    lock.upsert(entry("rbi:md:9"), body=b"a")
    lock.upsert(entry("rbi:md:10", content="z"), body=b"z")
    lock.save()
    path = tmp_path / "corpus.lock"
    lines = path.read_text().splitlines()
    assert [json.loads(x)["doc_key"] for x in lines] == ["rbi:md:10", "rbi:md:9", "rbi:nt:2"]
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_file()) == ["corpus.lock"]
    again = Lock.load(path, raw_dir=tmp_path / "raw")
    assert again.entries == lock.entries


def test_save_failure_leaves_old_file(tmp_path, monkeypatch):
    lock = make_lock(tmp_path)
    lock.upsert(entry(), body=b"x")
    lock.save()
    path = tmp_path / "corpus.lock"
    before = path.read_bytes()
    lock.upsert(entry(content="c2"), body=b"y")

    def boom(*a, **k):
        raise OSError("disk")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        lock.save()
    assert path.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir() if p.is_file()] == ["corpus.lock"]


def test_load_missing_is_empty(tmp_path):
    assert make_lock(tmp_path).entries == {}
