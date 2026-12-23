"""The design's CI test over a snapshot: every chunk is a verbatim substring of its document's
text, and each document's text equals its paragraphs joined by "\\n".

This is a structural test: Doc.text is defined as that join, so it cannot catch a parser that
drops or alters words. The check against the source pages is
tests/ingest/test_rbi_pages.py::test_paragraphs_in_source (both ways), which is the parser's
acceptance test. What this test adds is that the stored paragraph offsets in paragraphs.jsonl agree
with the joined text, and that the chunker's slices hold on the snapshot as stored.

It runs on a snapshot written from the six golden documents, and on the parsed corpus
(data/snapshot/rbi) where it is held. That one is built locally and is not in the repo.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from inforce.index.chunker import _spaced_headings, chunk_doc, count_tokens, load_tokenizer
from inforce.models import Doc
from inforce.store import SNAPSHOT_DIR, Snapshot, read_snapshot, write_snapshot

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "tests" / "golden"
LOCAL = ROOT / SNAPSHOT_DIR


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
    if not (LOCAL / "docs.jsonl").exists():
        pytest.skip(
            "the parsed corpus is not in the repo: `inforce parse` writes it locally"
        )
    assert check_snapshot(LOCAL, tok) > 0


def test_every_breadcrumb_is_whole_and_leaves_room_for_its_passage(tok):
    """On the parsed corpus: a breadcrumb names each section its passage holds text of, and the
    two together leave room for a question of 40 tokens in the 512 that the models read: 3 more
    mark where each begins and ends."""
    if not (LOCAL / "docs.jsonl").exists():
        pytest.skip("the parsed corpus is not in the repo: `inforce parse` writes it locally")
    for doc in read_snapshot(LOCAL).docs:
        spaced = _spaced_headings(doc)
        by_id = {p.para_id: p for p in doc.paragraphs}
        for c in chunk_doc(doc, tok):
            names = {x for p in map(by_id.get, c.para_ids) if p.kind != "heading"
                     for x in (p.chapter, p.section) if x}
            for name in names:
                start = spaced.get(name, name)[:35].rstrip(" :;,-(")
                assert start in c.breadcrumb, (c.chunk_id, name)
            assert count_tokens(tok, f"{c.breadcrumb}\n{c.text}") <= 512 - 3 - 40, c.chunk_id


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
