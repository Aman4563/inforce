"""What is indexed, and the text each index variant holds for it."""

from __future__ import annotations

import dataclasses

import pytest
from index_fixtures import ROOT, golden, golden_chunks, golden_docs

from inforce.index.chunker import chunk_doc, load_tokenizer
from inforce.index.passages import TITLE_ONLY, VARIANTS, index_chunks, index_text
from inforce.models import UnreadDoc
from inforce.store import SNAPSHOT_DIR, Snapshot, read_snapshot

LOCAL = ROOT / SNAPSHOT_DIR


@pytest.fixture(scope="module")
def tok():
    return load_tokenizer()


def test_index_text_variants():
    c = golden_chunks()[0]
    ctx = {c.chunk_id: "Sets the lending targets."}
    assert VARIANTS == ("text", "breadcrumb", "breadcrumb_llm")
    assert index_text(c, "text", ctx) == c.text
    assert index_text(c, "breadcrumb", ctx) == f"{c.breadcrumb}\n{c.text}"
    assert index_text(c, "breadcrumb_llm", ctx) == (
        f"{c.breadcrumb}\nSets the lending targets.\n{c.text}")


def test_index_text_without_a_context_is_an_error():
    c = golden_chunks()[0]
    assert index_text(c, "breadcrumb") == f"{c.breadcrumb}\n{c.text}"
    with pytest.raises(KeyError, match=c.chunk_id):
        index_text(c, "breadcrumb_llm", {})
    with pytest.raises(ValueError, match="unknown variant"):
        index_text(c, "llm", {})  # type: ignore[arg-type]


def test_index_chunks_are_every_document_in_id_order(tok):
    snap = Snapshot(docs=list(reversed(golden_docs())))
    chunks = index_chunks(snap, tok)
    assert [c.doc_id for c in chunks] == sorted(c.doc_id for c in chunks)
    assert {c.chunk_id for c in chunks} == {c.chunk_id for c in golden_chunks()}


def title_only(doc_id: str):
    """The golden notice cut to its reference, date and title: a page with nothing to quote."""
    doc = golden("rbi:nt:13755")
    return dataclasses.replace(doc, doc_id=doc_id, paragraphs=doc.paragraphs[:3])


def test_a_title_only_page_is_never_indexed(tok):
    assert "rbi:nt:12550" in TITLE_ONLY
    stub = title_only("rbi:nt:12550")
    assert chunk_doc(stub, tok)  # it would give a chunk
    unread = UnreadDoc("rbi:nt:2671", "empty", "A title", "no text")
    snap = Snapshot(docs=[stub, golden("rbi:md:12951")], unread=[unread])
    chunks = index_chunks(snap, tok)
    assert {c.doc_id for c in chunks} == {"rbi:md:12951"}
    # the rule is the list, not the shape of the page
    other = Snapshot(docs=[title_only("rbi:nt:1")])
    assert index_chunks(other, tok)
    assert index_chunks(other, tok, title_only={"rbi:nt:1": "why"}) == []


def test_a_listed_page_that_gains_its_text_stops_the_build(tok):
    """The list would otherwise go on hiding a rule that can now be quoted."""
    full = dataclasses.replace(golden("rbi:nt:13755"), doc_id="rbi:nt:12550")
    paras = list(full.paragraphs) * 3
    with pytest.raises(ValueError, match="rbi:nt:12550.*500 words"):
        index_chunks(Snapshot(docs=[dataclasses.replace(full, paragraphs=paras)]), tok)


def test_local_corpus_leaves_out_the_title_only_pages(tok):
    if not (LOCAL / "docs.jsonl").exists():
        pytest.skip("the parsed corpus is not in the repo: `inforce parse` writes it locally")
    snap = read_snapshot(LOCAL)
    held = {d.doc_id for d in snap.docs}
    assert "rbi:nt:12550" in held
    indexed = {c.doc_id for c in index_chunks(snap, tok)}
    assert indexed == held - set(TITLE_ONLY)
    assert indexed.isdisjoint(u.doc_id for u in snap.unread)
