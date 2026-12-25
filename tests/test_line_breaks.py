"""A file of JSON lines has one record per ``\\n``. ``str.splitlines`` also breaks a line at the
characters below, and the text of a page may hold any of them, so no reader may use it."""

import dataclasses
from pathlib import Path

import pytest

from inforce.graph import infer, owner, review
from inforce.graph.amendment_list import read_decisions
from inforce.ingest.lock import Lock
from inforce.ingest.rbi_pages import parse_page
from inforce.ingest.scope import MD_URL, PageTarget
from inforce.models import LockEntry
from inforce.store import Snapshot, read_snapshot, write_snapshot

PAGE = Path(__file__).parent / "fixtures" / "rbi" / "md12799.html"
BREAKS = "\u2028\u2029\x85\x0b\x0c\x1c\x1d\x1e"
TEXT = f"One{'x'.join(BREAKS)}two"


def test_every_one_of_them_is_a_line_break_to_splitlines():
    assert len(TEXT.splitlines()) == len(BREAKS) + 1


def test_a_snapshot_comes_back_as_it_was(tmp_path):
    target = PageTarget("rbi:md:12799", MD_URL.format(id=12799), "md_current", [])
    doc = parse_page(PAGE.read_text(encoding="utf-8"), target)
    paras = [dataclasses.replace(p, text=f"{TEXT} {p.text}") for p in doc.paragraphs]
    write_snapshot(Snapshot(docs=[dataclasses.replace(doc, title=TEXT, paragraphs=paras)]), tmp_path)
    (again,) = read_snapshot(tmp_path).docs
    assert again.title == TEXT
    assert [p.text for p in again.paragraphs] == [p.text for p in paras]


@pytest.mark.parametrize(("write", "read"), [
    (owner.append_log, owner.read_log),
    (review._append_sample, review.read_sample),
    (lambda at, r: infer.write_proposals(at, [r]), infer.read_proposals),
], ids=["owner's log", "sample", "proposals"])
def test_the_owners_records_come_back_as_they_were(tmp_path, write, read):
    record = {"cand_id": "c", "quote": TEXT}
    write(tmp_path, record)
    assert read(tmp_path) == [record]


def test_the_lock_file_comes_back_as_it_was(tmp_path):
    entry = LockEntry("rbi:md:1", "https://example.org", "2026-01-01", "2026-01-01", None, None,
                      etag=TEXT, last_modified=None, status="ok")
    lock = Lock(tmp_path / "corpus.lock", tmp_path, {entry.doc_key: entry})
    lock.save()
    assert Lock.load(tmp_path / "corpus.lock", tmp_path).entries == lock.entries


@pytest.mark.parametrize("br", BREAKS)
def test_a_title_cannot_tick_a_decision(tmp_path, br):
    path = tmp_path / "amendments.md"
    path.write_text(f"## A title{br}- [x] rbi:nt:1 amends rbi:nt:2\n- [x] rbi:nt:3 amends rbi:nt:4\n",
                    encoding="utf-8")
    held = {f"rbi:nt:{n}" for n in range(1, 5)}
    assert read_decisions(path, held) == {"rbi:nt:3": ["rbi:nt:4"]}
