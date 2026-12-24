"""Which questions stay together, and which part of the set they go to.

The pages are invented. A question here is only what the draw looks at: its type, its quotes and the
exceptions beside it.
"""

from __future__ import annotations

import itertools
import random
from collections import Counter
from datetime import date

from inforce.eval.gold import QUOTAS, Citation, GoldItem, make_id
from inforce.eval.parts import parts, together
from inforce.models import Doc, Paragraph


def page(doc_id: str, *blocks: tuple[str | None, str]) -> Doc:
    """A document of paragraphs, each with its number or None; a text that starts with # is a
    heading."""
    paras, at = [], 0
    for n, (number, text) in enumerate(blocks, 1):
        kind, text = ("heading", text[2:]) if text.startswith("# ") else ("text", text)
        paras.append(Paragraph(para_id=f"{doc_id}/{n:04d}", doc_id=doc_id, ordinal=n, number=number,
                               chapter=None, section=None, kind=kind, text=text, start=at,
                               end=at + len(text)))
        at += len(text) + 1
    return Doc(doc_id=doc_id, kind=doc_id.split(":")[1], rbi_id=int(doc_id.rsplit(":", 1)[1]),
               refs=[], title=f"Invented {doc_id}", issued=date(2025, 1, 1),
               effective=date(2025, 1, 1), version_date=date(2025, 1, 1), entity_types=["nbfc"],
               listed_status="current", parent_ids=[], paragraphs=paras)


FERRY = page(
    "rbi:md:810",
    (None, "# Chapter I"),
    ("1", "1. A ferry shall carry a bell and a lamp."),
    ("(1)", "(1) The bell is rung on leaving."),
    (None, "# Case 1"),
    (None, "On a foggy day the bell is rung twice."),
    ("2", "2. The captain shall sleep eight hours before a night crossing of the wide river."),
    (None, "Provided that a relief captain may sleep less."),
    ("3", "3. A dog travels free."),
)
# rule 2 as it was before, and a rule that has seven of its words in a row
OLD = page("rbi:nt:81", (
    "1", "1. The captain shall sleep six hours before a night crossing of the wide river."))
SEVEN = page("rbi:nt:82", ("1", "1. No cook may work before a night crossing of the wide."))
DOCS = {d.doc_id: d for d in (FERRY, OLD, SEVEN)}
SLEEP = Citation("rbi:md:810", "sleep eight hours before a night crossing of the wide river")
OLD_SLEEP = Citation("rbi:nt:81", "sleep six hours before a night crossing of the wide river")


def ask(question: str, *quotes: str | Citation, type: str = "single_fact", beside=(),
        old: Citation | None = None, **provenance) -> GoldItem:
    cited = [q if isinstance(q, Citation) else Citation("rbi:md:810", q) for q in quotes]
    return GoldItem(
        id=make_id(question), question=question, type=type, as_of=date(2026, 6, 1), entity="nbfc",
        answer="Invented.", citations=cited, trap_source=old,
        provenance={**provenance, **({"beside": list(beside)} if beside else {})})


def groups(*items: GoldItem) -> list[set[str]]:
    return sorted(({i.question for i in g} for g in together(items, DOCS)), key=sorted)


# ------------------------------------------------------------------ who stays together


def test_one_numbered_rule_ties_whichever_paragraph_is_quoted():
    assert groups(ask("a", "carry a bell"), ask("b", "rung on leaving"),
                  ask("c", "dog travels free")) == [{"a", "b"}, {"c"}]


def test_a_heading_inside_a_rule_does_not_end_it():
    assert groups(ask("a", "carry a bell"), ask("b", "the bell is rung twice")) == [{"a", "b"}]


def test_an_older_version_of_a_rule_ties_by_its_words():
    # nine words in a row are the same, in two documents that nothing links
    assert groups(ask("a", SLEEP), ask("b", OLD_SLEEP)) == [{"a", "b"}]
    seven = Citation("rbi:nt:82", "before a night crossing of the wide")
    assert groups(ask("a", SLEEP), ask("b", seven)) == [{"a"}, {"b"}]


def test_the_old_rule_of_a_trap_and_an_exception_left_out_tie_too():
    trap = ask("trap", "dog travels free", type="trap", old=OLD_SLEEP)
    assert groups(trap, ask("then", OLD_SLEEP)) == [{"trap", "then"}]
    beside = ask("bell", "carry a bell", beside=["rbi:md:810/0007"])
    assert groups(beside, ask("sleep", SLEEP)) == [{"bell", "sleep"}]
    gone = [ask(q, quote, beside=["rbi:md:810/0099"]) for q, quote in (
        ("bell", "carry a bell"), ("dog", "dog travels free"))]
    assert groups(*gone) == [{"bell", "dog"}]


def test_ties_carry_on_from_question_to_question():
    chain = [ask("a", "carry a bell"), ask("b", "rung on leaving", "dog travels free"),
             ask("c", "A dog travels")]
    for order in itertools.permutations(chain):
        assert groups(*order) == [{"a", "b", "c"}]


def test_a_question_without_an_answer_stands_by_itself():
    found = {"prechecks": {"found": [{"doc_id": "rbi:md:810", "para_ids": ["rbi:md:810/0002"]}]}}
    none = [ask(q, type="unanswerable", **found) for q in "ab"]
    assert groups(*none, ask("c", "carry a bell")) == [{"a"}, {"b"}, {"c"}]


# ------------------------------------------------------------------ where they go


def full_set() -> list[GoldItem]:
    return [ask(f"{t} {n}", type=t) for t, n_type in QUOTAS.items() for n in range(n_type)]


def count(items, split: str, given) -> Counter:
    return Counter(i.type for i in items if given[i.id]["split"] == split)


def test_three_in_ten_of_each_type_are_for_development():
    items = full_set()
    given = parts(items, DOCS)
    assert count(items, "dev", given) == {**dict.fromkeys(QUOTAS, 3), "single_fact": 5}
    assert count(items, "test", given).total() == 40
    assert {g["group"] for g in given.values()} == {None}


def test_a_group_goes_to_one_part_whole_and_is_named_after_its_first_id():
    bell = [ask(f"bell {n}", "carry a bell") for n in range(2)]
    items = [*(i for i in full_set() if i.question not in ("single_fact 0", "single_fact 1")), *bell]
    for seed in range(40):
        given = parts(items, DOCS, seed=seed)
        assert len({given[i.id]["split"] for i in bell}) == 1
        assert {given[i.id]["group"] for i in bell} == {min(i.id for i in bell)}
        assert count(items, "dev", given)["single_fact"] == 5  # there is always room for a pair


def test_a_group_without_room_leaves_development_short():
    # nine questions of which seven stay together: three would fit, so two are left for development
    items = [*(ask(f"bell {n}", "carry a bell", type="trap") for n in range(7)),
             *(ask(f"other {n}", type="trap") for n in range(2))]
    given = parts(items, DOCS)
    assert count(items, "dev", given) == {"trap": 2} and count(items, "test", given) == {"trap": 7}


def test_the_order_of_the_answers_does_not_matter():
    items = [*full_set()[:40], ask("a", "carry a bell"), ask("b", "rung on leaving"),
             ask("c", SLEEP, type="trap", old=OLD_SLEEP), ask("d", OLD_SLEEP, type="multi_hop")]
    given = parts(items, DOCS)
    for seed in range(20):
        shuffled = random.Random(seed).sample(items, len(items))
        assert parts(shuffled, DOCS) == given


def test_the_draw_is_fixed():
    # what the seed gives today it must give next year too, on any machine
    items = [ask(f"question {n}") for n in range(10)]
    given = parts(items, DOCS)
    assert [i.question for i in items if given[i.id]["split"] == "dev"] == [
        "question 4", "question 5", "question 9"]
    assert parts(items, DOCS, seed=1) != given
