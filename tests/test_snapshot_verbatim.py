"""The design's CI test over a snapshot: every chunk is a verbatim substring of its document's
text, and each document's text equals its paragraphs joined by "\\n".

This is a structural test (pre-flight H1): Doc.text is defined as that join, so it cannot catch
a parser that drops or alters words. The check against the source pages is
tests/ingest/test_rbi_pages.py::test_paragraphs_in_source (both ways), which is the M3
acceptance. What this test adds is that the stored paragraph offsets in paragraphs.jsonl agree
with the joined text, and that the chunker's slices hold on the snapshot as stored.

It runs on a snapshot written from the six golden documents, and on the committed corpus
snapshot (data/snapshot/rbi) once there is one.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from inforce.index.chunker import chunk_doc, load_tokenizer
from inforce.models import Doc
from inforce.store import SNAPSHOT_DIR, Snapshot, read_snapshot, write_snapshot

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "tests" / "golden"
COMMITTED = ROOT / SNAPSHOT_DIR


@pytest.fixture(scope="module")
def tok():
    return load_tokenizer()


def golden_snapshot(dir: Path) -> Path:
    docs = [
        Doc.from_dict(json.loads(p.read_text(encoding="utf-8")))
        for p in sorted(GOLDEN.glob("*.json"))
    ]
    assert len(docs) == 6
    write_snapshot(Snapshot(docs=docs), dir)
    return dir


def check_snapshot(dir: Path, tok) -> int:
    """Assert the structural rules over the snapshot in ``dir``; return the chunk count."""
    snap = read_snapshot(dir)
    assert snap.docs, dir
    stored: dict[str, list[dict]] = {}
    for line in (dir / "paragraphs.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        stored.setdefault(row["doc_id"], []).append(row)
    n = 0
    for doc in snap.docs:
        text = doc.text
        assert text == "\n".join(p.text for p in doc.paragraphs), doc.doc_id
        rows = sorted(stored.pop(doc.doc_id), key=lambda r: r["ordinal"])
        assert [r["ordinal"] for r in rows] == list(range(1, len(rows) + 1)), doc.doc_id
        for r in rows:  # the offsets as stored, not as recomputed
            assert r["para_id"] == f"{doc.doc_id}/{r['ordinal']:04d}"
            assert text[r["start"] : r["end"]] == r["text"], r["para_id"]
        for c in chunk_doc(doc, tok):
            assert c.text in text, c.chunk_id
            assert text[c.start : c.end] == c.text, c.chunk_id
            n += 1
    assert stored == {}
    return n


def test_snapshot_verbatim_goldens(tmp_path, tok):
    assert check_snapshot(golden_snapshot(tmp_path / "snap"), tok) > 0


def test_snapshot_verbatim(tok):
    if not (COMMITTED / "docs.jsonl").exists():
        pytest.skip(
            "no committed corpus snapshot yet: data/snapshot/rbi is written by `inforce parse` "
            "after the M2 corpus fetch, which is parked for the owner (Task 8 step 6)"
        )
    assert check_snapshot(COMMITTED, tok) > 0


def test_check_snapshot_catches_a_shifted_offset(tmp_path, tok):
    snap = golden_snapshot(tmp_path / "snap")
    path = snap / "paragraphs.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    rows[3]["start"] += 1
    path.write_text(
        "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8",
    )
    with pytest.raises(AssertionError):
        check_snapshot(snap, tok)
