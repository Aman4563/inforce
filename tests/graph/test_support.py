"""A document quote must name what the edge points at and say how the two are related."""

from __future__ import annotations

import dataclasses

from graph_fixtures import DL, build, by, carried_forward

from inforce.graph.clauses import repeal_clauses
from inforce.graph.edges import make_edge
from inforce.graph.verify import Verifier
from inforce.models import Evidence
from inforce.store import Snapshot

PSL_2020 = "rbi:ref:FIDD.CO.PLAN.BC.5/04.09.01/2020-21"
PSL = "rbi:md:12799"


def reasons(e, snap):
    return Verifier(snap).verify(e).reasons


def with_quote(e, quote):
    return dataclasses.replace(e, evidence=dataclasses.replace(e.evidence, quote=quote))


def test_supersedes_quote_names_its_target_after_the_verb():
    snap, edges = build("md12799")
    (sup,) = by(edges, type="SUPERSEDES", extractor="supersedes_clause")
    assert reasons(sup, snap) == []
    # the verb without the name, the name without the verb, and another document's name
    text = sup.evidence.quote
    verb = text[: text.index("supersede") + len("supersede")]
    name = text[text.index("Reserve Bank of India (Priority") :]
    assert f"the quote does not name dst {PSL_2020}" in reasons(with_quote(sup, verb), snap)
    assert "the quote does not say src supersedes anything" in reasons(
        with_quote(sup, name), snap)
    elsewhere = dataclasses.replace(sup, dst=DL)
    assert f"the quote does not name dst {DL}" in reasons(elsewhere, snap)


def test_consolidates_quote_is_a_row_of_the_consolidated_list():
    snap, edges = build("md12799")
    rows = by(edges, type="CONSOLIDATES")
    assert rows and all(reasons(e, snap) == [] for e in rows)
    first, second = rows[:2]
    assert f"the quote does not name dst {second.dst}" in reasons(
        dataclasses.replace(first, dst=second.dst), snap)
    # the same circular named elsewhere in the document is not said to be consolidated
    (sup,) = by(edges, type="SUPERSEDES", extractor="supersedes_clause")
    assert "the quote does not say dst is consolidated" in reasons(
        dataclasses.replace(sup, type="CONSOLIDATES"), snap)


def test_withdrawn_by_quote_names_the_withdrawn_document():
    # n13778 names a circular in a sentence that withdraws nothing, and md12616 withdraws
    # nothing by name; the notice's own rule is tested in test_verify
    snap, edges = build("n13778")
    (rep,) = by(edges, type="REPEALS")
    assert "the quote does not say anything is withdrawn" in reasons(
        dataclasses.replace(rep, type="WITHDRAWN_BY"), snap)
    doc = snap.doc("rbi:nt:13778")
    p = next(p for p in doc.paragraphs if p.kind == "text")
    says = dataclasses.replace(p, text="The earlier circulars are withdrawn.", links=[])
    changed = Snapshot(
        docs=[dataclasses.replace(doc, paragraphs=[says if q is p else q
                                                   for q in doc.paragraphs])],
        stubs=snap.stubs, lists=snap.lists)
    e = dataclasses.replace(rep, type="WITHDRAWN_BY", evidence=Evidence(doc.doc_id, says.text))
    assert reasons(e, changed) == [f"the quote does not name dst {rep.dst}"]


def test_a_repeal_names_its_target_before_the_verb():
    # md12965 para 69 ends "... stand repealed, as communicated vide <notice 13170>": the
    # notice announced the repeal and was not repealed
    snap, _ = build("md12965", "n13170")
    clause = next(c for c in repeal_clauses(snap) if c.doc_id == "rbi:md:12965")
    e = make_edge("REPEALS", "rbi:md:12965", "rbi:nt:13170",
                  effective=snap.doc("rbi:md:12965").issued,
                  observed=snap.doc("rbi:md:12965").issued, provenance="explicit",
                  evidence=Evidence("rbi:md:12965", clause.quote), extractor="test")
    para = snap.para(clause.para_id)
    assert any(ln.target == "rbi:nt:13170" for ln in para.links)
    assert "the quote does not name dst rbi:nt:13170" in reasons(e, snap)


def test_amends_quote_says_it_amends_the_parent():
    snap, edges = build("n13755", "md12951")
    (whole,) = by(edges, type="AMENDS", dst="rbi:md:12951")
    assert reasons(whole, snap) == []
    assert f"dst {DL} is neither named by the quote nor the document src amends" in reasons(
        dataclasses.replace(whole, dst=DL), snap)
    # "Explanation: Ticket size ..." says nothing is amended
    doc = snap.doc("rbi:nt:13755")
    plain = next(p.text for p in doc.paragraphs if p.text.startswith("Explanation: Ticket"))
    assert reasons(with_quote(whole, plain), snap) == [
        "the quote does not say anything is amended"]


def test_the_word_repealed_alone_backs_nothing():
    snap, _ = build("md12957", "md12965")
    e = carried_forward(snap, "proposed")
    assert reasons(e, snap) == []
    bare = with_quote(e, "repealed")
    assert reasons(bare, snap) == [
        ("an inferred edge's quote must include the clause's subject (\"credit facilities for "
        'Non-Banking Financial Companies")')]
    for type in ("REPEALS", "SUPERSEDES", "CONSOLIDATES", "WITHDRAWN_BY"):
        explicit = dataclasses.replace(bare, type=type, src="rbi:md:12957",
                                       provenance="explicit")
        assert f"the quote does not name dst {DL}" in reasons(explicit, snap), type


def test_an_inferred_edge_comes_from_a_repeal_clause():
    # a paragraph that says "repealed" about something else is not a clause that repeals
    # the existing Directions on a subject
    snap, _ = build("md12957", "md12965", "n13170")
    e = carried_forward(snap, "proposed")
    notice = snap.doc("rbi:nt:13170")
    p = next(p for p in notice.paragraphs if "hereby repealed" in p.text)
    other = dataclasses.replace(e, src=p.para_id, effective=notice.effective or notice.issued,
                                evidence=Evidence(notice.doc_id, p.text))
    assert reasons(other, snap) == [
        (f"an inferred edge's src must be a repeal clause (\"the existing Directions ... "
        f"relating to <subject> ... stand repealed\"); {p.para_id} is not one")]
