"""The dates a page's own endnotes give its passages. Every page here is invented, not RBI text."""

from __future__ import annotations

import dataclasses
import re
from datetime import date

import pytest

from inforce.graph.endnotes import added_later
from inforce.graph.status import Graph
from inforce.graph.updates import update_days
from inforce.index.bundle import BundleGraph
from inforce.models import Doc, FootnoteMark, Link, Paragraph
from inforce.store import Snapshot


def page(*blocks) -> Doc:
    """A page of ``blocks``: a text, or ``(text, mark, ...)`` for a text with those footnote marks,
    each in the place of a "^". "# ..." is a heading and "| ..." a row of a table."""
    paras, at = [], 0
    for n, block in enumerate(blocks, 1):
        text, *marks = block if isinstance(block, tuple) else (block,)
        kind = {"#": "heading", "|": "table_row"}.get(text[0], "text")
        text = text.lstrip("#| ")
        number = re.match(r"\W*(\d+[A-Z]*)\.", text)
        notes = []
        for mark in marks:
            where = text.index("^")
            text = text.replace("^", mark, 1)
            notes.append(FootnoteMark(mark, where, where + len(mark)))
        paras.append(Paragraph(
            para_id=f"rbi:md:1/{n:04d}", doc_id="rbi:md:1", ordinal=n,
            number=number and number[1], chapter=None, section=None, kind=kind, text=text,
            start=at, end=at + len(text), footnotes=notes))
        at += len(text) + 1
    day = date(2024, 1, 1)
    return Doc(doc_id="rbi:md:1", kind="md", rbi_id=1, refs=[], title="Invented Direction",
               issued=day, effective=day, version_date=date(2026, 6, 1), entity_types=["nbfc"],
               listed_status="current", parent_ids=[], paragraphs=paras)


def ids(doc: Doc) -> dict[int, date]:
    return {int(k[-4:]): v for k, v in added_later(doc).items()}


def test_with_effect_from_beats_the_date_of_the_instrument():
    doc = page(("A ^token rule.", "1"), "Other rule.",
               ("^ Added with effect from March 10, 2026, vide X dated January 5, 2026.", "1"))
    assert ids(doc) == {1: date(2026, 3, 10)}


def test_without_it_the_instrument_s_date_is_the_earliest():
    doc = page(("A ^token rule.", "1"), ("^ Substituted vide X dated June 24, 2026.", "1"))
    assert ids(doc) == {1: date(2026, 6, 24)}


@pytest.mark.parametrize("note", [
    "^ Inserted vide X No. 12 dated March 10,2026", "^ Inserted vide X No. 12 dated March 10 ,2026",
    "^ Added with effect from March 10,2026, vide X dated January 5, 2026.",
    "^ Inserted vide X (AB)-2026dated March 10, 2026", "^ Inserted vide X/2025-26 March 10, 2026",
])
def test_a_date_counts_as_the_page_prints_it(note):
    assert ids(page(("A ^token rule.", "1"), (note, "1"))) == {1: date(2026, 3, 10)}


@pytest.mark.parametrize("note", [
    "^ Inserted vide Notification No. 12.", "^ See circular X dated May 1, 2026.",
    "^ Inserted vide Notification No. 12, for tokens held since May 1, 2026."])
def test_a_note_with_no_date_of_a_change_marks_nothing(note):
    assert ids(page(("A ^token rule.", "1"), (note, "1"))) == {}


def test_ibid_is_the_note_before():
    doc = page(("A ^token rule.", "1"), ("B ^token rule.", "2"),
               ("^ Added with effect from March 10, 2026.", "1"), ("^ Ibid.", "2"))
    assert ids(doc) == {1: date(2026, 3, 10), 2: date(2026, 3, 10)}


@pytest.mark.parametrize("between", [
    "Some other line of the page.", ("^ See circular X dated May 1, 2020.", "3")])
def test_ibid_takes_a_date_only_from_the_note_directly_above(between):
    doc = page(("B ^token rule.", "2"), ("^ Added with effect from March 10, 2026.", "1"),
               between, ("^ Ibid.", "2"))
    assert ids(doc) == {}


@pytest.mark.parametrize("other", [
    "^ Inserted vide Notification No. 12.", "^ See circular X dated May 1, 2026.",
    "^ For example, a token."])
def test_a_number_with_a_second_note_that_cannot_be_read_gives_nothing(other):
    doc = page(("A ^token rule.", "1"), ("^ Added with effect from March 10, 2026.", "1"),
               (other, "1"))
    assert ids(doc) == {}


def test_two_notes_of_one_number_give_the_earlier():
    doc = page(("A ^token rule.", "1"), ("^ Added with effect from March 10, 2026.", "1"),
               ("^ Inserted with effect from April 10, 2026.", "1"))
    assert ids(doc) == {1: date(2026, 3, 10)}


def test_a_bracket_marks_every_paragraph_to_its_close():
    doc = page(("^[13A. The policy shall [at least] include:", "1"), "(a) limits;",
               "(b) terms.]", "14. Not marked.",
               ("^ Added with effect from March 10, 2026.", "1"))
    assert sorted(ids(doc)) == [1, 2, 3]


INSERTED = ("^ Added with effect from March 10, 2026.", "1")
SUBSTITUTED = ("^ Substituted with effect from March 10, 2026.", "1")
RULE = ["(a) limits;", "(b) terms.", "14. Another rule."]


@pytest.mark.parametrize("blocks, dated", [
    pytest.param([("^13A. The policy shall include:", "1"), *RULE, INSERTED], [1, 2, 3], id="rule"),
    pytest.param([("13 A. ^The policy shall include:", "1"), *RULE, INSERTED], [1, 2, 3],
                 id="rule with a space in its number"),
    pytest.param([("13 A^. The policy shall include:", "1"), *RULE, INSERTED], [1, 2, 3],
                 id="rule with the mark in its number"),
    pytest.param([("# ^Token files", "1"), "13A. A file is kept.", "It is then closed.",
                  "# Books", INSERTED], [1, 2, 3], id="title"),
    pytest.param([("# Token files^", "1"), "13A. A file is kept.", "# Books", INSERTED],
                 [1, 2], id="title with the mark at its end"),
    pytest.param(["13. A policy includes:", ("(1A) ^These limits:", "1"), "(i) by day;",
                  "(ii) by night;", "(2) terms.", INSERTED], [2, 3, 4], id="item"),
    pytest.param(["| (v) | Blue tokens | 5", ("| ^(vi) | Red tokens", "1"), "| (a) | light | 6",
                  "| (vii) | Green tokens | 7", INSERTED], [2, 3], id="row of a table"),
    pytest.param([("13A. The policy shall include^:", "1"), *RULE, INSERTED], [1],
                 id="not where the mark is on some of the words"),
    pytest.param([("^13A. The policy shall include:", "1"), *RULE, SUBSTITUTED], [1],
                 id="not where the line was only changed"),
])
def test_an_inserted_line_brings_what_stands_under_it(blocks, dated):
    assert sorted(ids(page(*blocks))) == dated


def test_a_bracket_never_closed_marks_what_stands_under_its_line():
    assert sorted(ids(page(("^[13A. The policy shall include:", "1"), *RULE, SUBSTITUTED))) == [
        1, 2, 3]


def test_a_bracket_that_closes_nothing_ends_the_wording_marked_above_it():
    items = ["(1) 'token' means a test unit;", ("^[(2) 'file' means a list;]", "1"),
             "(3) 'book' means a file;]", "(4) 'day' means a working day."]
    assert sorted(ids(page(*items, SUBSTITUTED))) == [2, 3]
    assert sorted(ids(page(*items[:2], "# Books", *items[2:], SUBSTITUTED))) == [2]


@pytest.mark.parametrize("words, dated", [
    ("Paras 13A and 13C inserted", [1, 2, 5, 6]),
    ("Instructions in para 13A, 13C introduced", [1, 2, 5, 6]),
    ("Paragraph 13A renumbered as 13A(1)", [1])])
def test_a_note_dates_the_rules_it_says_are_new(words, dated):
    doc = page(("# 13A. ^Token files", "1"), "A file is kept.", "# 13B. Letters", "They are short.",
               "# 13C. Books", "A book is closed at night.", "# 14. Fees",
               (f"^ {words} vide circular X dated March 10, 2026.", "1"))
    assert sorted(ids(doc)) == dated


VIDE = ("^ Vide circular X dated March 10, 2026.", "1")


@pytest.mark.parametrize("blocks, dated", [
    pytest.param([("# 13A. ^Token files", "1"), "A file is kept.", "# 14. Books", VIDE], [1, 2],
                 id="a rule put in between"),
    pytest.param([("# 13. Token files^", "1"), "A file is kept.", "# 14. Books", VIDE], [1],
                 id="any other rule"),
    pytest.param(["13. A policy includes:", ("(1A) ^These limits:", "1"), "(i) by day;",
                  "(2) terms.", VIDE], [2, 3], id="an item put in between"),
    pytest.param(["13. A policy includes:", ("(2) ^These limits:", "1"), "(i) by day;",
                  "(3) terms.", VIDE], [2], id="any other item"),
])
def test_a_note_that_only_names_its_circular(blocks, dated):
    assert sorted(ids(page(*blocks))) == dated


def test_a_table_s_own_notes_are_not_the_page_s():
    table = [("| Blue tokens^ | 5", "1"), "| Notes:", "| 1 | Includes the light ones"]
    assert ids(page(*table, INSERTED)) == {}
    assert sorted(ids(page(*table[:2], "The fee is small.", INSERTED))) == [1]


def test_a_note_ends_where_the_next_begins():
    notes = "^ Inserted vide X dated May 2, 2025. ^Inserted vide Y dated March 10, 2026."
    doc = page(("A ^token rule.", "1"), ("B ^token rule.", "2"), (notes, "1", "2"))
    assert ids(doc) == {1: date(2025, 5, 2), 2: date(2026, 3, 10)}
    doc = page(("A ^token rule.", "1"), ("B ^token rule.", "2"), (notes.replace(" ^", " 2. "), "1"))
    assert ids(doc) == {1: date(2025, 5, 2), 2: date(2026, 3, 10)}


@pytest.mark.parametrize("note", [
    "^ Inserted vide X dated May 2, 2025 and substituted vide Y dated March 10, 2026.",
    "^ Substituted with effect from March 10, 2026, and in part with effect from May 2, 2025."])
def test_of_several_dates_in_a_note_the_latest_counts(note):
    assert ids(page(("A ^token rule.", "1"), (note, "1"))) == {1: date(2026, 3, 10)}


@pytest.mark.parametrize("marks", [("1", "2"), ("2", "1")])
def test_of_several_marks_on_a_paragraph_the_latest_counts(marks):
    doc = page(("A ^token ^rule.", *marks), INSERTED,
               ("^ Substituted with effect from May 2, 2025.", "2"))
    assert ids(doc) == {1: date(2026, 3, 10)}


def test_the_status_follows_the_endnote():
    doc = page(("A ^token rule.", "1"), ("^ Added with effect from March 10, 2026.", "1"))
    graph = Graph(Snapshot(docs=[doc]))
    before = graph.status_on("rbi:md:1/0001", date(2026, 3, 9))
    assert before.status == "not_yet_effective"
    assert "added or changed later" in before.notes[0]
    assert graph.status_on("rbi:md:1/0001", date(2026, 3, 10)).status == "in_force"
    assert graph.status_on("rbi:md:1", date(2026, 3, 9)).status == "in_force"


FILES = {"twins": [], "edges": [], "document_amendments": [], "paragraph_changes": [],
         "added_later": {"rbi:md:1/0001": "2026-03-10"}, "last_endnote": {"rbi:md:1": "2026-04-10"},
         "wait": {"held": 0, "later": 0, "days": 0, "years": 1}, "listed_as": {}, "taken_in_part": {}}


def test_the_bundle_s_graph_reads_the_same_dates_from_the_files():
    graph = BundleGraph(Snapshot(), FILES, {}, {})
    assert graph.added_after("rbi:md:1/0001", date(2026, 3, 9)) == date(2026, 3, 10)
    assert graph.added_after("rbi:md:1/0001", date(2026, 3, 10)) is None


@pytest.mark.parametrize("files", [False, True])
def test_the_note_on_the_wording_runs_to_the_last_endnote(files):
    """RBI may update a page without saying so at its top: then only the endnotes show it. The last
    one counts even where it does not say which paragraph it is on, as with two of one number."""
    doc = dataclasses.replace(
        page(("A ^token rule.", "1"), "Other rule.", INSERTED,
             ("^ Substituted vide X dated April 10, 2026.", "1")), version_date=date(2024, 1, 1))
    snap = Snapshot(docs=[doc])
    wording = {doc.doc_id: doc.version_date}
    graph = BundleGraph(snap, FILES, wording, {}) if files else Graph(snap)
    note = ("wording as updated on 2026-04-10; we don't have the text that applied on 2026-04-09; "
            "it may differ")
    for node in ("rbi:md:1", "rbi:md:1/0001", "rbi:md:1/0002"):
        assert graph.status_on(node, date(2026, 4, 9)).notes == [note]
        assert graph.status_on(node, date(2026, 4, 10)).notes == []


def test_a_date_after_dated_anywhere_on_the_page_is_a_change_of_the_page():
    """RBI has changed pages without a new date at the top and without an endnote: then only a
    letter or circular that the text names shows it."""
    doc = dataclasses.replace(page("A token rule.", "A token letter dated April 10, 2026."),
                              version_date=date(2024, 1, 1))
    graph = Graph(Snapshot(docs=[doc]))
    note = ("wording as updated on 2026-04-10; we don't have the text that applied on 2026-04-09; "
            "it may differ")
    assert graph.status_on("rbi:md:1/0001", date(2026, 4, 9)).notes == [note]
    assert graph.status_on("rbi:md:1/0001", date(2026, 4, 10)).notes == []


@pytest.mark.parametrize("head", [
    "(Updated as on April 10, 2026)", "(As amended upto April 10, 2026)", "Amended up to April 10,2026",
    "January 1, 2024 (Updated as on April 10, 2026) (Updated as on March 1, 2026*)"])
def test_a_day_at_the_head_of_the_page_is_a_change_of_the_page(head):
    """RBI may write there that it has updated a page and leave out what was changed. If that day is
    later than each note, it is the last one."""
    issued = {"issued": date(2024, 1, 1), "version_date": date(2024, 1, 1)}
    doc = dataclasses.replace(page(head, ("A ^token rule.", "1"), INSERTED), **issued)
    assert Graph(Snapshot(docs=[doc])).last_endnote == {"rbi:md:1": date(2026, 4, 10)}
    assert update_days(doc)[-1] == date(2026, 4, 10)
    assert Graph(Snapshot(docs=[doc])).status_on("rbi:md:1", date(2026, 3, 20)).notes == [
        "wording as updated on 2026-04-10; we don't have the text that applied on 2026-03-20; it may differ"]
    # one before its own issue is that of the text it prints, and further down it is about another text
    for other in (page("Amended up to December 31, 2023", "A token rule."),
                  page(*(f"Rule {n}." for n in range(6)), head)):
        other = dataclasses.replace(other, **issued)
        assert Graph(Snapshot(docs=[other])).last_endnote == {} and update_days(other) == []


TITLE = "Reserve Bank of India (Token Files) Directions, 2026"


def naming(words: str, issued: date = date(2026, 7, 31)) -> Graph:
    """A page of 2024 whose first line links, with ``words``, a held document of ``issued``."""
    doc = dataclasses.replace(page(f"A lender shall follow the {words}.", "Other rule."),
                              version_date=date(2024, 1, 1))
    link = Link("rbi:md:2", words, 25, 25 + len(words))
    doc = dataclasses.replace(
        doc, paragraphs=[dataclasses.replace(doc.paragraphs[0], links=[link]), doc.paragraphs[1]])
    named = dataclasses.replace(page("A file is kept."), doc_id="rbi:md:2", rbi_id=2, title=TITLE,
                                issued=issued, effective=issued, version_date=issued, paragraphs=[])
    return Graph(Snapshot(docs=[doc, named]))


@pytest.mark.parametrize("words", [TITLE, TITLE + " (as amended from time to time)"])
def test_a_line_that_names_a_later_document_by_its_title_dates_from_it(words):
    graph = naming(words)
    before = graph.status_on("rbi:md:1/0001", date(2026, 7, 30))
    assert before.status == "not_yet_effective"
    assert before.notes == [("added or changed later: by the page's endnotes or a document it "
                            "names, not in force before 2026-07-31")]
    assert graph.status_on("rbi:md:1/0001", date(2026, 7, 31)).status == "in_force"
    other = graph.status_on("rbi:md:1/0002", date(2026, 7, 30))
    assert other.status == "in_force"
    assert other.notes[0].startswith("wording as updated on 2026-07-31;")


@pytest.mark.parametrize("words, issued", [
    ("Directions on token files", date(2026, 7, 31)),  # the link could point anywhere since
    (TITLE, date(2023, 7, 31)),  # not later than the page
])
def test_a_link_dates_nothing_unless_the_words_name_a_later_document(words, issued):
    graph = naming(words, issued)
    assert graph.added_after("rbi:md:1/0001", date(2024, 6, 1)) is None


def test_a_note_at_the_foot_is_no_older_than_the_change_it_tells_of():
    doc = page(("A ^token ^rule.", "1", "2"), "Other rule.",
               ("^ Added with effect from March 10, 2026.", "1"), ("^ Ibid.", "2"),
               ("^ See circular X dated May 1, 2020.", "3"))
    graph = Graph(Snapshot(docs=[doc]))
    for line in ("rbi:md:1/0003", "rbi:md:1/0004"):
        assert graph.status_on(line, date(2026, 3, 9)).status == "not_yet_effective"
        assert graph.status_on(line, date(2026, 3, 10)).status == "in_force"
    for line in ("rbi:md:1/0002", "rbi:md:1/0005"):
        assert graph.status_on(line, date(2026, 3, 9)).status == "in_force"


def test_a_rule_number_that_stands_twice_on_the_page_dates_neither():
    """An endnote that names "paragraph 15A" does not say which of two such rules it means."""
    once = ("15A. A file is kept.", "16. A book.", (("^ Paragraph 15A inserted vide X dated "
                                                     "March 10, 2026."), "1"))
    assert ids(page(*once)) == {1: date(2026, 3, 10)}
    assert ids(page("15A. A file is kept.", "15A. A file is closed.", *once[1:])) == {}


def test_a_document_that_was_only_updated_later_dates_nothing():
    graph = naming(TITLE, date(2023, 7, 31))
    named = dataclasses.replace(graph.docs["rbi:md:2"], version_date=date(2026, 7, 31))
    graph = Graph(Snapshot(docs=[graph.docs["rbi:md:1"], named]))
    assert graph.added_after("rbi:md:1/0001", date(2024, 6, 1)) is None


def test_a_title_that_every_edition_has_dates_nothing():
    """RBI may lead an old link to a newer edition of the same title."""
    graph = naming("Master Circular - Token Files")
    named = dataclasses.replace(graph.docs["rbi:md:2"], title="Master Circular - Token Files")
    graph = Graph(Snapshot(docs=[graph.docs["rbi:md:1"], named]))
    assert graph.added_after("rbi:md:1/0001", date(2024, 6, 1)) is None


def test_a_date_after_dated_counts_beside_an_older_endnote():
    d = page(("A ^token rule.", "1"), "A token letter dated April 10, 2026.",
             ("^ Inserted vide X dated March 10, 2025.", "1"))
    d = dataclasses.replace(d, version_date=date(2024, 1, 1))
    assert Graph(Snapshot(docs=[d])).last_endnote == {"rbi:md:1": date(2026, 4, 10)}


def test_of_two_notes_on_one_line_the_later_date_counts():
    d = page(("A ^token ^rule.", "1", "2"),
             ("^ Added with effect from April 10, 2026. ^ Added with effect from March 10, 2026.",
              "1", "2"))
    assert Graph(Snapshot(docs=[d])).added_later["rbi:md:1/0002"] == date(2026, 4, 10)
