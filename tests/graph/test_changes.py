"""What an amendment does to one paragraph: replaces it, deletes it, or changes a part."""

from __future__ import annotations

import dataclasses
from datetime import date

import pytest
from graph_fixtures import build, constructed_edge

from inforce.graph.changes import clause_effect, is_rule
from inforce.graph.status import Graph

ON = date(2027, 4, 1)


@pytest.mark.parametrize(("quote", "number", "effect"), [
    ("(1) Para 26 shall be substituted by the following, namely:", "26", "replaced"),
    ("(i) Paragraph 92 shall be substituted by the following, namely: -", "92", "replaced"),
    ("(ii) Paragraph 93 shall be deleted.", "93", "deleted"),
    ("(7) The paragraph 30 shall be deleted.", "30", "deleted"),
    ("Paragraph 6 of the said Directions shall be omitted.", "6", "deleted"),
    ("Paragraph 4.2 shall be deleted.", "4.2", "deleted"),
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
