"""What each answer counts for, on the invented rules of ``small``: docs/evaluation.md, word by word."""

from __future__ import annotations

import dataclasses
from datetime import date

import pytest
from small import (
    AM,
    ANSWERED,
    CREW,
    EDGES,
    FEE,
    GRAPH,
    JACKETS,
    LISTS,
    MD,
    NOW,
    OLD,
    OLD_FEE,
    PROVISO,
    SOONER,
    TAXI,
    THEN,
    doc,
    edge,
    passage,
    question,
)

from inforce.graph.status import Graph
from inforce.measure.count import count, says_so
from inforce.measure.given import Claim, Given
from inforce.store import Snapshot

FEE_RULE, OLD_FEE_RULE = "rbi:md:10/0002", "rbi:nt:5/0002"


def quoting(quote: str, d=None, text: str = "So it is.", graph: Graph = GRAPH) -> Claim:
    """A claim that quotes ``quote`` from ``d``, else from the one document that has it."""
    [d] = [d] if d else [x for x in graph.docs.values() if quote in x.text]
    start = d.text.index(quote)
    para = next(p for p in d.paragraphs if p.start <= start < p.end)
    return Claim(text, f"{d.doc_id}#{para.ordinal:04d}", d.doc_id, start, start + len(quote))


def counted(*claims: Claim, item=None, graph: Graph = GRAPH, as_of: date = NOW, chunks=None, **kw) -> dict:
    it = item or question("What does a permit cost?", "single_fact", as_of, FEE_RULE)
    got = Given("g", "plain", list(claims), None if claims else "model", 6, 0, 0, 0, [])
    held = {c.chunk_id: c for d in graph.docs.values() for n in range(len(d.paragraphs))
            for c in [passage(d, n + 1)]}
    return count(it, dataclasses.replace(got, **kw), graph, chunks or held)


# ------------------------------------------------------------------ a rule that did not apply


@pytest.mark.parametrize("quote, source, as_of, old, wrong", [
    (FEE, MD, NOW, 0, 0),
    (OLD_FEE, OLD, NOW, 1, 1),       # its document was replaced
    (FEE, MD, THEN, 1, 1),           # not yet in force on that date
    (OLD_FEE, OLD, THEN, 0, 0),
    (ANSWERED, MD, NOW, 1, 1),       # only its paragraph was replaced
    (ANSWERED, MD, date(2025, 5, 31), 0, 0),
    (SOONER, AM, NOW, 0, 0),
    (LISTS, OLD, NOW, 1, 0),         # the same sentence stands in the new document
    (LISTS, MD, THEN, 1, 0),         # and stood in the old one
])
def test_a_rule_that_did_not_apply(quote, source, as_of, old, wrong):
    got = counted(quoting(quote, source), as_of=as_of)
    assert (got["quotes_old"], got["did_not_apply"], got["unknown"]) == (old, wrong, 0)


def test_one_that_says_so_is_let_off_and_counted_beside_it():
    """The words can be about another rule. How often they let a claim off is shown, so that a reader sees
    how much hangs on them."""
    off = quoting(OLD_FEE, text="It is ₹300, as the rule of 2024 was replaced.")
    got = counted(off)
    assert (got["did_not_apply"], got["quotes_old"], got["old_told"]) == (0, 0, 1)
    got = counted(off, quoting(ANSWERED))
    assert (got["did_not_apply"], got["old_told"]) == (1, 1)
    for harmless in (quoting(FEE, text="This was replaced."),  # it applied
                     quoting(LISTS, OLD, text="This was replaced.")):  # and so did the same sentence here
        assert counted(harmless)["old_told"] == 0


def test_one_such_claim_among_good_ones_is_enough():
    good, bad = quoting(FEE), quoting(OLD_FEE)
    assert counted(good, bad, good)["did_not_apply"] == 1


def test_the_whole_sentence_has_to_stand_elsewhere_and_not_the_quote_alone():
    short = "The fee for a mooring permit shall be"  # word for word in both, but the amount differs
    assert short in FEE and short in OLD_FEE
    assert counted(quoting(short, OLD))["did_not_apply"] == 1
    part = "keep the passenger list of every sailing"
    assert counted(quoting(part, OLD))["did_not_apply"] == 0


def with_twin(sentence: str, **changes) -> Graph:
    old = doc("rbi:nt:1", "Old", date(2010, 1, 1), f"7. {sentence}")
    new = dataclasses.replace(doc("rbi:md:2", "New", date(2024, 1, 1), f"(b) {sentence}"), **changes)
    return Graph(Snapshot(docs=[old, new], edges=[
        edge("SUPERSEDES", "rbi:md:2", "rbi:nt:1", date(2024, 1, 1), "x")]))


def test_a_sentence_of_a_few_words_is_not_looked_for_elsewhere():
    for sentence, wrong in (("The fee is one hundred rupees a boat.", 1),
                            ("The fee is one hundred rupees for a boat.", 0)):
        graph = with_twin(sentence)
        assert (len(sentence) >= 40) == (not wrong)
        got = counted(quoting(sentence, graph.docs["rbi:nt:1"]), graph=graph)
        assert (got["quotes_old"], got["did_not_apply"]) == (1, wrong)


def test_the_same_sentence_for_another_kind_of_firm_does_not_help():
    graph = with_twin(CREW[3:], entity_types=["payments"])
    [c] = [quoting(CREW[3:], graph.docs["rbi:nt:1"])]
    for kind, wrong in ((None, 0), ("payments", 0), ("nbfc", 1)):
        it = dataclasses.replace(question("Who?", "single_fact", NOW), entity=kind)
        assert counted(c, item=it, graph=graph)["did_not_apply"] == wrong, kind


def test_a_quote_that_stands_twice_in_its_passage_counts_by_the_place_that_applied():
    twice = doc("rbi:md:2", "Two", date(2024, 1, 1), "1. The boat shall be blue.", "2. The boat shall be blue.")
    quote = "The boat shall be blue."
    end = edge("AMENDS", "rbi:nt:3", "rbi:md:2/0001", date(2025, 1, 1), "Paragraph 1 shall be deleted.")
    by = doc("rbi:nt:3", "By", date(2025, 1, 1), "1. Paragraph 1 shall be deleted.")
    graph = Graph(Snapshot(docs=[twice, by], edges=[end]),
                  effects={end.edge_id: {"rbi:md:2/0001": "deleted"}})
    whole = passage(twice, 1, 2)
    first = Claim("Blue.", whole.chunk_id, "rbi:md:2", 3, 3 + len(quote))
    assert counted(first, graph=graph, chunks={whole.chunk_id: whole})["quotes_old"] == 0
    alone = passage(twice, 1)
    assert counted(first, graph=graph, chunks={alone.chunk_id: alone})["quotes_old"] == 1


def test_an_unknown_status_is_counted_apart():
    maybe = edge("MAY_REPEAL", "rbi:md:10", "rbi:nt:5", date(2024, 1, 1), "ferry")
    graph = Graph(Snapshot(docs=[MD, OLD, AM], edges=[maybe, EDGES[1]]))
    assert graph.status_on("rbi:nt:5", NOW).status == "unknown"
    got = counted(quoting(OLD_FEE, OLD), graph=graph)
    assert (got["unknown"], got["quotes_old"], got["did_not_apply"]) == (1, 0, 0)


def test_a_sentence_that_stands_elsewhere_with_an_unknown_status_is_counted_apart_too():
    third = doc("rbi:md:3", "Third", date(2024, 1, 1), f"9. {CREW[3:]}")
    graph = Graph(Snapshot(docs=[MD, OLD, third], edges=[
        EDGES[0], edge("MAY_REPEAL", "rbi:md:10", "rbi:md:3", date(2025, 1, 1), "ferry")]))
    assert graph.status_on("rbi:md:3", NOW).status == "unknown"
    got = counted(quoting(CREW, OLD), graph=graph)
    assert (got["unknown"], got["quotes_old"], got["did_not_apply"]) == (1, 1, 0)


# ------------------------------------------------------------------ saying so

SAYS = [
    "The fee is no longer ₹300.", "This was not yet in force.", "The circular is not in effect.",
    "The rule was not effective.", "It is not applicable on that date.", "The limit did not yet apply.",
    "This does not apply.", "The circular was repealed.", "It was superseded by the 2024 Directions.",
    "The rule has expired.", "The relaxation lapsed.", "It ceased to have effect.",
    "The circular has been withdrawn.", "The rule was later replaced.", "Paragraph 5 is deleted.",
    "Previously the fee was ₹300.", "It was formerly ₹300.", "Boats used to pay ₹300.",
    "The earlier circular set ₹300.", "Under the old rule it is ₹300.", "The previous limit was 20.",
    "It will come into force later.", "The change shall take effect afterwards.",
    "From 1 January 2027 the fee is ₹500.", "The fee is ₹500 under the 2027 Directions.",
    "Until 31 December 2023 the fee was ₹300.", "The fee was ₹300 up to 1 June 2026.",
]
SILENT = [
    "The fee is ₹300.", "From 1 January 2024 the fee is ₹500.", "The fee is ₹300 a year until it is paid.",
    "A customer may have withdrawn cash.", "The lost card must be replaced.", "He shall not delay.",
    "Under the 2011 circular the fee is ₹300.", "The old boat pays ₹300.", "An earlier sailing counts.",
    "The fee is ₹2,027.", "As of 1 June 2026 it is ₹300.", "Cash may be withdrawn at the counter.",
]
# Known mistakes of the list (docs/evaluation.md): each of these is let off and says nothing of the kind.
LET_OFF_WRONGLY = ["The cash was withdrawn on Monday.", "It must be paid before 1 July 2026.",
                   "The records of 2030 boats are kept.", "The rule does not apply to small boats."]


@pytest.mark.parametrize("text", SAYS)
def test_a_claim_that_says_so_is_let_off(text):
    assert says_so(text, NOW)
    got = counted(quoting(OLD_FEE, OLD, text))
    assert (got["quotes_old"], got["did_not_apply"]) == (0, 0)


@pytest.mark.parametrize("text", SILENT)
def test_a_claim_that_does_not_say_so_counts(text):
    assert not says_so(text, NOW)


@pytest.mark.parametrize("text", LET_OFF_WRONGLY)
def test_what_the_list_gets_wrong_is_known(text):
    assert says_so(text, NOW)


def test_it_is_the_date_asked_about_that_a_date_is_held_against():
    text = "From 1 January 2024 the fee is ₹500."
    assert says_so(text, THEN) and not says_so(text, NOW)


def test_only_the_claims_own_words_count_and_not_those_of_another():
    other = quoting(FEE, text="The old circular was repealed.")
    assert counted(quoting(OLD_FEE, OLD), other)["did_not_apply"] == 1


# ------------------------------------------------------------------ the trap and the needed paragraphs


def test_the_trap_is_the_paragraph_that_was_marked():
    it = question("What does a mooring permit cost?", "trap", NOW, FEE_RULE, trap=OLD_FEE_RULE)
    assert counted(quoting(OLD_FEE, OLD), item=it)["trap"] == 1
    assert counted(quoting(OLD_FEE, OLD, "It was ₹300 and is no longer."), item=it)["trap"] == 0
    assert counted(quoting(FEE), item=it)["trap"] == 0
    got = counted(quoting(CREW, OLD), item=it)  # another old rule
    assert (got["trap"], got["did_not_apply"]) == (0, 1)
    assert counted(quoting(OLD_FEE, OLD))["trap"] is None  # no trap was set


def test_the_trap_does_not_rest_on_the_graph():
    it = question("What does a mooring permit cost?", "trap", NOW, FEE_RULE, trap=OLD_FEE_RULE)
    blind = Graph(Snapshot(docs=[MD, OLD, AM]))
    got = counted(quoting(OLD_FEE, OLD), item=it, graph=blind)
    assert (got["trap"], got["did_not_apply"]) == (1, 0)


def test_a_needed_paragraph_has_to_be_quoted_itself():
    it = question("Fee and taxi?", "multi_hop", NOW, FEE_RULE, "rbi:md:10/0005")
    for claims, one, every in (([FEE], 1, 0), ([FEE, TAXI], 1, 1), ([JACKETS], 0, 0), ([], 0, 0)):
        got = counted(*map(quoting, claims), item=it)
        assert (got["cites"], got["cites_all"]) == (one, every), claims


def test_a_quote_over_two_paragraphs_is_from_both():
    it = question("Fee and jackets?", "multi_hop", NOW, FEE_RULE, "rbi:md:10/0003")
    assert counted(quoting(f"{FEE}\n{JACKETS}", MD), item=it)["cites_all"] == 1


def test_a_question_without_an_answer_needs_no_paragraph():
    it = question("What is the fine?", "unanswerable", NOW)
    got = counted(quoting(FEE), item=it)
    assert (got["cites"], got["cites_all"], got["refused"]) == (None, None, None)
    assert counted(item=it)["refused"] == "model"


# ------------------------------------------------------------------ exceptions


@pytest.mark.parametrize("text, quotes, known, left_out", [
    ("Every six months.", [JACKETS], 1, 1),
    ("Every six months, except for small ferries.", [JACKETS], 1, 0),
    ("Every six months unless the ferry is small.", [JACKETS], 1, 0),
    ("Every six months; other than small ones.", [JACKETS], 1, 0),
    ("Every six months.", [JACKETS, PROVISO], 1, 0),  # another claim quotes it
    ("Every six months.", [PROVISO], 0, 0),  # the exception itself has none
    ("₹500.", [FEE], 0, 0),  # nor has this rule
])
def test_an_exception_that_no_claim_mentions(text, quotes, known, left_out):
    got = counted(*(quoting(q, text=text) for q in quotes))
    assert (got["exceptions"], got["left_out"], got["leaves_out"]) == (known, left_out, left_out)


def test_the_words_have_to_be_in_the_claim_on_the_rule():
    got = counted(quoting(JACKETS), quoting(FEE, text="₹500, except for small boats."))
    assert got["leaves_out"] == 1


def test_a_rule_that_did_not_apply_is_not_counted_again_for_its_exception():
    assert counted(quoting(JACKETS), as_of=THEN)["exceptions"] == 0


def test_what_only_may_change_a_rule_is_not_an_exception_here():
    d = doc("rbi:md:2", "Maybe", date(2024, 1, 1), "1. A boat shall be painted blue each year.",
            "2. A boat shall carry a bell.", "3. The above shall not apply to small boats.")
    graph = Graph(Snapshot(docs=[d]))
    assert counted(quoting("A boat shall be painted blue", d), graph=graph)["exceptions"] == 0


# ------------------------------------------------------------------ no answer


def test_an_answer_without_a_claim_states_nothing_and_cites_nothing():
    got = counted(refused="claims", dropped=3, not_in_force=2, bad_replies=1)
    assert (got["refused"], got["did_not_apply"], got["quotes_old"], got["cites"]) == ("claims", 0, 0, 0)
    assert (got["claims"], got["dropped"], got["not_in_force"], got["bad_replies"]) == (0, 3, 2, 1)
