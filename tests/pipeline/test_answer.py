"""The quote verifier and the answer contract.

Every passage and claim written here is invented, not RBI text; the tests of a replaced paragraph
read one from the committed fixture pages (``tests/graph/graph_fixtures.py``). The models are
fake: functions that return the replies a test gives them.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import jsonschema
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "graph"))

from graph_fixtures import ALL, build, numbered, parse

from inforce.graph.status import Graph, StatusResult
from inforce.models import Chunk, Doc, Paragraph
from inforce.pipeline.answer import answer, check_claims, verify_quote
from inforce.pipeline.retrieve import Hit, Query, Result
from inforce.pipeline.trace import Trace
from inforce.store import Snapshot
from inforce.textnorm import normalize

SHARED = Path(__file__).resolve().parents[1] / "shared"
CASES = json.loads((SHARED / "quote_cases.json").read_text(encoding="utf-8"))
SCHEMA = json.loads((SHARED / "claims_schema.json").read_text(encoding="utf-8"))

ONE = ("A test lender shall keep a ledger of blue tokens. The ledger is closed after 30 days. "
       "The fee is waived for small borrowers.")
TWO = "A test lender shall send each borrower a yearly statement of the tokens held."
SOON = "From next year a test lender shall send the statement every quarter."
CHUNKS = {"rbi:md:1#0001": ONE, "rbi:md:1#0002": TWO, "rbi:md:2#0001": SOON}
ONE_ID, TWO_ID, SOON_ID = CHUNKS
UPCOMING = [f"rbi:md:2#{n:04d}" for n in range(1, 5)]
DAY = date(2025, 1, 1)


def doc(doc_id: str, effective: date, *texts: str) -> Doc:
    paras, at = [], 0
    for n, text in enumerate(texts, 1):
        paras.append(Paragraph(
            para_id=f"{doc_id}/{n:04d}", doc_id=doc_id, ordinal=n, number=None, chapter=None,
            section=None, kind="text", text=text, start=at, end=at + len(text)))
        at += len(text) + 1
    return Doc(doc_id=doc_id, kind="md", rbi_id=int(doc_id.rsplit(":", 1)[1]), refs=[],
               title=f"Invented Direction {doc_id}", issued=date(2024, 1, 1), effective=effective,
               version_date=date(2024, 1, 1), entity_types=["nbfc"], listed_status="current",
               parent_ids=[], paragraphs=paras)


def cut(d: Doc, n: int, start: int, end: int) -> Chunk:
    return Chunk(chunk_id=f"{d.doc_id}#{n:04d}", doc_id=d.doc_id, n=n, para_ids=[],
                 text=d.text[start:end], start=start, end=end, tokens=10, breadcrumb="")


D1 = doc("rbi:md:1", date(2024, 1, 1), ONE, TWO)
D2 = doc("rbi:md:2", date(2026, 1, 1), SOON)
OBJECTS = {
    ONE_ID: cut(D1, 1, 0, len(ONE)),
    TWO_ID: cut(D1, 2, len(ONE) + 1, len(D1.text)),
    **{i: cut(D2, n, 0, len(SOON)) for n, i in enumerate(UPCOMING, 1)},
}
GRAPH = Graph(Snapshot(docs=[D1, D2]))


def check(raw: str, chunks: dict[str, Chunk] | None = None, graph: Graph = GRAPH, day=DAY):
    shown = chunks if chunks is not None else {i: OBJECTS[i] for i in CHUNKS}
    return check_claims(raw, shown, graph, day, None)


def claim(chunk_id: str = ONE_ID, quote: str = "The ledger is closed after 30 days.",
          text: str = "The ledger closes after a month.") -> dict:
    return {"text": text, "chunk_id": chunk_id, "quote": quote}


GOOD = claim()
BAD = {
    "wrong passage id": claim(TWO_ID),
    "two sentences stitched": claim(quote="A test lender shall keep a ledger of blue tokens. "
                                          "The fee is waived for small borrowers."),
    "a number changed": claim(quote="The ledger is closed after 90 days."),
    "passage not shown": claim("rbi:md:9#0001"),
    "too short": claim(quote="30 days."),
}


def reply(*claims: dict, refuse: bool = False, need_more: str | None = None) -> str:
    return json.dumps({"claims": list(claims), "refuse": refuse, "need_more": need_more})


class Model:
    """Gives its replies in turn, and keeps the prompts it was sent."""

    def __init__(self, *replies: str) -> None:
        self.replies, self.prompts = list(replies), []

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.replies.pop(0)


def hit(chunk_id: str | None, status: str = "in_force") -> Hit:
    return Hit(chunk_id.split("#")[0] if chunk_id else "rbi:md:3", chunk_id, 1.0,
               StatusResult(status, None, [], [], [], []), None)


def result(in_force=(ONE_ID, TWO_ID), upcoming=(), out_of_scope: bool = False) -> Result:
    return Result(
        route="answer", out_of_scope=out_of_scope, ref_matches=[], ranked=list(in_force),
        ranked_upcoming=list(upcoming), in_force=[hit(i) for i in in_force],
        upcoming=[hit(i, "not_yet_effective") for i in upcoming], superseded=[], trace=Trace())


Q = Query("When is the ledger closed?", DAY)


def ask(model: Model, res: Result | None = None, **kw):
    return answer(Q, res or result(), model, OBJECTS, GRAPH, **kw)


def assert_every_claim_is_quoted(got) -> None:
    for c in got.claims:
        start, end = c.span
        assert CHUNKS[c.chunk_id][start:end] == c.quote
        assert normalize(c.quote) in normalize(CHUNKS[c.chunk_id])


# ------------------------------------------------------------------ the verifier


def test_there_are_enough_quote_cases():
    assert len(CASES) >= 20


@pytest.mark.parametrize("case", CASES, ids=[c["note"] for c in CASES])
def test_quote_cases(case):
    span = verify_quote(case["quote"], case["text"])
    got = None if span is None else case["text"][span[0]:span[1]]
    assert got == case["expected"]


@pytest.mark.parametrize("case", [c for c in CASES if c["expected"]],
                         ids=[c["note"] for c in CASES if c["expected"]])
def test_span_maps_to_original(case):
    start, end = verify_quote(case["quote"], case["text"])
    assert normalize(case["text"][start:end]) == normalize(case["quote"])


# ------------------------------------------------------------------ check_claims


def test_a_good_claim_is_kept_with_the_passage_s_own_words():
    text = "The word “token” means a test unit."
    d = doc("rbi:md:1", date(2024, 1, 1), text)
    got = check(reply(claim(quote='The word "token" means')), {ONE_ID: cut(d, 1, 0, len(text))},
                Graph(Snapshot(docs=[d])))
    assert [(c.quote, c.span) for c in got.kept] == [("The word “token” means", (0, 22))]
    assert got.dropped == []
    assert (got.refuse, got.need_more) == (False, None)


@pytest.mark.parametrize("name, reason", [
    ("wrong passage id", "quote_not_found"), ("two sentences stitched", "quote_not_found"),
    ("a number changed", "quote_not_found"), ("passage not shown", "unknown_chunk"),
    ("too short", "too_short")])
def test_bad_claims_are_dropped_with_a_reason(name, reason):
    got = check(reply(BAD[name], GOOD))
    assert [c.quote for c in got.kept] == [GOOD["quote"]]
    assert got.dropped == [{"claim": BAD[name], "reason": reason}]


def test_unknown_chunk_dropped():
    got = check(reply(claim("rbi:md:9#0001")))
    assert got.kept == []
    assert [d["reason"] for d in got.dropped] == ["unknown_chunk"]


BAD_REPLIES = [
    "not json", "", "[]", "null", "```json\n" + reply(GOOD) + "\n```",
    json.dumps({"claims": [GOOD], "refuse": False}),
    json.dumps({"claims": GOOD, "refuse": False, "need_more": None}),
    json.dumps({"claims": [], "refuse": "no", "need_more": None}),
    json.dumps({"claims": [], "refuse": False, "need_more": 3}),
    json.dumps({"claims": [], "refuse": False, "need_more": None, "extra": 1}),
    reply(*[GOOD] * 7),
    "[" * 100_000,
]


@pytest.mark.parametrize("raw", BAD_REPLIES, ids=range(len(BAD_REPLIES)))
def test_bad_json_dropped(raw):
    got = check(raw)
    assert got.kept == []
    assert got.dropped == [{"claim": raw, "reason": "bad_json"}]
    assert (got.refuse, got.need_more) == (False, None)


BAD_SHAPES = [
    "a claim", {"text": "t", "chunk_id": ONE_ID}, {**GOOD, "extra": 1}, {**GOOD, "text": 1},
    {**GOOD, "chunk_id": ["x"]}, {**GOOD, "quote": None}, {**GOOD, "text": "x" * 301},
    {**GOOD, "quote": "x" * 401},
]


@pytest.mark.parametrize("item", BAD_SHAPES, ids=range(len(BAD_SHAPES)))
def test_a_misshapen_claim_is_dropped_alone(item):
    got = check(reply(item, GOOD))
    assert len(got.kept) == 1
    assert got.dropped == [{"claim": item, "reason": "bad_json"}]


def test_the_schema_and_the_checker_agree():
    jsonschema.Draft202012Validator.check_schema(SCHEMA)
    valid = jsonschema.Draft202012Validator(SCHEMA).is_valid
    assert valid(json.loads(reply(GOOD, need_more="the penalty")))
    assert valid(json.loads(reply(claim(text="x" * 300, quote="y" * 400))))
    for raw in BAD_REPLIES:
        if raw.startswith(("{", "[]", "null")):
            assert not valid(json.loads(raw)), raw
    for item in BAD_SHAPES:
        assert not valid(json.loads(reply(item))), item


# ------------------------------------------------------------------ answer


@pytest.mark.parametrize("name", BAD)
def test_answer_never_returns_an_unfound_quote(name):
    got = ask(Model(reply(BAD[name]), reply(BAD[name])))
    assert got.claims == []
    assert got.refused


def test_a_mix_of_good_and_bad_claims_keeps_only_the_good():
    model = Model(reply(*BAD.values(), GOOD))
    got = ask(model)
    assert [c.quote for c in got.claims] == [GOOD["quote"]]
    assert_every_claim_is_quoted(got)
    assert (got.refused, got.dropped, got.retries) == (False, len(BAD), 0)
    assert len(model.prompts) == 1


def test_retry_then_refuse():
    bad = reply(BAD["a number changed"])
    model = Model(bad, bad)
    got = ask(model)
    assert got.refused
    assert got.retries == 1
    assert got.dropped == 2
    assert [h.chunk_id for h in got.passages] == [ONE_ID, TWO_ID]
    assert len(model.prompts) == 2
    assert "after 90 days" not in model.prompts[0]
    assert "after 90 days" in model.prompts[1] and "quote_not_found" in model.prompts[1]


def test_the_retry_is_checked_like_the_first_reply():
    model = Model(reply(BAD["too short"]), reply(BAD["a number changed"], GOOD))
    got = ask(model)
    assert [c.quote for c in got.claims] == [GOOD["quote"]]
    assert_every_claim_is_quoted(got)
    assert (got.refused, got.dropped, got.retries) == (False, 2, 1)


def test_a_bad_reply_is_retried_and_is_not_counted_as_a_claim():
    model = Model("no JSON here", reply(GOOD))
    got = ask(model)
    assert (got.refused, got.dropped, got.retries) == (False, 0, 1)
    assert "bad_json" in model.prompts[1]


def test_a_refusal_is_not_retried():
    model = Model(reply(GOOD, refuse=True, need_more="the penalty"))
    got = ask(model)
    assert (got.claims, got.refused, got.retries) == ([], True, 0)
    assert got.need_more == "the penalty"
    assert got.passages


def test_the_prompt_holds_the_top_passages_and_flags_the_upcoming():
    model = Model(reply(GOOD))
    got = ask(model, result(upcoming=UPCOMING[:1]), max_chunks=2)
    prompt = model.prompts[0]
    assert ONE in prompt and SOON in prompt and TWO not in prompt
    assert "not yet effective" in prompt
    assert Q.text in prompt and "2025-01-01" in prompt
    assert [h.chunk_id for h in got.passages] == [ONE_ID, UPCOMING[0]]


def test_a_passage_left_out_of_the_prompt_cannot_be_quoted():
    later = claim(TWO_ID, TWO)
    got = ask(Model(reply(later), reply(later)), max_chunks=1)
    assert got.claims == [] and got.refused


@pytest.mark.parametrize("now, soon, kw, shown", [
    (8, 4, {}, (4, 2)), (8, 1, {}, (5, 1)), (8, 0, {}, (6, 0)), (1, 4, {}, (1, 2)),
    (0, 4, {}, (0, 2)), (8, 4, {"max_chunks": 20}, (4, 2)), (8, 4, {"max_chunks": 2}, (1, 1)),
    (8, 4, {"max_chunks": 1}, (1, 0))])
def test_at_most_six_passages_and_two_of_them_upcoming(now, soon, kw, shown):
    ids = [f"rbi:md:1#{n:04d}" for n in range(10, 10 + now)]
    chunks = {**OBJECTS, **{i: OBJECTS[ONE_ID] for i in ids}}
    model = Model(reply(refuse=True))
    got = answer(Q, result(in_force=ids, upcoming=UPCOMING[:soon]), model, chunks, GRAPH, **kw)
    assert [h.chunk_id for h in got.passages] == [*ids[:shown[0]], *UPCOMING[:shown[1]]]


def test_an_out_of_scope_question_is_refused_without_a_model_call():
    model = Model(reply(GOOD))
    got = ask(model, result(out_of_scope=True))
    assert (got.claims, got.refused, got.retries, model.prompts) == ([], True, 0, [])


def test_an_upcoming_rule_does_not_come_back_as_current():
    soon = claim(UPCOMING[0], SOON)
    got = ask(Model(reply(soon), reply(soon)), result(upcoming=UPCOMING[:1]))
    assert got.claims == [] and got.refused
    assert (got.not_in_force, got.dropped) == (2, 0)


def test_with_no_passage_the_model_is_not_asked():
    model = Model()
    got = ask(model, result(in_force=[None]))
    assert (got.claims, got.refused, got.retries, model.prompts) == ([], True, 0, [])
    assert [h.chunk_id for h in got.passages] == [None]


def test_the_trace_records_the_model_steps_and_leaves_the_result_s_alone():
    res = result()
    got = ask(Model("x", reply(GOOD)), res)
    assert [s.name for s in got.trace.spans] == ["generate", "verify"] * 2
    assert res.trace.spans == []


def test_a_match_that_cuts_a_word_is_passed_over_for_a_whole_one():
    text = "Unlisted entities list is long. A listed entities list is kept."
    start, end = verify_quote("listed entities list", text)
    assert (start, end) == (text.rindex("listed"), text.rindex("listed") + 20)


# ------------------------------------------------------------------ paragraphs


@pytest.mark.parametrize("sentence, quote, left_out", [
    ("A test lender shall not be permitted to lend blue tokens.",
     "be permitted to lend blue tokens.", "shall not"),
    ("A test lender may waive the fee, except for a large borrower.",
     "A test lender may waive the fee", "except for a large borrower"),
])
def test_a_claim_carries_the_whole_paragraph(sentence, quote, left_out):
    d = doc("rbi:md:1", date(2024, 1, 1), "Heading of the test rule", sentence, TWO)
    # the chunk stops where the quote does: the paragraph goes on in the next one
    begin = d.paragraphs[1].start
    end = begin + sentence.index(quote) + len(quote)
    got = check(reply(claim(quote=quote)), {ONE_ID: cut(d, 1, 0, end)}, Graph(Snapshot(docs=[d])))
    [c] = got.kept
    start, stop = c.paragraph_span
    assert d.text[start:stop] == sentence
    assert left_out in d.text[start:stop]
    assert d.text[c.doc_span[0]:c.doc_span[1]] == c.quote == quote
    assert (c.doc_id, c.para_ids) == ("rbi:md:1", ["rbi:md:1/0002"])


def test_a_quote_over_two_paragraphs_carries_both():
    quote = "The fee is waived for small borrowers.\nA test lender shall send"
    both = cut(D1, 1, 0, len(D1.text))
    [c] = check(reply(claim(quote=quote)), {ONE_ID: both}).kept
    assert c.para_ids == ["rbi:md:1/0001", "rbi:md:1/0002"]
    assert c.paragraph_span == (0, len(D1.text))


def test_a_chunk_that_is_not_the_graph_s_text_is_an_error():
    stale = {ONE_ID: cut(doc("rbi:md:1", DAY, "Some other words altogether, long enough."), 1, 0, 30)}
    with pytest.raises(ValueError, match="same snapshot"):
        check(reply(claim(quote="Some other words")), stale)


def replaced_paragraph():
    """Paragraph 26 of a fixture Direction, replaced from 2027-04-01, the one before it (which
    stays), and a chunk that holds both."""
    snap, edges = build(*ALL)
    snap.edges = edges
    held = parse("md12951")
    gone = numbered(held, "26")
    kept = next(p for p in reversed(held.paragraphs)
                if p.end < gone.start and p.kind == "text" and len(p.text) >= 60)
    both = cut(held, 1, kept.start, gone.end)
    # each paragraph's opening, up to a whole word
    claims = [claim(both.chunk_id, p.text[:60].rsplit(" ", 1)[0]) for p in (kept, gone)]
    return Graph(snap), both, claims


def test_a_quote_from_a_replaced_paragraph_is_dropped():
    graph, both, claims = replaced_paragraph()
    chunks = {both.chunk_id: both}
    before = check(reply(*claims), chunks, graph, date(2027, 3, 31))
    assert [c.quote for c in before.kept] == [c["quote"] for c in claims]
    after = check(reply(*claims), chunks, graph, date(2027, 4, 1))
    assert [c.quote for c in after.kept] == [claims[0]["quote"]]
    assert after.dropped == [{"claim": claims[1], "reason": "replaced_paragraph"}]


def test_answer_names_a_replaced_paragraph_in_its_retry():
    graph, both, claims = replaced_paragraph()
    model = Model(reply(claims[1]), reply(claims[1]))
    res = result(in_force=[both.chunk_id])
    got = answer(Query("q", date(2027, 4, 1)), res, model, {both.chunk_id: both}, graph)
    assert got.claims == [] and got.refused
    assert (got.not_in_force, got.dropped, got.retries) == (2, 0, 1)
    assert "replaced_paragraph" in model.prompts[1]
