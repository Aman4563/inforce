from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from typer.testing import CliRunner

from inforce.cli import app
from inforce.config import SourceFlags, Sources
from inforce.ingest.http import content_sha256
from inforce.ingest.lock import Lock
from inforce.ingest.rbi_pages import parse_page
from inforce.ingest.scope import MD_URL, NT_URL, PageTarget
from inforce.models import LockEntry
from inforce.store import Snapshot, parse_and_write, read_snapshot, to_sqlite, write_snapshot

FIX = Path(__file__).parent / "fixtures" / "rbi"

TARGETS = {
    "md12951": PageTarget("rbi:md:12951", MD_URL.format(id=12951), "md_current", ["nbfc"]),
    "md12957": PageTarget("rbi:md:12957", MD_URL.format(id=12957), "md_current", ["nbfc"]),
    "md12799": PageTarget("rbi:md:12799", MD_URL.format(id=12799), "md_current", []),
    "n13755": PageTarget("rbi:nt:13755", NT_URL.format(id=13755), "amendment", ["nbfc"]),
    "n13778": PageTarget("rbi:nt:13778", NT_URL.format(id=13778), "rss", []),
}


@pytest.fixture(scope="module")
def snap() -> Snapshot:
    docs = [
        parse_page((FIX / f"{name}.html").read_text(encoding="utf-8"), t)
        for name, t in TARGETS.items()
    ]
    return Snapshot(docs=docs)


def files(d: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(d.iterdir())}


def test_snapshot_roundtrip(snap, tmp_path):
    write_snapshot(snap, tmp_path / "a")
    again = read_snapshot(tmp_path / "a")
    write_snapshot(again, tmp_path / "b")
    assert files(tmp_path / "a") == files(tmp_path / "b")
    assert set(files(tmp_path / "a")) == {"docs.jsonl", "paragraphs.jsonl"}
    assert sorted(again.docs, key=lambda d: d.doc_id) == sorted(snap.docs, key=lambda d: d.doc_id)


def test_snapshot_file_format(snap, tmp_path):
    write_snapshot(snap, tmp_path)
    for name in ("docs.jsonl", "paragraphs.jsonl"):
        raw = (tmp_path / name).read_bytes()
        assert b"\r" not in raw and raw.endswith(b"\n")
        text = raw.decode("utf-8")
        lines = text.splitlines()
        rows = [json.loads(line) for line in lines]
        for line, row in zip(lines, rows, strict=True):
            assert line == json.dumps(row, sort_keys=True, ensure_ascii=False)
        key = "doc_id" if name == "docs.jsonl" else "para_id"
        assert [r[key] for r in rows] == sorted(r[key] for r in rows)
    assert "₹1 crore" in (tmp_path / "paragraphs.jsonl").read_text(encoding="utf-8")
    docs = [json.loads(x) for x in (tmp_path / "docs.jsonl").read_text().splitlines()]
    assert all("paragraphs" not in d for d in docs)


def test_snapshot_helpers(snap):
    assert snap.doc("rbi:nt:13755").rbi_id == 13755
    p = snap.para("rbi:md:12951/0001")
    assert p.doc_id == "rbi:md:12951" and p.ordinal == 1
    with pytest.raises(KeyError):
        snap.doc("rbi:md:1")
    with pytest.raises(KeyError):
        snap.para("rbi:md:12951/9999")
    assert snap.stubs == [] and snap.edges == [] and snap.lists == []


def test_to_sqlite(snap, tmp_path):
    db = tmp_path / "inforce.sqlite"
    to_sqlite(snap, db)
    to_sqlite(snap, db)  # rebuilds; never appends
    con = sqlite3.connect(db)
    n_docs = con.execute("select count(*) from docs").fetchone()[0]
    n_paras = con.execute("select count(*) from paragraphs").fetchone()[0]
    assert n_docs == 5
    assert n_paras == sum(len(d.paragraphs) for d in snap.docs)
    text = con.execute(
        "select text from paragraphs where doc_id = ? and number = ?", ("rbi:md:12951", "26")
    ).fetchone()[0]
    assert text.endswith("₹1 crore.")
    con.close()


# ------------------------------------------------------------------ inforce parse

LISTINGS = {
    "rbi:list:md": ("md_list.html", "https://www.rbi.org.in/Scripts/BS_ViewMasterDirections.aspx"),
    "rbi:list:amend": ("amend.html", "https://www.rbi.org.in/Scripts/Fs_AmendmentDirections.aspx"),
    "rbi:list:rss": ("notif_rss.xml", "https://rbi.org.in/notifications_rss.xml"),
    "rbi:list:wd": (
        "withdrawn.html",
        "https://www.rbi.org.in/Scripts/NotificationUserWithdrawnCircular.aspx",
    ),
}


def make_corpus(tmp_path: Path) -> Lock:
    """A lock and raw folder built from the fixtures: the four listings plus the golden pages."""
    lock = Lock.load(tmp_path / "corpus.lock", raw_dir=tmp_path / "raw")
    pages = {key: (name, url) for key, (name, url) in LISTINGS.items()}
    for name, t in TARGETS.items():
        pages[t.doc_id] = (f"{name}.html", t.url)
    for key, (name, url) in pages.items():
        body = (FIX / name).read_bytes()
        lock.upsert(
            LockEntry(
                doc_key=key, url=url, fetched_on="2026-12-22", first_seen="2026-12-22",
                raw_sha256=hashlib.sha256(body).hexdigest(), content_sha256=content_sha256(body),
                etag=None, last_modified=None, status="ok",
            ),
            body,
        )
    lock.save()
    return lock


def test_parse_and_write_selects_lens_pages(tmp_path):
    lock = make_corpus(tmp_path)
    report = parse_and_write(lock, tmp_path / "snap", tmp_path / "db.sqlite")
    # md12799 and n13778 are held but outside the lens: select_pages does not choose them
    assert report.doc_ids == ["rbi:md:12951", "rbi:md:12957", "rbi:nt:13755"]
    assert report.written
    snap = read_snapshot(tmp_path / "snap")
    assert [d.doc_id for d in snap.docs] == report.doc_ids
    assert report.dropped["rbi:md:12951"]["contents"] == 37
    assert report.missing  # lens pages with no raw file are listed, not invented


def test_parse_writes_only_redistributable_sources(tmp_path):
    lock = make_corpus(tmp_path)
    closed = SourceFlags(redistribute=False, deepLinks=False, homeLink=False, attribution="x")
    sources = Sources(rbi=closed, sebi=closed)
    report = parse_and_write(lock, tmp_path / "snap", tmp_path / "db.sqlite", sources=sources)
    assert not report.written
    assert not (tmp_path / "snap").exists()
    assert not (tmp_path / "db.sqlite").exists()


def test_parse_cli(tmp_path):
    make_corpus(tmp_path)
    result = CliRunner().invoke(
        app,
        [
            "parse", "--lock", str(tmp_path / "corpus.lock"), "--raw-dir", str(tmp_path / "raw"),
            "--out", str(tmp_path / "snap"), "--sqlite", str(tmp_path / "db.sqlite"),
        ],
    )
    assert result.exit_code == 0, result.output
    out = json.loads(result.stdout)
    assert out["docs"] == 3
    assert (tmp_path / "snap" / "docs.jsonl").exists()


def test_parse_cli_needs_every_listing(tmp_path):
    lock = make_corpus(tmp_path)
    del lock.entries["rbi:list:wd"]
    lock.save()
    result = CliRunner().invoke(
        app,
        [
            "parse", "--lock", str(tmp_path / "corpus.lock"), "--raw-dir", str(tmp_path / "raw"),
            "--out", str(tmp_path / "snap"), "--sqlite", str(tmp_path / "db.sqlite"),
        ],
    )
    assert result.exit_code == 1
    assert "rbi:list:wd" in result.output
    assert not (tmp_path / "snap").exists()


def test_parse_with_no_document_pages_writes_nothing(tmp_path):
    lock = make_corpus(tmp_path)
    for t in TARGETS.values():
        del lock.entries[t.doc_id]
    lock.save()
    result = CliRunner().invoke(
        app,
        [
            "parse", "--lock", str(tmp_path / "corpus.lock"), "--raw-dir", str(tmp_path / "raw"),
            "--out", str(tmp_path / "snap"), "--sqlite", str(tmp_path / "db.sqlite"),
        ],
    )
    assert result.exit_code == 1
    assert "no lens page" in result.output
    assert not (tmp_path / "snap").exists()
