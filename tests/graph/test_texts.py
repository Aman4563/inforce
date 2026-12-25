"""Repeals that name a text by its title or by the number of a notification. All pages here are
invented, not RBI text."""

from __future__ import annotations

import dataclasses
from datetime import date

import pytest
from graph_fixtures import constructed_edge, dor_list, invented

from inforce.graph.extract import extract
from inforce.graph.status import Graph
from inforce.graph.stubs import row_node_id
from inforce.graph.texts import (
    BY_NUMBER,
    BY_TITLE,
    ONE_OF_SEVERAL,
    Texts,
    named_texts,
)
from inforce.graph.verify import Verifier
from inforce.ingest.rbi_listings import ListingRow
from inforce.models import Edge, Link, Stub
from inforce.store import Snapshot

OLD = "Notification No. ABCD.12/CGM(XY)-2031 dated March 1, 2031"
MARCH = date(2031, 3, 1)
TITLE = "Token Lenders Reserves (Reserve Bank) Directions, 2031"


def row(node: str, title: str, day: date | None, ref: str | None = None) -> Stub:
    """An entry of a withdrawn list that we hold no page of."""
    page = int(node.split(":")[2]) if node.startswith("rbi:nt:") else None
    return Stub(node, "wd_dor", ref, title, day, None, page)


def holders(*docs, stubs=()) -> Texts:
    return Texts({d.doc_id: d for d in docs}, stubs)


# ---- what a clause names


@pytest.mark.parametrize("number", [
    "ABCD.12/CGM(XY)-2031", "ABCD. 12 / CGM (XY) - 2031", "ABCD(PD)12/CGM(XY)/2031",
    "ABCD.(PD).012/CGM(XY)-2031", "ABCD. PD.No. 12 /CGM(XY)-2031", "ABCD.12.CGM(XY)-31",
    "ABCD.12 CGM(XY)-2031", "ABCD.12/CGM.(XY)-2031",
])
def test_one_number_is_written_in_many_ways(number):
    name, = named_texts(f"the earlier rules contained in Notification No. {number}, gives")
    assert (name.number, name.year, name.day) == ("ABCD.12", 2031, None)


@pytest.mark.parametrize("other", [
    "ABCD.12/03.10.001/2031-32", "ABCD (PD) CC No. 12/ 03.02.001 / 2031-32", "Notification No. 12",
    "Press Release 12/2031", "ABCD.12",
])
def test_the_number_of_a_circular_is_not_one_of_a_notification(other):
    assert named_texts(f"in {other} dated March 1, 2031") == []


@pytest.mark.parametrize("said", [
    "dated March 1, 2031", "dated the 1st March 2031", "DATED THE 1ST MARCH 2031", ", dated March 1 , 2031",
    "March 01, 2031"])
def test_the_day_beside_a_number_is_its_own(said):
    name, = named_texts(f"Notification No.ABCD.12/CGM(XY)-2031 {said}")
    assert name.day == MARCH


def test_a_series_of_its_own_is_part_of_the_number():
    names = named_texts("ABCD(PD)QRS No.4/CGM(XY)-2031 and ABCD(QRS) 4/CGM (XY) - 2031 and ABCD.4/CGM(XY)-2031")
    assert [n.number for n in names] == ["ABCDQRS.4", "ABCDQRS.4", "ABCD.4"]


def test_titles_are_the_same_whatever_the_order_and_form_of_their_words():
    one, = named_texts("The Non-Banking Financial (Non - Token Taking) Companies Fee Norms (Reserve Bank) Directions, 2031")
    two, = named_texts("23. (1) NBFCs (Non-Token Taking) Fee Norm Directions 2031 shall")
    assert (one.title, one.year) == (two.title, two.year) and one.title
    other, = named_texts("the Non-Banking Financial (Token Taking) Companies Fee Norms (Reserve Bank) Directions, 2031")
    later, = named_texts("the NBFC (Non-Token Taking) Fee Norms (Reserve Bank) Directions, 2032")
    assert other.title != one.title and (later.title, later.year) != (one.title, one.year)


def test_a_title_with_its_number_is_one_name():
    text = f"the {TITLE} contained in {OLD}, and the Coin Fee Directions, 2030, gives"
    one, two = named_texts(text)
    assert (one.number, one.day, bool(one.title)) == ("ABCD.12", MARCH, True)
    assert (two.number, two.title, two.year) == (None, ("coin", "fee"), 2030)


def test_a_title_may_have_its_day():
    name, = named_texts(f"the {TITLE} dated March 1, 2031, shall")
    assert (name.number, name.day) == (None, MARCH)


# ---- who holds a text


ISSUED = invented("rbi:nt:1", "To all token lenders", f"# {OLD}", "1. A rule.",
                  title=TITLE, issued=date(2031, 3, 6))
PRINT = invented("rbi:nt:2", "# Master Circular - Token Lenders Reserves", f"# {OLD}", "1. A rule.",
                 title=f"Master Circular - \"{TITLE}\"", issued=date(2032, 7, 1))
UNMARKED = invented("rbi:nt:3", f"# {OLD}", "1. A rule.", title=TITLE, issued=date(2033, 7, 1))
NUMBERED = named_texts(OLD)[0]
TITLED = named_texts(f"the {TITLE}")[0]
LATE = date(2034, 1, 1)


@pytest.mark.parametrize("name", [NUMBERED, TITLED])
def test_the_page_that_issued_a_text_is_the_one_and_its_prints_are_open(name):
    assert holders(ISSUED, PRINT, UNMARKED).find(name, LATE, "rbi:nt:9") == (
        "rbi:nt:1", ["rbi:nt:2", "rbi:nt:3"])


def test_a_list_entry_can_be_the_one():
    entry = row("rbi:wd:aa", TITLE, MARCH, "Notification No.ABCD.12.CGM(XY)-2031")
    old_print = row("rbi:wd:bb", f"Amended upto 01.05.2031 - {TITLE}", MARCH, "Notification No.ABCD.12/CGM(XY)-31")
    assert holders(PRINT, stubs=[entry, old_print]).find(NUMBERED, LATE, "rbi:nt:9") == (
        "rbi:wd:aa", ["rbi:nt:2", "rbi:wd:bb"])


def test_prints_alone_are_all_open_and_a_single_one_is_the_one():
    assert holders(PRINT, UNMARKED).find(NUMBERED, LATE, "rbi:nt:9") == (None, ["rbi:nt:2", "rbi:nt:3"])
    assert holders(PRINT).find(NUMBERED, LATE, "rbi:nt:9") == ("rbi:nt:2", [])


def test_two_that_may_have_issued_it_are_both_open():
    other = row("rbi:nt:7", TITLE, date(2031, 9, 1), "Notification ABCD.19/CGM(XY)-2031")
    texts = holders(ISSUED, stubs=[other])
    assert texts.find(TITLED, LATE, "rbi:nt:9") == (None, ["rbi:nt:1", "rbi:nt:7"])
    # its number tells which
    assert texts.find(NUMBERED, LATE, "rbi:nt:9") == ("rbi:nt:1", [])
    dated = dataclasses.replace(TITLED, day=date(2031, 9, 1))
    assert texts.find(dated, LATE, "rbi:nt:9")[0] == "rbi:nt:7"


def test_a_print_known_by_its_title_goes_with_a_known_number():
    listed = row("rbi:wd:cc", f"Notification as amended up to June 30, 2033 - '{TITLE}'", date(2033, 7, 1), "ABCD (PD)CC No. 9/03.02/2033-34")
    name, = named_texts(f"the {TITLE} contained in {OLD}")
    assert holders(ISSUED, stubs=[listed]).find(name, LATE, "rbi:nt:9") == ("rbi:nt:1", ["rbi:wd:cc"])
    # but not where nothing has the number: another notification may have had the title
    assert holders(stubs=[listed]).find(name, LATE, "rbi:nt:9") == (None, [])
    # nor if it prints another number
    other = invented("rbi:nt:5", "# Notification No. ABCD.3/CGM(XY)-2031 dated January 2, 2031",
                     title=f"Master Circular - '{TITLE}'", issued=date(2031, 7, 1))
    assert holders(ISSUED, other).find(name, LATE, "rbi:nt:9") == ("rbi:nt:1", [])


AMENDS = row("rbi:nt:7", TITLE, date(2031, 9, 1), "Notification ABCD.19/CGM(XY)-2031")
"""An amendment that RBI's list gives the title of what it amends."""


def test_a_print_tells_which_number_a_title_means():
    texts = holders(ISSUED, PRINT, stubs=[AMENDS])
    assert texts.find(TITLED, LATE, "rbi:nt:9") == ("rbi:nt:1", ["rbi:nt:2"])
    # prints of two numbers under one title tell nothing
    other = invented("rbi:nt:5", "# Notification No. ABCD.19/CGM(XY)-2031 dated September 1, 2031",
                     title=f"Master Circular - '{TITLE}'", issued=date(2032, 7, 1))
    assert holders(ISSUED, PRINT, other, stubs=[AMENDS]).find(TITLED, LATE, "rbi:nt:9") == (
        None, ["rbi:nt:1", "rbi:nt:2", "rbi:nt:5", "rbi:nt:7"])


def test_a_print_tells_which_title_a_number_means():
    bare = invented("rbi:nt:4", "1. A rule.", title=f"Master Circular - '{TITLE}'", issued=date(2031, 7, 1))
    assert holders(ISSUED, bare).find(NUMBERED, LATE, "rbi:nt:9") == ("rbi:nt:1", [])
    assert holders(ISSUED, bare, PRINT).find(NUMBERED, LATE, "rbi:nt:9") == ("rbi:nt:1", ["rbi:nt:2", "rbi:nt:4"])


def test_a_page_known_from_a_link_has_the_number_in_its_text():
    link = Stub("rbi:nt:1", "link", None, OLD, MARCH, None, 1)
    assert holders(stubs=[link]).find(NUMBERED, LATE, "rbi:nt:9") == ("rbi:nt:1", [])


def test_the_title_that_a_list_gives_a_held_page_is_not_used():
    amending = invented("rbi:nt:7", "# Notification No. ABCD.19/CGM(XY)-2031 dated September 1, 2031",
                        "In the said Directions a word shall be left out.", title="Fees on coins",
                        issued=date(2031, 9, 1))
    assert holders(ISSUED, amending, stubs=[AMENDS]).find(TITLED, LATE, "rbi:nt:9") == ("rbi:nt:1", [])


def test_a_page_of_several_notifications_is_open():
    both = invented("rbi:nt:1", f"# {OLD}", "1. A rule.",
                    "# Notification No. ABCD.13/CGM(XY)-2031 dated March 1, 2031", "1. Another.",
                    issued=MARCH)
    assert holders(both).find(NUMBERED, LATE, "rbi:nt:9") == (None, ["rbi:nt:1"])


def test_what_is_newer_or_the_speaker_itself_is_left_out():
    texts = holders(ISSUED, PRINT, UNMARKED)
    assert texts.find(NUMBERED, date(2032, 1, 1), "rbi:nt:9") == ("rbi:nt:1", [])
    assert texts.find(NUMBERED, LATE, "rbi:nt:3") == ("rbi:nt:1", ["rbi:nt:2"])
    assert texts.find(named_texts("Notification No. ABCD.12/CGM(XY)-2031 dated May 1, 2031")[0], LATE, "rbi:nt:9") == (None, [])


def test_two_ids_of_one_page_count_once():
    other_id = row("rbi:md:1", TITLE, date(2031, 3, 6))
    assert holders(ISSUED, stubs=[other_id]).find(TITLED, LATE, "rbi:nt:9") == ("rbi:nt:1", [])


def test_a_text_can_give_itself_its_title():
    named = invented("rbi:nt:1", "1. They may be called the Coin Fee Directions, 2031.",
                     title="Fees on coins", issued=MARCH)
    assert holders(named).find(named_texts("the Coin Fee Directions, 2031")[0], LATE, "rbi:nt:9") == ("rbi:nt:1", [])


# ---- from which day a clause speaks


def test_a_clause_in_a_print_speaks_from_the_day_of_its_notification():
    page = invented("rbi:nt:4", "In supersession of all that.", f"# {OLD}", "1. A clause.",
                    "# Notification No. ABCD.13/CGM(XY)-2031", "# April 2, 2031", "1. Another.",
                    issued=date(2032, 7, 1))
    assert [holders(page).said_on(page, p) for p in page.paragraphs] == [
        date(2032, 7, 1), MARCH, MARCH, date(2031, 4, 2), date(2031, 4, 2), date(2031, 4, 2)]


def test_a_print_without_its_number_speaks_as_the_others_do():
    bare = invented("rbi:nt:4", "1. A rule.", title=f"Master Circular - '{TITLE}'", issued=date(2033, 7, 1))
    assert holders(bare).said_on(bare, bare.paragraphs[0]) == date(2033, 7, 1)
    assert holders(bare, PRINT).said_on(bare, bare.paragraphs[0]) == MARCH
    old = invented("rbi:nt:6", "1. A fee.", title="Coin Fee Directions, 2030", issued=date(2030, 1, 1))
    clause = "9. The Coin Fee Directions, 2030 shall stand repealed."
    bare, full = (dataclasses.replace(d, paragraphs=[*d.paragraphs, *(
        dataclasses.replace(p, para_id=f"{d.doc_id}/0009", doc_id=d.doc_id, ordinal=9)
        for p in newer(clause).paragraphs)]) for d in (bare, PRINT))
    edges = linked(old, bare, full)[0]
    assert {k: e.effective for k, e in edges.items()} == {("REPEALS", "rbi:nt:2", "rbi:nt:6"): MARCH}


# ---- the links


REPEALED = f"9. The {TITLE} shall stand repealed."


def entry(title: str, day: date, ref: str) -> ListingRow:
    """A row of RBI's withdrawn list, with no page."""
    return ListingRow("wd_dor", None, None, ref, title, day)


TWICE = entry(TITLE, date(2031, 9, 1), "Notification ABCD.19/CGM(XY)-2031")
"""Another notification that RBI gave the same title, such as an amendment."""


def linked(*docs, rows=()) -> tuple[dict[tuple[str, str, str], Edge], list[dict], Snapshot]:
    """The links that the pages make, all checked, what they leave open, and the snapshot."""
    snap = Snapshot(docs=list(docs), lists=[dor_list(list(rows))] if rows else [])
    found = extract(snap, list(rows))
    snap.edges = [e for e in found.edges if e.type not in ("REFERS_TO", "WITHDRAWN_BY")]
    assert [Verifier(snap).verify(e).reasons for e in snap.edges if not e.verified] == []
    return {(e.type, e.src, e.dst): e for e in snap.edges}, found.unresolved, snap


NEW = date(2035, 4, 1)


def newer(*blocks, **kw):
    return invented("rbi:nt:9", *blocks, title="Coin Lenders Directions, 2035", issued=NEW, **kw)


@pytest.mark.parametrize("clause, type, how", [
    (REPEALED, "REPEALS", BY_TITLE),
    (f"9. {OLD} stands repealed.", "REPEALS", BY_NUMBER),
    (f"The Bank, in supersession of the {TITLE}, issues to every lender these rules.", "SUPERSEDES", BY_TITLE),
    (f"The Bank, in supersession of the rules in {OLD}, gives these.", "SUPERSEDES", BY_NUMBER),
    (f"These rules supersede the {TITLE}.", "SUPERSEDES", BY_TITLE),
])
def test_a_text_named_by_title_or_number_is_linked(clause, type, how):
    edges, unresolved, _ = linked(ISSUED, PRINT, newer(clause))
    link, asked = edges[type, "rbi:nt:9", "rbi:nt:1"], edges["MAY_REPEAL", "rbi:nt:9", "rbi:nt:2"]
    assert (link.effective, link.evidence.quote, link.evidence.matched_by) == (NEW, clause, how)
    assert (asked.effective, asked.evidence.matched_by) == (NEW, ONE_OF_SEVERAL)
    assert len(edges) == 2 and [u for u in unresolved if u["doc_id"] == "rbi:nt:9"] == []


def test_the_rows_of_the_day_of_a_notification_end_with_it():
    """RBI's lists enter some notifications several times: as issued, and as amended up to a day."""
    number = "Notification ABCD.12/CGM(XY)-2031"
    amended = [entry(f"Amended upto {until} - {TITLE}", MARCH, number) for until in ("01.05.2031", "01.09.2032")]
    # with a day of its own it is a print, and with another number it is another text, wholly or in part
    print_title = f"Notification as amended up to June 30, 2033 - '{TITLE}'"
    printed = entry(print_title, date(2033, 7, 1), "ABCD (PD)CC No. 9/03.02/2033-34")
    numbered = entry(print_title, date(2033, 7, 1), OLD)  # with the day of the notification beside its number
    other = entry(f"Amended upto 01.09.2032 - {TITLE}", MARCH, "Notification ABCD.13/CGM(XY)-2031")
    both = entry(f"Amended upto 01.10.2032 - {TITLE}", MARCH, f"{number} and Notification ABCD.13/CGM(XY)-2031")
    rows = [*amended, printed, numbered, other, both]
    for clause, type in ((f"9. The {TITLE} contained in {OLD} shall stand repealed.", "REPEALS"),
                         (f"In supersession of the {TITLE} contained in {OLD}, the Bank gives these.", "SUPERSEDES")):
        edges, _, snap = linked(ISSUED, newer(clause), rows=rows)
        assert {k: e.effective for k, e in edges.items() if k[0] == type} == {
            (type, "rbi:nt:9", node): NEW for node in ("rbi:nt:1", *map(row_node_id, amended))}
        for open_ in (printed, numbered, both):
            assert ("MAY_REPEAL", "rbi:nt:9", row_node_id(open_)) in edges
        assert not [k for k in edges if k[2] == row_node_id(other)]
        # the checker works it out for itself
        end = edges[type, "rbi:nt:9", row_node_id(amended[0])]
        for wrong in map(row_node_id, (printed, numbered, other, both)):
            assert not Verifier(snap).verify(dataclasses.replace(end, dst=wrong)).ok
        # without the notification itself nothing says which of them RBI meant
        assert {k[0] for k in linked(newer(clause), rows=rows)[0] if k[2] != "rbi:nt:1"} == {"MAY_REPEAL"}


def test_what_the_new_rules_are_called_is_not_what_they_replace():
    clause = (f"The Bank, in supersession of the Coin Fee Directions, 2030, hereby issues the {TITLE} "
              f"vide {OLD}.")
    old = invented("rbi:nt:6", "1. A fee.", title="Coin Fee Directions, 2030", issued=date(2030, 1, 1))
    edges = linked(ISSUED, old, newer(clause))[0]
    assert set(edges) == {("SUPERSEDES", "rbi:nt:9", "rbi:nt:6")}


def test_every_print_repeats_the_clause_and_only_the_oldest_speaks():
    old = invented("rbi:nt:6", "1. A fee.", title="Coin Fee Directions, 2030", issued=date(2030, 1, 1))
    clause = "9. The Coin Fee Directions, 2030 shall stand repealed."
    prints = [invented(f"rbi:nt:{n}", f"# {OLD}", clause, title=f"Master Circular - '{TITLE}'", issued=date(y, 7, 1))
              for n, y in ((8, 2033), (7, 2032))]
    edges = linked(old, *prints)[0]
    edge, = edges.values()
    assert (edge.type, edge.src, edge.dst, edge.effective) == ("REPEALS", "rbi:nt:7", "rbi:nt:6", MARCH)


def _to(page: str, text: str, of: str) -> Link:
    at = text.index(of)
    return Link(page, of, at, at + len(of))


def with_link(doc, para: int, page: str, of: str):
    """``doc`` with a link on the words ``of`` of one of its paragraphs."""
    ps = list(doc.paragraphs)
    ps[para] = dataclasses.replace(ps[para], links=[_to(page, ps[para].text, of)])
    return dataclasses.replace(doc, paragraphs=ps)


def test_a_link_in_a_print_counts_from_the_day_of_the_notification_and_once():
    clause = "In supersession of the rules on coins the Bank issues these."
    prints = [with_link(invented(f"rbi:nt:{n}", f"# {OLD}", clause, title=f"Master Circular - '{TITLE}'",
                                 issued=date(y, 7, 1)), 1, page, "rules on coins")
              for n, y, page in ((7, 2032, "rbi:nt:5"), (8, 2033, "rbi:nt:5"), (9, 2034, "rbi:nt:6"))]
    old = [invented(f"rbi:nt:{n}", "1. A fee.", title="Coins", issued=date(2030, 1, n)) for n in (5, 6)]
    edges = linked(*prints, *old)[0]
    assert {k: e.effective for k, e in edges.items()} == {
        ("SUPERSEDES", "rbi:nt:7", "rbi:nt:5"): MARCH, ("SUPERSEDES", "rbi:nt:9", "rbi:nt:6"): MARCH}


def test_a_link_to_a_page_of_several_notifications_does_not_end_it():
    page = invented("rbi:nt:1", f"# {OLD}", "1. A rule.",
                    "# Notification No. ABCD.13/CGM(XY)-2031 dated March 1, 2031", "1. Another.", issued=MARCH)
    new = with_link(newer(f"In supersession of {OLD} the Bank issues these."), 0, "rbi:nt:1", OLD)
    edges = linked(page, new)[0]
    assert {k: e.evidence.matched_by for k, e in edges.items()} == {
        ("MAY_REPEAL", "rbi:nt:9", "rbi:nt:1"): ONE_OF_SEVERAL}


def test_a_page_that_gives_a_title_its_number_means_that_one_everywhere():
    page = newer(f"The Bank, in supersession of the {TITLE} contained in {OLD}, gives these.", REPEALED)
    assert set(linked(ISSUED, page, rows=[TWICE])[0]) == {
        (t, "rbi:nt:9", "rbi:nt:1") for t in ("SUPERSEDES", "REPEALS")}
    assert set(linked(ISSUED, newer(REPEALED), rows=[TWICE])[0]) == {
        ("MAY_REPEAL", "rbi:nt:9", node) for node in ("rbi:nt:1", row_node_id(TWICE))}


@pytest.mark.parametrize("clause, kind, reason", [
    ("9. The Coin Fee Directions, 2030 shall stand repealed.", "repeals", "no known document has this title"),
    ("9. The old notes stand repealed.", "repeals", "it names no document in a way that is read"),
    ("9. The rules in Notification No. ABCD.7/CGM(XY)-2030 dated May 2, 2030 stand repealed.", "repeals",
     "no known document holds notification ABCD.7 of 2030-05-02"),
    ("In supersession of Notification No. ABCD.7/CGM(XY)-2030 this is decided.", "supersedes",
     "no known document holds notification ABCD.7 of 2030"),
    ("In supersession of those instructions, this is decided.", "supersedes",
     "it names no document in a way that is read"),
])
def test_what_is_not_known_is_reported_with_the_reason(clause, kind, reason):
    edges, unresolved, _ = linked(ISSUED, newer(clause))
    assert edges == {}
    assert unresolved == [{"kind": kind, "doc_id": "rbi:nt:9", "para_id": "rbi:nt:9/0001",
                           "text": clause, "reason": reason}]


LIST = ["8. With the issue of this text, the following circulars stand repealed:",
        "| Sr. No. | Notification No. | Date | Subject"]


def test_a_clause_can_point_to_the_list_of_its_page():
    clause = "In supersession of the rules as given in Chapter II of these Directions, the Coin Directions, 2035."
    assert linked(ISSUED, newer(clause))[1][0]["reason"] == "no known document has this title"
    assert linked(ISSUED, newer(clause, *LIST, "| 1 | ABCD.12/CGM(XY)-2031 | March 1, 2031 | Reserves"))[1] == []


@pytest.mark.parametrize("clause, kind", [
    (f"9. Paragraph 4 of the {TITLE} stands repealed.", "repeals_partial"),
    (f"In supersession of paragraph 4 of the {TITLE}, this is decided.", "supersedes_partial"),
])
def test_a_part_of_a_text_ends_nothing(clause, kind):
    edges, unresolved, _ = linked(ISSUED, newer(clause))
    assert edges == {} and [u["kind"] for u in unresolved] == [kind]


def test_a_repeal_with_an_exception_is_open_and_says_so():
    clause = f"9. The {TITLE} shall stand repealed, except for lenders in liquidation."
    edges, unresolved, _ = linked(ISSUED, newer(clause))
    edge, = edges.values()
    assert (edge.type, edge.dst, edge.evidence.matched_by) == ("MAY_REPEAL", "rbi:nt:1", BY_TITLE)
    assert [u["kind"] for u in unresolved] == ["repeals_conditional"]


def test_a_row_of_a_list_can_name_a_notification():
    page = newer(*LIST, "| 1 | ABCD.12/CGM(XY)-2031 | March 1, 2031 | Reserves",
                 "| 2 | ABCD.7/CGM(XY)-2030 | May 2, 2030 | Fees")
    edges, unresolved, _ = linked(ISSUED, PRINT, page)
    link = edges["REPEALS", "rbi:nt:9", "rbi:nt:1"]
    assert (link.effective, link.evidence.anchor, link.evidence.matched_by) == (NEW, "rbi:nt:9/0001", BY_NUMBER)
    assert edges["MAY_REPEAL", "rbi:nt:9", "rbi:nt:2"].evidence.quote == page.paragraphs[2].text
    assert len(edges) == 2
    assert [(u["kind"], u["para_id"], u.get("reason")) for u in unresolved] == [
        ("repeals_list", "rbi:nt:9/0004", "no known document holds notification ABCD.7 of 2030-05-02")]


# ---- the checker


def checked(clause: str, *others, **change) -> list[str]:
    """What the checker says of the one link that ``clause`` makes, with ``change`` made to it."""
    edges, _, snap = linked(ISSUED, *others, newer(clause))
    edge = next(e for e in edges.values() if e.type != "MAY_REPEAL")
    how = change.pop("matched_by", edge.evidence.matched_by)
    edge = dataclasses.replace(edge, evidence=dataclasses.replace(edge.evidence, matched_by=how), **change)
    return Verifier(snap).verify(edge).reasons


def test_the_checker_agrees_with_what_was_made():
    assert checked(REPEALED, PRINT) == []


@pytest.mark.parametrize("change", [
    {"dst": "rbi:nt:2"}, {"dst": "rbi:nt:6"}, {"matched_by": None}, {"matched_by": BY_NUMBER},
    {"matched_by": ONE_OF_SEVERAL}, {"effective": date(2035, 3, 31)}, {"type": "SUPERSEDES"},
    {"type": "MAY_REPEAL"}, {"type": "MAY_REPEAL", "matched_by": ONE_OF_SEVERAL},
])
def test_the_checker_refuses(change):
    other = invented("rbi:nt:6", "1. A fee.", title="Coin Fee Directions, 2030", issued=date(2030, 1, 1))
    assert checked(REPEALED, PRINT, other, **change)


def test_the_checker_finds_the_second_one_for_itself():
    """A link made where only one was known fails once another that may be meant is known."""
    edges, _, snap = linked(ISSUED, newer(REPEALED))
    edge, = edges.values()
    assert Verifier(snap).verify(edge).ok
    other = row("rbi:nt:7", TITLE, date(2031, 9, 1), "Notification ABCD.19/CGM(XY)-2031")
    assert not Verifier(Snapshot(docs=snap.docs, stubs=[other])).verify(edge).ok


# ---- the status


def listed_too(clause: str, *, first_seen: date = date(2036, 1, 1)) -> Graph:
    """The issued text, with a row of a list that withdrew it and gives no day, seen on
    ``first_seen``, and new rules of April 2035 with ``clause``."""
    snap = linked(ISSUED, newer(clause))[2]
    snap.edges.append(dataclasses.replace(
        constructed_edge("WITHDRAWN_BY", "rbi:list:wd_dos", "rbi:nt:1", None), observed=first_seen))
    return Graph(snap)


def test_a_list_without_a_day_asks_nothing_until_the_end_that_rbi_dates():
    graph = listed_too(REPEALED)
    before, on = (graph.status_on("rbi:nt:1", d) for d in (date(2035, 3, 31), NEW))
    assert (before.status, before.notes) == ("in_force", [])
    assert (on.status, on.since) == ("repealed", NEW)
    assert graph.status_on("rbi:nt:1", date(2040, 1, 1)).since == NEW, "the row says nothing new"


def test_a_list_seen_before_the_dated_end_shows_an_earlier_one():
    graph = listed_too(REPEALED, first_seen=date(2035, 3, 31))
    assert graph.status_on("rbi:nt:1", date(2035, 3, 30)).status == "unknown"
    assert graph.status_on("rbi:nt:1", date(2035, 3, 31)).status == "withdrawn"
    # on the day itself, both can be of one act
    same = listed_too(REPEALED, first_seen=NEW)
    assert same.status_on("rbi:nt:1", date(2035, 3, 31)).status == "in_force"


def test_an_end_with_an_exception_explains_no_list():
    graph = listed_too(f"9. The {TITLE} shall stand repealed except for those who asked before.")
    assert graph.status_on("rbi:nt:1", date(2035, 3, 31)).status == "unknown"


def test_an_end_by_the_number_of_a_circular_explains_no_list():
    """A list of circulars repealed is long, and may name one that had gone before."""
    old = dataclasses.replace(ISSUED, refs=["RBI/2030-31/5"])
    snap = linked(old, newer("9. The circular RBI/2030-31/5 dated March 6, 2031 stands repealed."))[2]
    snap.edges.append(dataclasses.replace(
        constructed_edge("WITHDRAWN_BY", "rbi:list:wd_dos", "rbi:nt:1", None), observed=date(2036, 1, 1)))
    assert Graph(snap).status_on("rbi:nt:1", date(2035, 3, 31)).status == "unknown"


def test_the_one_ends_and_its_prints_are_not_known_from_that_day():
    graph = Graph(linked(ISSUED, PRINT, newer(REPEALED))[2])
    was, now = (graph.status_on("rbi:nt:1", on) for on in (date(2035, 3, 31), NEW))
    assert (was.status, now.status, now.since) == ("in_force", "repealed", NEW)
    was, now = (graph.status_on("rbi:nt:2", on) for on in (date(2035, 3, 31), NEW))
    assert (was.status, was.pending) == ("in_force", []), "nothing is known to end it"
    assert (now.status, now.since) == ("unknown", None)
    assert now.notes[0] == ("a repeal names a text that several documents hold, this one among them; "
                            "it is not known if this one still applies")
