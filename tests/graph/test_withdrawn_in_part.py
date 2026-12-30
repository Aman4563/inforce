"""RBI's notice withdraws what its annex names. Of some pages that is only a part, and the list of another
department names the rest: the notice then doesn't end the page. And by which number a list has a rule. All
pages and lists here are made up."""

from datetime import date

import pytest
from graph_fixtures import DEFERRAL_NOTE, LISTED_ON, by, dor_list, invented

from inforce.graph.edges import make_edge
from inforce.graph.extract import extract
from inforce.graph.status import Graph
from inforce.graph.verify import Verifier
from inforce.graph.withdrawal import WITHDRAWAL_DATE, WITHDRAWAL_NOTICE, is_one_of
from inforce.ingest.rbi_listings import ListingRow
from inforce.models import Evidence, ListSnapshot
from inforce.store import Snapshot

DAY = date(2007, 1, 4)
PAGE, OTHER = "rbi:nt:90088", "rbi:nt:90089"
OWN = ("RBI/2006-07/926", "DNBS (PD) CC. No. 988 / 03.02.21 / 2006-07")
SAID = "3. The 2 circulars listed in the Annex of this made-up notice are hereby repealed."
NOTICE = invented(WITHDRAWAL_NOTICE, SAID, title="A made-up notice", issued=WITHDRAWAL_DATE)
CIRCULAR = "DNBS.(PD).CC.No.988/03.02.21/2006-07"
FIRST, SECOND = "Notification No. DNBS.991/CGM(XY)-2007", "Notification No.DNBS.992/CGM.(XY)-2007"


def page(doc_id=PAGE, refs=OWN):
    return invented(doc_id, "A made-up letter.", f"{FIRST} dated January 4, 2007", "It says something.",
                    title="A made-up circular", issued=DAY, refs=refs)


def row(source, ref, page_id=90088, day=DAY, title="A made-up circular", deferred=False):
    return ListingRow(source=source, page_kind="nt", page_id=page_id, ref=ref, title=title, date=day, deferred=deferred)


def wd_dos(rows):
    return ListSnapshot(
        list_id="rbi:list:wd_dos", heading="Circulars Withdrawn by the Department of Supervision", rows=rows,
        row_titles=[r.title for r in rows], fetched_on=LISTED_ON, first_seen=LISTED_ON)


def read(annex, supervision, docs=None, footnotes=()):
    """What is made of a page, by the numbers that the two lists have for it."""
    one = [r if isinstance(r, ListingRow) else row("wd_dor", r) for r in annex]
    two = [r if isinstance(r, ListingRow) else row("wd_dos", r) for r in supervision]
    snap = Snapshot(docs=[NOTICE, *([page()] if docs is None else docs)], lists=[dor_list(one, list(footnotes)), wd_dos(two)])
    result = extract(snap, [*one, *two])
    snap.edges = result.edges
    return snap, result


def ends(result, dst=PAGE):
    return sorted(e.src for e in by(result.edges, type="WITHDRAWN_BY", dst=dst) if e.verified)


@pytest.mark.parametrize("supervision", [
    [CIRCULAR],  # the whole page
    [SECOND],  # another part of it
    [CIRCULAR, SECOND],
])
def test_the_notice_does_not_end_a_page_of_which_it_names_only_a_part(supervision):
    snap, result = read([FIRST], supervision)
    assert ends(result) == ["rbi:list:wd_dos"]
    assert result.notice["in_part"] == [PAGE]
    assert result.notice["rows"] == 1  # the row is one of the notice's all the same
    graph = Graph(snap)
    assert graph.withdrawn_part == {PAGE: [FIRST]}
    on = graph.status_on(PAGE, WITHDRAWAL_DATE)
    assert on.status == "unknown"  # the other list gives no day
    assert graph.status_on(PAGE, LISTED_ON).status == "withdrawn"


@pytest.mark.parametrize("annex", [
    [CIRCULAR],
    ["RBI/2006-2007/926"],  # with the year written out
    ["DNBS(PD)CCNo.988/03.02.21/2006-07"],  # RBI leaves out blanks and points
    [FIRST, CIRCULAR],
])
def test_a_page_whose_own_number_is_in_the_annex_keeps_its_end(annex):
    snap, result = read(annex, [SECOND])
    assert ends(result) == ["rbi:list:wd_dos", WITHDRAWAL_NOTICE]
    assert result.notice["in_part"] == []
    graph = Graph(snap)
    assert graph.status_on(PAGE, WITHDRAWAL_DATE).status == "withdrawn"
    assert graph.withdrawn_part == {}


def test_a_page_that_no_other_list_names_keeps_its_end():
    snap, result = read([FIRST], [row("wd_dos", CIRCULAR, page_id=90089)])
    assert ends(result) == [WITHDRAWAL_NOTICE]
    assert Graph(snap).status_on(PAGE, WITHDRAWAL_DATE).status == "withdrawn"


def test_a_page_without_a_number_keeps_its_end():
    # nothing says then that the annex doesn't mean it
    _, result = read([FIRST], [SECOND], docs=[page(refs=())])
    assert ends(result) == ["rbi:list:wd_dos", WITHDRAWAL_NOTICE]


def test_a_page_that_is_not_held_keeps_its_end():
    # nothing here tells what the page calls itself
    _, result = read([FIRST], [CIRCULAR], docs=[])
    assert ends(result) == ["rbi:list:wd_dos", WITHDRAWAL_NOTICE]


def test_a_row_without_a_number_leaves_the_end():
    # nor does the annex say then that it means a part
    _, result = read([None], [CIRCULAR])
    assert ends(result) == ["rbi:list:wd_dos", WITHDRAWAL_NOTICE]


def test_a_row_dated_after_the_notice_is_no_part_of_its_annex():
    later = row("wd_dor", CIRCULAR, day=date(2026, 2, 1))
    snap, result = read([FIRST, later], [SECOND])
    assert ends(result) == ["rbi:list:wd_dor", "rbi:list:wd_dos"]
    assert result.notice["in_part"] == [PAGE]
    assert Graph(snap).status_on(PAGE, WITHDRAWAL_DATE).status == "unknown"


def test_a_part_that_goes_on_a_later_day_does_not_end_the_page_either():
    late = row("wd_dor", FIRST, deferred=True)
    _, result = read([late], [CIRCULAR], footnotes=[DEFERRAL_NOTE])
    assert ends(result) == ["rbi:list:wd_dos"]
    assert result.notice["in_part"] == [PAGE]


def test_the_check_of_the_links_refuses_such_an_end():
    snap, _ = read([FIRST], [CIRCULAR])
    (quote,) = [p.text for p in NOTICE.paragraphs]
    made = make_edge("WITHDRAWN_BY", WITHDRAWAL_NOTICE, PAGE, effective=WITHDRAWAL_DATE, observed=LISTED_ON,
                     provenance="withdrawn_no_successor", evidence=Evidence(WITHDRAWAL_NOTICE, quote.removeprefix("3. The ")),
                     extractor="withdrawn_notice")
    got = Verifier(snap).verify(made)
    assert not got.ok and any("only a part" in r for r in got.reasons)
    # the same link into a page that the annex names by its own number is right
    snap, _ = read([CIRCULAR], [SECOND])
    assert Verifier(snap).verify(made).ok


def test_the_lists_keep_the_number_of_each_row():
    snap, _ = read([FIRST, None], [CIRCULAR])
    kept = {x.list_id: x.row_refs for x in snap.lists}
    assert kept == {"rbi:list:wd_dor": [FIRST, None], "rbi:list:wd_dos": [CIRCULAR]}
    again = [ListSnapshot.from_dict(x.to_dict()) for x in snap.lists]
    assert again == snap.lists
    before = {k: v for k, v in snap.lists[0].to_dict().items() if k != "row_refs"}
    assert ListSnapshot.from_dict(before).row_refs == []  # a graph of before can still be read, and built again


def test_a_list_that_has_a_rule_by_another_number_says_which():
    """The number on RBI's list is that of a notification printed on the page. Nobody finds the page's own there."""
    hyphen = SECOND.replace("992/", "992/\u00ad")
    snap, _ = read([FIRST, CIRCULAR], [hyphen, SECOND, FIRST, None])
    assert Graph(snap).listed_as == {("rbi:list:wd_dos", PAGE): [SECOND, FIRST]}
    # the notice has the rule by its own number, and the row without a number says nothing
    snap, _ = read([FIRST], [])
    assert Graph(snap).listed_as == {(WITHDRAWAL_NOTICE, PAGE): [FIRST]}
    snap, _ = read([row("wd_dor", FIRST, day=date(2026, 2, 1))], [])
    assert Graph(snap).listed_as == {("rbi:list:wd_dor", PAGE): [FIRST]}  # not by the notice
    snap, _ = read([None], [CIRCULAR])
    assert Graph(snap).listed_as == {}


def test_a_rule_known_by_number_has_that_of_the_first_list():
    snap, _ = read([CIRCULAR], [SECOND], docs=[])
    (stub,) = [s for s in snap.stubs if s.doc_id == PAGE]
    assert stub.ref == CIRCULAR
    assert Graph(snap).listed_as == {("rbi:list:wd_dos", PAGE): [SECOND]}


@pytest.mark.parametrize(("one", "other", "same"), [
    ("ABCD (EF) CC. No. 988 / 13.12.21 / 2006-07", "ABCD.(EF).CC.No.988/13.12.21/2006-2007", True),
    ("Notification No.ABCD. 954/CGM (XY) -2002", "Notification ABCD.954/CGM(XY)-2002", True),
    ("Notification No. ABCD.\u00ad954/CGM(XY)-2002", "ABCD.954/CGM(XY)-2002", True),
    ("Master Direction ABCD.EF.008/13.12.119/2016-17", "ABCD.EF.008/13.12.119/2016-17", True),
    ("ABCD.954/CGM(XY)-2002", "ABCD.955/CGM(XY)-2002", False),
    ("ABCD(EF)CC.No.8/13.12.21/2006-07", "ABCD(EF)CC.No.98/13.12.21/2006-07", False),
    ("", "ABCD.955/CGM(XY)-2002", False),
])
def test_the_number_of_a_page_in_another_spelling(one, other, same):
    assert is_one_of(one, [other]) is same
    assert is_one_of(other, ["RBI/2006-07/926", one]) is same
