"""Where to look for what took the place of a rule that the Department of Supervision withdrew. All pages and
rows here are invented, not RBI text."""

from __future__ import annotations

import dataclasses
from collections import Counter
from datetime import date
from pathlib import Path

import pytest
from graph_fixtures import constructed_edge, constructed_list_stub, invented

from inforce.graph.signpost import SUPERVISION_LIST, Signpost, signpost, subjects_of
from inforce.graph.status import Graph
from inforce.models import ListSnapshot
from inforce.store import Snapshot, read_snapshot

NOTICE, SEEN = "rbi:nt:13170", date(2026, 12, 22)
WITHDRAWN, SUPERVISED = date(2025, 11, 28), date(2026, 7, 31)
CLAUSE = "9. The existing directions relating to {} as applicable to NBFCs stand repealed."


def newer(n: int, subject: str, *chapters: str, day: date = SUPERVISED, department: str = "DoS"):
    return invented(f"rbi:md:{n}", "# Chapter I - Beginning", *chapters, "# Chapter VI - End", CLAUSE.format(subject),
                    title=f"Token Directions {n}", issued=day, refs=(f"RBI/{department}/2026-27/{n}",))


COINS, TOKENS = newer(1, "Care of Coins"), newer(2, "Token Framework and Token Safety")


def rule(title: str, n: int = 5, issued: date = date(2018, 3, 5)):
    return invented(f"rbi:nt:{n}", "1. A rule.", title=title, issued=issued)


def listed(doc, source: str = SUPERVISION_LIST):
    return constructed_edge("WITHDRAWN_BY", source, doc.doc_id, None, observed=SEEN)


def signs(*nodes, edges=(), newest=(COINS, TOKENS)) -> Signpost | None:
    nodes = (*nodes, *newest)
    return signpost(Graph(Snapshot(docs=[n for n in nodes if hasattr(n, "paragraphs")],
                                   stubs=[n for n in nodes if not hasattr(n, "paragraphs")], edges=list(edges))))


def test_the_day_is_that_of_the_directions_of_that_department():
    other = newer(3, "Loans", day=date(2026, 9, 1), department="DOR")
    more = newer(4, "Fees", day=date(2026, 9, 1))
    assert signs(newest=(COINS, TOKENS, other, more)) == Signpost(SUPERVISED, {})
    assert signs(newest=(COINS, other)) is None  # one is no list to look through
    # a circular of that department is none of them
    circular = dataclasses.replace(COINS, doc_id="rbi:nt:1", kind="nt")
    assert signs(newest=(circular, TOKENS)) is None


@pytest.mark.parametrize("title", ["Care of coins by lenders", "Master Direction - Token Framework, 2018", "Rules on token safety"])
def test_a_rule_with_the_subject_of_a_clause_in_its_title_belongs_to_that_day(title):
    doc = rule(title)
    assert signs(doc, edges=[listed(doc)]).only == {"rbi:nt:5": SUPERVISED}
    row = constructed_list_stub("ABCD.No.7/03.02/2017-18", date(2018, 3, 5), title, "wd_dos")
    assert signs(row, edges=[listed(row)]).only == {row.doc_id: SUPERVISED}


@pytest.mark.parametrize("title", ["Care of tokens", "Coins and their care", "Frameworks", "Token fees"])
def test_any_other_may_belong_to_either_day(title):
    doc = rule(title)
    assert signs(doc, edges=[listed(doc)]).only == {}


def test_a_function_needs_no_naming_but_one_word_is_no_subject():
    audit, care = newer(1, "Token Audit function"), newer(2, "Safety function")
    assert (subjects_of(audit), subjects_of(care)) == ([("Token Audit",)], [("Safety function",)])
    one, two, three = rule("Risk-based Token Audit", 5), rule("Safety of coins", 6), rule("Safety Function in firms", 7)
    got = signs(one, two, three, edges=map(listed, (one, two, three)), newest=(audit, care))
    assert got.only == {"rbi:nt:5": SUPERVISED, "rbi:nt:7": SUPERVISED}


def test_a_certificate_of_somebody_is_about_something_else():
    auditors = newer(1, "Token Auditors")
    one, two = rule("Fees of coins - Certificate from token auditors", 5), rule("Rotation of token auditors", 6)
    assert signs(one, two, edges=map(listed, (one, two)), newest=(auditors, TOKENS)).only == {"rbi:nt:6": SUPERVISED}


def test_directions_on_several_subjects_name_them_in_their_chapters():
    several = newer(1, "areas covered in these Directions", "# Chapter II - Code for Coins - Price of Tokens", "# A. Coins",
                    "# Chapter III - Lost Tokens")
    assert subjects_of(several) == [("Code for Coins", "Price of Tokens"), ("Lost Tokens",)]
    one, two, three = rule("Code for coins of lenders - Price of tokens", 5), rule("Code for coins", 6), rule("Lost tokens", 7)
    got = signs(one, two, three, edges=map(listed, (one, two, three)), newest=(several, TOKENS))
    assert got.only == {"rbi:nt:5": SUPERVISED, "rbi:nt:7": SUPERVISED}


def test_a_change_to_a_rule_that_the_notice_ended_belongs_to_the_day_of_the_notice():
    text, change = rule("Fees", 4), rule("Fees - a change", 5, date(2019, 3, 5))
    amends = constructed_edge("AMENDS", change.doc_id, text.doc_id, change.issued)
    ended = constructed_edge("WITHDRAWN_BY", NOTICE, text.doc_id, WITHDRAWN)
    assert signs(text, change, edges=[listed(change), amends, ended]).only == {"rbi:nt:5": WITHDRAWN}
    # not if the notice did not end the rule that it changed, or if its own subject says something else
    assert signs(text, change, edges=[listed(change), amends]).only == {}
    assert signs(text, change, edges=[listed(change), amends, listed(text)]).only == {}
    both = dataclasses.replace(change, title="Care of coins - a change")
    assert signs(text, both, edges=[listed(both), amends, ended]).only == {}


def test_a_change_to_two_rules_belongs_to_the_day_of_the_notice_only_if_it_ended_both():
    texts, change = [rule("Fees", 4), rule("Prices", 6)], rule("Fees and prices - a change", 5, date(2019, 3, 5))
    links = [listed(change), *(constructed_edge("AMENDS", change.doc_id, x.doc_id, change.issued) for x in texts)]
    one, two = (constructed_edge("WITHDRAWN_BY", NOTICE, x.doc_id, WITHDRAWN) for x in texts)
    assert signs(*texts, change, edges=[*links, one]).only == {}
    assert signs(*texts, change, edges=[*links, one, two]).only == {"rbi:nt:5": WITHDRAWN}


def test_a_page_of_which_each_of_the_two_departments_withdrew_a_part_stays_with_both_days():
    text = rule("Fees", 4)
    change = dataclasses.replace(rule("Fees - a change", 5, date(2019, 3, 5)), refs=["RBI/2018-19/905"])
    links = [listed(change), constructed_edge("AMENDS", change.doc_id, text.doc_id, change.issued),
             constructed_edge("WITHDRAWN_BY", NOTICE, text.doc_id, WITHDRAWN)]

    def only(number: str):
        lists = [ListSnapshot(f"rbi:list:{name}", "A made-up list", [], [], stub_ids=[change.doc_id],
                              row_dates=[change.issued], row_refs=[ref])
                 for name, ref in (("wd_dor", number), ("wd_dos", "RBI/2018-19/905"))]
        return signpost(Graph(Snapshot(docs=[text, change, COINS, TOKENS], edges=links, lists=lists))).only

    # the annex of the notice has a notification that is printed there, and the other list the circular itself
    assert only("Notification No. ABCD.991/CGM(XY)-2019") == {}
    assert only("RBI/2018-2019/905") == {"rbi:nt:5": WITHDRAWN}


@pytest.mark.parametrize("end", [
    constructed_edge("WITHDRAWN_BY", NOTICE, "rbi:nt:5", WITHDRAWN), constructed_edge("REPEALS", "rbi:md:1", "rbi:nt:5", SUPERVISED)])
def test_only_a_rule_of_which_nothing_but_that_list_says_the_end_needs_a_sign(end):
    doc = rule("Care of coins")
    assert signs(doc, edges=[listed(doc), end]).only == {}
    assert signs(doc, edges=[listed(doc, "rbi:list:wd_dor")]).only == {}


SNAPSHOT = Path("data/snapshot/rbi")


@pytest.mark.skipif(not (SNAPSHOT / "edges.jsonl").exists(), reason="the pages are not in the repo")
def test_the_pages_held_say_it_of_a_few():
    graph = Graph(read_snapshot(SNAPSHOT))
    got = signpost(graph)
    assert got.day == SUPERVISED
    held = {i: day for i, day in got.only.items() if i in graph.docs}
    # an IT framework and a print of the rules on auditor's reports, as two of the clauses name them; and changes to
    # rules on prudential norms and deposits
    assert held == {**{f"rbi:nt:{n}": SUPERVISED for n in (6565, 10999)},
                    **{f"rbi:nt:{n}": WITHDRAWN for n in (883, 6291, 6313, 6914, 7086)}}
    # rules on risk-based internal audit, of which nothing held says whom they bound
    assert {got.only[f"rbi:nt:{n}"] for n in (12011, 12018, 12112)} == {SUPERVISED}
    # one on the compliance function in NBFCs has its own end since that was read from a clause: no signpost
    assert "rbi:nt:12290" not in got.only and graph.known_ends("rbi:nt:12290")
    assert Counter(got.only.values()) == {SUPERVISED: 30, WITHDRAWN: 5}
