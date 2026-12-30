"""What is indexed, and the text each index variant holds for it."""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12896
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12704&Mode=0

from __future__ import annotations

import dataclasses
from datetime import date

import pytest
from index_fixtures import ROOT, golden, golden_chunks, golden_docs, issuing_notice

from inforce.graph.status import Graph
from inforce.index.chunker import breadcrumb, chunk_doc, load_tokenizer
from inforce.index.passages import (
    REVIEWED_OPENING_ONLY,
    VARIANTS,
    UnreviewedPage,
    index_chunks,
    index_text,
    opening_only,
    rerank_text,
)
from inforce.models import FootnoteMark, UnreadDoc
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


# ------------------------------------------------------------------ footnote marks


def marked(doc, index: int, text: str, *marks: tuple[int, int]):
    """``doc`` with this text, and footnote marks at these offsets, in one paragraph."""
    paras = list(doc.paragraphs)
    paras[index] = dataclasses.replace(
        paras[index], text=text, links=[], cells=[], number=None,
        footnotes=[FootnoteMark(text[a:b], a, b) for a, b in marks])
    at = 0
    for i, p in enumerate(paras):
        paras[i] = dataclasses.replace(p, start=at, end=at + len(p.text))
        at += len(p.text) + 1
    return dataclasses.replace(doc, paragraphs=paras)


@pytest.mark.parametrize(("text", "marks", "indexed"), [
    ("a deposit up to ₹1,00,0003 only", [(25, 26)], "a deposit up to ₹1,00,000 3 only"),
    ("3NBFCs shall lend", [(0, 1)], "3 NBFCs shall lend"),
    ("Middle Layer2and above", [(12, 13)], "Middle Layer 2 and above"),
    ("the limits1415 apply", [(10, 12), (12, 14)], "the limits 14 15 apply"),
    ("a limit# applies", [(7, 8)], "a limit# applies"),  # already splits the words
    ("a limit 3 applies", [(8, 9)], "a limit 3 applies"),
    ("Layer 2 and para 26", [], "Layer 2 and para 26"),  # digits that are not marks
])
def test_marks_are_spaced_out_of_the_indexed_text_only(tok, text, marks, indexed):
    doc = marked(golden("rbi:md:12957"), 8, text, *marks)
    (c,) = [c for c in chunk_doc(doc, tok) if text in c.text]
    assert c.text == doc.text[c.start:c.end]  # what is shown and quoted is RBI's
    assert index_text(c, "text") == c.text.replace(text, indexed)
    assert index_text(c, "breadcrumb") == f"{c.breadcrumb}\n{c.text.replace(text, indexed)}"
    # the cross-encoder reads what is shown, so the web app needs no offsets
    assert rerank_text(c, "breadcrumb") == f"{c.breadcrumb}\n{c.text}"


def test_marks_in_a_heading_are_spaced_out_of_the_breadcrumb():
    doc = golden("rbi:md:12957")
    label, name, sub, body = (dataclasses.replace(p, number=None) for p in doc.paragraphs[:4])
    label = dataclasses.replace(label, kind="heading", text="Annex I")
    name = dataclasses.replace(name, kind="heading", text="Limits3 for NBFCs",
                               footnotes=[FootnoteMark("3", 6, 7)])
    sub = dataclasses.replace(sub, kind="heading", text="2B.2Regulations",
                              footnotes=[FootnoteMark("2", 3, 4)])
    # the parser joins a bare label and the heading after it into one chapter name
    body = dataclasses.replace(body, chapter="Annex I Limits3 for NBFCs", section=sub.text)
    doc = dataclasses.replace(doc, title="Directions", paragraphs=[label, name, sub, body])
    chunk = dataclasses.replace(golden_chunks()[0], para_ids=[body.para_id])
    assert breadcrumb(doc, chunk).startswith(
        "Directions › Annex I Limits 3 for NBFCs › 2B.2 Regulations | issued")


def test_local_corpus_marks_are_spaces_and_nothing_else(tok):
    if not (LOCAL / "docs.jsonl").exists():
        pytest.skip("the parsed corpus is not in the repo: `inforce parse` writes it locally")
    snap = read_snapshot(LOCAL)
    text = {d.doc_id: d.text for d in snap.docs}
    changed = 0
    for c in index_chunks(snap, tok):
        assert c.text == text[c.doc_id][c.start:c.end]
        spaced = index_text(c, "text")
        assert spaced.replace(" ", "") == c.text.replace(" ", "")
        changed += spaced != c.text
    assert changed > 300


def test_index_chunks_are_every_document_in_id_order(tok):
    snap = Snapshot(docs=list(reversed(golden_docs())))
    chunks = index_chunks(snap, tok)
    assert [c.doc_id for c in chunks] == sorted(c.doc_id for c in chunks)
    assert {c.chunk_id for c in chunks} == {c.chunk_id for c in golden_chunks()}


TITLE, ENACTING = 2, 4  # paragraphs of the notice: its title, and "... hereby issues ..."


def cut(*keep: int):
    """The notice with its reference and date, and only the paragraphs in ``keep``."""
    doc = issuing_notice()
    return dataclasses.replace(doc, paragraphs=[doc.paragraphs[i] for i in (0, 1, *keep)])


def with_text(doc, index: int, text: str, kind: str = "text"):
    paras = list(doc.paragraphs)
    paras[index] = dataclasses.replace(paras[index], text=text, kind=kind)
    return dataclasses.replace(doc, paragraphs=paras)


def as_page(doc, doc_id: str):
    """``doc`` under another page's id."""
    paras = [dataclasses.replace(p, doc_id=doc_id, para_id=f"{doc_id}/{p.ordinal:04d}")
             for p in doc.paragraphs]
    return dataclasses.replace(doc, doc_id=doc_id, paragraphs=paras)


def test_the_reviewed_pages_with_no_rule():
    assert REVIEWED_OPENING_ONLY == {"rbi:nt:12030", "rbi:nt:12550"}


@pytest.mark.parametrize("doc_id", ["rbi:nt:12030", "rbi:nt:12550"])
def test_a_page_that_only_issues_its_directions_is_never_indexed(tok, doc_id):
    page = as_page(cut(TITLE, ENACTING), doc_id)
    assert page.paragraphs[3].text.endswith("hereby issues the Amendment Directions hereinafter "
                                            "specified.")
    assert chunk_doc(page, tok)  # it would give a chunk
    assert opening_only(page)
    unread = UnreadDoc("rbi:nt:2671", "empty", "A title", "no text")
    snap = Snapshot(docs=[page, golden("rbi:md:12951")], unread=[unread])
    assert {c.doc_id for c in index_chunks(snap, tok)} == {"rbi:md:12951"}


def test_a_page_the_rule_newly_matches_stops_the_build(tok):
    """Nobody has read it, so its text may be a rule: it is not left out silently."""
    pages = [as_page(cut(TITLE, ENACTING), i) for i in ("rbi:nt:12550", "rbi:nt:99", "rbi:md:98")]
    with pytest.raises(UnreviewedPage) as exc:
        index_chunks(Snapshot(docs=[*pages, golden("rbi:md:12951")]), tok)
    assert "rbi:md:98, rbi:nt:99" in str(exc.value)
    assert "12550" not in str(exc.value)
    assert "REVIEWED_OPENING_ONLY" in str(exc.value)


def test_a_reviewed_page_that_now_has_a_rule_is_indexed(tok):
    page = as_page(cut(TITLE, ENACTING, 5), "rbi:nt:12550")
    assert {c.doc_id for c in index_chunks(Snapshot(docs=[page]), tok)} == {"rbi:nt:12550"}


def test_only_a_starred_heading_is_a_note():
    page = cut(TITLE, ENACTING, 5)
    assert not opening_only(page)
    assert opening_only(with_text(page, 4, "* Replaced rather than marked up.", "heading"))
    rule = "* Provided that no NBFC shall lend above 1 crore."
    assert not opening_only(with_text(page, 4, rule))
    assert not opening_only(with_text(page, 4, rule, "heading"))
    assert not opening_only(with_text(page, 4, "* Replaced rather than marked up."))


def above_title(*texts: str, number: str | None = None):
    """The page that only issues its Directions, with ``texts`` between its date and title."""
    page = cut(TITLE, ENACTING)
    lines = [dataclasses.replace(page.paragraphs[1], text=t, number=number) for t in texts]
    return dataclasses.replace(
        page, paragraphs=[*page.paragraphs[:2], *lines, *page.paragraphs[2:]])


@pytest.mark.parametrize("texts", [
    ("The Chairman / Managing Director / Chief Executive Officer All Non-Banking Financial Companies",
     "Madam / Dear Sir,"),
    ("All Payment System Providers and Payment System Participants / All Authorised Dealer banks",
     "Madam / Dear Sir,"),
    ("To", "All Non-Banking Financial Companies", "Dear Sir/ Madam,"),
])
def test_an_address_above_the_title_is_not_a_rule(texts):
    assert opening_only(above_title(*texts))


@pytest.mark.parametrize("text", [
    "No NBFC shall lend above 1 crore.",
    "All NBFCs shall report every loan to the Bank",
    "The Chairman must sign the return",
    "All companies are to hold capital of 15 per cent",
    "To lend, a company needs a licence.",
    "Loans above the limit",  # not plainly an address: kept
    "Dear Sir, no NBFC shall lend.",
    "November 23, 2026 is the last day to lend",
])
def test_anything_else_above_the_title_keeps_the_page(text):
    assert not opening_only(above_title(text))
    assert not opening_only(above_title("Madam / Dear Sir,", text))


def test_a_numbered_paragraph_above_the_title_keeps_the_page():
    assert not opening_only(above_title("All Non-Banking Financial Companies", number="2"))


def test_three_rules_above_the_title_are_indexed(tok):
    page = above_title("1. No NBFC shall lend above 1 crore.", "2. Returns are due monthly.",
                       "3. This takes effect at once.")
    assert not opening_only(page)
    assert index_chunks(Snapshot(docs=[page]), tok)


def test_a_first_heading_that_is_not_the_title_keeps_the_page():
    page = cut(TITLE, ENACTING)
    assert not opening_only(with_text(page, 2, "No NBFC shall lend above 1 crore", "heading"))


@pytest.mark.parametrize("extra", range(5, 12))
def test_one_paragraph_more_is_enough_to_quote(extra):
    assert len(issuing_notice().paragraphs) == 12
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
    # they are still listed with a status
    graph = Graph(snap)
    for doc_id in held - indexed:
        assert graph.status_on(doc_id, date(2026, 12, 22)).status == "withdrawn"
    # two links quote one of them: the search names that page then, and has no passage of it to show
    assert sorted((e.type, e.src, e.dst) for e in snap.edges if e.evidence.doc_id in held - indexed) == [
        ("SUPERSEDES", "rbi:nt:12550", "rbi:md:10585"), ("SUPERSEDES", "rbi:nt:12550", "rbi:md:10586")]
