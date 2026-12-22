"""Spike inputs: the research chunker's chunks and the contents-table queries (marker raw).

Needs the local research folder (never committed). Set INFORCE_RESEARCH to point elsewhere.
"""

import json
import os
import re
from html.parser import HTMLParser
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


class _ContentsEntries(HTMLParser):
    """Entries of a page's contents tables, found with an HTML parser (no regex over markup).

    A contents table is a <table> that contains no other table and has at least three in-page
    links (<a href="#...">) with text. Each link's text, with entities decoded and whitespace
    collapsed, is one entry.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.entries: list[str] = []
        self._tables: list[dict] = []  # open tables, innermost last
        self._link: list[str] | None = None  # text parts of the open in-page link

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            if self._tables:
                self._tables[-1]["nested"] = True
            self._tables.append({"nested": False, "links": []})
        elif tag == "a" and len(dict(attrs).get("href") or "") > 1 and dict(attrs)["href"][0] == "#":
            self._link = []
        elif self._link is not None:
            self._link.append(" ")  # markup inside a link separates words

    def handle_endtag(self, tag):
        if tag == "a" and self._link is not None:
            text = " ".join("".join(self._link).replace("\xa0", " ").split())
            if text and self._tables:
                self._tables[-1]["links"].append(text)
            self._link = None
        elif tag == "table" and self._tables:
            t = self._tables.pop()
            if not t["nested"] and len(t["links"]) >= 3:
                self.entries += t["links"]
        elif self._link is not None:
            self._link.append(" ")

    def handle_data(self, data):
        if self._link is not None:
            self._link.append(data)


def _contents_entries(page: str) -> set[str]:
    p = _ContentsEntries()
    p.feed(page)
    p.close()
    return set(p.entries)


def test_queries_verbatim_in_contents_tables(prepare):
    """Each query is exactly one contents-table entry of its own Direction's page."""
    queries = prepare.sample_queries(MD_HTML)
    assert len(queries) == 30
    assert len({q["text"] for q in queries}) == 30
    assert len({q["doc_id"] for q in queries}) == 30
    missing = []
    for q in queries:
        page = MD_HTML / f"md{q['doc_id'].removeprefix('rbi:md:')}.html"
        if q["text"] not in _contents_entries(page.read_text(encoding="utf-8", errors="replace")):
            missing.append((q["doc_id"], q["text"]))
    assert missing == []


def test_written_outputs_match(prepare, chunks):
    """If prepare.py has been run, its chunks.json and queries.json are what the functions give."""
    data = ROOT / "web" / "spike" / "data"
    if not (data / "chunks.json").exists():
        pytest.skip("run spike/prepare.py first")
    assert json.loads((data / "chunks.json").read_text(encoding="utf-8")) == chunks
    written = json.loads((data / "queries.json").read_text(encoding="utf-8"))
    assert [q["text"] for q in written] == [q["text"] for q in prepare.sample_queries(MD_HTML)]
