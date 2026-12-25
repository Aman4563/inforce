"""The plain system: the same loop and the same quote check as ours, and nothing from the graph.

All pages, questions and replies here are invented."""

from __future__ import annotations

import dataclasses
import json
import re
from datetime import date

import pytest
from small import (
    ANSWERED,
    CHUNKS,
    CREW,
    FEE,
    GRAPH,
    JACKETS,
    NOW,
    OLD_FEE,
    REFUSE,
    SNAP,
    TAXI,
    Model,
    claim,
    doc,
    edge,
    passage,
    reply,
    result,
)

from inforce.browser_config import PROMPT_TOKENS_MAX
from inforce.graph.status import Graph
from inforce.measure.count import says_so
from inforce.measure.plain import PROMPT_PATH, answer_plain
from inforce.pipeline.answer import answer
from inforce.pipeline.prompt import FRAME_TOKENS, has_room, write
from inforce.pipeline.prompt import PROMPT_PATH as OURS
from inforce.pipeline.prompt_tokens import tokens_at_most
from inforce.pipeline.retrieve import Query
from inforce.store import Snapshot

Q = Query("What does a mooring permit cost?", NOW)
FEES, OLDER, TAXIS = "rbi:md:10#0002", "rbi:nt:5#0002", "rbi:md:10#0005"


def items(prompt: str) -> list[dict]:
    """The passages in a prompt."""
    return json.loads(re.search(r"<<<ITEMS \w+>>>\n(.*)\n<<<END", prompt, re.DOTALL)[1])


def both(replies: list[str], *shown: str, q: Query = Q):
    """The answers of the two sides to the same replies on the same passages, with their models."""
    models = Model(*replies), Model(*replies)
    return (answer_plain(q, result(*shown), models[0], CHUNKS, GRAPH),
            answer(q, result(*shown), models[1], CHUNKS, GRAPH), *models)


def kept(got) -> list[tuple]:
    return [(c.text, c.chunk_id, c.quote, c.span, c.doc_id, c.doc_span, c.para_ids) for c in got.claims]


SOUND = claim(FEES, "The fee for a mooring permit shall be ₹500")
FAULTY = {
    "a number changed": claim(FEES, "The fee for a mooring permit shall be ₹800"),
    "the wrong passage": claim(TAXIS, "The fee for a mooring permit shall be ₹500"),
    "a passage not shown": claim("rbi:md:9#0001", "The fee for a mooring permit"),
    "too short": claim(FEES, "₹500"),
    "a figure cut short": claim(FEES, "The fee for a mooring permit shall be ₹50"),
    "a claim too long": claim(FEES, "The fee for a mooring permit", text="x" * 301),
}


@pytest.mark.parametrize("fault", FAULTY)
def test_where_nothing_is_old_both_sides_keep_and_drop_the_same(fault):
    plain, ours, *_ = both([reply(SOUND, FAULTY[fault])], FEES, TAXIS)
    assert kept(plain) == kept(ours) and len(plain.claims) == 1
    assert plain.dropped == ours.dropped == 1
    assert plain.refused is ours.refused is False


@pytest.mark.parametrize("replies, calls", [
    ([REFUSE], 1),
    ([reply(), REFUSE], 2),  # no claim and no refusal: asked again
    (["not JSON", reply(SOUND)], 2),
    ([reply(FAULTY["a number changed"]), reply(SOUND)], 2),
    ([reply(FAULTY["a number changed"]), "not JSON"], 2),  # and never a third time
])
def test_both_sides_are_asked_again_for_the_same_reasons(replies, calls):
    plain, ours, a, b = both(replies, FEES, TAXIS)
    assert len(a.prompts) == len(b.prompts) == calls
    for name in ("refused", "dropped", "retries", "bad_replies", "no_room"):
        assert getattr(plain, name) == getattr(ours, name), name
    if calls == 2:  # told the same of what failed
        failed = [p[p.index("Your last reply could not be used") :] for m in (a, b) for p in m.prompts[1:]]
        assert failed[0] == failed[1]


def test_only_ours_throws_a_claim_away_because_the_rule_did_not_apply():
    old = claim(OLDER, "The fee for a mooring permit shall be ₹300")
    plain, ours, *_ = both([reply(old), reply(old)], OLDER, FEES)
    assert [c.chunk_id for c in plain.claims] == [OLDER]
    assert plain.not_in_force == 0 and plain.retries == 0
    assert ours.refused and ours.not_in_force == 2 and ours.dropped == 0


def test_the_plain_prompt_has_the_title_and_the_date_of_issue_and_nothing_from_the_graph():
    shown = [OLDER, "rbi:md:10#0006", "rbi:md:10#0003"]  # replaced, amended, and with a proviso
    model = Model(REFUSE)
    answer_plain(Q, result(*shown), model, CHUNKS, GRAPH)
    [prompt] = model.prompts
    assert items(prompt) == [
        {"id": OLDER, "title": "Ferry Circular, 2011", "issued": "2011-01-01", "text": OLD_FEE},
        {"id": shown[1], "title": "Ferry Directions, 2024", "issued": "2024-01-01", "text": ANSWERED},
        {"id": shown[2], "title": "Ferry Directions, 2024", "issued": "2024-01-01", "text": JACKETS}]
    assert "rbi:nt:20" not in prompt and "Provided that" not in prompt
    # the same prompt whatever the graph holds
    bare, again = Graph(Snapshot(docs=SNAP.docs)), Model(REFUSE)
    answer_plain(Q, result(*shown), again, CHUNKS, bare)
    assert again.prompts == [prompt]


@pytest.mark.parametrize("opener, given", [("1. An operator shall not:", True), ("1. An operator shall:", False)])
def test_the_line_that_opens_a_list_is_given_as_ours_does_if_it_turns_what_it_says(opener, given):
    """Without it a ban reads as a permission, on either side."""
    d = doc("rbi:md:50", "Invented", date(2024, 1, 1), opener, "(a) sail with the lights off;",
            "(b) carry more than twenty passengers.", "2. An operator shall keep a log.")
    new = doc("rbi:md:51", "New", date(2025, 1, 1), "1. An operator may sail.")
    within, whole = passage(d, 3, 4), passage(d, 1, 2)
    chunks = {c.chunk_id: c for c in (within, whole)}
    for edges in ([], [edge("SUPERSEDES", "rbi:md:51", "rbi:md:50", date(2025, 1, 1), "x")]):
        graph, plain, ours = Graph(Snapshot(docs=[d, new], edges=edges)), Model(REFUSE), Model(REFUSE)
        answer_plain(Q, result(*chunks), plain, chunks, graph)
        answer(Q, result(*chunks), ours, chunks, graph)
        for prompt in (*plain.prompts, *ours.prompts):
            opens = [i.get("opens") for i in items(prompt)]
            assert opens == [opener if given else None, None], (edges, prompt)


def test_the_plain_side_is_told_the_question_the_date_and_the_kind_of_firm():
    model, ours = Model(REFUSE), Model(REFUSE)
    q = Query("What does a \"mooring\" cost?", date(2015, 5, 3), "nbfc")
    answer_plain(q, result(FEES), model, CHUNKS, GRAPH)
    answer(q, result(FEES), ours, CHUNKS, GRAPH)
    asked = [p[p.index("Question: ") : p.index("The items below")] for p in model.prompts + ours.prompts]
    assert asked[0] == asked[1]
    assert "2015-05-03" in asked[0] and "nbfc" in asked[0]


def test_the_instructions_are_ours_less_what_the_graph_adds():
    """So that a difference does not come from the way the two are asked."""
    plain, ours = (p.read_text(encoding="utf-8").strip().split("\n\n") for p in (PROMPT_PATH, OURS))
    own = [part for part in plain if part not in ours]
    # the task, the form, its example, what each field is and the line that opens a list
    assert len(plain) - len(own) == 5
    assert own[0] == "A claim whose quote is not in its passage is thrown away."
    assert len(own) == 2 and own[1].startswith('"title" and "issued" are')
    for word in ("status", "notes", "under", "without", "rest", "not yet effective"):
        assert f'"{word}"' not in "\n".join(plain)


def test_the_plain_side_gets_the_words_for_a_rule_that_did_not_apply():
    """And if it writes them, the claim is let off."""
    told = " ".join(PROMPT_PATH.read_text(encoding="utf-8").split())
    assert 'If you state one that did not apply then, write in "text" that it did not apply on that date.' in told
    assert says_so("The fee is ₹300. It did not apply on that date.", NOW)


def test_the_plain_prompt_has_the_same_limit_and_leaves_passages_out_from_the_end():
    pages = [doc(f"rbi:md:{n}", f"Invented {n}", date(2024, 1, 1), f"{n}. " + "The long rule goes on. " * 170)
             for n in range(30, 36)]
    chunks = {c.chunk_id: c for c in (passage(d, 1) for d in pages)}
    model = Model(REFUSE)
    got = answer_plain(Q, result(*chunks), model, chunks, Graph(Snapshot(docs=pages)))
    read = [i["id"] for i in items(model.prompts[0])]
    assert 1 < len(read) < 6 and read == [*chunks][: len(read)]
    assert got.no_room == [*chunks][len(read) :]
    assert tokens_at_most(model.prompts[0]) + FRAME_TOKENS <= PROMPT_TOKENS_MAX
    more = [{"id": c.chunk_id, "title": f"Invented {n}", "issued": "2024-01-01", "text": c.text}
            for n, c in enumerate([*chunks.values()][: len(read) + 1], 30)]
    assert write(Q, more[:-1], PROMPT_PATH) == model.prompts[0]
    assert not has_room(write(Q, more, PROMPT_PATH))


def test_the_plain_side_reads_at_most_six_passages():
    model = Model(REFUSE)
    got = answer_plain(Q, result(*CHUNKS), model, CHUNKS, GRAPH)
    assert len(CHUNKS) > 6 and len(items(model.prompts[0])) == 6 == len(got.passages)


def test_a_quote_that_stands_twice_in_a_passage_is_taken_at_its_first_place():
    d = doc("rbi:md:40", "Invented", date(2024, 1, 1), f"1. {CREW}", f"2. {CREW}")
    c = passage(d, 1, 2)
    got = answer_plain(Q, result(c.chunk_id), Model(reply(claim(c.chunk_id, CREW))), {c.chunk_id: c},
                       Graph(Snapshot(docs=[d])))
    assert got.claims[0].para_ids == ["rbi:md:40/0001"]


def test_the_plain_side_says_nothing_that_only_the_graph_knows():
    got, *_ = both([reply(claim("rbi:md:10#0003", JACKETS))], "rbi:md:10#0003")
    assert got.claims[0].rules == [] and got.claims[0].notes == []
    assert (got.exceptions, got.may_change, got.left_out) == ({}, {}, [])


def test_a_passage_of_other_pages_is_an_error():
    c = CHUNKS[FEES]
    wrong = dataclasses.replace(c, text=c.text.replace("₹500", "₹900"))
    with pytest.raises(ValueError, match="not of the same snapshot"):
        answer_plain(Q, result(FEES), Model(reply(claim(FEES, "The fee for a mooring permit"))),
                     {FEES: wrong}, GRAPH)


def test_the_words_of_the_pages_are_as_the_tests_say():
    assert [CHUNKS[i].text for i in (FEES, OLDER, TAXIS)] == [FEE, OLD_FEE, TAXI]
