"""Rules that bind some firms, or in some parts, only from a day after their first; and the days on
which RBI changed a text that no link explains. Every page here is invented, not RBI text."""

from __future__ import annotations

import dataclasses
from datetime import date
from pathlib import Path

import pytest
from graph_fixtures import constructed_edge, invented

from inforce.graph.extract import extract
from inforce.graph.later import READ, Later, Read, later_days, unread_clauses
from inforce.graph.status import Graph
from inforce.graph.updates import update_days, updates
from inforce.models import Stub
from inforce.store import Snapshot, read_snapshot

RULE = "rbi:md:901"
MAY = date(2032, 5, 1)
SMALL = "Big lenders begin now. For tiny ones the directions shall come into force from May 1, 2032."


def test_the_day_is_the_clauses_and_the_words_are_ours():
    rule = invented(RULE, "1. A start.", SMALL)
    line = Read(RULE, RULE, "tiny", MAY, group="small lenders")
    assert later_days([rule], [line]) == {RULE: [Later(MAY, group="small lenders")]}
    assert unread_clauses([rule], [line]) == []


@pytest.mark.parametrize("clause", [
    SMALL,
    "These Master Directions shall come into effect with effect from 1 May 2032 for tiny lenders.",
    "The Directions under Part C shall come into force from May 1, 2032.",
    "They begin now, but not para 7, which shall become effective from May 1, 2032.",
    "Item 2(b) of the Annex shall be applicable on May 1, 2032.",
    "Every tiny lender shall ensure compliance with these directions by May 1, 2032.",
    "Tiny lenders shall comply with the Master Directions by May 1, 2032.",
    "Big ones begin now and tiny lenders shall comply by May 1, 2032.",
])
def test_a_clause_that_nobody_has_read_is_reported_and_shows_nothing(clause):
    rule = invented(RULE, "1. A start.", clause)
    assert later_days([rule], []) == {}
    assert unread_clauses([rule], []) == [(RULE, f"{RULE}/0002", clause)]
    logged = [u for u in extract(Snapshot(docs=[rule]), []).unresolved if u["kind"] == "begins_later"]
    assert logged == [{"kind": "begins_later", "doc_id": RULE, "para_id": f"{RULE}/0002",
                       "text": clause}]


@pytest.mark.parametrize("clause", [
    "A lender shall send its first return by May 1, 2032.",
    "Loans made after May 1, 2032 need a second signature.",
    "These Directions shall become effective on January 1, 2031.",  # its own first day
    "These Directions shall become effective on May 1, 2030.",  # those of an older text it prints
])
def test_a_duty_with_a_day_of_its_own_is_not_a_later_start(clause):
    assert unread_clauses([invented(RULE, clause)], []) == []


def test_a_line_whose_clause_is_gone_shows_nothing_and_is_reported():
    line = Read(RULE, RULE, "tiny", MAY, group="small lenders")
    for text in (SMALL.replace("2032", "2033"), SMALL.replace("tiny", "other"), "1. A start."):
        rule = invented(RULE, text)
        assert later_days([rule], [line]) == {}
        assert (RULE, RULE, "tiny, 2032-05-01") in unread_clauses([rule], [line])
    # and none of a rule that is not held, or that itself begins no sooner
    assert unread_clauses([invented("rbi:md:902", "1. A start.")], [line]) == []
    assert later_days([invented(RULE, SMALL, effective=MAY)], [line]) == {}


def test_another_document_may_put_a_part_off():
    rule = invented(RULE, "1. A start.", "2. Cards.")
    order = invented("rbi:nt:902", "1. The timeline for implementation of rule 2 moves to May 1, 2032.",
                     issued=date(2031, 6, 1))
    line = Read(RULE, "rbi:nt:902", "timeline", MAY, part="rule 2")
    assert later_days([rule, order], [line]) == {RULE: [Later(MAY, part="rule 2")]}
    assert unread_clauses([rule, order], [line]) == []
    assert unread_clauses([rule, order], []) == [("rbi:nt:902", "rbi:nt:902/0001",
                                                 order.paragraphs[0].text)]
    assert later_days([rule], [line]) == {}


def test_a_clause_about_other_directions_is_read_once_and_says_nothing():
    note = "See the Loan Directions. These Directions shall come into force from May 1, 2032."
    rule = invented(RULE, note)
    line = Read(RULE, RULE, "Loan", MAY)
    assert later_days([rule], [line]) == {} and unread_clauses([rule], [line]) == []


def test_the_first_of_several_days_comes_first():
    text = "They begin now, but para 7 shall come into effect from May 1, 2032 and para 8 shall come into effect from March 1, 2031."
    lines = [Read(RULE, RULE, "para 7", MAY, part="paragraph 7"),
             Read(RULE, RULE, "para 8", date(2031, 3, 1), part="paragraph 8")]
    assert [x.day for x in later_days([invented(RULE, text)], lines)[RULE]] == [date(2031, 3, 1), MAY]


def test_the_words_are_short_and_one_kind_each():
    for r in READ:
        assert r.group is None or r.part is None
        said = r.group or r.part or ""
        assert len(said.split()) < 8 and said == said.strip() and not said.endswith(".")
        assert not said[:1].isupper() or said.startswith("Part "), "it stands inside a sentence"


SNAPSHOT = Path("data/snapshot/rbi")


@pytest.mark.raw
def test_every_line_has_its_clause_in_the_held_pages():
    if not (SNAPSHOT / "docs.jsonl").exists():
        pytest.skip("no snapshot")
    docs = read_snapshot(SNAPSHOT).docs
    assert unread_clauses(docs) == []
    shown = {(k, x.day) for k, xs in later_days(docs).items() for x in xs}
    assert shown == {(r.rule, r.day) for r in READ if r.group or r.part}


# ---- the days on which RBI changed a text


def changed(*blocks, **kw):
    return invented(RULE, *blocks, title="Token Rules, 2031", version=date(2033, 1, 1), **kw)


HEAD = ("January 1, 2031 (Updated as on January 1, 2033) (Updated as on June 1, 2032*) "
        "(Updated as on December 1, 2030)")


def test_the_page_lists_the_days_of_its_versions_and_of_its_changes():
    doc = changed("# Token Rules, 2031", HEAD, "1. A ^1^rule.", "2. Another.",
                  "^1^ Inserted with effect from March 10, 2032.", "^2^ See X dated May 1, 2032.")
    assert update_days(doc) == [date(2032, 3, 10), date(2032, 6, 1), date(2033, 1, 1)]
    # further down the words are about another text
    doc = changed("1.", "2.", "3.", "4.", "5.", "6.", "As in the Loan Rules (Updated as on June 1, 2032).")
    assert update_days(doc) == []


def _edge(src, day, dst=f"{RULE}/0003"):
    return constructed_edge("AMENDS", src, dst, day)


def test_a_day_that_a_link_explains_is_not_an_open_update():
    doc = changed("# Token Rules, 2031", HEAD, "1. A ^1^rule.",
                  "^1^ Inserted with effect from March 10, 2032.")
    early = invented("rbi:nt:902", "1. A change.", issued=date(2032, 6, 1),
                     effective=date(2032, 8, 1))
    listed = Stub("rbi:nt:903", "link", None, "A change", date(2032, 2, 1), None, 903)
    snap = Snapshot(docs=[doc, early], stubs=[listed])
    assert updates(snap, Graph(snap)) == {
        RULE: [date(2032, 3, 10), date(2032, 6, 1), date(2033, 1, 1)]}
    # by the day an amendment was issued, or the day from which it applies
    snap.edges = [_edge("rbi:nt:902", date(2032, 8, 1)), _edge("rbi:nt:903", date(2032, 3, 10))]
    assert updates(snap, Graph(snap)) == {RULE: [date(2033, 1, 1)]}
    # not by one that a person refused, nor by a link of another kind
    refused = dataclasses.replace(snap.edges[1], provenance="inferred", review="rejected")
    refers = constructed_edge("REFERS_TO", "rbi:nt:903", RULE, None, observed=date(2032, 3, 10))
    snap.edges = [refused, refers]
    assert updates(snap, Graph(snap))[RULE] == [date(2032, 3, 10), date(2032, 6, 1), date(2033, 1, 1)]


def test_two_ids_of_one_page_share_their_days():
    doc = changed("# Token Rules, 2031", HEAD)
    twin = dataclasses.replace(
        doc, doc_id="rbi:nt:901", kind="nt",
        paragraphs=[dataclasses.replace(p, doc_id="rbi:nt:901", para_id=p.para_id.replace("md", "nt"))
                    for p in doc.paragraphs])
    other = invented("rbi:nt:902", "1. A change.", issued=date(2032, 6, 1))
    snap = Snapshot(docs=[doc, twin, other])
    snap.edges = [_edge("rbi:nt:902", date(2032, 6, 1), RULE)]
    assert updates(snap, Graph(snap)) == {
        RULE: [date(2033, 1, 1)], "rbi:nt:901": [date(2033, 1, 1)]}


def test_a_page_that_was_never_changed_is_not_in_it():
    snap = Snapshot(docs=[invented(RULE, "1. A rule.")])
    assert updates(snap, Graph(snap)) == {}
