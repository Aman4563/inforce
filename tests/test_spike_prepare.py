"""Spike inputs: the research chunker's chunks and the contents-table queries (marker raw).

Needs the local research folder (never committed). Set INFORCE_RESEARCH to point elsewhere.
"""

import html
import json
import os
import re
from pathlib import Path

import pytest

from inforce import models_lock

pytestmark = pytest.mark.raw

ROOT = Path(__file__).resolve().parent.parent
RESEARCH = Path(
    os.environ.get("INFORCE_RESEARCH", ROOT.parent / "docs" / "research" / "regulatory-copilot")
)
MD_HTML = RESEARCH / "rbi" / "md_html"


@pytest.fixture(scope="module")
def prepare():
    if not MD_HTML.is_dir():
        pytest.skip(f"research folder not found: {MD_HTML}")
    from spike import prepare

    return prepare


@pytest.fixture(scope="module")
def bge():
    from tokenizers import Tokenizer

    tok = Tokenizer.from_file(str(models_lock.path("embedder", "tokenizer.json")))
    tok.no_truncation()
    tok.no_padding()
    return tok


@pytest.fixture(scope="module")
def chunks(prepare, bge):
    return prepare.chunk_directions(MD_HTML, bge)


def test_chunk_count(chunks):
    assert len(chunks) == 1717


def test_chunks_at_most_350_bge_tokens(chunks, bge):
    over = []
    for c in chunks:
        n = len(bge.encode(c["text"], add_special_tokens=False).ids)
        if n > 350:
            over.append((c["id"], n))
    assert over == []


def test_chunk_ids(chunks):
    ids = [c["id"] for c in chunks]
    assert len(set(ids)) == len(ids)
    assert all(re.fullmatch(r"rbi:md:\d+#\d{4}", i) for i in ids)


def _contents_tables(page: str) -> list[str]:
    """Text of each innermost <table> that lists in-page anchors (a contents table)."""
    out = []
    for m in re.finditer(
        r"<table\b[^>]*>((?:(?!<table\b).)*?)</table>", page, re.DOTALL | re.IGNORECASE
    ):
        inner = m.group(1)
        if len(re.findall(r"<a\s[^>]*href=\"#[^\"]+\"", inner, re.IGNORECASE)) < 3:
            continue
        text = html.unescape(re.sub(r"<[^>]+>", " ", inner))
        out.append(re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip())
    return out


def test_queries_verbatim_in_contents_tables(prepare):
    queries = prepare.sample_queries(MD_HTML)
    assert len(queries) == 30
    assert len({q["text"] for q in queries}) == 30
    tables: list[str] = []
    for f in sorted(MD_HTML.glob("*.html")):
        tables += _contents_tables(f.read_text(encoding="utf-8", errors="replace"))
    missing = [q["text"] for q in queries if not any(q["text"] in t for t in tables)]
    assert missing == []


def test_written_outputs_match(prepare, chunks):
    """If prepare.py has been run, its chunks.json and queries.json are what the functions give."""
    data = ROOT / "web" / "spike" / "data"
    if not (data / "chunks.json").exists():
        pytest.skip("run spike/prepare.py first")
    assert json.loads((data / "chunks.json").read_text(encoding="utf-8")) == chunks
    written = json.loads((data / "queries.json").read_text(encoding="utf-8"))
    assert [q["text"] for q in written] == [q["text"] for q in prepare.sample_queries(MD_HTML)]
