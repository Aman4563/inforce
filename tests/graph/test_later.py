"""Rules that bind some firms, or in some parts, only from a day after their first; the first day of a
rule that its page alone does not give; and the days on which RBI changed a text that no link
explains. Every page here is invented, not RBI text."""

from __future__ import annotations

import dataclasses
from datetime import date, timedelta
from pathlib import Path

import pytest
from graph_fixtures import constructed_edge, invented

from inforce.graph.extract import extract
from inforce.graph.later import (
    READ,
    Early,
    First,
    Later,
    Read,
    Wait,
    early_starts,
    first_days,
    later_days,
    longest_wait,
    unread_clauses,
)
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
    assert later_days([rule, order], [line]) == {RULE: [Later(MAY, part="rule 2", said_in="rbi:nt:902")]}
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


# ---- a rule known by number only, and the first day of a rule as a whole


NUMBER = "rbi:nt:903"
NUMBERED = Stub(NUMBER, "wd_dor", None, "Token loans", date(2031, 2, 1), None, 903)
ORDER = invented("rbi:md:904", "1. A start.", "2. Token loans follow this from May 1, 2032, or from a "
                 "sooner day that the lender picks.", issued=date(2031, 12, 1))


def test_a_held_document_may_say_it_of_a_rule_known_by_number():
    line = Read(NUMBER, ORDER.doc_id, "sooner day", MAY, group="lenders that picked no day")
    later = Later(MAY, group="lenders that picked no day", said_in=ORDER.doc_id)
    assert later_days([ORDER], [line], [NUMBERED]) == {NUMBER: [later]}
    assert unread_clauses([ORDER], [line], [NUMBERED]) == []
    # not of one that nothing knows, nor of one that itself is no older, nor without the document
    young = dataclasses.replace(NUMBERED, date=MAY)
    assert later_days([ORDER], [line]) == later_days([ORDER], [line], [young]) == {}
    assert later_days([], [line], [NUMBERED]) == {}


def test_a_lost_clause_on_a_rule_known_by_number_is_reported():
    line = Read(NUMBER, ORDER.doc_id, "any day at all", MAY, group="some lenders")
    assert later_days([ORDER], [line], [NUMBERED]) == {}
    lost = (NUMBER, ORDER.doc_id, "any day at all, 2032-05-01")
    assert lost in unread_clauses([ORDER], [line], [NUMBERED])
    assert lost not in unread_clauses([ORDER], [line])  # a build without that rule says nothing of it
    assert lost not in unread_clauses([], [line], [NUMBERED])


def test_a_rule_as_a_whole_may_begin_on_a_day_that_was_read():
    before = date(2030, 12, 1)  # the parser takes no first day that is before the issue
    rule = invented(RULE, "1. The older rules stand amended with effect from December 1, 2030.")
    line = Read(RULE, RULE, "stand amended", before, whole=True)
    assert first_days([rule], [line]) == {RULE: First(before)}
    assert later_days([rule], [line]) == {} and unread_clauses([rule], [line]) == []
    other = Read(NUMBER, ORDER.doc_id, "Token loans", MAY, whole=True)
    assert first_days([ORDER], [other], [NUMBERED]) == {NUMBER: First(MAY, said_in=ORDER.doc_id)}
    assert first_days([ORDER], [other]) == {}


def test_a_first_day_may_hang_on_a_notice_that_is_not_held():
    rule = invented(RULE, "1. These rules begin with a notice in the Token Gazette.")
    line = Read(RULE, RULE, "Token Gazette", event="a notice in the Token Gazette")
    assert first_days([rule], [line]) == {RULE: First(event="a notice in the Token Gazette")}
    assert later_days([rule], [line]) == {} and unread_clauses([rule], [line]) == []
    other = invented(RULE, "1. These rules begin now.")
    assert first_days([other], [line]) == {}
    assert unread_clauses([other], [line]) == [(RULE, RULE, "Token Gazette")]


def _graph(*docs, stubs=(NUMBERED,), firsts=None, later=None, edges=()):
    graph = Graph(Snapshot(docs=list(docs), stubs=list(stubs), edges=list(edges)))
    if firsts is not None:
        graph.firsts = firsts
    if later is not None:
        graph.later = later
    return graph


def test_the_status_goes_by_the_first_day_and_the_issue_stays_what_it_is():
    graph = _graph(ORDER, firsts={NUMBER: First(MAY, said_in=ORDER.doc_id)})
    eve = MAY - timedelta(1)
    assert [graph.status_on(NUMBER, d).status for d in (date(2031, 1, 31), date(2031, 2, 1), eve, MAY)] == [
        "not_yet_effective", "not_yet_effective", "not_yet_effective", "in_force"]
    assert graph.status_on(NUMBER, MAY).since == MAY
    assert graph.issue_day(NUMBER) == date(2031, 2, 1)
    early = _graph(invented(RULE, "1. A rule."), firsts={RULE: First(date(2030, 12, 1))})
    assert early.status_on(RULE, date(2030, 12, 1)).status == "in_force"
    assert early.status_on(RULE, date(2030, 11, 30)).status == "not_yet_effective"
    assert early.issue_day(RULE) == date(2031, 1, 1)
    # a day that is not known moves nothing
    unknown = _graph(invented(RULE, "1. A rule."), firsts={RULE: First(event="a notice")})
    assert unknown.status_on(RULE, date(2031, 1, 1)).since == date(2031, 1, 1)


# ---- a rule that a firm may begin with earlier, by its own choice


CHOICE = "4. These changes shall apply from May 1, 2032, or from an earlier date that a lender picks."
CHANGE = invented(RULE, "1. A change.", CHOICE, title="Token Rules (Second Change), 2031", effective=MAY)
PICKED = Read(RULE, RULE, "an earlier date", MAY, early=True)


def test_a_firm_may_begin_earlier_with_a_rule_and_its_first_day_stays():
    assert early_starts([CHANGE], [PICKED]) == {RULE: Early()}
    assert later_days([CHANGE], [PICKED]) == first_days([CHANGE], [PICKED]) == {}
    assert unread_clauses([CHANGE], [PICKED]) == []
    graph = _graph(CHANGE)
    assert [graph.status_on(RULE, on).status for on in (CHANGE.issued, MAY - timedelta(1), MAY)] == [
        "not_yet_effective", "not_yet_effective", "in_force"]


def test_it_may_begin_along_with_another_rule():
    """The clause must name that one by its title."""
    clause = "4. This applies when the lender begins with the Token Rules (Second Change), 2031 or from May 1, 2032, whichever is earlier."
    rule = invented("rbi:md:902", "1. More of it.", clause, effective=MAY)
    line = Read(rule.doc_id, rule.doc_id, "whichever is earlier", MAY, early=True, along=RULE)
    assert early_starts([rule, CHANGE], [line]) == {rule.doc_id: Early(along=RULE)}
    other = dataclasses.replace(CHANGE, title="Token Rules (Third Change), 2031")
    lost = (rule.doc_id, rule.doc_id, "whichever is earlier, 2032-05-01")
    for docs in ([rule, other], [rule]):
        assert early_starts(docs, [line]) == {} and lost in unread_clauses(docs, [line])


@pytest.mark.parametrize("clause", [
    CHOICE, "4. This begins on May 1, 2032. A lender may take any earlier date.",
    "4. This applies once a lender takes up the other change, or from May 1, 2032, whichever is earlier."])
def test_such_a_clause_that_nobody_has_read_is_reported_and_shows_nothing(clause):
    rule = invented(RULE, clause, effective=MAY)
    assert early_starts([rule], []) == {}
    assert unread_clauses([rule], []) == [(RULE, f"{RULE}/0001", clause)]


def test_an_earlier_day_for_something_else_is_none():
    for clause in ("4. A lender reports by May 1, 2032 or by an earlier date.",  # it began before
                   "4. Loans end after six months or on demand, whichever is earlier."):
        assert unread_clauses([invented(RULE, clause)], []) == []
    late = invented(RULE, "4. A lender reports by June 1, 2032, or on any earlier date.", effective=MAY)
    assert unread_clauses([late], []) == []
    assert early_starts([late], [PICKED]) == {} and (RULE, RULE, "an earlier date, 2032-05-01") in unread_clauses([late], [PICKED])


# ---- how long after its issue a rule may begin


NEW_YEAR = date(2031, 1, 1)


@pytest.mark.parametrize("waits, wait", [
    ((), Wait(0, 0, 0, 1)), ((None,), Wait(1, 0, 0, 1)), ((0, -30), Wait(2, 0, 0, 1)),
    ((None, 18, 339), Wait(3, 2, 339, 1)), ((365,), Wait(1, 1, 365, 1)), ((366,), Wait(1, 1, 366, 2)),
    ((800, 40), Wait(2, 2, 800, 3)),
])
def test_the_wait_is_the_longest_of_the_held_rules_in_whole_years(waits, wait):
    docs = [invented(f"rbi:md:{900 + n}", "1. A rule.",
                     effective=None if days is None else NEW_YEAR + timedelta(days))
            for n, days in enumerate(waits)]
    assert longest_wait(docs) == wait


def test_a_year_from_a_leap_day_is_over_on_the_first_of_march():
    leap = date(2032, 2, 29)
    for first, years in ((date(2033, 2, 28), 1), (date(2033, 3, 1), 1), (date(2033, 3, 2), 2)):
        assert longest_wait([invented(RULE, "1. A rule.", issued=leap, effective=first)]).years == years


def open_days(graph, node, *days):
    return [graph.may_begin_later(node, day) for day in days]


def test_an_unread_rule_may_begin_later_for_as_long_as_the_read_ones_took():
    issued, eve, over = date(2031, 2, 1), date(2032, 1, 31), date(2032, 2, 1)
    slow = invented(RULE, "1. A rule.", effective=NEW_YEAR + timedelta(200))
    graph = _graph(slow)
    assert open_days(graph, NUMBER, issued - timedelta(1), issued, eve, over) == [False, True, True, False]
    assert open_days(graph, RULE, NEW_YEAR, NEW_YEAR + timedelta(201)) == [False, False]  # it is read
    slower = _graph(dataclasses.replace(slow, effective=date(2032, 6, 1)))
    assert open_days(slower, NUMBER, over, date(2033, 1, 31), date(2033, 2, 1)) == [True, True, False]


def test_what_was_read_of_its_beginning_settles_it():
    issued = date(2031, 2, 1)
    for said in ({"firsts": {NUMBER: First(MAY, said_in=ORDER.doc_id)}},
                 {"later": {NUMBER: [Later(MAY, group="late ones", said_in=ORDER.doc_id)]}}):
        assert open_days(_graph(ORDER, **said), NUMBER, issued, MAY) == [False, False]
    held = _graph(invented(RULE, "1. A rule."), firsts={RULE: First(event="a notice")})
    assert open_days(held, RULE, NEW_YEAR, date(2031, 12, 31), date(2032, 1, 1)) == [True, True, False]


def test_the_day_of_an_update_starts_no_wait_and_a_held_page_ends_it():
    """RBI had the rule in use on the day of an update."""
    updated = dataclasses.replace(NUMBERED, updated=True)
    assert open_days(_graph(stubs=[updated]), NUMBER, date(2031, 2, 1)) == [False]
    twin = invented("rbi:md:903", "1. A rule.", title="Token loans of lenders", issued=date(2031, 2, 1))
    graph = _graph(twin, stubs=[dataclasses.replace(NUMBERED, title="Token loans of lenders")])
    assert graph.numbered_twice() == [("rbi:md:903", NUMBER)]
    assert open_days(graph, NUMBER, date(2031, 2, 1)) == [False]


def test_the_words_are_short_and_one_kind_each():
    for r in READ:
        assert sum((r.group is not None, r.part is not None, r.event is not None, r.whole, r.early)) <= 1
        assert r.early or r.along is None
        assert (r.day is None) == (r.event is not None)
        said = r.group or r.part or r.event or ""
        assert len(said.split()) < 12 and said == said.strip() and not said.endswith(".")
        assert not said[:1].isupper() or said.startswith("Part "), "it stands inside a sentence"


SNAPSHOT = Path("data/snapshot/rbi")


@pytest.mark.raw
def test_every_line_has_its_clause_in_the_held_pages():
    if not (SNAPSHOT / "docs.jsonl").exists():
        pytest.skip("no snapshot")
    snap = read_snapshot(SNAPSHOT)
    docs, stubs = snap.docs, snap.stubs
    assert unread_clauses(docs, stubs=stubs) == []
    shown = {(k, x.day) for k, xs in later_days(docs, stubs=stubs).items() for x in xs}
    assert shown == {(r.rule, r.day) for r in READ if r.group or r.part}
    assert {(k, x.day, x.event) for k, x in first_days(docs, stubs=stubs).items()} == {
        (r.rule, r.day, r.event) for r in READ if r.whole or r.event}
    assert early_starts(docs) == {
        "rbi:nt:13244": Early(), "rbi:nt:13245": Early(along="rbi:nt:13244"), "rbi:nt:13255": Early(),
        "rbi:nt:13263": Early()}
    # one part of a rule that begins at once: paragraph 95 lets a firm decide on an earlier day for it
    (part,) = later_days(docs, stubs=stubs)["rbi:md:12952"]
    assert part == Later(date(2026, 1, 1), part="Part B on co-lending (a firm may choose an earlier day)")


@pytest.mark.raw
def test_one_year_covers_every_held_rule():
    """The number is measured, and stands on the page. If a new page breaks it, the page changes."""
    if not (SNAPSHOT / "docs.jsonl").exists():
        pytest.skip("no snapshot")
    snap = read_snapshot(SNAPSHOT)
    assert longest_wait(snap.docs) == Wait(held=256, later=23, days=339, years=1)
    graph = Graph(snap)
    for node in ("rbi:nt:12888", "rbi:nt:12889", "rbi:nt:12878"):
        assert open_days(graph, node, date(2025, 10, 1)) == [False] and graph.later[node]
    assert graph.status_on("rbi:nt:12873", date(2025, 8, 1)).status == "not_yet_effective"
    assert graph.status_on("rbi:nt:12873", date(2025, 10, 1)).status == "in_force"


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
