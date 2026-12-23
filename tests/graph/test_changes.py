"""What an amendment does to one paragraph: replaces it, deletes it, or changes a part."""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13187&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13501&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=3625&Mode=0

from __future__ import annotations

import dataclasses
import json
from datetime import date
from pathlib import Path

import pytest
from graph_fixtures import build, constructed_edge

from inforce.graph.changes import _whole_rule, clause_effect, is_rule
from inforce.graph.status import Graph
from inforce.models import FootnoteMark, Paragraph

ON = date(2027, 4, 1)


@pytest.mark.parametrize(("quote", "number", "effect"), [
    ("(1) Para 26 shall be substituted by the following, namely:", "26", "replaced"),
    ("(i) Paragraph 92 shall be substituted by the following, namely: -", "92", "replaced"),
    ("(ii) Paragraph 93 shall be deleted.", "93", "deleted"),
    ("(7) The paragraph 30 shall be deleted.", "30", "deleted"),
    ("Paragraph 6 of the said Directions shall be omitted.", "6", "deleted"),
    ("Paragraph 4.2 shall be deleted.", "4.2", "deleted"),
    ("(11) Paragraph 101 shall be deleted;", "101", "deleted"),
    ("(9) Paragraph 31 shall be substituted as under, namely: -", "31", "replaced"),
    ("Paragraph 20 shall be substituted by the following, namely, -", "20", "replaced"),
    ("(2) Paragraph 19 shall stand deleted.", "19", "deleted"),
    ("Paragraph 9 shall be replaced by the following:", "9", "replaced"),
    ("(iii) For paragraph 32 of the Master Direction, the following shall be substituted, namely:-",
     "32", "replaced"),
    # a limit after the verb
    ("Paragraph 5 shall be deleted in so far as it applies to Middle Layer NBFCs.", "5", "amended"),
    ("Paragraph 5 shall be deleted for NBFC-UL.", "5", "amended"),
    ("Paragraph 5 shall be deleted other than its proviso.", "5", "amended"),
    ("Paragraph 5 shall be deleted, but the Explanation shall continue.", "5", "amended"),
    ("Paragraph 5 shall be deleted; but the Explanation shall continue.", "5", "amended"),
    ("Paragraph 5 shall be deleted from the table.", "5", "amended"),
    ("Paragraph 5 shall be deleted with effect from April 1, 2028.", "5", "amended"),
    ("Paragraph 5 shall be deleted", "5", "amended"),  # the sentence was cut
    ("Paragraph 5 shall be substituted in part.", "5", "amended"),
    ("Paragraph 5 shall be substituted by the following proviso:", "5", "amended"),
    ("Paragraph 5 shall be substituted by the following in the table:", "5", "amended"),
    ("For paragraphs 98 and 99, the following shall be substituted, namely:", "98", "replaced"),
    ("For paragraph 5(2), the following shall be substituted, namely:", "5", "amended"),
    ("For paragraph 5, the following shall be substituted for NBFC-UL:", "5", "amended"),
    # a part of the paragraph
    ("i. Paragraph 10(15A) shall be inserted as below:", "10", "amended"),
    ("i) The paragraph 10(2) of the said Directions shall be substituted by the following",
     "10", "amended"),
    ("1.The proviso to sub-clause (i) of sub-paragraph (1) of paragraph 6 shall be deleted.",
     "6", "amended"),
    ("(5) The explanation of paragraph 10(2)(iv) shall be deleted.", "10", "amended"),
    # not clear enough to call the whole paragraph dead
    ("Paragraph 45 shall be deleted, except the Notes.", "45", "amended"),
    ("After paragraph 5, paragraph 6 shall be deleted.", "6", "amended"),
    ("Paragraph 26 shall be deleted.", "27", "amended"),
    ("Paragraph 27A shall be inserted as below", "27A", "amended"),
])
def test_what_a_clause_does_to_the_paragraph(quote, number, effect):
    assert clause_effect(quote, number) == effect


def changes(*edges, names=("md12951", "n13755", "md12938")):
    snap, found = build(*names, lists=False)
    g = Graph(dataclasses.replace(snap, edges=[*found, *edges]))
    return g, g.paragraph_changes


def test_a_change_covers_all_that_belongs_to_the_paragraph():
    g, got = changes()
    doc = g.docs["rbi:md:12951"]
    at = next(i for i, p in enumerate(doc.paragraphs)
              if p.number == "26" and p.text.startswith("26. The minimum ticket"))
    para26, explanation, para27, after = doc.paragraphs[at : at + 4]
    assert explanation.text.startswith("Explanation: Ticket size") and explanation.number is None
    assert not is_rule(after)
    (own,), (held,) = got[para26.para_id], got[explanation.para_id]
    assert (own.named, held.named) == (para26.para_id, para26.para_id)
    assert own.effect == held.effect == "replaced"
    assert (own.by, own.effective, own.edge_id) == ("rbi:nt:13755", ON, held.edge_id)
    assert got[para27.para_id][0].named == para27.para_id
    assert after.para_id not in got


def test_notes_on_past_changes_belong_to_no_rule():
    g, _ = changes()
    notes = [p for p in g.docs["rbi:md:12938"].paragraphs if p.text.startswith("1 Inserted with")]
    assert notes and not any(is_rule(p) for p in notes)
    assert not is_rule(g.docs["rbi:md:12951"].paragraphs[2])  # a heading


def test_an_amendment_already_in_the_held_wording_is_no_change():
    _, got = changes()
    para26 = next(k for k, v in got.items() if v[0].named == k and k.startswith("rbi:md:12951/"))
    past = constructed_edge("AMENDS", "rbi:nt:13755", para26, date(2026, 1, 1))
    snap, _ = build("md12951", "n13755", lists=False)
    assert Graph(dataclasses.replace(snap, edges=[past])).paragraph_changes == {}
    unsure = dataclasses.replace(past, effective=ON, verified=False)
    assert Graph(dataclasses.replace(snap, edges=[unsure])).paragraph_changes == {}


# ------------------------------------------------------------------ where a rule ends


INSERTED = json.loads((Path(__file__).resolve().parents[1] / "fixtures" /
                       "inserted_paragraphs.json").read_text(encoding="utf-8"))["cases"]


def paragraph(text: str, number: str | None = None, kind: str = "text", id: str = "x",
              marks=()) -> Paragraph:
    return Paragraph(
        para_id=id, doc_id="d", ordinal=1, kind=kind, number=number, chapter="I", section="A",  # type: ignore
        text=text, start=0, end=len(text),
        footnotes=[FootnoteMark(*m) for m in marks])


@pytest.mark.parametrize("case", INSERTED, ids=[c["live"] for c in INSERTED])
def test_a_rule_ends_where_rbi_inserted_another(case):
    rows = [paragraph(p["text"], p["number"], p["kind"], p["id"], p["marks"])
            for p in case["paragraphs"]]
    # all before it belong to the first, and the inserted one does not
    assert [p.para_id for p in _whole_rule(rows, 0)] == [p.para_id for p in rows[:-1]]
    assert rows[-1].para_id == case["live"]


@pytest.mark.parametrize("text", [
    '"16A. Something new.', "\u201c[16A. Something new.", "16A Something new", "[(16A. Something",
    "13AA. New", "A.3 General Principles", "C2. Additional provisioning", "Chapter VI-A - Relief",
    "[Section B - Scope",
    "9[Mandatory compliance with Prudential Norms 4D. A residuary non-banking company",
    "Annex II", "B. Scope", "2[", "12 An NBFC shall"])
def test_a_new_number_or_label_ends_the_rule(text):
    assert len(_whole_rule([paragraph("16. Old.", "16"), paragraph(text)], 0)) == 1


@pytest.mark.parametrize("row", [
    paragraph("Explanation: Ticket size is the investment."), paragraph("[Provided that it holds."),
    paragraph("(1) Any transaction", "(1)"), paragraph("i. State banks", "i"),
    paragraph("5[(15A) 'asset' means"), paragraph("NBFC-UL shall comply."),
    paragraph("A person shall apply."), paragraph("1 | Cash | 0", kind="table_row"),
    paragraph("7[Explanation: as amended.", marks=[("7", 0, 1)]), paragraph("16.1 A part.", "16.1")])
def test_what_belongs_to_the_rule_stays_with_it(row):
    assert len(_whole_rule([paragraph("16. Old.", "16"), row], 0)) == 2


# ------------------------------------------------------------------ an amendment that went itself


def withdrawn_on(day: date | None, observed: date | None = None):
    gone = constructed_edge("WITHDRAWN_BY", "rbi:md:12938", "rbi:nt:13755", day, observed)
    g, got = changes(gone)
    para26 = next(k for k, v in got.items() if v[0].named == k) if got else None
    return g, got, para26


def test_an_amendment_withdrawn_before_its_date_changes_nothing():
    g, got, _ = withdrawn_on(date(2027, 2, 1))
    assert got == {}
    para26 = next(p.para_id for p in g.docs["rbi:md:12951"].paragraphs
                  if p.text.startswith("26. The minimum ticket"))
    status = g.status_on(para26, ON)
    assert (status.status, status.pending) == ("in_force", [])
    assert withdrawn_on(None, date(2027, 2, 1))[1] == {}  # on the list by then: gone by then


@pytest.mark.parametrize(("day", "observed"), [
    (ON, None), (date(2027, 9, 1), None), (None, date(2027, 9, 1))])
def test_an_amendment_withdrawn_later_is_noted(day, observed):
    _, got, para26 = withdrawn_on(day, observed)
    (change,) = got[para26]
    assert (change.effect, change.effective, change.by_ended) == ("replaced", ON, day or observed)
    assert changes()[1][para26][0].by_ended is None


def test_a_numbered_sub_heading_is_inside_the_rule_and_another_section_is_not():
    """As in 12961: "50. An NBFC desirous ...", "(1) Operational Aspects", "(i) An NBFC ..."."""
    first = paragraph("50. Old.", "50", id="first")
    under = dataclasses.replace(paragraph("(i) A part.", "(i)", id="under"), section="(1)")
    sub = dataclasses.replace(paragraph("(1) Aspects", "(1)", "heading", id="sub"), section="(1)")
    assert [p.para_id for p in _whole_rule([first, sub, under], 0)] == ["first", "under"]
    assert [p.para_id for p in _whole_rule([first, under], 0)] == ["first"]
    title = dataclasses.replace(sub, text="D. Funds", number=None)
    assert [p.para_id for p in _whole_rule([first, title, under], 0)] == ["first"]
