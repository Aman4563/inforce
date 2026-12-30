"""Repeals that do not settle a circular's status, circulars known only from a citation, and
one RBI page known by two ids."""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12704&Mode=0

from __future__ import annotations

import dataclasses
from datetime import date

import pytest
from graph_fixtures import by, constructed_edge, parse

from inforce.graph.edges import make_edge
from inforce.graph.extract import extract
from inforce.graph.repeal_lists import only_or_part
from inforce.graph.review import _stopped
from inforce.graph.status import Graph, page_pairs
from inforce.graph.verify import Verifier, verify
from inforce.models import Stub
from inforce.store import Snapshot


def built(*names):
    snap = Snapshot(docs=[parse(n) for n in names])
    x = extract(snap, [])
    v = Verifier(snap)
    snap.edges = [dataclasses.replace(e, verified=v.verify(e).ok) for e in x.edges]
    assert all(e.verified for e in snap.edges), [
        v.verify(e).reasons for e in snap.edges if not e.verified]
    return snap, x


def status(snap, node, day):
    return Graph(snap).status_on(node, date.fromisoformat(day)).status


# ---- lists in an annex


def test_annex_list_repeals_each_circular():
    snap, x = built("n12848")
    reps = by(x.edges, type="REPEALS")
    assert len(reps) == 3
    assert {e.effective for e in reps} == {date(2025, 5, 8)}
    # the anchor is the sentence that repeals them, not the annex heading
    assert {e.evidence.anchor for e in reps} == {"rbi:nt:12848/0005"}
    assert status(snap, "rbi:nt:12382", "2025-05-07") == "unknown"  # known only from this list
    assert status(snap, "rbi:nt:12382", "2025-05-08") == "repealed"
    assert not [u for u in x.unresolved if u["kind"].startswith("repeals")]


def test_a_list_binding_everyone_only_later_is_unknown_until_then():
    # 12898: "shall ensure compliance with these directions by April 01, 2026"
    snap, x = built("md12898")
    assert len(by(x.edges, type="REPEALS")) == len(by(x.edges, type="MAY_REPEAL")) == 8
    assert status(snap, "rbi:nt:9183", "2025-09-24") == "unknown"
    assert status(snap, "rbi:nt:9183", "2025-09-25") == "unknown"
    assert status(snap, "rbi:nt:9183", "2026-03-31") == "unknown"
    assert status(snap, "rbi:nt:9183", "2026-04-01") == "repealed"


def test_a_list_binding_small_operators_later_is_unknown_until_then():
    # 13751: "For small non-bank PSOs, the directions shall come into effect from April 01, 2028"
    snap, x = built("md13751")
    assert len(by(x.edges, type="REPEALS")) == len(by(x.edges, type="MAY_REPEAL")) == 6
    assert "Acronyms" not in " ".join(e.evidence.quote for e in x.edges)
    assert status(snap, "rbi:nt:11773", "2026-12-22") == "unknown"
    assert status(snap, "rbi:nt:11773", "2028-04-01") == "repealed"
    early = dataclasses.replace(by(x.edges, type="REPEALS")[0], effective=date(2026, 11, 5))
    assert any("not in effect for everyone before 2028-04-01" in r
               for r in verify(early, snap).reasons)


def test_a_list_with_a_saving_in_its_sentence_is_unknown():
    snap, x = built("md12896_annex")
    assert not by(x.edges, type="REPEALS") and len(by(x.edges, type="MAY_REPEAL")) == 3
    assert [u["kind"] for u in x.unresolved] == ["repeals_list_conditional"]
    r = Graph(snap).status_on("rbi:nt:11822", date(2026, 12, 22))
    assert (r.status, r.since, len(r.by)) == ("unknown", None, 1)
    assert r.notes == ["a repeal is stated in part, with an exception or from a later date; read the passage"]


def test_repeals_with_an_exception_are_unknown():
    # 12896 para 19 (a lettered list) and para 20 (three circulars named in the sentence)
    snap, x = built("md12896")
    may = by(x.edges, type="MAY_REPEAL")
    assert not by(x.edges, type="REPEALS") and len(may) == 6
    assert status(snap, "rbi:nt:6107", "2026-12-22") == "unknown"
    assert status(snap, "rbi:ref:DPSS.CO.OSD.NO.1381/06.08.001/2010-11", "2026-12-22") == "unknown"


def test_an_annex_to_be_repealed_needs_a_sentence_that_repeals_it():
    doc = parse("n12848")
    doc = dataclasses.replace(doc, paragraphs=[p for p in doc.paragraphs
                                               if "stand repealed" not in p.text])
    snap = Snapshot(docs=[doc])
    x = extract(snap, [])
    assert not by(x.edges, type="REPEALS") and len(by(x.edges, type="MAY_REPEAL")) == 3


def test_a_list_of_circulars_or_part_thereof_does_not_say_which():
    # the heading of nt:10622's list, over n12848's table
    doc = parse("n12848")
    head = "Annex III: List of Circulars or part thereof repealed with the issuance of these"
    doc = dataclasses.replace(doc, paragraphs=[
        dataclasses.replace(p, text=head) if p.text.startswith("Annex III") else p
        for p in doc.paragraphs])
    snap = Snapshot(docs=[doc])
    x = extract(snap, [])
    may = by(x.edges, type="MAY_REPEAL")
    assert not by(x.edges, type="REPEALS") and len(may) == 3
    assert all(e.verified for e in may)
    # neither an exception nor a later day: only that some of them may be repealed in part
    snap.edges = x.edges
    assert all(Graph(snap).maybe_in_part(e) for e in may)


@pytest.mark.parametrize("name", ["md12896", "md12898", "md13751"])
def test_a_repeal_with_an_exception_or_from_a_later_day_is_not_one_of_or_part_thereof(name):
    snap, x = built(name)
    may = by(x.edges, type="MAY_REPEAL")
    assert may and not any(Graph(snap).maybe_in_part(e) for e in may)


@pytest.mark.parametrize(("sentence", "said"), [
    ("The circulars or parts thereof in the Appendix stand repealed.", True),
    ("The circulars or part thereof in the Appendix, except No. 3, stand repealed.", False),
    ("The circulars or part thereof in the Appendix stand repealed with effect from April 1, 2032.", False),
    ("The circulars in the Appendix stand repealed.", False)])
def test_only_or_part_thereof_and_no_other_limit(sentence, said):
    assert only_or_part(sentence, date(2031, 1, 1)) is said


@pytest.mark.parametrize(("saving", "type"), [("", "REPEALS"), ("Save as provided, ", "MAY_REPEAL")])
def test_an_appendix_with_no_label_is_read_with_its_sentence(saving, type):
    # the wording of nt:12704, over n12848's table
    texts = {"i. With": saving + "the instructions / guidelines contained in the Circulars issued by "
                                 "the Reserve Bank of India listed in Appendix stand repealed.",
             "Annex III": "List of Circulars Repealed"}
    doc = parse("n12848")
    paras = []
    for p in doc.paragraphs:
        new = next((t for start, t in texts.items() if p.text.startswith(start)), p.text)
        if new == texts["Annex III"]:
            paras.append(dataclasses.replace(p, para_id=f"{p.para_id}a", text="Appendix"))
        paras.append(dataclasses.replace(p, text=new))
    x = extract(Snapshot(docs=[dataclasses.replace(doc, paragraphs=paras)]), [])
    edges = [e for e in x.edges if e.type in ("REPEALS", "MAY_REPEAL")]
    assert [e.type for e in edges] == [type] * 3
    assert {e.evidence.anchor for e in edges} == {"rbi:nt:12848/0005"}


def test_review_says_an_unsettled_end_is_not_settled():
    snap, _ = built("md12896_annex")
    assert _stopped(snap, snap.edges, "rbi:nt:11822") == "not settled"


def test_may_repeal_needs_a_doubt():
    snap, x = built("n12848")
    e = by(x.edges, type="REPEALS")[0]
    plain = make_edge("MAY_REPEAL", e.src, e.dst, effective=e.effective, observed=e.observed,
                      provenance="explicit", evidence=e.evidence, extractor="owner_added")
    assert any("without an exception" in r for r in verify(plain, snap).reasons)


def test_a_settled_change_decides_over_a_doubt():
    snap, _ = built("md12896_annex")
    snap.edges.append(constructed_edge("WITHDRAWN_BY", "rbi:md:12896", "rbi:nt:11822",
                                       date(2026, 1, 1)))
    assert status(snap, "rbi:nt:11822", "2025-12-31") == "unknown"
    assert status(snap, "rbi:nt:11822", "2026-01-01") == "withdrawn"


# ---- circulars known only from a citation


def stub(node, source="ref", **kw):
    return Stub(node, source, kw.pop("ref", None), kw.pop("title", "t"), kw.pop("date", None),
                None, None, **kw)


@pytest.mark.parametrize("source", ["ref", "link", "page"])
def test_cited_only_is_unknown(source):
    snap = Snapshot(stubs=[stub("rbi:nt:7", source, date=date(2010, 1, 1))])
    r = Graph(snap).status_on("rbi:nt:7", date(2026, 12, 22))
    assert (r.status, r.since, r.by) == ("unknown", None, [])
    assert r.notes == ["known only from a citation; RBI's page or list entry for it is not held"]
    assert status(snap, "rbi:nt:7", "2009-12-31") == "not_yet_effective"


def test_cited_but_listed_as_current_is_in_force():
    snap = Snapshot(stubs=[stub("rbi:md:7", "link", listed_on=date(2026, 12, 22))])
    assert status(snap, "rbi:md:7", "2026-12-22") == "in_force"


def test_cited_and_repealed_later_is_unknown_before():
    # something we do not hold may have ended it first
    snap = Snapshot(docs=[parse("n12848")],
                    stubs=[stub("rbi:nt:7", "link", date=date(2010, 1, 1))])
    snap.edges = [constructed_edge("REPEALS", "rbi:nt:12848", "rbi:nt:7", date(2025, 5, 8))]
    assert status(snap, "rbi:nt:7", "2025-05-07") == "unknown"
    assert status(snap, "rbi:nt:7", "2025-05-08") == "repealed"
    # the repealing document says it was in force until then
    snap.edges = [dataclasses.replace(snap.edges[0], deemed_until=date(2025, 5, 8))]
    assert status(snap, "rbi:nt:7", "2025-05-07") == "in_force"


# ---- one RBI page, two ids


def pair(md_title="Master Direction - Monitoring of Frauds in NBFCs, 2016",
         nt_title="Monitoring of Frauds in NBFCs, 2016 (Updated as on May 2, 2018)"):
    return Snapshot(
        docs=[parse("n12848")],
        stubs=[stub("rbi:md:50", "link", title=md_title, date=date(2016, 9, 29)),
               stub("rbi:nt:50", "wd_dor", title=nt_title, date=date(2016, 9, 28))],
        edges=[constructed_edge("REPEALS", "rbi:nt:12848", "rbi:md:50", date(2024, 7, 15)),
               constructed_edge("WITHDRAWN_BY", "rbi:nt:12848", "rbi:nt:50", date(2025, 11, 28))])


def test_two_ids_of_one_page_agree_on_every_date():
    snap = pair()
    g = Graph(snap)
    for day in ("2016-09-27", "2016-09-28", "2016-09-29", "2024-07-15", "2025-11-28"):
        a, b = (g.status_on(n, date.fromisoformat(day)) for n in ("rbi:md:50", "rbi:nt:50"))
        assert a == b, day
    assert status(snap, "rbi:nt:50", "2025-01-01") == "repealed"
    assert g.resolve("rbi:md:50") == "rbi:md:50"  # both ids stay
    assert page_pairs(g) == [{"md": "rbi:md:50", "nt": "rbi:nt:50", "joined": True,
                              "disagree_on": None}]


def test_two_unlike_pages_with_one_number_are_not_joined_but_reported():
    g = Graph(pair(md_title="Rural Co-operative Banks - Interest on Deposits"))
    assert page_pairs(g) == [{"md": "rbi:md:50", "nt": "rbi:nt:50", "joined": False,
                              "disagree_on": "2016-09-28"}]


def test_a_held_page_gives_both_ids_its_start():
    snap = pair()
    held = dataclasses.replace(parse("n12848"), doc_id="rbi:nt:50", paragraphs=[],
                               title="Monitoring of Frauds in NBFCs, 2016",
                               issued=date(2016, 9, 29))
    snap.docs.append(held)
    assert status(snap, "rbi:md:50", "2016-09-28") == "not_yet_effective"
    assert status(snap, "rbi:nt:50", "2016-09-29") == "in_force"
