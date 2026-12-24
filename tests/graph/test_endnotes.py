"""The dates a page's own endnotes give its passages. Every page here is invented, not RBI text."""

from __future__ import annotations

from datetime import date

import pytest

from inforce.graph.endnotes import added_later
from inforce.graph.status import Graph
from inforce.index.bundle import BundleGraph
from inforce.models import Doc, FootnoteMark, Paragraph
from inforce.store import Snapshot


def page(*blocks) -> Doc:
    """A page of ``blocks``: text, or ``(text, mark)`` for a text with that footnote mark in it."""
    paras, at = [], 0
    for n, block in enumerate(blocks, 1):
        text, mark = block if isinstance(block, tuple) else (block, None)
        marks = []
        if mark:
            where = text.index("^")
            text = text.replace("^", mark, 1)
            marks = [FootnoteMark(mark, where, where + len(mark))]
        paras.append(Paragraph(
            para_id=f"rbi:md:1/{n:04d}", doc_id="rbi:md:1", ordinal=n, number=None, chapter=None,
            section=None, kind="text", text=text, start=at, end=at + len(text), footnotes=marks))
        at += len(text) + 1
    day = date(2024, 1, 1)
    return Doc(doc_id="rbi:md:1", kind="md", rbi_id=1, refs=[], title="Invented Direction",
               issued=day, effective=day, version_date=date(2026, 6, 1), entity_types=["nbfc"],
               listed_status="current", parent_ids=[], paragraphs=paras)


def ids(doc: Doc) -> dict[int, date]:
    return {int(k[-4:]): v for k, v in added_later(doc).items()}


def test_with_effect_from_beats_the_date_of_the_instrument():
    doc = page(("A ^token rule.", "1"), "Other rule.",
               ("^ Inserted with effect from March 10, 2026, vide X dated January 5, 2026.", "1"))
    assert ids(doc) == {1: date(2026, 3, 10)}


def test_without_it_the_instrument_s_date_is_the_earliest():
    doc = page(("A ^token rule.", "1"), ("^ Substituted vide X dated June 24, 2026.", "1"))
    assert ids(doc) == {1: date(2026, 6, 24)}


def test_a_note_with_no_date_marks_nothing():
    doc = page(("A ^token rule.", "1"), ("^ Inserted vide Notification No. 12.", "1"),
               ("B ^token rule.", "2"), ("^ Vide circular X dated May 1, 2026.", "2"))
    assert ids(doc) == {}


def test_ibid_is_the_note_before():
    doc = page(("A ^token rule.", "1"), ("B ^token rule.", "2"),
               ("^ Inserted with effect from March 10, 2026.", "1"), ("^ Ibid.", "2"))
    assert ids(doc) == {1: date(2026, 3, 10), 2: date(2026, 3, 10)}


@pytest.mark.parametrize("between", [
    "Some other line of the page.", ("^ Vide circular X dated May 1, 2020.", "3")])
def test_ibid_takes_a_date_only_from_the_note_directly_above(between):
    doc = page(("B ^token rule.", "2"), ("^ Inserted with effect from March 10, 2026.", "1"),
               between, ("^ Ibid.", "2"))
    assert ids(doc) == {}


@pytest.mark.parametrize("other", [
    "^ Inserted vide Notification No. 12.", "^ Vide circular X dated May 1, 2026.",
    "^ For example, a token."])
def test_a_number_with_a_second_note_that_cannot_be_read_gives_nothing(other):
    doc = page(("A ^token rule.", "1"), ("^ Inserted with effect from March 10, 2026.", "1"),
               (other, "1"))
    assert ids(doc) == {}


def test_two_notes_of_one_number_give_the_earlier():
    doc = page(("A ^token rule.", "1"), ("^ Inserted with effect from March 10, 2026.", "1"),
               ("^ Inserted with effect from April 10, 2026.", "1"))
    assert ids(doc) == {1: date(2026, 3, 10)}


def test_a_bracket_marks_every_paragraph_to_its_close():
    doc = page(("^[13A. The policy shall [at least] include:", "1"), "(a) limits;",
               "(b) terms.]", "14. Not marked.",
               ("^ Inserted with effect from March 10, 2026.", "1"))
    assert sorted(ids(doc)) == [1, 2, 3]


def test_a_bracket_never_closed_marks_its_first_paragraph():
    doc = page(("^[13A. A rule that opens:", "1"), "14. Another.",
               ("^ Inserted with effect from March 10, 2026.", "1"))
    assert sorted(ids(doc)) == [1]


def test_the_status_follows_the_endnote():
    doc = page(("A ^token rule.", "1"), ("^ Inserted with effect from March 10, 2026.", "1"))
    graph = Graph(Snapshot(docs=[doc]))
    before = graph.status_on("rbi:md:1/0001", date(2026, 3, 9))
    assert before.status == "not_yet_effective"
    assert "added or changed later" in before.notes[0]
    assert graph.status_on("rbi:md:1/0001", date(2026, 3, 10)).status == "in_force"
    assert graph.status_on("rbi:md:1", date(2026, 3, 9)).status == "in_force"


def test_the_bundle_s_graph_reads_the_same_dates_from_the_files():
    data = {"twins": [], "edges": [], "document_amendments": [], "paragraph_changes": [],
            "added_later": {"rbi:md:1/0001": "2026-03-10"}}
    graph = BundleGraph(Snapshot(), data, {})
    assert graph.added_after("rbi:md:1/0001", date(2026, 3, 9)) == date(2026, 3, 10)
    assert graph.added_after("rbi:md:1/0001", date(2026, 3, 10)) is None
