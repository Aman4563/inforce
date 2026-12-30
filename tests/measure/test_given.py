"""How an answer is kept, so that it can be counted again without asking the model."""

from __future__ import annotations

import json

import pytest
from small import (
    CHUNKS,
    GRAPH,
    NOW,
    PROVISO,
    REFUSE,
    Model,
    claim,
    reply,
    result,
)

from inforce.measure.given import Call, Given, given
from inforce.measure.plain import answer_plain
from inforce.pipeline.answer import answer
from inforce.pipeline.retrieve import Query

Q = Query("How often are life jackets inspected?", NOW)
RULE = "rbi:md:10#0003"
SOUND = claim(RULE, "have the life jackets of a ferry inspected every six months", "Every six months.")
WRONG = claim(RULE, "have the life jackets of a ferry inspected every two months")


def ask(*replies: str, shown=(RULE,), system=answer, **kw) -> Given:
    said: list[str] = []
    model = Model(*replies)

    def llm(prompt: str) -> str:
        said.append(model(prompt))
        return said[-1]

    got = system(Q, result(*shown, **kw), llm, CHUNKS, GRAPH)
    return given("g-1", "ours", got, said, [Call(100, 20, 1.5)] * len(said))


def test_a_claim_is_kept_with_its_place_in_the_document():
    got = ask(reply(SOUND, WRONG))
    [c] = got.claims
    assert (c.text, c.chunk_id, c.doc_id) == ("Every six months.", RULE, "rbi:md:10")
    assert GRAPH.docs[c.doc_id].text[c.start : c.end] == SOUND["quote"]
    assert (got.refused, got.read, got.dropped, got.not_in_force, got.bad_replies) == (None, 1, 1, 0, 0)


def test_a_quoted_exception_has_its_place_too():
    [c] = ask(reply(claim("rbi:md:10/0004", PROVISO))).claims
    assert GRAPH.docs[c.doc_id].text[c.start : c.end] == PROVISO


@pytest.mark.parametrize("replies, why", [
    ([REFUSE], "model"),
    ([reply(SOUND, refuse=True)], "model"),  # with a claim or not
    ([reply(WRONG), REFUSE], "model"),
    ([reply(WRONG), reply(WRONG)], "claims"),
    ([reply(), reply()], "claims"),
    ([reply(WRONG), "no JSON"], "form"),
    (["no JSON", '{"claims": []}'], "form"),
])
def test_it_is_said_why_there_is_no_answer(replies, why):
    for system in (answer, answer_plain):
        got = ask(*replies, system=system)
        assert got.refused == why and got.claims == []


def test_with_nothing_found_the_model_is_not_asked():
    got = ask(shown=())
    assert (got.refused, got.read, got.calls) == ("search", 0, [])


def test_it_is_the_same_after_a_file():
    got = ask("no JSON", reply(SOUND))
    assert got.calls == [Call(100, 20, 1.5)] * 2 and got.bad_replies == 1
    assert Given.from_dict(json.loads(json.dumps(got.to_dict()))) == got
