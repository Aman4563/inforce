"""From which day it is open whether a circular still applied, if only RBI's great notice ends it. All
pages and rows here are invented, not RBI text."""

from __future__ import annotations

import dataclasses
from datetime import date, timedelta
from functools import cache
from pathlib import Path

import pytest
from graph_fixtures import constructed_edge, constructed_list_stub, invented

from inforce.graph.late_end import is_direction
from inforce.graph.repeal_lists import ENDS_PART
from inforce.graph.status import Graph
from inforce.models import Edge, Evidence
from inforce.store import Snapshot, read_snapshot

SNAPSHOT = Path("data/snapshot/rbi")
NOTICE, OTHER = "rbi:nt:13170", "rbi:nt:900"
WITHDRAWN, DEFERRED = date(2025, 11, 28), date(2026, 1, 1)
EVE = WITHDRAWN - timedelta(1)
JULY = date(2012, 7, 1)
CIRCULAR, DIRECTIONS = "Token fees of lenders", "Reserve Bank of India (Token Fees) Directions, 2018"


def note(day: date = WITHDRAWN) -> str:
    return (f"RBI withdrew it only from {day}, with thousands of others, and says that some of them had "
            "become obsolete before; it may not have applied any more on this date")


def held(n: int, issued: date, title: str = CIRCULAR, kind: str = "nt", **kw):
    return invented(f"rbi:{kind}:{n}", "1. A rule.", title=title, issued=issued, **kw)


def gone(doc, day: date = WITHDRAWN) -> Edge:
    return constructed_edge("WITHDRAWN_BY", NOTICE, getattr(doc, "doc_id", doc), day)


def amends(newer, older) -> Edge:
    return constructed_edge("AMENDS", newer.doc_id, older.doc_id, newer.issued)


def graph(*nodes, edges=()) -> Graph:
    """The nodes with their links, and the document from which other links come."""
    nodes = (*nodes, held(900, date(2016, 1, 1), "Another subject"))
    return Graph(Snapshot(docs=[n for n in nodes if hasattr(n, "paragraphs")],
                          stubs=[n for n in nodes if not hasattr(n, "paragraphs")], edges=list(edges)))


def opens(g: Graph, node) -> date | None:
    """The day of the question, after a look at what the status says on that day and around it."""
    node = getattr(node, "doc_id", node)
    day = g.question_from.get(node)
    last = g.status_on(node, date.max).since - timedelta(1)
    for on in {last} | ({day, day - timedelta(1)} if day else set()):
        got = g.status_on(node, on)
        asked = any(n.startswith("RBI withdrew it only") for n in got.notes)
        assert asked == (day is not None and day <= on and got.status == "in_force"), (on, got)
    return day


# ---- circulars


@pytest.mark.parametrize("issued, day", [
    (date(2012, 6, 30), JULY), (date(2012, 1, 1), JULY), (JULY, date(2013, 7, 1)),
    (date(2012, 7, 2), date(2013, 7, 1)), (date(2011, 12, 31), JULY),
])
def test_the_question_is_open_from_the_first_july_after_the_issue(issued, day):
    """RBI collected its circulars anew on that day. One of that very day has the next one."""
    doc = held(1, issued)
    g = graph(doc, edges=[gone(doc)])
    assert opens(g, doc) == day
    assert g.status_on("rbi:nt:1", day - timedelta(1)).notes == []
    for on in (day, EVE):
        got = g.status_on("rbi:nt:1", on)
        assert (got.status, got.since, got.by, got.notes) == ("in_force", issued, [], [note()])
    assert g.status_on("rbi:nt:1", WITHDRAWN).notes == []


def test_so_it_is_for_a_circular_known_by_number_only():
    row = constructed_list_stub("ABCD.No.7/03.02/2011-12", date(2012, 3, 5), CIRCULAR, "wd_dor")
    g = graph(row, edges=[gone(row)])
    assert opens(g, row) == JULY
    assert g.status_on(row.doc_id, EVE).notes == [note()]


def test_the_paragraphs_of_a_page_have_the_question_too():
    doc = held(1, date(2012, 3, 5), version=date(2013, 1, 1))
    got = graph(doc, edges=[gone(doc)]).status_on("rbi:nt:1/0001", JULY)
    assert got.status == "in_force"
    assert got.notes == [note(), ("wording as updated on 2013-01-01; we don't have the text that applied "
                                  "on 2012-07-01; it may differ")]


def test_a_row_that_goes_later_says_from_when():
    doc = held(1, date(2012, 3, 5))
    g = graph(doc, edges=[gone(doc, DEFERRED)])
    assert opens(g, doc) == JULY
    assert g.status_on("rbi:nt:1", DEFERRED - timedelta(1)).notes == [note(DEFERRED)]


def test_a_row_with_only_the_day_of_an_update_counts_from_that_day():
    """RBI's list has no other day of it, and on that one RBI had it in use."""
    row = dataclasses.replace(
        constructed_list_stub("ABCD.No.7/03.02/2011-12", date(2012, 3, 5), CIRCULAR, "wd_dor"), updated=True)
    g = graph(row, edges=[gone(row)])
    assert opens(g, row) == JULY
    assert g.status_on(row.doc_id, JULY - timedelta(1)).status == "in_force"
    assert g.status_on(row.doc_id, date(2012, 3, 4)).status == "unknown"


def test_both_ids_of_a_page_have_one_day():
    md, nt = held(1, date(2012, 3, 5), kind="md"), held(1, date(2011, 3, 5))
    g = graph(md, nt, edges=[gone(nt)])
    assert opens(g, md) == opens(g, nt) == date(2011, 7, 1)


# ---- what else is known of the end


@pytest.mark.parametrize("type, by, day", [
    ("REPEALS", "title", date(2016, 8, 25)), ("SUPERSEDES", None, date(2016, 8, 25)),
    ("CONSOLIDATES", None, date(2016, 8, 25)), ("WITHDRAWN_BY", None, None),
])
def test_another_end_that_is_known_leaves_no_question(type, by, day):
    doc = held(1, date(2012, 3, 5))
    end = dataclasses.replace(constructed_edge(type, OTHER, "rbi:nt:1", day),
                              evidence=Evidence(OTHER, "constructed; not RBI text", matched_by=by))
    g = graph(doc, edges=[gone(doc), end])
    assert g.question_from == {}
    assert g.status_on("rbi:nt:1", date(2016, 8, 24)).notes == ([] if day else [
        "withdrawal date not stated; on RBI's list by 2026-12-22"])


@pytest.mark.parametrize("asks", [
    constructed_edge("MAY_REPEAL", OTHER, "rbi:nt:1", date(2016, 9, 29)),
    dataclasses.replace(constructed_edge("MAY_REPEAL", OTHER, "rbi:nt:1", date(2016, 9, 29)),
                        evidence=Evidence(OTHER, "constructed; not RBI text", matched_by="one of several")),
    constructed_edge("NEW_EDITION_OF", OTHER, "rbi:nt:1", date(2016, 9, 29)),
    dataclasses.replace(constructed_edge("REPEALS", OTHER, "rbi:nt:1", date(2016, 9, 29)), review="rejected"),
    constructed_edge("RESCINDS_FOR", OTHER, "rbi:nt:1", date(2016, 9, 29), audience="nbfc"),
])
def test_what_only_asks_or_does_not_count_is_no_known_end(asks):
    doc = held(1, date(2012, 3, 5))
    g = graph(doc, edges=[gone(doc), asks])
    assert opens(g, doc) == JULY
    assert note() in g.status_on("rbi:nt:1", date(2016, 9, 28)).notes


def test_without_the_notice_there_is_no_question():
    doc = held(1, date(2012, 3, 5))
    for edges in ([], [dataclasses.replace(gone(doc), verified=False)], [dataclasses.replace(gone(doc), review="rejected")]):
        g = graph(doc, edges=edges)
        assert g.question_from == {}
        assert g.status_on("rbi:nt:1", EVE).notes == []


# ---- an amendment shows that RBI still had its rule in use


def test_a_rule_is_not_in_question_before_the_last_of_its_amendments():
    text, change, last = held(1, date(2012, 3, 5)), held(2, date(2013, 8, 5)), held(3, date(2016, 2, 18))
    g = graph(text, change, last, edges=[*map(gone, (text, change, last)), amends(change, text), amends(last, text)])
    assert opens(g, text) == date(2016, 7, 1)
    # nor are the others, whose content it had
    assert opens(g, change) == opens(g, last) == date(2016, 7, 1)
    row = constructed_list_stub("ABCD.No.7/03.02/2011-12", date(2012, 3, 5), CIRCULAR, "wd_dor")
    known = constructed_edge("AMENDS", last.doc_id, row.doc_id, last.issued)
    assert opens(graph(row, last, edges=[gone(row), gone(last), known]), row) == date(2016, 7, 1)


def test_the_day_on_which_rbi_issued_the_amendment_counts():
    text, change = held(1, date(2012, 3, 5)), held(2, date(2013, 6, 5))
    edge = dataclasses.replace(amends(change, text), effective=date(2013, 10, 1))
    assert opens(graph(text, change, edges=[gone(text), edge]), text) == date(2013, 7, 1)


@pytest.mark.parametrize("change", [
    {"review": "rejected"}, {"verified": False}, {"provenance": "inferred", "review": "proposed"}, {"audience": "nbfc"},
    # a row of a repeal list, which may name what had gone before
    {"extractor": ENDS_PART, "evidence": Evidence("rbi:nt:3", "Paragraph 4 of the Token Directions")}])
def test_an_amendment_that_does_not_count_shows_nothing(change):
    text, last = held(1, date(2012, 3, 5)), held(3, date(2016, 2, 18))
    edge = dataclasses.replace(amends(last, text), **change)
    assert opens(graph(text, last, edges=[gone(text), edge]), text) == JULY
    assert graph(text, last, edges=[listed(text), edge]).status_on("rbi:nt:1", JULY).status == "unknown"


def test_a_list_without_a_day_asks_only_after_the_last_amendment():
    text, last = held(1, date(2011, 12, 2)), held(3, date(2016, 4, 13))
    g = graph(text, last, edges=[row := listed(text), amends(last, text)])
    before, after = g.status_on("rbi:nt:1", date(2016, 6, 30)), g.status_on("rbi:nt:1", date(2016, 7, 1))
    assert (before.status, before.since, before.notes) == ("in_force", text.issued, [])
    assert (after.status, after.by, after.notes) == ("unknown", [row.edge_id], [NO_DAY])
    assert g.next_turn("rbi:nt:1", text.issued) == date(2016, 7, 1)


def test_a_list_that_was_read_before_the_next_july_asks_from_the_day_after_the_amendment():
    text, last = held(1, date(2011, 12, 2)), held(3, date(2026, 8, 5))
    g = graph(text, last, edges=[listed(text), amends(last, text)])
    assert [g.status_on("rbi:nt:1", last.issued + timedelta(n)).status for n in (0, 1)] == ["in_force", "unknown"]


# ---- a list that names a rule and gives no day


SEEN = date(2026, 12, 22)
NO_DAY = "withdrawal date not stated; on RBI's list by 2026-12-22"


def listed(doc, seen: date = SEEN) -> Edge:
    return constructed_edge("WITHDRAWN_BY", "rbi:list:wd_rra", getattr(doc, "doc_id", doc), None, observed=seen)


@pytest.mark.parametrize("issued, day", [
    (date(2012, 6, 30), JULY), (JULY, date(2013, 7, 1)), (date(2012, 7, 2), date(2013, 7, 1))])
def test_a_list_without_a_day_asks_from_the_first_july_after_the_issue(issued, day):
    """RBI had withdrawn it by the day on which the list was read, and nothing says since when. So from
    then on it is not known, where the notice, which gives its day, only leaves a question."""
    doc = held(1, issued)
    g = graph(doc, edges=[row := listed(doc)])
    for on in (issued, day - timedelta(1)):
        got = g.status_on("rbi:nt:1/0001", on)
        assert (got.status, got.since, got.by, got.notes) == ("in_force", issued, [], [])
    for on in (day, SEEN - timedelta(1)):
        got = g.status_on("rbi:nt:1", on)
        assert (got.status, got.since, got.by, got.notes) == ("unknown", None, [row.edge_id], [NO_DAY])
    assert g.status_on("rbi:nt:1", SEEN).status == "withdrawn"
    assert g.question_from == {}


def test_so_it_is_for_a_rule_known_by_number_and_for_the_day_of_an_update():
    row = constructed_list_stub("ABCD.No.7/03.02/2011-12", date(2012, 3, 5), CIRCULAR, "wd_dos")
    for stub, before in ((row, "not_yet_effective"), (dataclasses.replace(row, updated=True), "unknown")):
        g = graph(stub, edges=[listed(stub)])
        assert [g.status_on(row.doc_id, d).status for d in (
            date(2012, 3, 4), date(2012, 3, 5), JULY - timedelta(1), JULY)] == [before, "in_force", "in_force", "unknown"]


def test_a_list_that_was_read_before_that_july_asks_from_the_issue_on():
    """The rule did not live to see it."""
    doc = held(1, date(2026, 8, 5))
    assert graph(doc, edges=[listed(doc)]).status_on("rbi:nt:1", doc.issued).status == "unknown"
    doc = held(1, date(2026, 3, 5))
    assert graph(doc, edges=[listed(doc, date(2026, 7, 1))]).status_on("rbi:nt:1", doc.issued).status == "in_force"


def test_a_row_whose_rule_has_no_known_issue_asks_on_every_day():
    stub = dataclasses.replace(
        constructed_list_stub("ABCD.No.7/03.02/2011-12", date(2012, 3, 5), CIRCULAR, "wd_dos"), date=None)
    assert graph(stub, edges=[listed(stub)]).status_on(stub.doc_id, date(1990, 1, 1)).notes == [NO_DAY]


def test_an_end_that_rbi_dates_answers_for_such_a_list():
    doc = held(1, date(2012, 3, 5))
    end = constructed_edge("REPEALS", OTHER, "rbi:nt:1", date(2016, 8, 25))
    for how, status in (("title", "in_force"), ("subject", "in_force"), (None, "unknown")):
        named = dataclasses.replace(end, evidence=Evidence(OTHER, "constructed; not RBI text", matched_by=how))
        g = graph(doc, edges=[listed(doc), named])
        assert g.status_on("rbi:nt:1", date(2016, 8, 24)).status == status
        assert g.status_on("rbi:nt:1", date(2016, 8, 25)).status == "repealed"


def test_an_amendment_is_in_question_once_such_a_list_asks_for_the_text_that_it_amends():
    text, change = held(1, date(2010, 8, 5)), held(2, date(2010, 9, 5))
    late = held(3, date(2010, 10, 5))
    g = graph(text, change, late, edges=[listed(text), gone(change), gone(late), amends(change, text), amends(late, change)])
    assert opens(g, change) == opens(g, late) == date(2011, 7, 1)
    # the text is still certain on the first July of a change that is older than it
    early = held(4, date(2010, 1, 5))
    young = held(5, date(2010, 6, 5))
    asks = listed(young, date(2026, 12, 22))
    g = graph(young, early, edges=[asks, gone(early), amends(early, young)])
    assert g.next_turn(young.doc_id, young.issued) == JULY.replace(year=2010) == opens(g, early)


# ---- Directions, which RBI kept up to date


@pytest.mark.parametrize("title", [
    DIRECTIONS, "Master Direction - Token Fees (Reserve Bank) Directions, 2018 (Updated as on May 05, 2025)",
    "Master Directions - Reserve Bank of India (Token Fees) Directions, 2018", "Master Direction on Token Fees",
    "Reserve Bank of India - Token Fees of Lenders, Directions, 2018 (Updated as on 01-04-2025)",
])
def test_directions_are_not_in_question(title):
    assert is_direction(title)
    doc = held(1, date(2018, 3, 5), title)
    assert opens(graph(doc, edges=[gone(doc)]), doc) is None
    since = held(1, date(2016, 1, 1), title)  # the year of the first ones
    assert opens(graph(since, edges=[gone(since)]), since) is None
    early = held(1, date(2015, 12, 31), title)
    assert opens(graph(early, edges=[gone(early)]), early) == date(2016, 7, 1)


@pytest.mark.parametrize("title", [
    "Amendment to Master Direction - Token Fees (Reserve Bank) Directions, 2018",
    "Review of Master Directions - Token Fees (Reserve Bank) Directions, 2018",
    "Reserve Bank of India (Token Fees) (2nd Amendment) Directions, 2018",
    "Reserve Bank of India (Token Fees) Directions, 2018 : Clarifications",
    "Longer time for some parts of Master Direction - Token Fees Directions, 2018",
    "Token Fees (Reserve Bank) Directions, 2011 - Fees of agents", "Following the Master Direction on Token Fees",
    "Master Circular - 'Token Lenders' (TLs) - Directions", "Reserve Bank of India - Token fees",
])
def test_a_circular_about_directions_is_in_question(title):
    assert not is_direction(title)
    doc = held(1, date(2018, 3, 5), title)
    assert opens(graph(doc, edges=[gone(doc)]), doc) == date(2018, 7, 1)


def test_directions_are_in_question_once_later_ones_have_their_name():
    old, updated = held(1, date(2018, 3, 5), DIRECTIONS), held(2, date(2019, 3, 5), f"{DIRECTIONS} (Updated as on March 05, 2019)")
    new = held(3, date(2025, 4, 1), "Master Direction - Reserve Bank of India (Token Fees) Directions, 2025")
    g = graph(old, updated, new, edges=[gone(d) for d in (old, updated, new)])
    assert (opens(g, old), opens(g, updated), opens(g, new)) == (new.issued, new.issued, None)


def test_a_circular_that_is_only_named_like_earlier_directions_is_none():
    """It has no year of its own in its name."""
    old = held(1, date(2018, 3, 5), DIRECTIONS)
    for title in ("Master Directions on Token Fees", "Master Direction on Token Fees - Fees of agents"):
        doc = held(2, date(2019, 3, 5), title)
        g = graph(old, doc, edges=[gone(old), gone(doc)])
        assert (opens(g, old), opens(g, doc)) == (None, date(2019, 7, 1))


# ---- amendments


def test_an_amendment_is_not_in_question_while_the_text_that_it_amends_is_not():
    text, change = held(1, date(2018, 3, 5), DIRECTIONS), held(2, date(2020, 3, 5))
    assert opens(graph(text, change, edges=[gone(text), gone(change), amends(change, text)]), change) is None
    assert opens(graph(text, change, edges=[gone(text), gone(change)]), change) == date(2020, 7, 1)


@pytest.mark.parametrize("type, day", [("REPEALS", date(2015, 3, 27)), ("MAY_REPEAL", date(2015, 3, 27)),
                                       ("NEW_EDITION_OF", date(2015, 3, 27))])
def test_it_is_in_question_from_the_day_on_which_that_text_ends_or_is_no_longer_certain(type, day):
    text, change = held(1, date(2010, 3, 5)), held(2, date(2012, 3, 5))
    end = constructed_edge(type, OTHER, "rbi:nt:1", day)
    late = constructed_edge("SUPERSEDES", OTHER, "rbi:nt:1", date(2020, 1, 1))  # so that its end is known
    g = graph(text, change, edges=[gone(change), amends(change, text), end, late])
    assert opens(g, change) == day


def test_the_question_of_that_text_is_one_of_the_amendment_too():
    text, change = held(1, date(2012, 5, 5)), held(2, date(2012, 6, 5))
    assert opens(graph(text, change, edges=[gone(text), gone(change), amends(change, text)]), change) == JULY
    late = held(3, date(2013, 6, 5))
    assert opens(graph(text, late, edges=[gone(text), gone(late), amends(late, text)]), late) == date(2013, 7, 1)


def test_one_text_that_is_still_certain_is_enough():
    first, second = held(1, date(2010, 3, 5)), held(2, date(2011, 3, 5))
    change = held(3, date(2012, 3, 5))
    ends = [constructed_edge("REPEALS", OTHER, "rbi:nt:1", date(2014, 1, 1)),
            constructed_edge("REPEALS", OTHER, "rbi:nt:2", date(2015, 1, 1))]
    g = graph(first, second, change, edges=[gone(change), amends(change, first), amends(change, second), *ends])
    assert opens(g, change) == date(2015, 1, 1)


def test_an_amendment_of_an_amendment_follows_it():
    text, change, next_one = held(1, date(2018, 3, 5), DIRECTIONS), held(2, date(2020, 3, 5)), held(3, date(2021, 3, 5))
    edges = [gone(d) for d in (text, change, next_one)] + [amends(change, text), amends(next_one, change)]
    assert opens(graph(text, change, next_one, edges=edges), next_one) is None


def test_two_circulars_that_amend_each_other_make_neither_certain():
    one, two = held(1, date(2012, 3, 5)), held(2, date(2012, 4, 5))
    g = graph(one, two, edges=[gone(one), gone(two), amends(one, two), amends(two, one)])
    assert opens(g, one) == opens(g, two) == JULY


def test_a_page_that_amends_its_own_other_id_is_not_certain_by_that():
    md, nt = held(1, date(2012, 3, 5), kind="md"), held(1, date(2012, 3, 5))
    g = graph(md, nt, edges=[gone(nt), amends(nt, md)])
    assert opens(g, nt) == opens(g, md) == JULY


def test_an_amendment_of_one_paragraph_counts_and_one_that_nobody_confirmed_does_not():
    text, change = held(1, date(2018, 3, 5), DIRECTIONS), held(2, date(2020, 3, 5))
    para = constructed_edge("AMENDS", "rbi:nt:2/0001", "rbi:nt:1/0001", change.issued)
    assert opens(graph(text, change, edges=[gone(text), gone(change), para]), change) is None
    guess = dataclasses.replace(para, provenance="inferred", review="proposed")
    assert opens(graph(text, change, edges=[gone(text), gone(change), guess]), change) == date(2020, 7, 1)


# ---- amendments that a print names in its footnotes


def notifies(n: int, serial: int, issued: date, *more: str):
    """A circular that encloses a notification, which changes other rules and gives no link to them."""
    number = f"# Notification No. ABCD.{serial}/CGM(XY)-{issued.year} dated {issued:%B %d, %Y}"
    return invented(f"rbi:nt:{n}", number, "1. A word is left out.", *more, title="Token fees - Changes", issued=issued)


def printed(n: int, issued: date, *notes: str, title: str = "Master Circular - Token Fees (Reserve Bank) Directions, 2007"):
    return invented(f"rbi:nt:{n}", "1. A rule.", *notes, title=title, issued=issued)


CHANGE = notifies(1, 12, date(2010, 12, 1))
NOTED = "^1^ Inserted vide Notification No. ABCD.12/CGM(XY)-2010 dated December 01, 2010"
PRINTED = date(2014, 7, 1)


def test_an_amendment_that_a_print_names_is_certain_as_long_as_the_print_is():
    """RBI printed it as a part of the rules on that day, so it still applied, on all days before too."""
    plain, noted = printed(2, PRINTED), printed(2, PRINTED, NOTED)
    assert opens(graph(CHANGE, plain, edges=[gone(CHANGE), gone(plain)]), CHANGE) == date(2011, 7, 1)
    assert opens(graph(CHANGE, noted, edges=[gone(CHANGE), gone(noted)]), CHANGE) == date(2015, 7, 1)
    # the last of the prints that name it counts
    later = printed(3, date(2016, 7, 1), NOTED)
    asks = constructed_edge("NEW_EDITION_OF", "rbi:nt:3", "rbi:nt:2", later.issued)
    g = graph(CHANGE, noted, later, edges=[gone(CHANGE), gone(noted), gone(later), asks])
    assert opens(g, CHANGE) == date(2017, 7, 1)


@pytest.mark.parametrize("type", ["REPEALS", "MAY_REPEAL", "NEW_EDITION_OF"])
def test_it_is_in_question_from_the_day_on_which_the_print_no_longer_is_certain(type):
    noted = printed(2, PRINTED, NOTED)
    end = constructed_edge(type, OTHER, "rbi:nt:2", date(2015, 3, 27))
    assert opens(graph(CHANGE, noted, edges=[gone(CHANGE), gone(noted), end]), CHANGE) == date(2015, 3, 27)


@pytest.mark.parametrize("note, counts", [
    ("^1^ Substituted vide Notification No. ABCD.12/CGM(XY)-2010 dated December 1 ,2010", True),
    ("^1^ Deleted vide Notification ABCD. PD.No.12 / CGM (XY) - 2010 dated December 01, 2010", True),
    # a year is enough: RBI's numbers go on from year to year
    ("^1^ Inserted vide Notification No. ABCD.12/CGM(XY)-2010", True),
    ("^1^ Inserted vide Notification No. ABCD.12/CGM(XY)-2009", False),
    ("^1^ Inserted vide Notification No. ABCD.12/CGM(XY)-2010 dated December 02, 2010", False),
    ("^1^ Inserted vide Notification No. ABCD.13/CGM(XY)-2010 dated December 01, 2010", False),
    ("^1^ Inserted vide Notification No. 12 dated December 01, 2010", False),
    ("^1^ Fees are meant as in Notification No. ABCD.12/CGM(XY)-2010 dated December 01, 2010", False),
    ("Inserted vide Notification No. ABCD.12/CGM(XY)-2010 dated December 01, 2010", False),  # no footnote
])
def test_only_a_note_on_a_change_that_gives_the_number_names_an_amendment(note, counts):
    noted = printed(2, PRINTED, note)
    g = graph(CHANGE, noted, edges=[gone(CHANGE), gone(noted)])
    assert opens(g, CHANGE) == (date(2015, 7, 1) if counts else date(2011, 7, 1))


def test_only_the_footnotes_of_a_print_count():
    """Another circular with such a note says nothing about whether rules still apply."""
    other = printed(2, PRINTED, NOTED, title="Token fees")
    assert opens(graph(CHANGE, other, edges=[gone(CHANGE), gone(other)]), CHANGE) == date(2011, 7, 1)


def test_a_page_of_two_notifications_is_certain_if_a_print_names_one():
    both = notifies(1, 11, date(2010, 12, 1), "# Notification No. ABCD.12/CGM(XY)-2010 dated December 01, 2010", "1. Another.")
    noted = printed(2, PRINTED, NOTED)
    assert opens(graph(both, noted, edges=[gone(both), gone(noted)]), both) == date(2015, 7, 1)


def test_an_amendment_known_by_number_only_can_be_named_too():
    row = constructed_list_stub("Notification No. ABCD.12/CGM(XY)-2010", date(2010, 12, 1), "Token fees - Changes", "wd_dor")
    noted = printed(2, PRINTED, NOTED)
    assert opens(graph(row, noted, edges=[gone(row), gone(noted)]), row) == date(2015, 7, 1)


def test_a_print_that_rbi_changed_later_names_newer_amendments():
    change = notifies(1, 24, date(2015, 5, 21))
    noted = dataclasses.replace(printed(2, PRINTED, "^1^ Inserted vide Notification No. ABCD.24/CGM(XY)-2015 dated May 21, 2015"),
                                version_date=date(2015, 5, 25))
    end = constructed_edge("REPEALS", OTHER, "rbi:nt:2", date(2015, 12, 1))
    assert opens(graph(change, noted, edges=[gone(change), end]), change) == date(2015, 12, 1)


# ---- the pages held, where they are


pages_here = pytest.mark.skipif(not (SNAPSHOT / "edges.jsonl").exists(), reason="the pages are not in the repo")


@cache
def pages() -> Graph:
    return Graph(read_snapshot(SNAPSHOT))


@pages_here
def test_prints_name_amendments_that_have_no_link_to_what_they_change():
    ends = {6125: date(2016, 7, 1), 8600: date(2016, 7, 1)}
    assert {n: pages().question_from[f"rbi:nt:{n}"] for n in ends} == ends


@pages_here
def test_rules_that_rbi_amended_in_2016_are_certain_until_then():
    """The Directions for factors of 2012, those for deposit-taking NBFCs of 2007 with an amendment of 2011 to them,
    and, on a list without a day, those on microfinance NBFCs of 2011."""
    g, july = pages(), date(2016, 7, 1)
    last = {"rbi:nt:7462": date(2016, 2, 18), "rbi:wd:5f4ac6661406": date(2016, 5, 26), "rbi:nt:6857": date(2016, 4, 13)}
    assert {n: g.last_amended[n] for n in last} == last
    for n in ("rbi:nt:7462", "rbi:wd:5f4ac6661406", "rbi:nt:6267"):
        assert g.question_from[n] == july
        for on in (date(2012, 10, 15), july - timedelta(1)):
            assert g.status_on(n, on).status == "in_force" and note() not in g.status_on(n, on).notes, (n, on)
    assert [g.status_on("rbi:nt:6857", on).status for on in (date(2014, 6, 1), july - timedelta(1), july)] == [
        "in_force", "in_force", "unknown"]


@pages_here
def test_which_rules_held_are_certain_on_the_eve_of_the_notice():
    """The Directions since 2016 that RBI kept up to date, the amendments of those, and 12704, which RBI ended on
    31 July 2026 in a clause on its subject."""
    g = pages()
    rules = {n: g.status_on(n, EVE) for n in g.docs}
    on = {n for n, st in rules.items() if st.status == "in_force"}
    assert {n for n in on if note() not in rules[n].notes} == {
        *(f"rbi:md:{n}" for n in (10563, 10564, 10567, 10598, 10690, 11137, 12156, 12616, 12896, 12898)),
        *(f"rbi:nt:{n}" for n in (10568, 10621, 11137, 12030, 12256, 12300, 12550, 12620, 12704, 12848))}
    assert len(on) == 67
    today = date(2026, 12, 25)
    assert not [n for n in g.docs if any("withdrew it only" in x for x in g.status_on(n, today).notes)]
