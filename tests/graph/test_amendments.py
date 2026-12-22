"""What an amendment amends, and what checks it: excerpts of RBI's own amendments."""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13540&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13672&Mode=0

import dataclasses
from datetime import date

import pytest

from inforce.graph import amendment_report
from inforce.graph.amend_clauses import only_adds, read_clause
from inforce.graph.amendment_list import read_decisions
from inforce.graph.amendments import looks_like_one
from inforce.graph.status import Graph
from inforce.graph.verify import verify
from inforce.models import Evidence
from inforce.store import Snapshot
from tests.graph.excerpts import built, excerpts
from tests.graph.graph_fixtures import (
    by,
    constructed_edge,
    constructed_list_stub,
    numbered,
)

BEFORE, FROM = date(2026, 12, 31), date(2027, 1, 1)


def edges_of(result, src):
    return by(result.edges, type="AMENDS", src=f"rbi:nt:{src}")


def docs_hit(result, src):
    return {e.dst.split("/")[0] for e in edges_of(result, src)}


# ------------------------------------------------------------------ the target


@pytest.mark.parametrize(("src", "right", "wrong"), [
    (13428, "rbi:md:12948", "rbi:nt:13424"),
    (13431, "rbi:md:12942", "rbi:nt:13424"),
    (13435, "rbi:md:12954", "rbi:nt:13424"),
    (13575, "rbi:md:12948", "rbi:nt:13567"),
])
def test_the_first_link_is_not_what_is_amended(src, right, wrong):
    """Each opens with "Please refer to <another amendment>", a link, and amends another
    Direction. The edge to the linked page passed the check that read the same link."""
    snap, result = built()
    assert docs_hit(result, src) == {right}
    e = edges_of(result, src)[0]
    assert e.verified
    moved = dataclasses.replace(e, dst=wrong)
    assert not verify(moved, snap).ok
    assert not verify(dataclasses.replace(moved, extractor="amends_doc"), snap).ok


def test_the_rule_that_made_an_edge_cannot_verify_it():
    """13575 with its title only: no endnote of the Direction names it. That is one sign, so
    no edge is made, and one made by hand is refused."""
    snap, result = built(13575, 12948)
    (e, *_) = edges_of(result, 13575)
    md = snap.doc("rbi:md:12948")
    bare = dataclasses.replace(
        md, paragraphs=[p for p in md.paragraphs if not any(
            ln.target == "rbi:nt:13575" for ln in p.links)])
    snap2, alone = built(13575, docs=[bare])
    assert edges_of(alone, 13575) == []
    (why,) = verify(e, snap2).reasons
    assert "only the rule that made the edge (title)" in why
    (log,) = alone.report["amendments"]["unresolved"]
    assert log["doc_id"] == "rbi:nt:13575"
    assert log["unresolved"][0]["suggested"] == ["rbi:md:12948"]


def test_two_signs_that_disagree_leave_it_unresolved():
    doc = excerpts()["rbi:nt:13494"]  # its title and its opening say Housing Finance Companies
    other = dataclasses.replace(doc, title=doc.title.replace(
        "Housing Finance Companies", "Non-Banking Financial Companies - Credit Risk Management"))
    assert other.title != doc.title
    _, result = built(12939, 12954, docs=[other])
    assert edges_of(result, 13494) == []
    (log,) = result.report["amendments"]["unresolved"]
    assert set(log["unresolved"][0]["suggested"]) == {"rbi:md:12939", "rbi:md:12954"}


def test_a_target_not_held_is_logged_by_name():
    _, result = built(421)
    assert edges_of(result, 421) == []
    (log,) = result.report["amendments"]["unresolved"]
    assert log["doc_id"] == "rbi:nt:421" and "not held" in log["unresolved"][0]["reason"]
    assert result.report["amendments"]["unaccounted"] == []


def test_1173_is_linked_for_the_first_of_its_two_notifications():
    _, result = built(1173, 1113)
    assert docs_hit(result, 1173) == {"rbi:nt:1113"}
    (partly,) = result.report["amendments"]["partly_resolved"]
    assert partly["doc_id"] == "rbi:nt:1173" and len(partly["unresolved"]) == 1


def test_709_is_left_for_a_person():
    _, result = built(709, 1113)
    assert edges_of(result, 709) == []
    (log,) = result.report["amendments"]["unresolved"]
    assert log["unresolved"][0]["suggested"] == ["rbi:nt:1113"]


def test_13407_changes_the_directions_it_lists():
    _, result = built()
    assert docs_hit(result, 13407) == {
        "rbi:md:12965", "rbi:md:12961", "rbi:md:12954", "rbi:md:12948", "rbi:md:12947",
        "rbi:md:12944"}
    (partly,) = [x for x in result.report["amendments"]["partly_resolved"]
                 if x["doc_id"] == "rbi:nt:13407"]  # the excerpts hold no more of them
    assert "rbi:md:12959" in str(partly["unresolved"])


# ------------------------------------------------------------------ dates


@pytest.mark.parametrize(("src", "dst", "dead", "changed"), [
    (13493, "rbi:md:12942", ["98", "99", "101"], ["5", "6", "7"]),
    (13672, "rbi:md:12942", ["26", "27", "89", "97", "98", "99", "100"], ["6", "7"]),
    (13494, "rbi:md:12939", ["150", "154", "155", "157"], []),
    (13673, "rbi:md:12939", ["170"], []),
    (13501, "rbi:md:12961", ["6", "32", "33", "40", "45", "49", "50", "54", "56"], ["4"]),
])
def test_changes_from_1_january_2027(src, dst, dead, changed):
    snap, result = built()
    graph = Graph(snap)
    md = snap.doc(dst)
    from_src = {e.dst: e for e in edges_of(result, src)}
    for number in dead + changed:
        para = numbered(md, number).para_id
        e = from_src[para]
        assert e.verified and e.effective == FROM, number
        assert graph.status_on(para, BEFORE).status == "in_force", number
        assert graph.status_on(para, FROM).status == (
            "superseded" if number in dead else "in_force"), number
        reading = read_clause(e.evidence.quote)
        effects = {reading.effect_on(number) if reading else None}
        assert (effects <= {"deleted", "replaced"}) == (number in dead), number
    assert graph.unread_amendments(dst) == []  # every clause was read


def test_an_amendment_already_in_the_wording_changes_nothing():
    """13294 is in effect from 13 February 2026, and 12948 is updated as on 1 October 2026."""
    snap, result = built()
    graph = Graph(snap)
    assert edges_of(result, 13294)
    assert graph.unread_amendments("rbi:md:12948") == []
    for p in snap.doc("rbi:md:12948").paragraphs:
        assert graph.status_on(p.para_id, FROM).status == "in_force"


def test_a_later_amendment_of_new_text_reaches_that_text():
    """13493 puts new paragraphs 98 and 99, and 13672 deletes 98 to 100, both on 1 January."""
    snap, result = built()
    new = [e for e in edges_of(result, 13672) if e.dst.startswith("rbi:nt:13493/")]
    assert [snap_text(snap, e.dst)[:4] for e in sorted(new, key=lambda e: e.dst)] == ['"98.',
                                                                                    "99. "]
    assert all(e.verified for e in new)
    title = snap.doc("rbi:nt:13493").paragraphs[0].para_id
    assert not verify(dataclasses.replace(new[0], dst=title), snap).ok


def snap_text(snap, para_id):
    return next(p.text for p in snap.doc(para_id.split("/")[0]).paragraphs
                if p.para_id == para_id)


# ------------------------------------------------------------------ paragraphs not identified


def unread(when=FROM):
    doc = excerpts()["rbi:nt:13673"]
    lost = dataclasses.replace(doc, effective=when, paragraphs=[
        dataclasses.replace(p, text="Part D of Chapter X shall be deleted.")
        if "paragraph 170 thereunder" in p.text else p for p in doc.paragraphs])
    return built(12939, docs=[lost])


def test_a_clause_that_cannot_be_read_warns_on_the_document_only():
    snap, result = unread()
    (e,) = edges_of(result, 13673)
    assert e.dst == "rbi:md:12939" and e.verified
    graph = Graph(snap)
    assert graph.unread_amendments("rbi:md:12939") == [(e, FROM, None)]
    para = numbered(snap.doc("rbi:md:12939"), "170").para_id
    assert graph.status_on(para, FROM).status == "in_force"
    (log,) = result.report["amendments"]["paragraphs_not_identified"]
    assert log["clauses"] == ["Part D of Chapter X shall be deleted."]


def test_a_document_known_only_from_a_list_warns_too():
    """13388 changes paragraph 23(5) of 13155, whose text is not held."""
    stub = constructed_list_stub("DOR.X.1/2025-26", date(2025, 11, 28), "Not held")
    e = dataclasses.replace(
        constructed_edge("AMENDS", "rbi:nt:13673", stub.doc_id, FROM),
        evidence=Evidence("rbi:nt:13673", "The Amendment Directions shall modify the paragraph "
                                          "23(5) as below:"))
    snap = Snapshot(docs=[excerpts()["rbi:nt:13673"]], stubs=[stub], edges=[e])
    notes = [[a.in_effect for a in Graph(snap).document_amendments(stub.doc_id, on)]
             for on in (BEFORE, FROM)]
    assert notes == [[False], [True]]


@pytest.mark.parametrize("clause", [
    "Paragraph 93 shall be deleted for NBFC-UL.",
    "Paragraph 93 shall be deleted other than its proviso.",
    "Paragraph 93 shall be deleted with effect from April 1, 2028.",
    "Paragraph 93 shall be substituted by the following for NBFC-ML:",
    "For NBFC-UL, paragraph 93 shall be deleted.",
    "Paragraph 93 in Chapter III for NBFC-UL shall stand deleted.",
    "In Chapter III, for NBFC-UL, paragraph 93 shall stand deleted.",
    "Paragraph 93 shall be deleted. The proviso shall continue to apply.",
])
def test_a_limit_leaves_the_paragraph_changed_in_part(clause):
    assert read_clause(clause).effect_on("93") == "amended"


@pytest.mark.parametrize(("clause", "effect"), [
    (("(2) Paragraph 19 in 'Chapter III - Guidelines Applicable to NBFC - Middle Layer' shall "
     "stand deleted."), "deleted"),
    (("(3) In Chapter III on 'Responsible Lending Conduct', the paragraphs 11, 12 and 15 to 25 "
     "shall be deleted."), "deleted"),
    ("(10) For paragraphs 18 and 19, the following shall be substituted, namely:", "replaced"),
])
def test_a_clause_that_takes_the_whole_paragraph(clause, effect):
    assert read_clause(clause).effect_on("19") == effect


def test_more_text_after_the_clause_makes_it_a_change_in_part():
    doc = excerpts()["rbi:nt:13493"]
    more = dataclasses.replace(doc, paragraphs=[
        dataclasses.replace(p, text=p.text + " The proviso shall continue to apply.")
        if "Paragraph 101 shall be deleted." in p.text else p for p in doc.paragraphs])
    snap, result = built(12942, docs=[more])
    para = numbered(snap.doc("rbi:md:12942"), "101").para_id
    (e,) = by(result.edges, type="AMENDS", dst=para)
    assert e.verified and e.evidence.quote.endswith("The proviso shall continue to apply.")
    assert {c.effect for c in Graph(snap).paragraph_changes[para]} == {"amended"}


def test_a_following_clause_that_only_adds_elsewhere_sets_no_limit():
    """13672: "... the paragraphs 98 to 100 thereunder shall be deleted. Further, the following
    section and paragraphs shall be inserted after paragraph 100, namely:"."""
    snap, _ = built()
    changes = Graph(snap).paragraph_changes
    for number in ("98", "99", "100"):
        para = numbered(snap.doc("rbi:md:12942"), number).para_id
        assert "deleted" in {c.effect for c in changes[para] if c.by == "rbi:nt:13672"}, number


@pytest.mark.parametrize(("src", "dst", "dead", "part"), [
    (13493, "rbi:md:12942", ["98", "99", "101"], ["5", "6", "7"]),
    (13672, "rbi:md:12942", ["26", "27", *map(str, range(89, 101))], ["6", "7"]),
    (13494, "rbi:md:12939", [str(n) for n in range(150, 158)], []),
    (13673, "rbi:md:12939", ["170"], []),
    (13501, "rbi:md:12961", ["6", "32", "33", "40", "45", "46", "47", "48", "49", "50", "54",
                             "56"], ["4"]),
])
def test_exactly_these_paragraphs_go_and_no_other(src, dst, dead, part):
    snap, _ = built()
    numbers = {p.para_id: p.number for p in snap.doc(dst).paragraphs}
    got: dict[bool, set] = {True: set(), False: set()}
    for changes in Graph(snap).paragraph_changes.values():
        for c in changes:
            if c.by == f"rbi:nt:{src}" and c.para_id == c.named and c.named in numbers:
                assert c.effective == FROM
                got[c.effect != "amended"].add(numbers[c.named])
    assert got == {True: set(dead), False: set(part)}


def test_only_new_text_is_no_warning():
    assert only_adds("Paragraph 27A shall be inserted as under:")
    assert not only_adds("Part D of the Chapter VI shall be deleted.")


# ------------------------------------------------------------------ the report and its check


def test_the_report_counts_by_rule_and_accounts_for_all():
    _, result = built()
    r = result.report["amendments"]
    assert r["found"] == 19 and r["unaccounted"] == []
    assert "rbi:nt:13428" in r["by_rule"]["title"] and "rbi:nt:1173" in r["by_rule"]["number"]
    counted = r["linked"] + [x["doc_id"] for x in r["partly_resolved"] + r["unresolved"]]
    assert sorted(counted) == sorted(a["doc_id"] for a in r["all"])


def test_an_amendment_with_no_edge_and_no_entry_is_caught():
    doc = excerpts()["rbi:nt:13494"]
    assert looks_like_one(doc)
    assert amendment_report([], [doc], [], [])["unaccounted"] == ["rbi:nt:13494"]
    logged = [{"kind": "amends_target", "doc_id": "rbi:nt:13494"}]
    assert amendment_report([], [doc], [], logged)["unaccounted"] == []


# ------------------------------------------------------------------ a person's list


def test_only_a_ticked_line_counts(tmp_path):
    path = tmp_path / "amendments.md"
    held = {"rbi:nt:709", "rbi:nt:1113", "rbi:nt:421"}
    path.write_text("- [ ] rbi:nt:709 amends rbi:nt:1113\n- [x] rbi:nt:421 amends nothing\n")
    assert read_decisions(path, held) == {"rbi:nt:421": []}
    assert read_decisions(tmp_path / "none.md", held) == {}
    for bad in ("- [x] rbi:nt:709 changes 1113", "- [x] rbi:nt:709 amends rbi:nt:5",
                "- [x] rbi:nt:709 amends rbi:nt:1113\n- [x] rbi:nt:709 amends nothing"):
        path.write_text(bad)
        with pytest.raises(ValueError, match="amendments.md:"):
            read_decisions(path, held)


def test_a_persons_decision_makes_the_edge():
    _, result = built(709, 1113, decided={"rbi:nt:709": ["rbi:nt:1113"]})
    (e,) = edges_of(result, 709)
    assert (e.dst, e.extractor, e.verified) == ("rbi:nt:1113", "amends_person", True)
    _, wrong = built(709, 1113, 12939, decided={"rbi:nt:709": ["rbi:md:12939"]})
    assert wrong.failed  # the page does not name it at all


def test_the_committed_list_has_nothing_ticked():
    assert read_decisions("config/amendments.md", ()) == {}
