"""What is indexed, and the text each index variant holds for it."""

from __future__ import annotations

import dataclasses
from datetime import date

import pytest
from index_fixtures import ROOT, golden, golden_chunks, golden_docs

from inforce.graph.status import Graph
from inforce.index.chunker import chunk_doc, load_tokenizer
from inforce.index.passages import VARIANTS, index_chunks, index_text, opening_only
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


TITLE, ENACTING = 2, 4  # paragraphs of the golden notice: its title, and "... hereby issues ..."


def cut(*keep: int):
    """The golden notice with its reference and date, and only the paragraphs in ``keep``."""
    doc = golden("rbi:nt:13755")
    return dataclasses.replace(doc, paragraphs=[doc.paragraphs[i] for i in (0, 1, *keep)])


def with_text(doc, index: int, text: str, kind: str = "text"):
    paras = list(doc.paragraphs)
    paras[index] = dataclasses.replace(paras[index], text=text, kind=kind)
    return dataclasses.replace(doc, paragraphs=paras)


def test_a_page_that_only_issues_its_directions_is_never_indexed(tok):
    page = cut(TITLE, ENACTING)
    assert page.paragraphs[3].text.endswith("hereby issues the Amendment Directions hereinafter "
                                            "specified.")
    assert chunk_doc(page, tok)  # it would give a chunk
    assert opening_only(page)
    unread = UnreadDoc("rbi:nt:2671", "empty", "A title", "no text")
    snap = Snapshot(docs=[page, golden("rbi:md:12951")], unread=[unread])
    assert {c.doc_id for c in index_chunks(snap, tok)} == {"rbi:md:12951"}


def test_a_starred_note_is_not_a_rule():
    page = cut(TITLE, ENACTING, 5)
    assert not opening_only(page)
    assert opening_only(with_text(page, 4, "* Replaced rather than marked up.", "heading"))


@pytest.mark.parametrize("extra", range(5, 15))
def test_one_paragraph_more_is_enough_to_quote(extra):
    assert not opening_only(cut(TITLE, ENACTING, extra))


def test_pages_that_issue_nothing_are_kept():
    page = cut(TITLE, ENACTING)
    assert not opening_only(cut(TITLE, 3))  # a letter of one paragraph
    assert not opening_only(cut(TITLE))
    assert not opening_only(cut(ENACTING))  # no title to start from
    text = page.paragraphs[3].text
    assert not opening_only(with_text(page, 3, text + " No NBFC shall lend."))
    assert not any(opening_only(d) for d in golden_docs())


def test_local_corpus_leaves_out_exactly_two_documents(tok):
    if not (LOCAL / "docs.jsonl").exists():
        pytest.skip("the parsed corpus is not in the repo: `inforce parse` writes it locally")
    snap = read_snapshot(LOCAL)
    held = {d.doc_id for d in snap.docs}
    indexed = {c.doc_id for c in index_chunks(snap, tok)}
    assert held - indexed == {"rbi:nt:12030", "rbi:nt:12550"}
    assert indexed.isdisjoint(u.doc_id for u in snap.unread)
    # they are still listed with a status, and no edge quotes them
    graph = Graph(snap)
    for doc_id in held - indexed:
        assert graph.status_on(doc_id, date(2026, 12, 22)).status == "withdrawn"
    assert not [e for e in snap.edges if e.evidence.doc_id in held - indexed]
