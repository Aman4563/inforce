"""The yearly editions of a text: which is the next one, and what is not known from its day on. All
pages here are invented, not RBI text."""

from __future__ import annotations

import dataclasses
from datetime import date, timedelta

import pytest
from graph_fixtures import dor_list, invented

from inforce.graph.edges import make_edge
from inforce.graph.extract import extract
from inforce.graph.status import Graph
from inforce.graph.verify import Verifier
from inforce.ingest.rbi_listings import ListingRow
from inforce.models import Edge, Evidence
from inforce.store import Snapshot

TITLE = "Token Lenders Margins (Reserve Bank) Directions, 2031"
OLD = "Notification No. ABCD.12/CGM(XY)-2031 dated March 1, 2031"
MARCH = date(2031, 3, 1)
ASKS = "a later edition exists: {}; RBI does not say when this one stopped applying"


def edition(n: int, year: int, title: str = f'Master Circular - "{TITLE}"', *more: str, **kw):
    """A held page that prints the text in July of ``year``."""
    return invented(f"rbi:nt:{n}", f"# {title}", *more, "1. A rule.", title=title,
                    **{"issued": date(year, 7, 1), **kw})


def entry(title: str, day: date, ref: str = "ABCD.(PD).CC.No.7/03.02/2033-34", page: int | None = None) -> ListingRow:
    """A row of RBI's withdrawn list, of a page that we don't hold."""
    return ListingRow("wd_dor", "nt" if page else None, page, ref, title, day)


def next_ones(*docs, rows=()) -> tuple[dict[tuple[str, str], Edge], Snapshot]:
    """The links to a later edition, all checked, by the newer and the older, and the snapshot."""
    snap = Snapshot(docs=list(docs), lists=[dor_list(list(rows))] if rows else [])
    snap.edges = extract(snap, list(rows)).edges
    assert [(e, Verifier(snap).verify(e).reasons) for e in snap.edges if not e.verified] == []
    return {(e.src, e.dst): e for e in snap.edges if e.type == "NEW_EDITION_OF"}, snap


def only(snap: Snapshot, title: str) -> str:
    node, = {s.doc_id for s in snap.stubs if s.title == title}
    return node


# ---- which edition is the next


def test_each_edition_is_followed_by_the_next():
    first, second, third = edition(1, 2032), edition(2, 2033), edition(3, 2034)
    edges, _ = next_ones(third, first, second)
    assert set(edges) == {("rbi:nt:2", "rbi:nt:1"), ("rbi:nt:3", "rbi:nt:2")}
    e = edges["rbi:nt:2", "rbi:nt:1"]
    assert (e.effective, e.observed, e.provenance, e.audience) == (date(2033, 7, 1), date(2033, 7, 1), "explicit", None)
    assert e.evidence == Evidence("rbi:nt:2", second.title, matched_by="title")


def test_the_page_that_issued_the_text_is_not_an_edition():
    issued = invented("rbi:nt:1", f"# {OLD}", "1. A rule.", title=TITLE, issued=date(2031, 3, 6))
    assert next_ones(issued, edition(2, 2032))[0] == {}


def test_an_edition_known_only_from_a_list_counts_on_both_sides():
    title = f"Notification as amended up to June 30, 2033 - '{TITLE}'"
    edges, snap = next_ones(edition(1, 2032), edition(3, 2034), rows=[entry(title, date(2033, 7, 1))])
    row = only(snap, title)
    assert set(edges) == {(row, "rbi:nt:1"), ("rbi:nt:3", row)}
    e = edges[row, "rbi:nt:1"]
    assert (e.effective, e.observed) == (date(2033, 7, 1), snap.lists[0].first_seen)
    assert e.evidence == Evidence("rbi:list:wd_dor", f"{snap.lists[0].heading} | {title}", matched_by="title")


def test_a_text_of_which_no_edition_is_held_is_left_alone():
    """A title in a list says too little: two departments may give two circulars one title."""
    rows = [entry(f"Master Circular - {TITLE}", date(y, 7, 1), f"ABCD.(PD).CC.No.{y}/03.02/{y}-{y - 1999}")
            for y in (2032, 2033)]
    assert next_ones(edition(1, 2032, "Master Circular - Coin Fee Directions, 2030"), rows=rows)[0] == {}


@pytest.mark.parametrize("other", [
    'Master Circular - "Token Lenders Margins (Reserve Bank) Directions, 2032"',
    'Master Circular - "Token Lenders Fees (Reserve Bank) Directions, 2031"',
    'Master Circular - "Token Lenders"',
    f"{TITLE} (Amendment)",
])
def test_another_text_is_no_later_edition(other):
    assert next_ones(edition(1, 2032), edition(2, 2033, other))[0] == {}


def test_a_heading_can_say_that_a_page_is_an_edition():
    page = edition(2, 2033, TITLE, f"# Notification as amended upto June 30, 2033 - '{TITLE}'", f"# {OLD}")
    page = dataclasses.replace(page, paragraphs=page.paragraphs[1:])
    edges, _ = next_ones(edition(1, 2032), page)
    assert set(edges) == {("rbi:nt:2", "rbi:nt:1")}


def test_a_heading_can_say_which_text_an_edition_holds():
    page = edition(2, 2033, "Master Circular - Token Rules", f"# II. The {TITLE}")
    edges, _ = next_ones(edition(1, 2032), page)
    assert edges["rbi:nt:2", "rbi:nt:1"].evidence.quote == f"II. The {TITLE}"


def test_a_page_shows_the_name_that_it_shares_if_it_has_two():
    """What it calls itself inside is no title that it shows, and its own title will do."""
    name = "Master Circular - New Token Rules"
    called = f"1. These rules may be called the {TITLE}."
    first, second = edition(1, 2032, name, called), edition(2, 2033, name, called)
    edges, _ = next_ones(first, second, edition(3, 2034))
    assert edges["rbi:nt:2", "rbi:nt:1"].evidence.quote == name
    assert ("rbi:nt:3", "rbi:nt:2") in edges


def test_a_title_without_a_year_is_that_of_the_text_with_the_same_words():
    title = "Master Circular - Token Lenders Margins"
    edges, snap = next_ones(edition(1, 2032), rows=[entry(title, date(2033, 7, 1))])
    assert set(edges) == {(only(snap, title), "rbi:nt:1")}


def test_editions_can_have_no_other_name_than_their_own():
    name = "Master Circular - 'Token Lenders' (TLs) - Directions"
    edges, _ = next_ones(edition(1, 2032, name), edition(2, 2033, name), edition(3, 2034, "Master Circular - Token Lenders"))
    assert set(edges) == {("rbi:nt:2", "rbi:nt:1")}


def test_a_row_that_was_updated_counts_from_the_day_of_the_update():
    """RBI's list has only that day, so it is the first one on which the edition is known to be out."""
    title = f"Master Circular - '{TITLE}' (Updated as on 20-04-2034)"
    edges, snap = next_ones(edition(1, 2032), rows=[entry(title, date(2034, 4, 20))])
    e, = edges.values()
    assert (e.src, e.dst, e.effective) == (only(snap, title), "rbi:nt:1", date(2034, 4, 20))


def test_a_row_with_the_day_of_its_notification_comes_after_the_day_in_its_title():
    title = f"Amended upto 01.08.2032 - {TITLE}"
    rows = [entry(title, MARCH, "Notification No. ABCD.12/CGM(XY)-2031")]
    edges, snap = next_ones(edition(1, 2032), edition(2, 2033), edition(3, 2034), rows=rows)
    assert ("rbi:nt:2", only(snap, title)) in edges, "the edition of July 2032 is older"
    assert not any(src == only(snap, title) for src, _ in edges), "no day is known on which it was out"


def test_a_page_with_two_texts_is_followed_by_an_edition_of_each():
    fees = "Token Lenders Fees (Reserve Bank) Directions, 2031"
    both = edition(1, 2032, f'Master Circular - "{TITLE}" and "{fees}"')
    edges, _ = next_ones(both, edition(2, 2034), edition(3, 2033, f"Master Circular - {fees}"))
    assert set(edges) == {("rbi:nt:2", "rbi:nt:1"), ("rbi:nt:3", "rbi:nt:1")}


def test_of_two_on_one_day_one_is_enough_and_a_held_page_goes_first():
    title = f"Notification as amended up to June 30, 2033 - {TITLE}"
    edges, _ = next_ones(edition(1, 2032), edition(5, 2033), rows=[entry(title, date(2033, 7, 1))])
    assert set(edges) == {("rbi:nt:5", "rbi:nt:1")}


# ---- the checker


def refused(**change) -> list[str]:
    title = f"Notification as amended up to June 30, 2034 - '{TITLE}'"
    other = edition(4, 2033, "Master Circular - Coin Fee Directions, 2030")
    _, snap = next_ones(edition(1, 2032), edition(2, 2033), other, rows=[entry(title, date(2034, 7, 1))])
    good = {"src": "rbi:nt:2", "dst": "rbi:nt:1", "effective": date(2033, 7, 1), "doc_id": "rbi:nt:2",
            "quote": f'Master Circular - "{TITLE}"', "matched_by": "title"}
    if change.pop("listed", False):
        lst = snap.lists[0]
        good |= {"src": only(snap, title), "dst": "rbi:nt:2", "effective": date(2034, 7, 1),
                 "doc_id": lst.list_id, "quote": f"{lst.heading} | {title}"}
    good |= change
    edge = make_edge("NEW_EDITION_OF", good["src"], good["dst"], effective=good["effective"], observed=date(2035, 1, 1),
                     provenance="explicit", extractor="edition",
                     evidence=Evidence(good["doc_id"], good["quote"], None, good["matched_by"]))
    return Verifier(snap).verify(edge).reasons


def test_the_checker_agrees_with_a_right_link():
    assert refused() == [] and refused(listed=True) == []


@pytest.mark.parametrize("listed", [False, True])
@pytest.mark.parametrize("change", [
    {"dst": "rbi:nt:4"}, {"src": "rbi:nt:4"}, {"effective": date(2033, 7, 2)}, {"effective": None},
    {"matched_by": None}, {"matched_by": "one of several"}, {"quote": "A rule."}, {"doc_id": "rbi:nt:4"},
    {"src": "rbi:nt:1", "dst": "rbi:nt:2"}, {"src": "rbi:nt:2/0001"},
])
def test_the_checker_refuses(change, listed):
    assert refused(**change, listed=listed)


def test_the_checker_knows_an_edition_between():
    first, second, third = edition(1, 2032), edition(2, 2033), edition(3, 2034)
    edges, _ = next_ones(first, third)
    edge, = edges.values()
    assert Verifier(Snapshot(docs=[first, third])).verify(edge).ok
    assert not Verifier(Snapshot(docs=[first, second, third])).verify(edge).ok


# ---- the status


DAY = timedelta(1)


def test_an_edition_is_not_known_to_apply_from_the_day_of_the_next():
    graph = Graph(next_ones(edition(1, 2032), edition(2, 2033))[1])
    was, now = (graph.status_on("rbi:nt:1", on) for on in (date(2033, 6, 30), date(2033, 7, 1)))
    assert (was.status, was.pending) == ("in_force", []), "nothing is known to end it"
    assert (now.status, now.since, now.notes) == ("unknown", None, [ASKS.format("rbi:nt:2")])
    assert graph.status_on("rbi:nt:1/0002", date(2033, 7, 1)).status == "unknown"
    assert graph.status_on("rbi:nt:2", date(2040, 1, 1)).status == "in_force"
    assert graph.successors("rbi:nt:1", date(2040, 1, 1)) == [], "RBI doesn't say that it replaced it"


def test_a_known_end_decides_over_the_question():
    first = edition(1, 2032, refs=("RBI/2032-33/5",))
    newer = invented("rbi:nt:9", "9. The circular RBI/2032-33/5 dated July 1, 2032 stands repealed.",
                     title="Coin Lenders Directions, 2035", issued=date(2035, 4, 1))
    graph = Graph(next_ones(first, edition(2, 2033), newer)[1])
    assert graph.status_on("rbi:nt:1", date(2035, 3, 31)).status == "unknown"
    assert graph.status_on("rbi:nt:1", date(2035, 4, 1)).status == "repealed"
