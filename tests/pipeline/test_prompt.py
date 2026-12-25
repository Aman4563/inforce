"""What the model is given with a passage, and what the reader sees under a quote. Every page, question and
claim here is invented, not RBI text, and the model is a stand-in that returns the replies a test gives it."""

from __future__ import annotations

import dataclasses
import json
import random
import re
from datetime import date

import pytest
from pipeline_fixtures import book_of, constructed_edge

from inforce.browser_config import PROMPT_TOKENS_MAX
from inforce.graph.status import Graph, StatusResult
from inforce.models import Chunk, Doc
from inforce.pipeline.answer import answer
from inforce.pipeline.limits import Limits
from inforce.pipeline.prompt import EXCEPTION_TOKENS_MAX, FRAME_TOKENS, PROMPT_PATH
from inforce.pipeline.prompt_tokens import tokens_at_most
from inforce.pipeline.retrieve import Hit, Query, Result
from inforce.pipeline.trace import Trace
from inforce.pipeline.whole_rule import Rules
from inforce.store import Snapshot

DAY = date(2026, 7, 1)
REFUSE = json.dumps({"claims": [], "refuse": True, "need_more": None})


def pid(line: int) -> str:
    return f"rbi:md:1/{line:04d}"


def passage(d: Doc, n: int, first: int, last: int | None = None) -> Chunk:
    """The passage ``n`` of ``d``: its lines ``first`` to ``last``, counted from 1 as in the paragraph ids."""
    lines = d.paragraphs[first - 1 : last or first]
    start, end = lines[0].start, lines[-1].end
    return Chunk(f"{d.doc_id}#{n:04d}", d.doc_id, n, [p.para_id for p in lines], d.text[start:end], start, end,
                 10, "")


def ask(d: Doc, chunks: list[Chunk], *replies: str, question: str = "Which book is kept?", day: date = DAY,
        gone: str | None = None, how: str = "WITHDRAWN_BY", whom: str | None = None, entity: str | None = None,
        upcoming: list[Chunk] = ()):
    """The answer, and the prompts the model was sent. ``gone``: the paragraph that another Direction withdrew on
    2026-02-01, or did to it what ``how`` says, for the kind of firm ``whom`` or for all. ``entity``: the kind of
    firm that asks."""
    left, prompts = list(replies or [REFUSE]), []

    def model(prompt: str) -> str:
        prompts.append(prompt)
        return left.pop(0)

    other = dataclasses.replace(d, doc_id="rbi:md:2", rbi_id=2, paragraphs=[])
    edges = [constructed_edge(how, "rbi:md:2", gone, date(2026, 2, 1), audience=whom)] if gone else []
    hits = {s: [Hit(c.doc_id, c.chunk_id, 1.0, StatusResult(s, None, [], [], [], []), None) for c in cs]
            for s, cs in (("in_force", chunks), ("not_yet_effective", upcoming))}
    result = Result(
        route="answer", out_of_scope=False, ref_matches=[], ranked=[], ranked_upcoming=[],
        in_force=hits["in_force"], upcoming=hits["not_yet_effective"], superseded=[], trace=Trace())
    got = answer(Query(question, day, entity), result, model, {c.chunk_id: c for c in [*chunks, *upcoming]},
                 Graph(Snapshot(docs=[d, other], edges=edges)))
    return got, prompts


def items(prompt: str) -> list[dict]:
    return json.loads(re.search(r"<<<ITEMS (\w+)>>>\n(.*?)\n<<<END ITEMS \1>>>", prompt, re.DOTALL)[2])


def given(d: Doc, *lines: tuple[int, int], **kw) -> list[dict]:
    """What the prompt holds for the passages made of these lines."""
    _, [prompt] = ask(d, [passage(d, n, *cut) for n, cut in enumerate(lines, 1)], **kw)
    return items(prompt)


def under(item: dict) -> list[str]:
    return [e if isinstance(e, str) else e["text"] for e in item.get("under", [])]


def words(start: str, tokens: int) -> str:
    """``start`` made longer until it counts exactly ``tokens``."""
    text = start + " token" * (tokens - tokens_at_most(start + "."))
    assert tokens_at_most(text + ".") == tokens
    return text + "."


def said(quote: str, chunk_id: str = "rbi:md:1#0001", text: str = "A book is kept.") -> str:
    return json.dumps({"claims": [{"text": text, "chunk_id": chunk_id, "quote": quote}], "refuse": False,
                       "need_more": None})


KEEPS = "5. A lender keeps a book."
SMALL = "Provided that a small lender may keep a list."
FEE = "6. A fee is paid."


# ------------------------------------------------------------------ the exceptions the model is given


@pytest.mark.parametrize(("behind", "entries"), [
    ([SMALL], [(2, SMALL)]),
    ([SMALL, "Provided further that the list is closed at night."],
     [(2, SMALL), (3, "Provided further that the list is closed at night.")]),
    (["Provided that,", "a small lender may keep a list."], [(2, "Provided that,\na small lender may keep a list.")]),
    (["A small lender need not keep it."], [(2, "A small lender need not keep it.")]),
    (["Note: A small lender may keep a list."], [(2, "Note: A small lender may keep a list.")]),
], ids=["the next paragraph", "two in a row", "over two paragraphs", "without a marker word", "a note"])
def test_an_exception_behind_the_passage_is_given_with_it(behind, entries):
    [item] = given(book_of(KEEPS, *behind, FEE), (1,))
    assert item["under"] == [{"id": pid(line), "text": text} for line, text in entries]
    assert "without" not in item and "rest" not in item


def test_the_note_of_a_table_is_given_with_the_item_that_holds_the_table():
    texts = ["5. A lender pays as follows:", "(1) for tokens, by the table:", "| Token | Fee", "| blue | 1",
             "| Note : A lost token costs nothing.", "(2) for files, nothing.", FEE]
    [item] = given(book_of(*texts), (1, 4))
    assert item["under"] == [{"id": pid(5), "text": "Note : A lost token costs nothing."}]


def test_every_item_of_a_list_has_the_note_behind_the_whole_list():
    note = "Note: A small lender may keep a list."
    d = book_of("5. A lender keeps a book of:", "(1) blue tokens;", "(2) red tokens;", "(3) old tokens.", note, FEE)
    first, second, third = given(d, (1, 2), (3,), (4,))
    assert first["under"] == [{"id": pid(5), "text": note}]
    assert second["under"] == third["under"] == [pid(5)]  # given once


def test_a_proviso_behind_a_list_is_sure_for_the_last_item_and_a_guess_for_the_others():
    d = book_of("5. A lender keeps a book of:", "(1) blue tokens;", "(2) red tokens;", "(3) old tokens.", SMALL, FEE)
    first, second, third = given(d, (1, 2), (3,), (4,))
    assert first["under"] == [{"id": pid(5), "text": SMALL}]  # it holds the line that opens the list
    assert second["under_maybe"] == third["under"] == [pid(5)]
    assert not any("under_maybe" in x for x in (first, third)) and "under" not in second


def test_an_exception_in_another_passage_of_the_prompt_is_named_there():
    d = book_of(KEEPS, SMALL, FEE)
    first, second = given(d, (1,), (2, 3))
    assert first["under"] == [{"id": "rbi:md:1#0002", "begins": SMALL}]
    assert "under" not in second
    first, second = given(d, (1,), (2,))
    assert first["under"] == ["rbi:md:1#0002"]  # it is all that stands there


def test_what_is_sure_and_what_is_a_guess_in_one_passage_can_be_told_apart():
    d = book_of(KEEPS, "Note: A small lender may keep a list, and a new one a card.", "Explanation: A list:", "(a) is blue; and",
                "(b) is thin.", NEED, "7. A clerk need not sign it.")
    first, _ = given(d, (1,), (2, 7))
    there = "rbi:md:1#0002"
    assert first["under"] == [{"id": there, "begins": "Note: A small lender may keep a list, and"},
                              {"id": there, "begins": "Explanation: A list:\n(a) is blue; and\n(b)"}]
    assert first["under_maybe"] == [{"id": there, "begins": NEED},
                                    {"id": there, "begins": "7. A clerk need not sign it."}]


def test_the_words_an_exception_begins_with_are_as_many_as_tell_it_from_the_rest_of_the_passage():
    start = "Provided that a small lender that keeps a blue book"
    d = book_of(KEEPS, f"{start} may keep a list.", f"{start} pays no fee.", f"{start} pays no fee.", start, FEE)
    first, _ = given(d, (1,), (2, 6))
    assert [x["begins"] for x in first["under"]] == [f"{start} may", *[f"{start} pays no fee."] * 2, start]


def test_a_short_first_line_is_named_with_the_words_behind_it():
    d = book_of("5. A lender keeps a book of:", "(1) blue tokens;", "Explanation: A token may be old.", "(2) red tokens.",
                "Explanation:", "(i) A list will do for a small lender.", "(ii) A card will not.", FEE)
    first, _ = given(d, (1, 2), (3, 8))
    there = "rbi:md:1#0002"
    assert first["under"] == [{"id": there, "begins": "Explanation: A token may be old."},
                              {"id": there, "begins": "Explanation:\n(i) A list will do for a small"}]
    texts = "\n".join(p.text for p in d.paragraphs[2:])
    assert [texts.count(x["begins"]) for x in first["under"]] == [1, 1]


def test_an_exception_that_stands_in_parts_elsewhere_is_named_by_each_part():
    d = book_of(KEEPS, "This rule shall not apply to:", "(1) a small lender;", "(2) a new lender;", "(3) a lost book.",
                FEE)
    first, *_ = given(d, (1,), (2, 6), gone=pid(4))
    assert first["under"] == [{"id": "rbi:md:1#0002", "begins": "This rule shall not apply to:\n(1) a small"},
                              {"id": "rbi:md:1#0002", "begins": "(3) a lost book."}]
    first, *_ = given(d, (1,), (2, 3), (4, 6))
    assert first["under"] == ["rbi:md:1#0002",
                              {"id": "rbi:md:1#0003", "begins": "(2) a new lender;\n(3) a lost book."}]


def test_a_part_of_an_exception_that_stands_under_another_passage_is_named_too():
    d = book_of(KEEPS, "Notes:", "(1) The book is blue.", "(2) Paragraph 6 shall not apply to a new lender.", FEE)
    first, second = given(d, (1,), (5,))
    assert first["under"] == [{"id": pid(2), "text": "\n".join(p.text for p in d.paragraphs[1:4])}]
    assert second["under"] == [{"id": pid(2), "begins": "(2) Paragraph 6 shall not apply to a new"}]


def test_a_passage_that_is_cut_in_a_line_holds_more_than_the_exception():
    d = book_of(KEEPS, SMALL, FEE)
    cut = passage(d, 2, 2, 3)
    cut = dataclasses.replace(cut, text=cut.text[:-9], end=cut.end - 9)
    _, [prompt] = ask(d, [passage(d, 1, 1), cut])
    assert items(prompt)[0]["under"] == [{"id": "rbi:md:1#0002", "begins": SMALL}]


def test_the_instructions_tell_what_every_field_of_a_passage_means():
    texts = ["5. A lender shall not keep a book of:", "(1) blue tokens;", "1[Provided that it is new.]",
             "Note: A small one may.", "It is thin.", "(2) red tokens.", "The end is open.", "# Fees",
             "6. A fee is paid.", "7. The above shall not apply to a small lender.", "8. A clerk need not sign.",
             words("9. A new lender need not sign", 800), "# Words", "A token is a TKN.",
             "^1 Vide circular dated March 10, 2026."]
    d, seen = book_of(*texts), set()

    def look(x) -> None:
        for name, value in x.items() if isinstance(x, dict) else ():
            seen.add(name)
            look(value)
        for value in x if isinstance(x, list) else ():
            look(value)

    for lines in (((2,), (4, 5)), ((9,), (10, 11)), ((12,),)):
        look(given(d, *lines, day=date(2026, 3, 9)))
    assert seen == {"id", "status", "text", "notes", "opens", "under", "under_maybe", "begins", "without",
                    "without_maybe", "rest", "rest_maybe"}
    told = PROMPT_PATH.read_text(encoding="utf-8")
    assert [name for name in sorted(seen - {"status"}) if f'"{name}"' not in told] == []


def test_an_exception_that_stands_partly_in_the_passage():
    d = book_of(KEEPS, "Provided that a small lender keeps only:", "(a) a list; or", "(b) a card.", FEE)
    [item] = given(d, (1, 3))
    assert item["under"] == [{"id": pid(4), "text": "(b) a card."}]


def test_an_exception_elsewhere_that_names_the_rule_by_its_number():
    d = book_of(KEEPS, FEE, "7. Paragraph 5 shall not apply to a small lender.", "8. A token is blue.")
    first, second = given(d, (1,), (2,))
    assert first["under"] == [{"id": pid(3), "text": d.paragraphs[2].text}]
    assert "under" not in second


def test_a_number_that_could_mean_two_rules_may_change_each_of_them():
    d = book_of(KEEPS, FEE, "# Annex", "5. A form is sent.", "6. Paragraph 5 shall not apply to a small lender.")
    first, second = given(d, (1,), (4,))
    assert first["under_maybe"] == [{"id": pid(5), "text": d.paragraphs[4].text}] and "under" not in first
    assert second["under_maybe"] == [pid(5)] and "under" not in second


NEED = "6. A small lender need not keep one."  # it may speak of rule 5, or of something else


def test_a_later_rule_that_may_change_the_passage_is_given_apart_from_what_limits_it():
    d = book_of(KEEPS, SMALL, NEED, "It is blue.", "7. A token is blue.")
    [item] = given(d, (1,))
    assert item["under"] == [{"id": pid(2), "text": SMALL}]
    assert item["under_maybe"] == [{"id": pid(3), "text": f"{NEED}\nIt is blue."}]
    assert "without" not in item and "without_maybe" not in item
    first, second = given(d, (1, 2), (3, 4))
    assert first["under_maybe"] == ["rbi:md:1#0002"] and "under" not in first
    assert second.keys() == {"id", "status", "text"}
    first, _ = given(d, (1,), (2, 4))
    assert [first[k][0]["begins"] for k in ("under", "under_maybe")] == [SMALL, f"{NEED}\nIt is"]


def test_a_later_rule_in_the_passage_itself_is_not_given_again():
    [item] = given(book_of(KEEPS, NEED, "7. A token is blue."), (1, 2))
    assert item.keys() == {"id", "status", "text"}


def test_one_that_is_not_in_force_on_the_date_or_in_other_words_then():
    d = book_of(KEEPS, "1[6. A small lender need not keep one.]", "7. A token is blue.",
                "^1 Vide circular dated March 10, 2026.")
    for day, gone, how, named, reason in (
            (date(2026, 3, 9), None, "", [pid(2)], "added_later"),
            (DAY, pid(2), "SUPERSEDES", [pid(2)], "replaced"), (DAY, pid(2), "WITHDRAWN_BY", [], "")):
        got, [prompt] = ask(d, [passage(d, 1, 1)], said("A lender keeps a book."), day=day, gone=gone, how=how)
        [item], [rule] = items(prompt), got.claims[0].rules
        assert item.get("without_maybe", []) == got.may_change_left_out == named
        assert "under_maybe" not in item and "without" not in item and rule.may_change == []
        assert [(x.para_ids, x.reason) for x in rule.may_change_not_held] == [([i], reason) for i in named]
        assert got.left_out == rule.not_held == []


def test_a_next_rule_that_begins_with_however_is_given():
    d = book_of(KEEPS, "6. However, a small lender may keep a list.", "7. A fee is paid.")
    [item] = given(d, (1,))
    assert item["under"] == [{"id": pid(2), "text": d.paragraphs[1].text}]


def test_an_exception_not_in_force_on_the_date_is_neither_given_nor_shown():
    d = book_of(KEEPS, SMALL, FEE)
    for day, there in ((date(2026, 1, 15), True), (DAY, False)):
        got, [prompt] = ask(d, [passage(d, 1, 1)], said("A lender keeps a book."), day=day, gone=pid(2))
        assert (SMALL in prompt) == there
        assert ("under" in items(prompt)[0]) == there and "without" not in items(prompt)[0]
        assert [x.text for x in got.claims[0].rules[0].limits] == [SMALL] * there


def test_an_exception_added_after_the_date_is_neither_given_nor_shown():
    added = "1[Provided that a small lender may keep a list.]"
    d = book_of(KEEPS, added, FEE, "^1 Added with effect from March 10, 2026.")
    for day, there in ((date(2026, 3, 9), False), (date(2026, 3, 10), True)):
        got, [prompt] = ask(d, [passage(d, 1, 1)], said("A lender keeps a book."), day=day)
        assert ("under" in items(prompt)[0]) == ("small lender" in prompt) == there
        assert [x.text for x in got.claims[0].rules[0].limits] == [added] * there


def not_held(got) -> list[tuple[list[str], str]]:
    return [(x.para_ids, x.reason) for x in got.claims[0].rules[0].not_held]


def test_an_exception_added_or_changed_after_the_date_is_named():
    d = book_of(KEEPS, "1[Provided that a small lender may keep:", "(i) a list; or", "(ii) a note.]", FEE,
                "^1 Vide circular dated March 10, 2026.")
    for day, named in ((date(2026, 3, 9), [pid(2)]), (date(2026, 3, 10), [])):
        got, [prompt] = ask(d, [passage(d, 1, 1)], said("A lender keeps a book."), day=day)
        assert items(prompt)[0].get("without", []) == got.left_out == named
        assert "rest_maybe" not in items(prompt)[0]  # it is named once
        assert not_held(got) == [([pid(2), pid(3), pid(4)], "added_later")] * len(named)
        assert got.claims[0].rules[0].may_go_on is None


def test_a_line_of_an_exception_changed_after_the_date_is_named():
    d = book_of(KEEPS, "Provided that a small lender may keep:", "(i) a list; or", "1[(ii) a note; or]",
                "(iii) a card.", FEE, "^1 Vide circular dated March 10, 2026.")
    got, [prompt] = ask(d, [passage(d, 1, 1)], said("A lender keeps a book."), day=date(2026, 3, 9))
    [item] = items(prompt)
    assert under(item) == ["\n".join(p.text for p in d.paragraphs[1:3]), d.paragraphs[4].text]
    assert item["without"] == got.left_out == [pid(4)]
    assert [x.para_ids for x in got.claims[0].rules[0].limits] == [[pid(2), pid(3), pid(5)]]
    assert not_held(got) == [([pid(4)], "added_later")]


def test_an_exception_replaced_before_the_date_is_named():
    d = book_of(KEEPS, SMALL, FEE)
    for day, named in ((date(2026, 1, 15), []), (DAY, [pid(2)])):
        got, [prompt] = ask(d, [passage(d, 1, 1)], said("A lender keeps a book."), day=day, gone=pid(2),
                            how="SUPERSEDES")
        assert (SMALL in prompt) == (not named)
        assert items(prompt)[0].get("without", []) == got.left_out == named
        assert not_held(got) == [([i], "replaced") for i in named]


def test_an_exception_of_which_nothing_tells_whether_it_held_is_named():
    d = book_of(KEEPS, SMALL, FEE)
    got, [prompt] = ask(d, [passage(d, 1, 1)], said("A lender keeps a book."), gone=pid(2), how="MAY_REPEAL")
    assert SMALL not in prompt and items(prompt)[0]["without"] == got.left_out == [pid(2)]
    assert not_held(got) == [([pid(2)], "status_unknown")]


def test_an_exception_repealed_for_one_kind_of_firm_is_shown_to_the_others():
    d = book_of(KEEPS, SMALL, FEE)
    for entity, held in (("nbfc", False), ("bank", True), (None, True)):
        got, [prompt] = ask(d, [passage(d, 1, 1)], said("A lender keeps a book."), gone=pid(2), how="RESCINDS_FOR",
                            whom="nbfc", entity=entity)
        assert [x.text for x in got.claims[0].rules[0].limits] == [SMALL] * held
        assert (SMALL in prompt) == held and not_held(got) == []


def test_an_exception_that_ended_before_the_date_is_not_named():
    d = book_of(KEEPS, SMALL, FEE)
    got, _ = ask(d, [passage(d, 1, 1)], said("A lender keeps a book."), gone=pid(2))
    assert got.left_out == not_held(got) == []


def test_an_upcoming_passage_has_no_exceptions():
    d = dataclasses.replace(book_of(KEEPS, SMALL, FEE), effective=date(2027, 1, 1))
    _, [prompt] = ask(d, [], upcoming=[passage(d, 1, 1)])
    assert items(prompt)[0].keys() == {"id", "status", "text"}


def test_the_line_that_opens_the_list_of_an_exception_is_given_too():
    d = book_of(KEEPS, "6. These lenders have it easier:", "(a) small ones: paragraph 5 shall not apply to them;",
                "(b) new ones: they pay no fee.", "7. A fee is paid.")
    [item] = given(d, (1,))
    assert item["under"] == [{"id": pid(3), "opens": d.paragraphs[1].text, "text": d.paragraphs[2].text}]


def test_all_the_lines_that_open_a_list_are_given():
    d = book_of(KEEPS, "6. Not all have to do it:", "(1) those that are:", "(a) small: paragraph 5 shall not apply;",
                "(b) new: they pay no fee.", "7. A lender shall not:", "(1) lend a token, except:", "(a) a blue one;",
                "8. A fee is paid.")
    first, second = given(d, (1,), (8,))
    texts = [p.text for p in d.paragraphs]
    assert first["under"] == [{"id": pid(4), "opens": "\n".join(texts[1:3]), "text": texts[3]}]
    assert second["opens"] == "\n".join(texts[5:7])


@pytest.mark.parametrize("opens", [
    "5. A lender shall not:", "5. No lender shall:", "5. A lender has these duties except to:",
    "5. A small lender is exempted from the duty to:", "5. A lender is prohibited to:",
    "5. These duties are those of a lender, other than:"])
def test_a_passage_is_given_the_line_that_opens_its_list_if_that_turns_the_items(opens):
    d = book_of(opens, "(1) lend a token;", "(2) keep a red book.", FEE)
    whole, item = given(d, (1, 2), (3,))
    assert item["opens"] == opens and "opens" not in whole
    [item] = given(book_of("5. A lender shall:", "(1) lend a token;", "(2) keep a red book.", FEE), (3,))
    assert item.keys() == {"id", "status", "text"}


def test_an_opening_line_of_a_later_date_is_marked():
    d = book_of("1[5. A lender shall not:]", "(1) lend a token;", "(2) keep a red book.", FEE,
                "^1 Vide circular dated March 10, 2026.")
    quote = said("(2) keep a red book.")
    for day, later in ((date(2026, 3, 9), True), (date(2026, 3, 10), False)):
        got, prompts = ask(d, [passage(d, 1, 3)], quote, quote, day=day)
        [item] = items(prompts[0])
        assert item["opens"] == d.paragraphs[0].text
        assert any("not in force on the date asked" in n for n in item.get("notes", [])) == later
        assert (got.claims == []) == later


def test_the_notes_on_an_exception_are_given():
    d = book_of(KEEPS, SMALL, FEE)
    d = dataclasses.replace(d, version_date=date(2024, 1, 1))
    other = dataclasses.replace(d, doc_id="rbi:md:2", rbi_id=2, paragraphs=[])
    c = passage(d, 1, 1)
    hit = Hit(c.doc_id, c.chunk_id, 1.0, StatusResult("in_force", None, [], [], [], []), None)
    edges = [constructed_edge("AMENDS", "rbi:md:2", pid(2), date(2026, 2, 1))]
    graph = Graph(Snapshot(docs=[d, other], edges=edges))
    prompts = []
    res = Result(route="answer", out_of_scope=False, ref_matches=[], ranked=[], ranked_upcoming=[], in_force=[hit],
                 upcoming=[], superseded=[], trace=Trace())
    answer(Query("Which book?", DAY), res, lambda p: prompts.append(p) or REFUSE, {c.chunk_id: c}, graph)
    [entry] = items(prompts[0])[0]["under"]
    assert entry["notes"] == ["changed in part by rbi:md:2 from 2026-02-01; the rest may still hold"]


# ------------------------------------------------------------------ what is left out


def test_exceptions_up_to_the_cap_are_given_whole_and_one_over_it_is_named():
    fits, over = (words("Provided that it is blue", EXCEPTION_TOKENS_MAX + more) for more in (0, 1))
    [item] = given(book_of(KEEPS, fits, FEE), (1,))
    assert under(item) == [fits] and "without" not in item
    d = book_of(KEEPS, over, FEE)
    got, [prompt] = ask(d, [passage(d, 1, 1)])
    [item] = items(prompt)
    assert item["without"] == [pid(2)] and "under" not in item
    assert "token token" not in prompt  # never cut in the middle
    assert got.left_out == [pid(2)]


def test_one_that_does_not_fit_does_not_stop_the_ones_behind_it():
    d = book_of("5. A lender keeps a book of:", "(1) blue tokens;", words("Provided that it is blue", 800),
                "(2) red tokens.", "(3) This rule shall not apply to a small lender.", FEE)
    [item] = given(d, (1, 2))
    assert item["without"] == [pid(3)] and under(item) == [d.paragraphs[4].text]


def test_the_cap_is_for_each_passage():
    long = [words(f"Provided that it is {c}", 700) for c in ("blue", "red")]
    d = book_of(KEEPS, long[0], FEE, long[1], "7. A token is blue.")
    first, second = given(d, (1,), (3,))
    assert under(first) == [long[0]] and under(second) == [long[1]]


def test_what_is_sure_comes_before_what_may_change_a_rule():
    sure, maybe = (words(start, 700) for start in ("Provided that it is blue", "6. A small lender need not keep one"))
    d = book_of(KEEPS, sure, maybe, "7. A token is blue.")
    got, [prompt] = ask(d, [passage(d, 1, 1)])
    [item] = items(prompt)
    assert under(item) == [sure] and item["without_maybe"] == [pid(3)]  # the two share the cap
    assert "under_maybe" not in item and "without" not in item
    assert (got.left_out, got.may_change_left_out) == ([], [pid(3)])


def test_a_sure_one_of_the_last_passage_comes_before_a_guess_of_the_first():
    rules = [line for n in range(1, 13, 2) for line in (
        f"# {n}", words(f"{n}. A lender keeps the book {n}", 260), words("Provided that it is blue", 120),
        words(f"{n + 1}. A small lender need not keep one", 150))]
    d = book_of(*rules)
    got, [prompt] = ask(d, [passage(d, k, 4 * k - 2) for k in range(1, 7)])
    passages = items(prompt)
    assert [len(under(p)) for p in passages] == [1] * 6 and got.left_out == []
    given_too = [len(p.get("under_maybe", [])) for p in passages]
    assert given_too[0] == 1 and sum(given_too) < 6  # as many as there is room for, from the first on
    assert [p.get("without_maybe") for p in passages] == [
        None if n else [pid(4 * k)] for k, n in enumerate(given_too, 1)]
    assert got.may_change_left_out == [pid(4 * k) for k, n in enumerate(given_too, 1) if not n]


def test_where_the_rule_goes_on_is_said():
    d = book_of("5. A lender keeps a book of:", "(1) blue tokens;", "(2) red tokens;", SMALL, "(3) old tokens.", FEE)
    [item] = given(d, (1, 2))
    assert item["rest"] == pid(3) and under(item) == [SMALL]  # the exception is said once
    [item] = given(d, (1, 3))
    assert item["rest"] == pid(5) and under(item) == [SMALL]
    first, second = given(d, (1, 3), (5,))
    assert "rest" not in first and "rest" not in second


def test_a_paragraph_that_the_passage_cuts_goes_on_at_itself():
    d = book_of("5. A lender keeps a book. It is blue. It is closed at night.", FEE)
    c = dataclasses.replace(passage(d, 1, 1), text="5. A lender keeps a book.", end=25)
    _, [prompt] = ask(d, [c])
    assert items(prompt)[0]["rest"] == pid(1)


def test_where_the_rule_may_go_on_is_said():
    d = book_of("9. The last rule is on books.", "# Short words", "A token is a TKN.")
    assert Rules(d.paragraphs).reach(0).doubt == 2
    [item] = given(d, (1,))
    assert item["rest_maybe"] == pid(3) and "rest" not in item


def test_a_rest_added_or_changed_after_the_date_may_be_one():
    d = book_of("5. A lender keeps a book of:", "(1) blue tokens;", "1[(2) red tokens;]", "(3) old tokens.", FEE,
                "^1 Vide circular dated March 10, 2026.")
    for cut, day, rest, maybe in ((2, date(2026, 3, 9), pid(4), pid(3)), (2, date(2026, 3, 10), pid(3), None),
                                  (4, date(2026, 3, 9), None, None)):
        got, [prompt] = ask(d, [passage(d, 1, 1, cut)], said("A lender keeps a book of:\n(1) blue tokens;"), day=day)
        assert (items(prompt)[0].get("rest"), items(prompt)[0].get("rest_maybe")) == (rest, maybe)
        last = got.claims[0].rules[-1]
        assert (last.goes_on, last.may_go_on) == ((pid(4), pid(3)) if day < date(2026, 3, 10) else (pid(3), None))


def test_a_later_line_of_the_rule_is_named_behind_one_that_was_there():
    d = book_of("5. A lender keeps a book of:", "(1) blue tokens;", "(2) red tokens;", "1[(3) old tokens;]",
                "1[(4) lost tokens.]", FEE, "^1 Vide circular dated March 10, 2026.")
    for day, maybe in ((date(2026, 3, 9), pid(4)), (date(2026, 3, 10), None)):
        got, [prompt] = ask(d, [passage(d, 1, 1, 2)], said("(1) blue tokens;"), day=day)
        assert (items(prompt)[0]["rest"], items(prompt)[0].get("rest_maybe")) == (pid(3), maybe)
        [rule] = got.claims[0].rules
        assert (rule.goes_on, rule.may_go_on) == (pid(3), maybe)


def test_a_later_line_whose_words_on_the_date_are_not_held_may_be_where_the_rule_goes_on():
    d = book_of("5. A lender keeps a book of:", "(1) blue tokens;", "(2) red tokens.", FEE)
    for how in ("SUPERSEDES", "MAY_REPEAL"):  # replaced by then, and of a status that nothing tells
        got, [prompt] = ask(d, [passage(d, 1, 1, 2)], said("(1) blue tokens;"), gone=pid(3), how=how)
        [item], [rule] = items(prompt), got.claims[0].rules
        assert (item.get("rest"), item["rest_maybe"]) == (rule.goes_on, rule.may_go_on) == (None, pid(3))
    last = book_of("9. The last rule is on books.", "# Short words", "A token is a TKN.")  # it may be rule 9's
    for how, maybe in (("SUPERSEDES", pid(3)), ("MAY_REPEAL", pid(3)), ("WITHDRAWN_BY", None)):
        assert given(last, (1,), gone=pid(3), how=how)[0].get("rest_maybe") == maybe


def test_a_rest_not_in_force_is_not_said():
    d = book_of("5. A lender keeps a book of:", "(1) blue tokens;", "(2) red tokens.", FEE)
    [item] = given(d, (1, 2), gone=pid(3))
    assert "rest" not in item


# ------------------------------------------------------------------ the whole prompt


def long_book(rules: int, rule: int, exception: int) -> tuple[Doc, list[Chunk]]:
    lines = [line for n in range(1, rules + 1) for line in (
        words(f"{n}. A lender keeps the book {n}", rule), words(f"Provided that it is not {n}", exception))]
    d = book_of(*lines)
    return d, [passage(d, n, 2 * n - 1) for n in range(1, rules + 1)]


def test_the_whole_prompt_stops_and_names_what_it_leaves_out():
    d, chunks = long_book(6, 300, 400)
    got, [prompt] = ask(d, chunks)
    assert tokens_at_most(prompt) + FRAME_TOKENS <= PROMPT_TOKENS_MAX
    passages = items(prompt)
    assert [p["id"] for p in passages] == [c.chunk_id for c in chunks]  # the passages come first
    whole = [len(under(p)) for p in passages]
    assert whole == sorted(whole, reverse=True) and 0 < sum(whole) < 6  # in the order of the passages
    assert [p.get("without") for p in passages] == [None if n else [pid(2 * k)] for k, n in enumerate(whole, 1)]
    assert got.left_out == [pid(2 * k) for k, n in enumerate(whole, 1) if not n]
    # the next one did not fit: with it the prompt would be too long
    assert tokens_at_most(prompt) + 400 > PROMPT_TOKENS_MAX - FRAME_TOKENS


def test_passages_that_are_too_long_are_left_out_from_the_last():
    d, chunks = long_book(6, 900, 50)
    got, [prompt] = ask(d, chunks)
    assert tokens_at_most(prompt) + FRAME_TOKENS <= PROMPT_TOKENS_MAX
    shown = [p["id"] for p in items(prompt)]
    assert shown == [c.chunk_id for c in chunks[: len(shown)]] and 1 <= len(shown) < 6
    assert [h.chunk_id for h in got.passages] == shown
    assert got.no_room == [c.chunk_id for c in chunks[len(shown):]]


def test_with_a_question_that_leaves_no_room_the_model_is_not_asked():
    d, chunks = long_book(1, 300, 50)
    got, prompts = ask(d, chunks, question="Which book is kept" + " by a lender" * 1300 + "?")
    assert prompts == [] and got.refused and got.passages == []
    assert got.no_room == [chunks[0].chunk_id]
    got, _ = ask(d, chunks)
    assert got.refused and got.no_room == []


def test_a_prompt_leaves_17_tokens_for_the_chat_around_it():
    d = book_of(KEEPS, FEE)
    _, [short] = ask(d, [passage(d, 1, 1)], question="Why" + " a" * 100)
    longest = 100 + 3_696 - 17 - tokens_at_most(short)
    _, [prompt] = ask(d, [passage(d, 1, 1)], question="Why" + " a" * longest)
    assert tokens_at_most(prompt) == 3_696 - 17
    assert ask(d, [passage(d, 1, 1)], question="Why" + " a" * (longest + 1))[1] == []


@pytest.mark.parametrize("seed", range(6))
def test_no_prompt_is_too_long_whatever_the_passages_and_the_reply_are(seed):
    rnd = random.Random(seed)
    d, chunks = long_book(6, rnd.randrange(50, 700), rnd.randrange(5, 760))
    junk = "".join(rnd.choice("aZ9 \u20b9\u0915\"\\<\n") for _ in range(300))
    bad = json.dumps({"claims": [{"text": junk, "chunk_id": junk[:150], "quote": junk[:200]}] * 6, "refuse": False,
                      "need_more": None})
    _, prompts = ask(d, chunks, bad, bad, question=f"Is it {junk}?")
    assert len(prompts) == 2 and prompts[1] != prompts[0]
    for prompt in prompts:
        assert tokens_at_most(prompt) + FRAME_TOKENS <= PROMPT_TOKENS_MAX
    assert "Your last reply could not be used." in prompts[1] and "Reply again, or refuse." in prompts[1]


def test_the_second_prompt_keeps_the_passages_and_tells_what_failed():
    d, chunks = long_book(6, 300, 400)
    _, prompts = ask(d, chunks, said("A lender keeps no book at all."), REFUSE)
    assert [p["id"] for p in items(prompts[1])] == [c.chunk_id for c in chunks]
    assert "A lender keeps no book at all." in prompts[1] and "quote_not_found" in prompts[1]


def test_the_trace_says_how_much_was_given():
    d, chunks = long_book(6, 300, 400)
    got, [prompt] = ask(d, chunks)
    [span] = [s for s in got.trace.spans if s.name == "generate"]
    assert span.counts == {"passages": 6, "exceptions": 6 - len(got.left_out), "left_out": len(got.left_out),
                           "may_change": 0, "may_change_left_out": 0, "tokens_at_most": tokens_at_most(prompt)}
    d = book_of(KEEPS, NEED, words("7. A small lender need not pay a fee", 800), "8. A token is blue.")
    got, _ = ask(d, [passage(d, 1, 1)])
    [span] = [s for s in got.trace.spans if s.name == "generate"]
    assert (span.counts["may_change"], span.counts["may_change_left_out"], span.counts["exceptions"]) == (1, 1, 0)


# ------------------------------------------------------------------ a claim that quotes an exception


def test_a_quote_from_an_exception_is_cited_with_its_own_paragraph():
    d = book_of(KEEPS, "Provided that,", "a small lender may keep a list.", FEE)
    got, _ = ask(d, [passage(d, 1, 1)], said("a small lender may keep a list.", pid(2)))
    [c] = got.claims
    assert (c.chunk_id, c.para_ids, c.quote) == (pid(2), [pid(3)], "a small lender may keep a list.")
    assert d.text[slice(*c.doc_span)] == c.quote
    assert got.exceptions[c.chunk_id].text[slice(*c.span)] == c.quote


def test_a_quote_from_an_exception_goes_through_the_same_checks():
    d = book_of(KEEPS, SMALL, FEE)
    replies = [said("a small lender may keep a book.", pid(2)), said("A lender keeps a book.", pid(2))]
    got, _ = ask(d, [passage(d, 1, 1)], *replies)
    assert got.claims == [] and got.dropped == 2


def test_a_later_rule_that_may_change_the_passage_can_be_quoted_too():
    d = book_of(KEEPS, NEED, "7. A token is blue.")
    got, _ = ask(d, [passage(d, 1, 1)], said("A small lender need not keep one.", pid(2)))
    [c] = got.claims
    assert (c.chunk_id, c.para_ids) == (pid(2), [pid(2)])
    assert got.exceptions == {} and got.may_change[c.chunk_id].text[slice(*c.span)] == c.quote


def test_an_exception_that_was_left_out_cannot_be_quoted():
    d = book_of(KEEPS, words("Provided that a small lender may keep a list", 800), FEE)
    reply = said("a small lender may keep a list", pid(2))
    got, prompts = ask(d, [passage(d, 1, 1)], reply, reply)
    assert got.claims == [] and "unknown_chunk" in prompts[1]


def test_an_exception_with_a_line_not_in_force_is_given_in_two_parts():
    d = book_of(KEEPS, "This rule shall not apply to:", "(1) a small lender;", "(2) a new lender;", "(3) a lost book.",
                FEE)
    got, [prompt] = ask(d, [passage(d, 1, 1)], said("(3) a lost book.", pid(5)), gone=pid(4))
    assert [e["id"] for e in items(prompt)[0]["under"]] == [pid(2), pid(5)]
    assert "a new lender" not in prompt
    assert got.claims[0].para_ids == [pid(5)]


# ------------------------------------------------------------------ what the reader sees

LOOKED_FOR = ("A program searched this document for exceptions to this rule, and it finds only some of them. Rules "
              "that only name this one, or stand under the same heading, are listed apart, unjudged. Before you rely "
              "on it, read the whole rule and the rules around it on RBI's page.")


@pytest.mark.parametrize("behind", [[], [SMALL], [NEED], [SMALL, NEED]])
def test_every_claim_says_that_the_search_finds_only_some_exceptions(behind):
    d = book_of(KEEPS, *behind, "7. A fee is paid.")
    for reply in (said("A lender keeps a book."), *(said(x, pid(2)) for x in behind[:1])):
        [c] = ask(d, [passage(d, 1, 1)], reply)[0].claims
        assert c.looked_for == dataclasses.asdict(c)["looked_for"] == LOOKED_FOR


def test_the_reader_sees_the_exceptions_of_each_quoted_paragraph():
    d = book_of("5. A lender keeps a book of:", "(1) blue tokens;", "Provided that a lost token is left out.",
                "(2) red tokens.", SMALL, "6. Paragraph 5 shall not apply to a new lender.", "7. A fee is paid.")
    quote = "(1) blue tokens;\nProvided that a lost token is left out.\n(2) red tokens."
    got, _ = ask(d, [passage(d, 1, 1, 4)], said(quote.replace("\n", " ")))
    one, _, two = got.claims[0].rules
    assert (one.para_id, two.para_id) == (pid(2), pid(4))
    assert [(x.para_ids, x.text, x.far, x.read) for x in two.limits] == [
        ([pid(5)], SMALL, False, True), ([pid(6)], d.paragraphs[5].text, True, True)]
    assert [x.para_ids for x in one.limits] == [[pid(6)]] and two.may_change == []
    assert [(x.para_ids, x.text, x.far, x.read) for x in one.may_change] == [([pid(5)], SMALL, False, True)]


def test_the_reader_sees_what_may_change_a_rule_apart_from_what_limits_it():
    d = book_of(KEEPS, SMALL, "6. The above shall not apply:", "(1) to a new lender;",
                "(2) where paragraph 5 does not apply.", "7. A small lender need not keep one.", "8. A token is blue.")
    got, _ = ask(d, [passage(d, 1, 1)], said("A lender keeps a book."))
    [rule] = got.claims[0].rules
    assert [(x.para_ids, x.far, x.read) for x in rule.limits] == [([pid(2)], False, True), ([pid(5)], True, True)]
    # what limits the rule for sure is not said again
    assert [(x.para_ids, x.far, x.read) for x in rule.may_change] == [
        ([pid(3), pid(4)], True, True), ([pid(6)], True, True)]
    assert [x.text for x in rule.may_change] == ["\n".join(p.text for p in d.paragraphs[2:4]), d.paragraphs[5].text]
    assert rule.goes_on is None


def test_the_rules_that_are_only_listed_are_for_the_reader_and_change_no_byte_of_a_prompt():
    seen = []
    for number, heading in (("5", "Fees"), ("8", "Fees"), ("8", "Books")):
        d = book_of("# Books", KEEPS, SMALL, NEED, f"# {heading}", f"7. A clerk signs the book of paragraph {number}.",
                    "# Tokens", "8. A token is blue.")
        if heading == "Books":  # the clerk's rule stands under the same heading, which is given once
            d = book_of(*(p.text if p.kind != "heading" else f"# {p.text}" for p in d.paragraphs if p.ordinal != 5))
        clerk = next(p.para_id for p in d.paragraphs if "clerk" in p.text)
        got, prompts = ask(d, [passage(d, 1, 2), passage(d, 2, len(d.paragraphs))], said("A cat is kept."),
                           said("A lender keeps a book."))
        [rule] = got.claims[0].rules
        seen.append(([x == [clerk] for x in (rule.named_in, rule.same_heading)], [p.encode() for p in prompts]))
        assert len(prompts) == 2 and not any(clerk in p or "clerk" in p for p in prompts)
        assert [x.text for x in (*rule.limits, *rule.may_change)] == [SMALL, NEED]
    listed, prompts = zip(*seen)
    assert listed == ([True, False], [False, False], [False, True])
    assert prompts[0] == prompts[1] == prompts[2]


@pytest.mark.parametrize("listed", ["named_in", "same_heading"])
def test_no_prompt_is_made_with_the_rules_that_are_only_listed(monkeypatch, listed):
    monkeypatch.setattr(Limits, listed, lambda *_: pytest.fail("asked for a prompt"))
    [item] = given(book_of("# Books", KEEPS, SMALL, "6. A clerk signs the book of paragraph 5."), (2,))
    assert item["under"] == [{"id": pid(3), "text": SMALL}]


def test_the_reader_sees_an_exception_that_the_model_was_not_given():
    d = book_of(KEEPS, words("Provided that it is blue", 800), FEE)
    got, [prompt] = ask(d, [passage(d, 1, 1)], said("A lender keeps a book."))
    assert "under" not in items(prompt)[0]
    [limit] = got.claims[0].rules[0].limits
    assert (limit.para_ids, limit.text, limit.read) == ([pid(2)], d.paragraphs[1].text, False)


def test_an_exception_of_which_the_model_was_given_a_part_was_not_read():
    d = book_of(KEEPS, "Provided that a small lender keeps:", words("(a) a list", 800), FEE)
    got, [prompt] = ask(d, [passage(d, 1, 1, 2)], said("A lender keeps a book."))
    assert items(prompt)[0]["without"] == [pid(3)]
    assert [(x.para_ids, x.read) for x in got.claims[0].rules[0].limits] == [([pid(2), pid(3)], False)]


def test_the_reader_sees_the_line_that_opens_the_list_of_an_exception():
    d = book_of(KEEPS, "6. These lenders have it easier:", "(a) small ones: paragraph 5 shall not apply to them;",
                "(b) new ones: they pay no fee.", "7. A fee is paid.")
    got, _ = ask(d, [passage(d, 1, 1)], said("A lender keeps a book."))
    [limit] = got.claims[0].rules[0].limits
    assert limit.openers == [(pid(2), d.paragraphs[1].text)]


def test_the_reader_is_told_where_the_rule_goes_on():
    d = book_of("5. A lender keeps a book of:", "(1) blue tokens;", "(2) red tokens;", SMALL, "(3) old tokens.", FEE)
    for quote, exceptions, goes_on in (("(1) blue tokens;", [], pid(3)), ("(2) red tokens;", [[pid(4)]], pid(5)),
                                       ("(3) old tokens.", [], None)):
        got, _ = ask(d, [passage(d, 1, 1, 5)], said(quote))
        [rule] = got.claims[0].rules
        assert [x.para_ids for x in rule.limits] == exceptions
        assert (rule.goes_on, rule.may_go_on) == (goes_on, None)


def test_the_reader_is_told_where_the_rule_may_go_on():
    d = book_of("9. The last rule is on books.", "# Short words", "A token is a TKN.")
    got, _ = ask(d, [passage(d, 1, 1)], said("The last rule is on books."))
    assert [(r.goes_on, r.may_go_on) for r in got.claims[0].rules] == [(None, pid(3))]


def test_what_the_reader_sees_does_not_hang_on_what_the_model_says():
    d = book_of(KEEPS, SMALL, FEE)
    texts = ("A book is kept by everyone, with no exception.", "Small lenders may keep a list instead.")
    first, second = (ask(d, [passage(d, 1, 1)], said("A lender keeps a book.", text=t))[0] for t in texts)
    assert first.claims[0].rules == second.claims[0].rules
    assert first.claims[0].rules[0].limits[0].text == SMALL
