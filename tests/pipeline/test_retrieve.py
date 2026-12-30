"""From a question to ranked, dated passages, on the small committed snapshot."""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12951

from __future__ import annotations

import dataclasses
import json
from datetime import date

import numpy as np
import pytest
from pipeline_fixtures import SHARED, constructed_edge, graph, index, snapshot

from inforce import browser_config
from inforce.graph.status import Graph
from inforce.models import Evidence
from inforce.pipeline import retrieve as retrieve_module
from inforce.pipeline.retrieve import (
    FULL_CONFIG,
    LI_DEPTH,
    Query,
    RetrievalConfig,
    _Search,
    browser_retrieval_config,
    retrieve,
    rrf,
    web_retrieval_config,
)

NOW = date(2026, 12, 21)
LATER = date(2027, 4, 1)
TICKET = "minimum ticket size for securitisation notes"
# the amendment to come answers this one best of all
CHANGE = "which paragraphs on securitisation notes are substituted from April 2027"
APPS = "What must a digital lending app disclose to borrowers?"
CFG = browser_retrieval_config(browser_config.load())


def ask(text: str, as_of: date = NOW, entity=None, *, cfg=CFG, idx=None, g=None, thresholds=None):
    return retrieve(Query(text, as_of, entity), cfg, idx or index(), g or graph(),
                    thresholds or {})


def docs(hits) -> list[str]:
    return [h.doc_id for h in hits]


def one(hits, doc_id: str):
    (hit,) = [h for h in hits if h.doc_id == doc_id]
    return hit


def chunk(chunk_id: str):
    (c,) = [c for c in index().chunks if c.chunk_id == chunk_id]
    return c


# ------------------------------------------------------------------ configurations


def test_configurations():
    assert CFG == RetrievalConfig(
        bm25=True, dense=True, fusion=True, late_interaction=False, rerank_depth=30,
        variant="breadcrumb", graph=True, bm25_k=50, dense_k=50, rrf_k=60, li_k=20, final_k=8,
        eval_k=10, superseded_k=3)
    late = dataclasses.replace(browser_config.load(), late_interaction="browser-1bit")
    assert browser_retrieval_config(late).late_interaction
    assert FULL_CONFIG.bm25 and FULL_CONFIG.dense and FULL_CONFIG.fusion and FULL_CONFIG.graph
    assert FULL_CONFIG.late_interaction
    assert (FULL_CONFIG.li_k, FULL_CONFIG.rerank_depth, FULL_CONFIG.final_k) == (20, 20, 8)


@pytest.mark.parametrize("change", [
    {"bm25": False, "dense": False}, {"fusion": False}, {"bm25": False}])
def test_a_configuration_that_makes_no_sense_is_refused(change):
    with pytest.raises(ValueError, match="fusion"):
        ask(TICKET, cfg=dataclasses.replace(CFG, **change))


def test_the_index_must_be_of_the_variant_asked_for():
    with pytest.raises(ValueError, match="breadcrumb index.*text"):
        ask(TICKET, cfg=dataclasses.replace(CFG, variant="text"))


# ------------------------------------------------------------------ fusion


CASES = json.loads((SHARED / "pipeline_cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES["rrf"], ids=[c["name"] for c in CASES["rrf"]])
def test_rrf_cases(case):
    got = rrf(case["rankings"], case["k"])
    assert [i for i, _ in got] == case["order"]
    assert [[i, s] for i, s in got] == case["expected"]


def test_rrf_adds_one_over_k_plus_rank():
    assert rrf([[7, 3], [3]], 60) == [(3, 1 / 62 + 1 / 61), (7, 1 / 61)]


@pytest.mark.parametrize("on", ["bm25", "dense"])
def test_one_ranking_alone_keeps_its_own_order(on):
    cfg = dataclasses.replace(CFG, **{"bm25": False, "dense": False, on: True},
                              fusion=False, rerank_depth=None, graph=False)
    res = ask(CHANGE, cfg=cfg)
    assert res.ranked[0] == "rbi:nt:13755#0001"
    scores = [h.score for h in res.in_force]
    assert scores == sorted(scores, reverse=True)
    assert scores[0] > 0.1  # the ranking's own score, not 1/61


# ------------------------------------------------------------------ who and when


def test_entity_filter():
    everyone = docs(ask(TICKET).in_force)
    assert {"rbi:md:12951", "rbi:md:12938"} <= set(everyone)
    # 12951 is for NBFCs only; 12938 and 12799 name no kind of firm, so they stay
    payments = ask(TICKET, entity="payments")
    kept = {*docs(payments.in_force), *docs(payments.upcoming), *docs(payments.superseded)}
    assert "rbi:md:12938" in kept
    assert kept.isdisjoint({"rbi:md:12951", "rbi:md:12957", "rbi:nt:13755", "rbi:nt:12848"})
    assert docs(ask(TICKET, entity="nbfc").in_force) == everyone


def with_edges(*edges) -> Graph:
    return Graph(dataclasses.replace(snapshot(), edges=[*snapshot().edges, *edges]))


def test_a_status_is_the_one_for_the_kind_of_firm_asked_about():
    gone = dataclasses.replace(
        constructed_edge("RESCINDS_FOR", "rbi:nt:13170", "rbi:md:12951", date(2026, 12, 1)),
        audience="nbfc")
    g = with_edges(gone)
    res = ask(TICKET, entity="nbfc", g=g)
    assert "rbi:md:12951" not in docs(res.in_force)
    assert one(res.superseded, "rbi:md:12951").status.status == "repealed"
    hit = one(ask(TICKET, g=g).in_force, "rbi:md:12951")  # no kind named: noted only
    assert (hit.status.status, hit.status.notes) == ("in_force", ["rescinded for nbfc"])


def test_status_buckets_by_date():
    res = ask(TICKET)
    assert "rbi:md:12951" in docs(res.in_force)
    assert "rbi:nt:13755" in docs(res.upcoming)
    assert all(h.status.status == "in_force" for h in res.in_force)
    assert all(h.status.status == "not_yet_effective" for h in res.upcoming)
    assert not [a for h in res.in_force for a in h.attached if a.kind == "amended_by"]

    res = ask(TICKET, LATER)
    assert "rbi:nt:13755" in docs(res.in_force)
    assert not res.upcoming
    hit = one(res.in_force, "rbi:md:12951")
    assert "rbi:md:12951/0010" in chunk(hit.chunk_id).para_ids  # para 26
    amended = [a for a in hit.attached if a.kind == "amended_by"]
    assert {a.doc_id for a in amended} == {"rbi:nt:13755"}
    para26 = next(a for a in amended if a.edge_id == "50117bdba575fcdc")
    assert "Para 26 shall be substituted" in chunk(para26.chunk_id).text
    # the edge into the document as a whole (27A is inserted) names none of the paragraphs shown
    assert "5febb15657e13de0" not in [a.edge_id for a in amended]


def test_superseded_hit_replaced_by():
    res = ask(APPS)
    hit = res.superseded[0]
    assert hit.doc_id == "rbi:nt:12848"
    assert hit.status.status == "withdrawn"  # its real status, not "superseded"
    (link,) = hit.attached
    assert (link.kind, link.doc_id) == ("replaced_by", "rbi:md:12957")
    assert chunk(link.chunk_id).doc_id == "rbi:md:12957"
    # the edge is test data: without it nothing is known to replace the page
    snap = snapshot()
    g = Graph(dataclasses.replace(snap, edges=[e for e in snap.edges if e.review == "none"]))
    alone = ask(APPS, g=g).superseded
    assert docs(alone)[0] == "rbi:nt:12848" and not any(h.attached for h in alone)


def test_only_what_has_replaced_a_document_by_the_date_is_named():
    later = constructed_edge("SUPERSEDES", "rbi:md:12799", "rbi:nt:12848", date(2027, 6, 1))
    g = with_edges(later)

    def replaced(on: date) -> list[str]:
        hit = ask(APPS, on, g=g).superseded[0]
        assert hit.doc_id == "rbi:nt:12848"
        return [a.doc_id for a in hit.attached if a.kind == "replaced_by"]

    assert replaced(date(2027, 5, 31)) == ["rbi:md:12957"]
    assert replaced(date(2027, 6, 1)) == ["rbi:md:12799", "rbi:md:12957"]


def test_superseded_keeps_the_best_three():
    before_any = ask(APPS, date(2020, 1, 1))
    assert not before_any.in_force and before_any.upcoming
    g = Graph(dataclasses.replace(snapshot(), edges=[
        constructed_edge("WITHDRAWN_BY", "rbi:nt:13170", d.doc_id, date(2026, 12, 20))
        for d in snapshot().docs if d.doc_id != "rbi:nt:13170"]))
    res = ask(APPS, g=g)
    assert len(res.superseded) == 3
    scores = [h.score for h in res.superseded]
    assert scores == sorted(scores, reverse=True) and scores[0] <= 2 / 61  # fused scores


def test_an_unknown_rule_keeps_its_real_status():
    """It sits beside the superseded ones, but it may be live, so it must say so."""
    doubt = constructed_edge("MAY_REPEAL", "rbi:nt:13755", "rbi:md:12951", date(2026, 12, 1))
    g = Graph(dataclasses.replace(snapshot(), edges=[*snapshot().edges, doubt]))
    res = ask(TICKET, g=g)
    assert "rbi:md:12951" not in docs(res.in_force)
    hit = one(res.superseded, "rbi:md:12951")
    assert hit.status.status == "unknown"
    assert hit.status.by == [doubt.edge_id]
    assert hit.status.notes == [
        "a repeal is stated in part, with an exception or from a later date; read the passage"]
    row = next(h for h in res.to_dict()["superseded"] if h["doc_id"] == "rbi:md:12951")
    assert row["status"]["status"] == "unknown" and row["status"]["notes"]


# ------------------------------------------------------------------ paragraphs that changed


DAY_BEFORE = date(2027, 3, 31)
HAIRCUT = "formula for adjustment of the haircut for different holding periods"
WHOLE = "rbi:md:12938#0002"  # the end of para 19's table, and para 48


def clause(quote: str, dst: str, on: date = LATER):
    """An amendment of one paragraph, as if 13755 held this clause."""
    e = constructed_edge("AMENDS", "rbi:nt:13755", dst, on)
    return dataclasses.replace(e, evidence=dataclasses.replace(e.evidence, quote=quote))


DELETED = clause("(4) Paragraph 48 shall be deleted.", "rbi:md:12938/0019")
REPLACED = clause("(5) Paragraph 19 shall be substituted by the following:", "rbi:md:12938/0004")


def shown(res) -> dict[str, list[str]]:
    return {n: [h.chunk_id for h in getattr(res, n)] for n in ("in_force", "upcoming", "superseded")}


@pytest.mark.parametrize("edges", [(DELETED, REPLACED), (REPLACED, DELETED)])
def test_a_passage_of_dead_paragraphs_only_is_not_in_force(edges):
    g = with_edges(*edges)
    res = ask(HAIRCUT, LATER, g=g)
    assert WHOLE not in res.ranked and WHOLE not in shown(res)["in_force"]
    (hit,) = [h for h in res.superseded if h.chunk_id == WHOLE]
    assert hit.status.status == "superseded" and hit.status.since == LATER
    assert hit.status.by in ([DELETED.edge_id], [REPLACED.edge_id])
    links = [(a.kind, a.doc_id, a.edge_id) for a in hit.attached]
    assert set(links) == {("amended_by", "rbi:nt:13755", e.edge_id) for e in (DELETED, REPLACED)}
    told = {p.para_id: (p.status, p.change, p.by, p.effective) for p in hit.paragraphs}
    assert told["rbi:md:12938/0019"] == ("superseded", "deleted", "rbi:nt:13755", LATER)
    assert told["rbi:md:12938/0016"] == ("superseded", "replaced", "rbi:nt:13755", LATER)
    assert "rbi:md:12938/0023" not in told  # a note on a past change
    # the rest of the document stays
    assert "rbi:md:12938#0001" in res.ranked


def test_the_day_before_only_a_note_is_added():
    g = with_edges(DELETED, REPLACED)
    res, plain = ask(HAIRCUT, DAY_BEFORE, g=g), ask(HAIRCUT, DAY_BEFORE)
    assert res.ranked == plain.ranked and shown(res) == shown(plain)
    assert res.ranked[0] == WHOLE
    top, same = res.in_force[0], plain.in_force[0]
    assert dataclasses.replace(top, paragraphs=[]) == same and same.paragraphs == []
    told = {p.para_id: (p.status, p.change, p.by, p.effective) for p in top.paragraphs}
    assert told["rbi:md:12938/0019"] == ("in_force", "deleted", "rbi:nt:13755", LATER)


def test_with_one_live_paragraph_the_passage_stays():
    res = ask(HAIRCUT, LATER, g=with_edges(DELETED))
    hit = next(h for h in res.in_force if h.chunk_id == WHOLE)
    assert hit.status.status == "in_force"
    dead = {p.para_id for p in hit.paragraphs}
    assert dead == {f"rbi:md:12938/00{n}" for n in (19, 20, 21, 22)}  # 48 and its formula
    if hit.highlight is not None:
        text = chunk(WHOLE).text
        assert hit.highlight[0] >= text.index("1 Inserted") or (
            hit.highlight[1] <= text.index("48. Formula"))


def test_a_mixed_passage_names_the_replaced_paragraphs_and_points_at_none_of_them():
    before = one(ask(TICKET, DAY_BEFORE).in_force, "rbi:md:12951")
    hit = one(ask(TICKET, LATER).in_force, "rbi:md:12951")
    assert hit.status.status == "in_force"
    assert [(p.para_id, p.status, p.change, p.by, p.effective) for p in hit.paragraphs] == [
        (f"rbi:md:12951/00{n}", "superseded", "replaced", "rbi:nt:13755", LATER)
        for n in (10, 11, 12)]  # para 26, its Explanation, para 27
    text = chunk(hit.chunk_id).text
    a, b = before.highlight
    assert text[a:b].startswith("The minimum ticket size")
    if hit.highlight is not None:
        a, b = hit.highlight
        dead = (text.index("26. The minimum"), text.index("1 Substituted with effect"))
        assert b <= dead[0] or a >= dead[1]


def test_a_heading_with_no_rule_left_under_it_is_not_pointed_at():
    question = "issuance and listing"
    text = chunk("rbi:md:12951#0001").text

    def marked(on: date) -> str:
        a, b = one(ask(question, on).in_force, "rbi:md:12951").highlight or (0, 0)
        return text[a:b]

    assert marked(DAY_BEFORE) == "Issuance and Listing"
    assert "Issuance and Listing" not in marked(LATER)  # over paras 26 and 27 only


def test_a_paragraph_amended_in_part_stays_and_says_so():
    part = clause("(4) Paragraph 48(2) shall be inserted as below:", "rbi:md:12938/0019")
    g = with_edges(part, REPLACED)
    res, plain = ask(HAIRCUT, LATER, g=g), ask(HAIRCUT, LATER)
    hit = next(h for h in res.in_force if h.chunk_id == WHOLE)
    same = next(h for h in plain.in_force if h.chunk_id == WHOLE)
    assert res.ranked == plain.ranked and hit.highlight == same.highlight
    (mark,) = [p for p in hit.paragraphs if p.edge_id == part.edge_id]
    assert (mark.para_id, mark.status, mark.change, mark.by, mark.effective) == (
        "rbi:md:12938/0019", "in_force", "amended", "rbi:nt:13755", LATER)
    assert part.edge_id in [a.edge_id for a in hit.attached if a.kind == "amended_by"]


def test_an_amendment_withdrawn_before_its_date_ends_no_paragraph():
    gone = constructed_edge("WITHDRAWN_BY", "rbi:nt:13170", "rbi:nt:13755", date(2027, 2, 1))
    res = ask(HAIRCUT, LATER, g=with_edges(DELETED, REPLACED, gone))
    hit = next(h for h in res.in_force if h.chunk_id == WHOLE)
    assert (hit.status.status, hit.paragraphs) == ("in_force", [])


def test_a_paragraph_whose_amendment_was_withdrawn_later_is_unclear():
    gone = constructed_edge("WITHDRAWN_BY", "rbi:nt:13170", "rbi:nt:13755", date(2027, 9, 1))
    g = with_edges(DELETED, REPLACED, gone)

    def whole(on: date):
        res = ask(HAIRCUT, on, g=g)
        assert WHOLE not in res.ranked
        return next(h for h in res.superseded if h.chunk_id == WHOLE)

    assert whole(date(2027, 8, 31)).status.status == "superseded"
    hit = whole(date(2027, 9, 1))
    assert (hit.status.status, hit.status.since) == ("unknown", None)
    assert "withdrawn or replaced from 2027-09-01" in hit.status.notes[-1]
    assert {p.status for p in hit.paragraphs} == {"unknown"}
    for p in (DELETED.dst, REPLACED.dst):  # the calculator, asked directly, says the same
        assert g.status_on(p, date(2027, 8, 31)).status == "superseded"
        assert g.status_on(p, date(2027, 9, 1)).status == "unknown"
    # a part changed: the passage stays, and says it is not clear
    part = clause("(4) Paragraph 48(2) shall be inserted as below:", "rbi:md:12938/0019")
    res = ask(HAIRCUT, date(2027, 9, 1), g=with_edges(part, gone))
    hit = next(h for h in res.in_force if h.chunk_id == WHOLE)
    assert [(p.status, p.change) for p in hit.paragraphs] == [("unknown", "amended")]


def test_a_pinned_document_shows_a_passage_that_is_in_force():
    text = f"RBI/DOR/2025-26/366 {HAIRCUT}"
    assert ask(text, DAY_BEFORE, g=with_edges(DELETED, REPLACED)).ranked[0] == WHOLE
    res = ask(text, LATER, g=with_edges(DELETED, REPLACED))
    assert res.ranked[0] == "rbi:md:12938#0001"
    assert WHOLE not in res.ranked


def test_with_the_graph_off_a_dead_passage_is_listed_and_says_what_it_is():
    res = ask(HAIRCUT, LATER, g=with_edges(DELETED, REPLACED),
              cfg=dataclasses.replace(CFG, graph=False))
    assert res.ranked[0] == WHOLE
    assert res.in_force[0].status.status == "superseded" and res.in_force[0].paragraphs


def unread_amendment(quote="Part D of the Chapter VI shall be deleted."):
    return dataclasses.replace(
        constructed_edge("AMENDS", "rbi:nt:13755", "rbi:md:12938", LATER),
        evidence=Evidence("rbi:nt:13755", quote))


@pytest.mark.parametrize(("as_of", "in_effect", "note"), [
    (DAY_BEFORE, False,
     "upcoming: to be amended by rbi:nt:13755 from 2027-04-01; paragraphs not identified"),
    (LATER, True, "amended by rbi:nt:13755 from 2027-04-01; paragraphs not identified"),
])
def test_every_hit_warns_of_an_amendment_whose_paragraphs_are_not_known(as_of, in_effect, note):
    e = unread_amendment()
    res, plain = ask(HAIRCUT, as_of, g=with_edges(e)), ask(HAIRCUT, as_of)
    assert res.ranked == plain.ranked  # a warning moves nothing
    hits = res.in_force + res.upcoming + res.superseded
    assert "rbi:md:12938" in docs(hits)
    for h in hits:
        told = [(a.by, a.effective, a.in_effect, a.edge_id, a.note) for a in h.amendments]
        assert told == ([("rbi:nt:13755", LATER, in_effect, e.edge_id, note)]
                        if h.doc_id == "rbi:md:12938" else [])
    json.dumps(res.to_dict())


def test_no_warning_for_new_text_only():
    e = unread_amendment("Paragraph 27A shall be inserted as below")
    res = ask(HAIRCUT, LATER, g=with_edges(e))
    assert all(h.amendments == [] for h in res.in_force + res.upcoming + res.superseded)


def test_what_the_wording_should_have_warns_only_if_its_endnotes_leave_it_out():
    """The endnotes of 12938 name the amendments its text has, and 13755 is none of them."""
    e = dataclasses.replace(unread_amendment(), effective=date(2026, 3, 10))
    (hit,) = [h for h in ask(HAIRCUT, LATER, g=with_edges(e)).in_force if h.doc_id == e.dst]
    assert [(a["why"], a["by"]) for a in hit.to_dict()["amendments"]] == [
        ("wording", "rbi:nt:13755")]


def test_the_paragraphs_are_plain_json():
    row = next(h for h in ask(TICKET, LATER).to_dict()["in_force"]
               if h["doc_id"] == "rbi:md:12951")
    assert row["paragraphs"][0] == {
        "para_id": "rbi:md:12951/0010", "status": "superseded", "change": "replaced",
        "by": "rbi:nt:13755", "effective": "2027-04-01", "edge_id": "50117bdba575fcdc"}
    assert row["attached"][0]["status"]["status"] == "in_force"


def test_a_link_says_the_status_of_what_it_points_at():
    to_doc = constructed_edge("REFERS_TO", "rbi:md:12951/0006", "rbi:nt:12848", None)
    top = ask(TICKET, g=with_edges(to_doc)).in_force[0]
    (link,) = [a for a in top.attached if a.kind == "refers_to"]
    assert (link.doc_id, link.status.status) == ("rbi:nt:12848", "withdrawn")
    # a paragraph's own status, where that is what is named
    to_para = constructed_edge("REFERS_TO", "rbi:nt:13755/0009", "rbi:md:12951/0011", None)
    g = with_edges(to_para)
    for on, status in ((DAY_BEFORE, "in_force"), (LATER, "superseded")):
        res = ask("RBI/2026-27/306 dematerialised form", on, g=g)
        top = next(h for h in (*res.upcoming, *res.in_force) if h.doc_id == "rbi:nt:13755")
        (link,) = [a for a in top.attached if a.kind == "refers_to"]
        assert (link.doc_id, link.status.status) == ("rbi:md:12951", status)
    for a in ask(APPS).superseded[0].attached:
        assert (a.kind, a.status.status) == ("replaced_by", "in_force")


# ------------------------------------------------------------------ references


@pytest.mark.parametrize("ref", ["DOR.STR.REC.258/21.04.177/2026-27", "rbi/2026-2027/306"])
def test_ref_lookup_variants(ref):
    res = ask(ref)
    assert res.route == "lookup"
    assert res.ref_matches == ["rbi:nt:13755"]
    assert res.upcoming[0].doc_id == "rbi:nt:13755"
    assert res.ranked_upcoming[0].startswith("rbi:nt:13755#")
    assert not any(c.startswith("rbi:nt:13755#") for c in res.ranked)  # not in force yet
    both = [*res.ranked, *res.ranked_upcoming]
    assert len(both) == len(set(both))


def test_a_pinned_document_comes_first_whatever_the_reranker_says():
    res = ask(f"RBI/DOR/2025-26/366 {TICKET}")  # 12938, on capital for primary dealers
    assert res.ref_matches == ["rbi:md:12938"]
    assert res.ranked[0].startswith("rbi:md:12938#")
    assert res.in_force[0].doc_id == "rbi:md:12938"
    assert "rbi:md:12951" in docs(res.in_force)


def test_a_pinned_document_shows_its_best_passage():
    ref = "RBI/DOR/2025-26/366"
    assert ask(f"{ref} haircut for different holding periods").ranked[0] == "rbi:md:12938#0002"
    assert ask(f"{ref} computation of general market risk").ranked[0] == "rbi:md:12938#0001"
    assert ask(ref).ranked[0] == "rbi:md:12938#0001"  # nothing else asked: its first
    ref, coming = "RBI/DOR/2025-26/347", more_to_come()  # the same where it is not in force yet
    notes = ask(f"{ref} footnotes inserted vide amendment directions with effect from", g=coming)
    assert notes.ranked_upcoming[0] == "rbi:md:12957#0002"
    assert ask(ref, g=coming).ranked_upcoming[0] == "rbi:md:12957#0001"


def test_without_keywords_a_pinned_passage_is_chosen_by_the_rest_of_the_question():
    """The vector of the whole question is near one passage, and that of the rest near another."""
    ids = [c.chunk_id for c in index().chunks]
    first, second = ids.index("rbi:md:12938#0001"), ids.index("rbi:md:12938#0002")
    ref, rest = "RBI/DOR/2025-26/366", "haircut for different holding periods"

    @dataclasses.dataclass
    class Told:
        at_rest: int
        at_whole: int
        role = index().embedder.role

        def embed_query(self, text):
            at = self.at_rest if text == rest else self.at_whole
            v = index().codes[at] * index().scales[at]
            return (v / np.linalg.norm(v)).astype(np.float32)

    for whole, chosen in ((first, second), (second, first)):
        idx = dataclasses.replace(index(), embedder=Told(chosen, whole))
        res = ask(f"{ref} {rest}", cfg=web_retrieval_config(), idx=idx)
        assert res.ranked[0] == ids[chosen]


def test_a_pinned_document_is_kept_for_any_kind_of_firm():
    assert ask("RBI/2026-27/306", entity="payments").upcoming[0].doc_id == "rbi:nt:13755"


def test_a_stub_is_a_hit_with_no_passage():
    res = ask("DOR.MCS.REC.17/01.01.003/2025-26")
    assert res.ref_matches == ["rbi:nt:12835"]
    hit = res.superseded[0]
    assert (hit.doc_id, hit.chunk_id, hit.highlight) == ("rbi:nt:12835", None, None)
    assert hit.status.status == "withdrawn"
    assert None not in res.ranked


def test_a_stub_of_unknown_status_says_so():
    # RBI's withdrawn list gives this circular no date, and was first seen on 2026-12-22
    res = ask("DOS.CO.PPG.SEC.No.8/11.01.005/2024-25")
    hit = res.superseded[0]
    assert (hit.doc_id, hit.status.status) == ("rbi:nt:12711", "unknown")
    assert hit.status.notes
    assert ask("DOS.CO.PPG.SEC.No.8/11.01.005/2024-25", date(2026, 12, 22)
               ).superseded[0].status.status == "withdrawn"


def test_every_reference_named_is_shown():
    refs = ["DOR.MCS.REC.17/01.01.003/2025-26", "DOR.LRG.REC.18/03.10.001/2025-26",
            "DoR.FIN.REC.16/26.03.001/2024-25", "DoR.AUT.REC.81/24.01.001/2022-23"]
    res = ask(" and ".join(refs))
    assert res.ref_matches == ["rbi:nt:12835", "rbi:nt:12836", "rbi:nt:12669", "rbi:nt:12407"]
    assert docs(res.superseded) == res.ref_matches  # four, though three is the usual limit
    earlier = ask(" and ".join(refs), date(2025, 12, 31))
    assert docs(earlier.superseded)[:3] == ["rbi:nt:12835", "rbi:nt:12836", "rbi:nt:12669"]
    assert docs(earlier.in_force)[0] == "rbi:nt:12407"  # withdrawn only from 1 January 2026


def test_a_document_named_twice_is_pinned_once():
    res = ask("RBI/2026-27/306, that is DOR.STR.REC.258/21.04.177/2026-27, and RBI/2026-27/306")
    assert res.ref_matches == ["rbi:nt:13755"]
    assert [c for c in res.ranked_upcoming if c == res.ranked_upcoming[0]] == [
        res.ranked_upcoming[0]]


def test_an_unknown_reference_matches_nothing():
    res = ask("RBI/2019-20/999 ticket size")
    assert res.route == "lookup" and res.ref_matches == []
    assert res.in_force


# ------------------------------------------------------------------ ranking


class Fake:
    """A scorer that likes the passages in the order given by ``key``."""

    role = "reranker"

    def __init__(self, key) -> None:
        self.key, self.asked = key, []

    def score(self, query, texts):
        self.asked.append(list(texts))
        return np.array([self.key(t) for t in texts], dtype=np.float32)

    def rescore(self, query, cand, k):
        self.asked.append(list(cand))
        return [(i, float(i)) for i in sorted(cand, reverse=True)[:k]]


def test_only_the_top_is_reranked():
    plain = ask(TICKET, LATER, cfg=dataclasses.replace(CFG, rerank_depth=None))
    fake = Fake(lambda t: -len(fake.asked[-1]) if t == fake.asked[-1][0] else 0.5)
    idx = dataclasses.replace(index(), reranker=fake)
    res = ask(TICKET, LATER, cfg=dataclasses.replace(CFG, rerank_depth=3), idx=idx)
    (asked,) = fake.asked  # nothing is upcoming by then
    text = dict(zip((c.chunk_id for c in index().chunks), index().reads, strict=True))
    assert asked == [text[c] for c in plain.ranked[:3]]  # with the breadcrumb
    a, b, c = plain.ranked[:3]
    place = [x.chunk_id for x in index().chunks].index
    assert res.ranked[:3] == [*sorted((b, c), key=place), a]  # a tie: the lower index
    assert res.ranked[3:] == plain.ranked[3:]


def test_late_interaction_narrows_each_list():
    fake = Fake(None)
    idx = dataclasses.replace(index(), colbert=fake)
    cfg = dataclasses.replace(CFG, late_interaction=True, li_k=1, rerank_depth=None)
    res = ask(TICKET, cfg=cfg, idx=idx, g=more_to_come())
    now, later = fake.asked
    assert res.trace.spans[3].counts["late_interaction"] == len(now) + len(later)
    assert len(now) > 1 and len(later) > 1
    ids = [c.chunk_id for c in index().chunks]
    assert res.ranked == [ids[max(now)]]
    assert res.ranked_upcoming == [ids[max(later)]]


def test_late_interaction_reads_the_first_fifty(monkeypatch):
    assert LI_DEPTH == 50
    cfg = dataclasses.replace(CFG, late_interaction=True, li_k=2, rerank_depth=None)
    plain = ask(TICKET, cfg=dataclasses.replace(CFG, rerank_depth=None)).ranked
    monkeypatch.setattr(retrieve_module, "LI_DEPTH", 3)
    fake = Fake(None)
    ask(TICKET, cfg=cfg, idx=dataclasses.replace(index(), colbert=fake))
    assert [index().chunks[i].chunk_id for i in fake.asked[0]] == plain[:3]


# ------------------------------------------------------------------ in force and upcoming apart


UPCOMING = {"rbi:nt:13755#0001"}


def test_rules_in_force_and_upcoming_are_ranked_apart():
    res = ask(TICKET)
    assert set(res.ranked_upcoming) == UPCOMING
    assert res.ranked[0] == "rbi:md:12951#0001"  # the rule that applies on the date
    assert not UPCOMING & set(res.ranked)
    assert [h.chunk_id for h in res.in_force] == res.ranked[:8]
    assert [h.chunk_id for h in res.upcoming] == res.ranked_upcoming[:8]
    assert res.to_dict()["ranked_upcoming"] == res.ranked_upcoming


def more_to_come() -> Graph:
    """The graph with two more documents that are not in force yet."""
    snap = snapshot()
    return Graph(dataclasses.replace(snap, docs=[
        dataclasses.replace(d, issued=date(2030, 1, 1), effective=date(2030, 1, 1),
                            version_date=date(2030, 1, 1))
        if d.doc_id in ("rbi:md:12957", "rbi:md:12799") else d for d in snap.docs]))


def test_each_list_has_its_own_cuts():
    """A rule not yet in force never takes the place of one that is, at any cut."""
    cfg = dataclasses.replace(CFG, rerank_depth=2, final_k=3, eval_k=4)
    fake = Fake(lambda t: 1.0)
    idx = dataclasses.replace(index(), reranker=fake)
    res = ask(TICKET, cfg=cfg, idx=idx, g=more_to_come())
    assert [len(x) for x in fake.asked] == [2, 2]
    assert (len(res.ranked), len(res.ranked_upcoming)) == (4, 4)
    assert (len(res.in_force), len(res.upcoming)) == (3, 3)
    assert res.trace.spans[3].counts == {"scored": 2, "scored_upcoming": 2}


def test_late_interaction_needs_its_scorer():
    with pytest.raises(ValueError, match="late_interaction=True"):
        ask(TICKET, cfg=FULL_CONFIG)


def test_graph_off_keeps_superseded_in_ranked():
    off = ask(APPS, cfg=dataclasses.replace(CFG, graph=False))
    assert any(c.startswith("rbi:nt:12848#") for c in off.ranked)
    assert not off.superseded and not off.upcoming
    hit = next(h for h in off.in_force if h.doc_id == "rbi:nt:12848")
    assert hit.status.status == "withdrawn"  # listed with the rest, and still says what it is
    assert not any(h.attached for h in off.in_force)
    on = ask(APPS)
    assert not any(c.startswith("rbi:nt:12848#") for c in on.ranked)
    assert off.ranked_upcoming == []
    for res in (on, off):
        assert len(res.ranked) <= 10 and len(res.in_force) <= 8


def test_ranked_is_the_list_before_the_display_cut():
    res = ask(TICKET, cfg=dataclasses.replace(CFG, final_k=2, eval_k=5))
    assert len(res.ranked) == 5
    assert [h.chunk_id for h in res.in_force] == res.ranked[:2]


# ------------------------------------------------------------------ hops and highlights


def test_the_top_hit_of_each_list_shows_one_document_it_refers_to():
    ref = constructed_edge("REFERS_TO", "rbi:nt:13755/0009", "rbi:md:12957/0012", None)
    other = constructed_edge("REFERS_TO", "rbi:nt:13755/0011", "rbi:nt:12835", None)
    now = constructed_edge("REFERS_TO", "rbi:md:12951/0010", "rbi:nt:13755", None)
    g = Graph(dataclasses.replace(snapshot(), edges=[*snapshot().edges, other, ref, now]))
    res = ask(TICKET, g=g)
    links = [(h.chunk_id, a.doc_id, a.chunk_id, a.edge_id)
             for h in (*res.in_force, *res.upcoming, *res.superseded)
             for a in h.attached if a.kind == "refers_to"]
    # the first reference in the passage, at the passage that holds the paragraph named
    assert links == [
        ("rbi:md:12951#0001", "rbi:nt:13755", "rbi:nt:13755#0001", now.edge_id),
        ("rbi:nt:13755#0001", "rbi:md:12957", "rbi:md:12957#0001", ref.edge_id)]
    alone = Graph(dataclasses.replace(snapshot(), edges=[*snapshot().edges, other]))
    (link,) = [a for a in ask(TICKET, g=alone).upcoming[0].attached if a.kind == "refers_to"]
    assert (link.doc_id, link.chunk_id) == ("rbi:nt:12835", None)  # we hold no text of it


def test_a_link_to_a_whole_document_shows_its_best_passage():
    g = with_edges(constructed_edge("REFERS_TO", "rbi:md:12951/0010", "rbi:md:12938", None))
    for more, best in (("", "rbi:md:12938#0001"),
                       (" and haircut for different holding periods", "rbi:md:12938#0002")):
        top = ask(TICKET + more, g=g).in_force[0]
        assert top.chunk_id == "rbi:md:12951#0001"
        assert [a.chunk_id for a in top.attached if a.kind == "refers_to"] == [best]


def test_a_passage_does_not_refer_to_itself():
    own = constructed_edge("REFERS_TO", "rbi:md:12951/0010", "rbi:md:12951/0012", None)
    assert {"rbi:md:12951/0010", "rbi:md:12951/0012"} <= set(chunk("rbi:md:12951#0001").para_ids)
    top = ask(TICKET, g=with_edges(own)).in_force[0]
    assert top.chunk_id == "rbi:md:12951#0001"
    assert not [a for a in top.attached if a.kind == "refers_to"]
    # the next reference in it is shown instead
    other = constructed_edge("REFERS_TO", "rbi:md:12951/0012", "rbi:nt:13755", None)
    top = ask(TICKET, g=with_edges(own, other)).in_force[0]
    assert [a.edge_id for a in top.attached if a.kind == "refers_to"] == [other.edge_id]


def test_a_passage_holds_its_first_character_and_not_the_one_after_its_last():
    s = _Search(Query(TICKET, NOW), CFG, index(), graph())
    a, b = (chunk(f"rbi:md:12938#000{n}") for n in (1, 2))
    at = {n: index().chunks.index(c) for n, c in ((1, a), (2, b))}
    assert s.chunk_at("rbi:md:12938", a.start) == s.chunk_at("rbi:md:12938", a.end - 1) == at[1]
    assert s.chunk_at("rbi:md:12938", b.start) == s.chunk_at("rbi:md:12938", b.end - 1) == at[2]
    assert s.chunk_at("rbi:md:12938", a.end) == (at[2] if a.end == b.start else None)
    assert s.chunk_at("rbi:md:12938", b.end) is None


def test_every_highlight_is_a_slice_of_the_passage():
    res = ask(TICKET)
    top = one(res.in_force, "rbi:md:12951")
    a, b = top.highlight
    assert chunk(top.chunk_id).text[a:b] == (
        "The minimum ticket size for issuance of securitisation notes shall be ₹1 crore.")
    for h in (*res.in_force, *res.upcoming, *res.superseded):
        if h.highlight is not None:
            a, b = h.highlight
            assert 0 <= a < b <= len(chunk(h.chunk_id).text)


# ------------------------------------------------------------------ scope and trace


def test_out_of_scope_threshold():
    odd = "best recipe for mango pickle"
    assert not ask(odd).out_of_scope  # no threshold: never set
    assert ask(odd, thresholds={"oos": 0.0}).out_of_scope
    assert not ask(TICKET, thresholds={"oos": 0.0}).out_of_scope
    off = dataclasses.replace(CFG, rerank_depth=None)
    assert not ask(odd, cfg=off, thresholds={"oos": 0.0}).out_of_scope  # nothing was scored


def test_out_of_scope_is_strictly_below():
    idx = dataclasses.replace(index(), reranker=Fake(lambda t: 1.0))
    assert not ask(TICKET, idx=idx, thresholds={"oos": 1.0}).out_of_scope
    assert ask(TICKET, idx=idx, thresholds={"oos": 1.5}).out_of_scope


def test_no_other_rule_uses_up_the_search_places_of_those_in_force():
    cfg = dataclasses.replace(CFG, bm25_k=1, dense_k=1, rerank_depth=None)
    res = ask(CHANGE, cfg=cfg)
    assert res.ranked == ["rbi:md:12951#0001"]
    assert res.ranked_upcoming == ["rbi:nt:13755#0001"]
    res = ask(APPS, cfg=cfg)  # the best passages of all are the withdrawn page's
    assert res.ranked[0] == "rbi:md:12957#0001"
    assert docs(res.superseded)[0] == "rbi:nt:12848"
    # each is first in both rankings of its own list
    assert res.superseded[0].score == res.in_force[0].score == 2 / 61
    assert not res.upcoming  # none is among the best of all rules, so none is shown


def test_a_question_answered_only_by_an_upcoming_rule_is_in_scope():
    texts = {i: t for i, t in zip((c.chunk_id for c in index().chunks), index().reads, strict=True)}
    later = {texts[i] for i in UPCOMING}
    idx = dataclasses.replace(index(), reranker=Fake(lambda t: 2.0 if t in later else -2.0))
    assert not ask(TICKET, idx=idx, thresholds={"oos": 0.0}).out_of_scope


def test_trace_spans():
    res = ask(TICKET)
    spans = {s.name: s for s in res.trace.spans}
    assert list(spans) == ["route", "retrieve", "fuse", "rerank", "graph"]
    assert "arctic-embed" in spans["retrieve"].model
    assert "MiniLM" in spans["rerank"].model
    assert spans["rerank"].counts["scored"] > 0
    off = ask(TICKET, cfg=dataclasses.replace(CFG, rerank_depth=None, graph=False))
    assert [s.name for s in off.trace.spans] == list(spans)
    assert off.trace.spans[3].model is None and off.trace.spans[3].counts["scored"] == 0


def test_the_result_is_plain_json():
    res = ask(TICKET, LATER)
    data = json.loads(json.dumps(res.to_dict()))
    assert data["ranked"] == res.ranked
    assert data["in_force"][0]["status"]["since"]
    assert data["in_force"][0]["highlight"] == list(res.in_force[0].highlight)
