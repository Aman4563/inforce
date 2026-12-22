"""A repeal of part of a document ("Paragraph 60 and Annex XVII of the Master Direction ...")
must never become a repeal of the whole document, from the extractor or by hand."""

from __future__ import annotations

import dataclasses
from datetime import date

import pytest
from graph_fixtures import build, by, parse

from inforce.graph.edges import make_edge
from inforce.graph.extract import extract
from inforce.graph.repeal_lists import intro_scope, partial_scope, repeal_exception, repeal_lists
from inforce.graph.status import Graph
from inforce.graph.verify import verify
from inforce.models import Evidence
from inforce.store import Snapshot

SBR_MD = "rbi:md:12550"
SBR_TITLE = ("Master Direction - Reserve Bank of India (Non-Banking Financial Company- Scale "
             "Based Regulation) Directions, 2023")


def sbr_held():
    """A test double for the held Scale Based Regulation page the n12620 row links to."""
    doc = dataclasses.replace(parse("md12965"), doc_id=SBR_MD, rbi_id=12550, refs=[],
                              issued=date(2023, 10, 19), effective=None)
    paras = [dataclasses.replace(p, doc_id=SBR_MD, para_id=f"{SBR_MD}/{p.ordinal:04d}")
             for p in doc.paragraphs]
    return dataclasses.replace(doc, paragraphs=paras)


def partials(x):
    return [u for u in x.unresolved if u["kind"] == "repeals_list_partial"]


def test_paragraph_row_does_not_repeal_the_direction():
    snap = Snapshot(docs=[parse("n12620"), sbr_held()])
    x = extract(snap, [])
    snap.edges = x.edges
    # the two circulars named whole are repealed; the scoped row is reported
    assert len(by(x.edges, type="REPEALS")) == 2
    assert [u["text"][:32] for u in partials(x)] == ["Paragraph 60 and Annex XVII of t"]
    assert Graph(snap).status_on(SBR_MD, date(2024, 6, 1)).status == "in_force"


def test_subject_scoped_to_paragraphs_is_reported():
    snap = Snapshot(docs=[parse("md13761")])
    x = extract(snap, [])
    reps = by(x.edges, type="REPEALS")
    assert [e.evidence.quote.split(" | ")[0] for e in sorted(reps, key=lambda e: e.evidence.quote)
            ] == ["14.", "16."]
    (u,) = partials(x)
    assert u["text"].startswith("15. | DPSS.CO.PD.No.S-99/02.14.006/2021-22 |")


@pytest.mark.parametrize("quote", [
    None,  # the whole row
    # the row without its scope: the verifier reads the row, not only the quote
    SBR_TITLE,
])
def test_verifier_refuses_a_document_repeal_from_a_scoped_row(quote):
    doc = parse("n12620")
    row = next(p for p in doc.paragraphs if p.text.startswith("Paragraph 60"))
    snap = Snapshot(docs=[doc, sbr_held()])
    e = make_edge("REPEALS", doc.doc_id, SBR_MD, effective=doc.issued, observed=doc.issued,
                  provenance="explicit", evidence=Evidence(doc.doc_id, quote or row.text),
                  extractor="owner_added", review="confirmed")
    result = verify(e, snap)
    assert not result.ok
    assert any("only part of a document (Paragraph 60 and Annex XVII)" in r
               for r in result.reasons)


@pytest.mark.parametrize(("sentence", "scoped"), [
    ("Paragraph 5 of the following circulars shall stand repealed:", True),
    ("The following paragraphs of the Master Direction stand repealed:", True),
    ("The following instructions in Chapter III of the Master Direction stand repealed:", True),
    ("The provisions contained in Annex II to the following circulars stand repealed:", True),
    ("The following circular/paragraph stands repealed with the issuance of these directions:",
     False),  # some rows are circulars; each row says which it is
    ("In terms of paragraph 3 of these Directions, the following circulars stand repealed:",
     False),
    ("10.1 With the issue of these Directions, the following guidelines stands repealed", False),
    ("Under Section 45L of the RBI Act, 1934, the following circulars stand repealed", False),
])
def test_intro_scope(sentence, scoped):
    assert (intro_scope(sentence) is not None) == scoped


@pytest.mark.parametrize(("text", "scope"), [
    ("Para 5 and 6 of Prepaid Payment Instruments (PPIs)", "Para 5 and 6"),
    ("Annex XVII to Circular X", "Annex XVII"),
    ("Clause 4(b) of the Notification", "Clause 4(b)"),
    ("Chapter III, Section II of the Master Direction", "Chapter III, Section II"),
    ("Circular on KYC (paragraphs 2.1 to 2.4 only)", "paragraphs 2.1 to 2.4"),
    ("Annex to the circular on cards", "Annex"),
    ("Notification No. 85", None),
    ("Amendments to Regulations (i) Transactions in Government Securities", None),
    ("Master Circular on Prepaid Payment Instruments - Amendments to paragraph 7.9", None),
    ("Nomination Rules under Section 45QB of RBI Act for NBFC Deposits", None),
    ("Cash Withdrawal at Points-of-Sale (PoS) Devices", None),
    ("Returns - Department of Payment and Settlement Systems - Submission in CIMS", None),
])
def test_partial_scope(text, scope):
    assert partial_scope(text) == scope


def test_scoped_intro_makes_every_row_partial():
    # Test double: md13374's sentence narrowed to a paragraph; the rows are the page's own.
    doc = parse("md13374")
    paras = [dataclasses.replace(p, text="Paragraph 2 of the following circulars, issued by "
                                         "the Reserve Bank, stands repealed.")
             if "following circulars" in p.text else p for p in doc.paragraphs]
    doc = dataclasses.replace(doc, paragraphs=paras)
    x = extract(Snapshot(docs=[doc]), [])
    assert not by(x.edges, type="REPEALS") and len(partials(x)) == 8
    snap, _ = build("md13374", lists=False)
    whole = by(extract(snap, []).edges, type="REPEALS")[0]
    snap.docs = [doc]
    assert any("only part of a document" in r for r in verify(whole, snap).reasons)


def test_named_repeal_of_a_paragraph_is_reported():
    # Test double: a repeal sentence that names a paragraph of a circular.
    doc = parse("md13374")
    text = ("Paragraph 4 of the circular DPSS.CO.PD.No.447/02.14.003/2019-20 dated August 21, "
            "2019 stands repealed.")
    paras = [dataclasses.replace(p, text=text, links=[]) if "following circulars" in p.text else p
             for p in doc.paragraphs if p.kind != "table_row"]
    snap = Snapshot(docs=[dataclasses.replace(doc, paragraphs=paras)])
    x = extract(snap, [])
    assert not by(x.edges, type="REPEALS")
    assert [u["kind"] for u in x.unresolved] == ["repeals_partial"]


@pytest.mark.parametrize(("sentence", "excepted"), [
    ("The following circulars are hereby repealed except for an existing PA - CB:", True),
    ("Except for paragraph 4, the following circulars stand repealed:", True),
    ("Save as provided herein, the following circulars stand repealed:", True),
    ("The following circulars, save to the extent applicable to banks, stand repealed:", True),
    ("The following circulars stand repealed:", False),
])
def test_exception_before_or_after_the_verb(sentence, excepted):
    assert (repeal_exception(sentence) is not None) == excepted
    intro = next(p for p in parse("md13374").paragraphs if "following circulars" in p.text)
    doc = parse("md13374")
    doc = dataclasses.replace(doc, paragraphs=[
        dataclasses.replace(p, text=sentence) if p is intro else p for p in doc.paragraphs])
    assert repeal_lists(doc)[0].conditional == excepted
