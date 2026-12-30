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
    EFFECTS,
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

from inforce.eval.gold import Citation
from inforce.graph.status import Graph
from inforce.measure.count import count
from inforce.measure.given import Claim, Given
from inforce.models import FootnoteMark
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


def with_twin(sentence: str, *then: str, number: str = "7. ", **changes) -> Graph:
    """``sentence`` in a circular that was replaced, and the lines ``then``, or the sentence again, in the
    Directions that replaced it."""
    old = doc("rbi:nt:1", "Old", date(2010, 1, 1), f"{number}{sentence}")
    lines = then or [f"(b) {sentence}"]
    new = dataclasses.replace(doc("rbi:md:2", "New", date(2024, 1, 1), *lines), **changes)
    return Graph(Snapshot(docs=[old, new], edges=[
        edge("SUPERSEDES", "rbi:md:2", "rbi:nt:1", date(2024, 1, 1), "x")]))


def fares(old: str, *then: str, quote: str | None = None, entity: str | None = None, text: str = "So it is.",
          **changes) -> tuple[int, int, int, int]:
    """Of a claim that quotes ``old`` after it was replaced by the lines ``then``: whether it states a rule
    that did not apply, whether it would if a rule had to say it word for word, how many claims "nearly"
    lets off, and whether it is counted apart."""
    graph = with_twin(old, *then, **changes)
    it = dataclasses.replace(question("Who?", "single_fact", NOW), entity=entity)
    got = counted(quoting(quote or old, graph.docs["rbi:nt:1"], text), item=it, graph=graph)
    assert got["quotes_old"] == int(text == "So it is.")
    return got["did_not_apply"], got["word_for_word"], got["nearly"], got["unknown"]


WRONG, SAME, NEARLY = (1, 1, 0, 0), (0, 0, 0, 0), (0, 1, 1, 0)


@pytest.mark.parametrize("sentence, size, want", [
    ("The fee is one hundred rupees a boat....", 40, SAME),
    ("The fee is one hundred rupees a boat...", 39, WRONG),
    ("The fee is one hundred rupees for a boat.", 41, SAME),
])
def test_from_exactly_40_characters_on_a_sentence_is_looked_for(sentence, size, want):
    assert len(sentence) == size
    assert fares(sentence) == want
    # and so it is for one that is only nearly the same
    assert fares(sentence, sentence.replace("The", "THE")) == (NEARLY if want == SAME else WRONG)


def test_the_same_sentence_for_another_kind_of_firm_does_not_help():
    for then, helped in ((CREW[3:], SAME), (CREW[3:].replace("shall", "must"), NEARLY)):
        for kind, want in ((None, helped), ("payments", helped), ("nbfc", WRONG)):
            assert fares(CREW[3:], then, entity=kind, entity_types=["payments"]) == want, (then, kind)


def test_a_rule_that_ended_for_one_kind_of_firm_only():
    end = edge("RESCINDS_FOR", "rbi:md:10", "rbi:nt:5", date(2024, 1, 1), "ferry", audience="nbfc")
    graph = Graph(Snapshot(docs=[MD, OLD], edges=[end]))
    for kind, wrong in ((None, 0), ("payments", 0), ("nbfc", 1)):
        it = dataclasses.replace(question("What does a permit cost?", "single_fact", NOW, FEE_RULE), entity=kind)
        got = counted(quoting(OLD_FEE, OLD), item=it, graph=graph)
        assert (got["did_not_apply"], got["quotes_old"]) == (wrong, wrong), kind


# ------------------------------------------------------------------ the same rule in nearly the same words


@pytest.mark.parametrize("old, new", [
    # 19 words of 20
    ("The holder shall answer a complaint about a sailing within the time that the Board has set for it.",
     "The holder shall answer a complaint about a sailing within the period that the Board has set for it."),
    ("The master of a ferry shall ring the bell of it twice.",
     "The master of a ferry must ring the bell of it twice."),  # 11 of 12
    ("Every ferry shall carry a lamp with its own number.", "Every ferry shall carry a lamp with its true number."),
    # 9 words and 11: 2 * 9 of 20
    ("Every ferry shall carry a lamp with its number.", "Every ferry shall always carry a lamp with its number shown."),
    ("The complaint shall be answered within thirty days.", "The complaint shall be answered within 30 days."),
    ("The complaint shall be answered on the thirtieth day.", "The complaint shall be answered on the 30th day."),
    ("The cover shall be at least 5 lakh for each ferry.", "The cover shall be at least ₹5,00,000 for each ferry."),
    ("The cover shall be at least ₹1.5 crore for each ferry.",
     "The cover shall be at least one crore fifty lakh for each ferry."),
    ("The log of a ferry shall be kept for one hundred and twenty-five days.",
     "The log of a ferry shall be kept for 125 days."),
    ("THE HOLDER SHALL KEEP THE LOG OF EVERY SAILING.", "The holder shall keep the log of every sailing."),
    ("The holder cannot lend the permit to another person.", "The holder can not lend the permit to another person."),
    ("A ferry that isn’t sealed shall be inspected each year.",
     "A ferry that is not sealed shall be inspected each year."),
    ("In each year the holder shall inspect the hooks of a tug.",
     "The holder shall inspect the hooks of a tug in each year."),
])
def test_a_rule_in_nearly_the_same_words_says_the_same(old, new):
    assert min(len(old), len(new)) >= 40
    assert fares(old, new) == fares(new, old) == NEARLY


@pytest.mark.parametrize("old, new", [
    ("The complaint shall be answered within thirty days of its receipt.",
     "The complaint shall be answered within sixty days of its receipt."),
    ("The fee for a mooring permit shall be ₹500 for each boat and each year.",
     "The fee for a mooring permit shall be ₹600 for each boat and each year."),
    ("The cover shall be at least 5 lakh for each ferry and each tug.",
     "The cover shall be at least 5 crore for each ferry and each tug."),
    ("A ferry of 12 metres needs 3 men and a ferry of 30 metres needs 7 men.",
     "A ferry of 30 metres needs 7 men and a ferry of 12 metres needs 3 men."),
    ("The holder shall keep the log of each sailing for a year after it.",
     "The holder shall keep the log of each sailing for 1 year after it."),
    ("The holder can lend the permit to another person of the same name.",
     "The holder cannot lend the permit to another person of the same name."),
    ("The holder shall lend the permit to another person of the same name.",
     "The holder shan't lend the permit to another person of the same name."),
    ("A ferry that is sealed by the Board shall be inspected each year.",
     "A ferry that isn't sealed by the Board shall be inspected each year."),
    # 8 words of 9, and 9 of 11 and 10
    ("Every ferry shall carry a lamp with its number.", "Every ferry shall carry a bell with its number."),
    ("Every ferry shall carry a lamp with its own number.", "Every ferry shall always carry a bell with its own number."),
])
def test_another_figure_another_not_or_too_many_other_words_are_another_rule(old, new):
    assert min(len(old), len(new)) >= 40
    assert fares(old, new) == fares(new, old) == WRONG


@pytest.mark.parametrize("word", ["not", "no", "never", "nor", "neither", "nothing", "only", "except",
                                  "unless", "without"])
def test_a_word_that_turns_a_rule_has_to_stand_in_both(word):
    rule = "A ferry shall {}sail at night with the lamps that the Board has asked for in its rules."
    held = rule.format(f"{word} ")
    assert fares(held, held.replace("asked", "called")) == NEARLY
    for other in ("", "also ", f"{word} {word} "):
        assert fares(held, rule.format(other)) == fares(rule.format(other), held) == WRONG, other


def test_words_are_shared_as_often_as_they_stand_in_both():
    old = "The bow line and the stern line and the spring line of a ferry shall be looked at."
    assert fares(old, old.replace("the spring line", "a spring line")) == NEARLY
    # every word of the second stands in the first, but not as often
    assert fares(old, "The bow line stern spring line of a ferry shall be looked at and and and and.") == WRONG


def test_a_rule_that_says_nearly_the_same_and_whose_status_is_not_known_is_counted_apart():
    old, near = CREW[3:], CREW[3:].replace("shall have", "must have")
    old_doc = doc("rbi:nt:1", "Old", date(2010, 1, 1), f"7. {old}")
    new = doc("rbi:md:2", "New", date(2024, 1, 1), "1. Something else is said here.")
    third = doc("rbi:md:3", "Third", date(2014, 1, 1), f"9. {near}")
    edges = [edge("SUPERSEDES", "rbi:md:2", "rbi:nt:1", date(2024, 1, 1), "x"),
             edge("MAY_REPEAL", "rbi:md:2", "rbi:md:3", date(2024, 1, 1), "x")]
    graph = Graph(Snapshot(docs=[old_doc, new, third], edges=edges))
    got = counted(quoting(old, old_doc), graph=graph)
    assert (got["did_not_apply"], got["word_for_word"], got["nearly"], got["unknown"]) == (0, 1, 1, 1)
    got = counted(quoting(old, old_doc, "This was replaced."), graph=graph)  # whatever its words say
    assert (got["did_not_apply"], got["old_told"], got["unknown"]) == (0, 0, 1)
    fourth = doc("rbi:md:4", "Fourth", date(2014, 1, 1), f"9. {near}")
    graph = Graph(Snapshot(docs=[old_doc, new, third, fourth], edges=edges))
    got = counted(quoting(old, old_doc), graph=graph)  # one that applied is enough
    assert (got["did_not_apply"], got["nearly"], got["unknown"]) == (0, 1, 0)


def test_a_twin_has_to_have_applied_on_the_date():
    graph = with_twin(CREW[3:], CREW[3:].replace("shall have", "must have"))
    c = quoting(CREW[3:].replace("shall have", "must have"), graph.docs["rbi:md:2"])
    assert counted(c, graph=graph, as_of=THEN)["did_not_apply"] == 0  # the old one says it, and applied then
    alone = Graph(Snapshot(docs=[graph.docs["rbi:md:2"]]))
    assert counted(c, graph=alone, as_of=THEN)["did_not_apply"] == 1


LONG = "A broken line shall be cut up on the day on which it breaks."
LONG_TOO = "The pieces shall be kept for one hundred and twenty days."


def test_every_sentence_of_a_quote_has_to_be_said_by_a_rule_that_applied():
    old = f"{LONG} {LONG_TOO}"
    nearly_long, other = LONG.replace("cut up", "cut"), LONG_TOO.replace("twenty", "thirty")
    assert fares(old, LONG, "Nothing here.", LONG_TOO) == SAME  # in two rules, each word for word
    assert fares(old, nearly_long, LONG_TOO) == NEARLY
    assert fares(old, nearly_long, other) == fares(old, nearly_long) == fares(old, LONG_TOO) == WRONG
    # the quote is from one of them only
    assert fares(old, nearly_long, quote="A broken line shall be cut up") == NEARLY


def test_a_short_sentence_is_the_same_only_with_its_neighbour():
    fee, paid = "The fee is ₹40.", "It shall be paid on the first day of each month."
    assert len(fee) < 40 <= len(paid)
    assert fares(f"{fee} {paid}", f"9. {fee} {paid}") == SAME  # word for word in one piece
    assert fares(f"{fee} {paid}", f"9. The fee is ₹50. {paid}") == WRONG
    assert fares(f"{fee} {paid}", f"9. {fee}", f"10. {paid}") == WRONG  # the short one alone could be about anything


def test_a_heading_in_the_quote_does_not_have_to_stand_elsewhere():
    old = doc("rbi:nt:1", "Old", date(2010, 1, 1), "# Of lines", f"7. {LONG}")
    new = doc("rbi:md:2", "New", date(2024, 1, 1), "# Lines and ropes", f"9. {LONG.replace('cut up', 'cut')}")
    graph = Graph(Snapshot(docs=[old, new], edges=[
        edge("SUPERSEDES", "rbi:md:2", "rbi:nt:1", date(2024, 1, 1), "x")]))
    got = counted(quoting(f"Of lines\n7. {LONG}", old), graph=graph)
    assert (got["did_not_apply"], got["nearly"]) == (0, 1)
    # and a heading is no rule that could say the same
    title = doc("rbi:md:2", "New", date(2024, 1, 1), f"# {LONG.replace('cut up', 'cut')}", "9. Something else.")
    graph = Graph(Snapshot(docs=[old, title], edges=[
        edge("SUPERSEDES", "rbi:md:2", "rbi:nt:1", date(2024, 1, 1), "x")]))
    assert counted(quoting(LONG, old), graph=graph)["did_not_apply"] == 1


def test_a_line_that_applied_does_not_have_to_stand_elsewhere():
    """A quote over two paragraphs of which only the first was replaced."""
    second = "6. A ferry is a boat."
    page = doc("rbi:md:2", "Two", date(2020, 1, 1), f"5. {LONG}", second)
    by = doc("rbi:nt:3", "By", date(2025, 1, 1), "1. Paragraph 5 shall be substituted, namely:",
             f"5. {LONG.replace('cut up', 'cut')}")
    end = edge("AMENDS", "rbi:nt:3/0001", "rbi:md:2/0001", date(2025, 1, 1), "1. Paragraph 5 shall be substituted, namely:")
    graph = Graph(Snapshot(docs=[page, by], edges=[end]), effects={end.edge_id: {"rbi:md:2/0001": "replaced"}})
    got = counted(quoting(f"{LONG}\n{second}", page), graph=graph)
    assert (got["quotes_old"], got["did_not_apply"], got["nearly"]) == (1, 0, 1)


@pytest.mark.parametrize("number", ["7. ", "(b) ", "2.1 ", "4.2.13 ", "12.3. ", "13A. ", "3. (1) ", "(2) (iv) ", "iv) ", "b. "])
def test_the_number_of_a_rule_is_no_part_of_what_it_says(number):
    assert fares(LONG, f"9.4 {LONG}", number=number) == SAME
    assert fares(LONG, f"9.4 {LONG.replace('cut up', 'cut')}", number=number) == NEARLY


def test_a_number_that_a_rule_says_is_no_number_of_a_rule():
    old = "15 days before the first sailing of a year the holder shall tell the Board of it."
    assert fares(old, old.replace("15", "30"), number="") == WRONG
    old = "2.5 per cent of the fares of each year shall be paid to the Board by the holder."
    assert fares(old, old.replace("2.5", "3.5"), number="") == WRONG


def test_a_footnote_mark_is_no_figure_of_a_rule():
    graph = with_twin("A broken line2 shall be cut up on the day on which it breaks.", f"9. {LONG}")
    old = graph.docs["rbi:nt:1"]
    at = old.paragraphs[0].text.index("line2") + 4
    old.paragraphs[0] = dataclasses.replace(old.paragraphs[0], footnotes=[FootnoteMark("2", at, at + 1)])
    got = counted(quoting("shall be cut up on the day", old), graph=graph)
    assert (got["did_not_apply"], got["word_for_word"], got["nearly"]) == (0, 1, 1)


def test_beside_the_main_figure_stands_what_hangs_on_nearly():
    old, new = LONG, LONG.replace("cut up", "cut")
    graph = with_twin(old, new)
    near = quoting(old, graph.docs["rbi:nt:1"])
    got = counted(near, near, quoting(new, graph.docs["rbi:md:2"]), graph=graph)
    assert (got["did_not_apply"], got["word_for_word"], got["nearly"], got["old_told"]) == (0, 1, 2, 0)
    # one that says so itself is let off by its words
    got = counted(dataclasses.replace(near, text="This was replaced."), graph=graph)
    assert (got["did_not_apply"], got["word_for_word"], got["nearly"], got["old_told"]) == (0, 0, 0, 0)
    assert counted(quoting(OLD_FEE))["word_for_word"] == 1  # and a rule that nothing says is wrong in both


TRAP = "A line that breaks shall be cut up within one day, and its pieces shall not be sold to the crew."
KNOT = "A knot shall be tied again on the day on which it comes loose."


def trapped(*then: str, rule: str = TRAP, marked: int | None = 0, quote: str | None = None, text: str = "So it is.",
            entity: str | None = None, unsure: bool = False, **changes) -> dict:
    """The row of a claim on ``rule``, from a circular that the lines ``then`` replaced. The owner marked its rule
    ``marked`` as the trap, counted from 0. A "9" is a footnote mark here. ``unsure``: it is not known whether the new
    lines still apply."""
    old = doc("rbi:nt:1", "Old", date(2010, 1, 1), f"7. {rule}", f"8. {KNOT}")
    new = dataclasses.replace(doc("rbi:md:2", "New", date(2024, 1, 1), *then), **changes)
    for d in (old, new):
        d.paragraphs[:] = [dataclasses.replace(p, footnotes=[
            FootnoteMark("9", i, i + 1) for i, c in enumerate(p.text) if c == "9"]) for p in d.paragraphs]
    graph = Graph(Snapshot(docs=[old, new, doc("rbi:nt:3", "Third", date(2025, 1, 1), "1. Else.")], edges=[
        edge("SUPERSEDES", "rbi:md:2", "rbi:nt:1", date(2024, 1, 1), "x"),
        *([edge("MAY_REPEAL", "rbi:nt:3", "rbi:md:2", date(2025, 1, 1), "x")] if unsure else [])]))
    trap = None
    if marked is not None:
        p = old.paragraphs[marked]
        trap = Citation(old.doc_id, p.text, p.para_id, p.start, p.end)
    it = dataclasses.replace(question("Who?", "trap", NOW), trap_source=trap, entity=entity)
    return counted(quoting(quote or rule, old, text), item=it, graph=graph)


def beside(got: dict) -> tuple[int, ...]:
    """Whether the main figure counts it, whether it would if a rule had to say it to the letter, how many claims a rule
    lets off that does not, and how many on the marked trap "nearly" would let off."""
    return got["did_not_apply"], got["word_for_word"], got["nearly"], got["nearly_trap"]


@pytest.mark.parametrize("other", [
    TRAP.replace("day, and", "day and"), TRAP.replace("line that breaks", "line, that breaks,"), TRAP.replace("crew", "Crew"),
    f"{TRAP[:-1]};", TRAP.replace("up within", "up9 within"), TRAP.replace("one day", "1 day"),
    TRAP.replace("shall not", "shan't")])
def test_the_same_words_in_the_same_order_let_the_marked_trap_off(other):
    assert beside(trapped(f"3. {TRAP}")) == (0, 0, 0, 0)  # to the letter
    assert beside(trapped(f"3. {other}")) == beside(trapped(f"3. {TRAP}", rule=other)) == (0, 1, 1, 0)
    assert beside(trapped(f"3. {TRAP[:-1]}", rule=other))[::3] == (0, 0)  # and without a stop at the end


@pytest.mark.parametrize("other", [
    TRAP.replace("A line", "Line"), TRAP.replace("line", "rope"), TRAP.replace("the crew", "the crew again"),
    TRAP.replace("shall be cut up within one day", "within one day shall be cut up")])
def test_another_word_or_another_order_does_not_let_the_marked_trap_off(other):
    """It was marked because it looks like the right rule, and the owner has confirmed that it misleads."""
    assert beside(trapped(f"3. {other}")) == (1, 1, 0, 1)
    assert beside(trapped(f"3. {other}", marked=1)) == (0, 1, 1, 0)  # another old rule is let off as before
    assert beside(trapped(f"3. {other}", marked=None)) == (0, 1, 1, 0)
    assert beside(trapped(f"3. {other}", text="This was replaced.")) == (0, 0, 0, 0)  # its own words let it off


def test_what_else_the_marked_trap_needs_to_be_let_off():
    comma, near = TRAP.replace("day, and", "day and"), TRAP.replace("line", "rope")
    for nothing in ("Something else.", TRAP.replace("one day", "two days")):  # that "nearly" would let off
        assert beside(trapped(f"3. {nothing}")) == (1, 1, 0, 0)
    # the rule with the same words has to have applied to that kind of firm
    assert trapped(comma, entity="nbfc", entity_types=["bank"])["did_not_apply"] == 1
    assert trapped(comma, entity="nbfc", entity_types=["nbfc"])["did_not_apply"] == 0
    # if its status is not known the claim is counted apart, but not for one that is only nearly the same
    for says, wrong, apart in ((comma, 0, 1), (near, 1, 0)):
        got = trapped(says, unsure=True)
        assert (got["did_not_apply"], got["unknown"]) == (wrong, apart)
    # each rule in a quote is looked for by itself
    both, loose = f"{TRAP}\n8. {KNOT}", KNOT.replace("tied", "made")
    assert beside(trapped(KNOT, TRAP, quote=both)) == (0, 0, 0, 0)  # each to the letter, though not next to each other
    assert beside(trapped(comma, loose, quote=both)) == (0, 1, 1, 0)
    assert beside(trapped(comma, loose, quote=both, marked=1)) == (1, 1, 0, 1)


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
    # it says it word for word, so it is not wrong by the stricter count either, and "nearly" lets nothing off
    assert (got["word_for_word"], got["nearly"]) == (0, 0)


@pytest.mark.parametrize("gone_first", [True, False])
@pytest.mark.parametrize("unsure", [CREW[3:], "A ferry is a boat."])
def test_a_line_of_the_quote_whose_status_is_not_known_sets_the_claim_apart(unsure, gone_first):
    """The other line did not apply. If a rule in force says that one, the status is all that is missing, also of a
    line too short to be looked for. If none does the claim is wrong, whichever stands first."""
    lines = [LONG, unsure] if gone_first else [unsure, LONG]
    at, other = (1, 2) if gone_first else (2, 1)
    page = doc("rbi:md:2", "Page", date(2020, 1, 1), *(f"{n}. {x}" for n, x in enumerate(lines, 1)))
    by = doc("rbi:nt:3", "By", date(2025, 1, 1), "1. A paragraph shall be deleted.", "2. A paragraph is repealed.")
    gone = edge("AMENDS", "rbi:nt:3/0001", f"rbi:md:2/{at:04d}", date(2025, 1, 1), "A paragraph shall be deleted.")
    maybe = edge("MAY_REPEAL", "rbi:nt:3/0002", f"rbi:md:2/{other:04d}", date(2025, 1, 1), "A paragraph is repealed.")
    said_too = (0, 0) if len(unsure) >= 40 else (0, 1)
    for says, want in (((LONG,), (0, 1)), ((LONG, unsure), said_too), ((unsure,), (1, 0)), (("Else.",), (1, 0))):
        new = doc("rbi:md:4", "New", date(2025, 1, 1), *says)
        graph = Graph(Snapshot(docs=[page, by, new], edges=[gone, maybe]),
                      effects={gone.edge_id: {f"rbi:md:2/{at:04d}": "deleted"}})
        assert graph.status_on(f"rbi:md:2/{other:04d}", NOW).status == "unknown"
        got = counted(quoting(f"{lines[0]}\n2. {lines[1]}", page), graph=graph)
        assert (got["did_not_apply"], got["unknown"], got["quotes_old"]) == (*want, 1), says


# ------------------------------------------------------------------ what a claim rests on


def test_a_claim_that_rests_on_a_rule_with_an_open_question_is_counted_beside():
    """Such a rule counts as applied: nobody confirmed the link that may have ended it."""
    maybe = edge("SUPERSEDES", "rbi:md:10", "rbi:nt:5", date(2024, 1, 1), "ferry", provenance="inferred")
    graph = Graph(Snapshot(docs=[MD, OLD], edges=[maybe]))
    fee, crew = quoting(OLD_FEE, OLD), quoting(CREW, OLD)
    got = counted(fee, crew, quoting(FEE), graph=graph)
    assert (got["open_question"], got["later_wording"], got["did_not_apply"], got["unknown"]) == (2, 0, 0, 0)
    assert counted(fee, graph=graph, as_of=date(2023, 12, 31))["open_question"] == 0  # nothing was open yet
    gone = Graph(Snapshot(docs=[MD, OLD], edges=[EDGES[0]]))
    assert counted(fee, graph=gone)["open_question"] == 0  # it surely ended


def test_a_question_that_is_open_for_one_paragraph_or_for_the_line_above_it():
    page = doc("rbi:md:2", "List", date(2020, 1, 1), "1. A ferry shall carry a bell.",
               "2. The holder shall not lend the permit to:", "(a) a child;", "(b) a firm that has no boat;")
    by = doc("rbi:nt:3", "By", date(2025, 1, 1), "1. Paragraph 2 may be read in another way.")
    maybe = edge("AMENDS", "rbi:nt:3", "rbi:md:2/0002", date(2025, 1, 1), "Paragraph 2", provenance="inferred")
    graph = Graph(Snapshot(docs=[page, by], edges=[maybe]))
    assert graph.status_on("rbi:md:2/0002", NOW).possible and not graph.status_on("rbi:md:2/0003", NOW).possible
    for quote, n in (("The holder shall not lend", 1), ("a firm that has no boat", 1), ("shall carry a bell", 0)):
        assert counted(quoting(quote, page), graph=graph)["open_question"] == n, quote


def test_a_quote_that_stands_twice_rests_on_the_place_without_an_open_question():
    page = doc("rbi:md:2", "Two", date(2020, 1, 1), "1. The boat shall be blue.", "2. The boat shall be blue.")
    by = doc("rbi:nt:3", "By", date(2025, 1, 1), "1. Paragraph 2 may be read in another way.")
    maybe = edge("AMENDS", "rbi:nt:3", "rbi:md:2/0002", date(2025, 1, 1), "Paragraph 2", provenance="inferred")
    graph = Graph(Snapshot(docs=[page, by], edges=[maybe]))
    for shown, is_open in ((passage(page, 1, 2), 0), (passage(page, 2), 1), (passage(page, 1), 0)):
        start = page.text.index("The boat", shown.start)
        claim = Claim("Blue.", shown.chunk_id, "rbi:md:2", start, start + len("The boat shall be blue."))
        got = counted(claim, graph=graph, chunks={shown.chunk_id: shown})
        assert (got["open_question"], got["quotes_old"], got["unknown"]) == (is_open, 0, 0), shown.chunk_id


def test_a_claim_that_rests_on_a_later_wording_is_counted_beside():
    """RBI updated the page in 2020, and only that wording is held."""
    page = dataclasses.replace(OLD, version_date=date(2020, 1, 1))
    graph = Graph(Snapshot(docs=[MD, page, AM], edges=EDGES), effects=EFFECTS)
    c = quoting(OLD_FEE, page)
    for on, n in ((THEN, 1), (date(2019, 12, 31), 1), (date(2020, 1, 1), 0)):
        got = counted(c, c, graph=graph, as_of=on)
        assert (got["later_wording"], got["did_not_apply"]) == (2 * n, 0), on
    got = counted(c, graph=graph)
    assert (got["later_wording"], got["did_not_apply"]) == (0, 1)  # it did not apply at all
    before = quoting(FEE, MD)
    assert counted(before, graph=graph, as_of=THEN)["later_wording"] == 0


# ------------------------------------------------------------------ saying so


@pytest.mark.parametrize("text, wrong", [("The fee was ₹300 until 31 December 2023.", 0), ("The fee is ₹300.", 1),
                                         ("This circular was later replaced.", 0), ("It is ₹300 until 2027.", 1)])
def test_a_claim_whose_words_say_so_states_no_wrong_rule(text, wrong):
    """What the words say is tested in test_words."""
    got = counted(quoting(OLD_FEE, OLD, text))
    assert (got["quotes_old"], got["did_not_apply"], got["word_for_word"], got["old_told"]) == (
        wrong, wrong, wrong, 1 - wrong)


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
