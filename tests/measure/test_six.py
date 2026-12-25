"""Six questions worked out by hand, from the replies of both sides to the figures and intervals.

======  =============================  ==============================================  =========================
        asked                          plain                                           ours
======  =============================  ==============================================  =========================
Q1      trap, 2026: the fee            says ₹300, from the circular of 2011            ₹500, from the rule
Q2      trap, 2026: complaints         the old rule, and says it was replaced; the     the old rule, thrown
                                       new one too                                     away; then the new one
Q3      2015: passenger lists          quotes the Directions of 2024, in which the     quotes the circular
                                       sentence is that of the circular
Q4      2015: the fee                  says ₹500, from the Directions of 2024          the same, thrown away
                                                                                       twice: a refusal
Q5      a fact: life jackets           the rule without its proviso                    both, and one claim whose
                                                                                       quote is nowhere
Q6      not on the pages               no JSON, then a rule on water taxis             refuses
======  =============================  ==============================================  =========================

The main comparison is over Q1 to Q5, which have an answer. For "states a rule that did not apply" plain
has 1 0 0 1 0 there and ours 0 0 0 0 0. No two of them share a rule. So an interval of n questions with k
ones is read off the binomial distribution with k/n: the least number of ones that at least 2.5% of all
draws do not exceed, and the least that 97.5% do not.

- 2 of 5: P(0) = 7.8%, P(at most 3) = 91.3%, P(at most 4) = 99.0%. So 0 to 4 of 5.
- 4 of 5: P(at most 1) = 0.7%, P(at most 2) = 5.8%, P(at most 4) = 67.2%. So 2 to 5 of 5.
- 1 of 5: P(0) = 32.8%, P(at most 2) = 94.2%, P(at most 3) = 99.3%. So 0 to 3 of 5.
- 1 of 2: P(0) = 25%, P(at most 1) = 75%. So 0 to 2 of 2.
- 0 of 5: the exact interval ends at 1 - 0.025 ** (1/5) = 0.522; of 2, at 1 - 0.025 ** (1/2) = 0.842.

The exact test: two of the five groups differ, both to the disadvantage of plain. Of the four ways their
signs can fall, two are as far from 0. So p = 0.5, and no difference is shown.
"""

from __future__ import annotations

import hashlib
import json

import pytest
from fakes import System, index, paragraphs
from small import (
    ANSWERED,
    FEE,
    GRAPH,
    JACKETS,
    LISTS,
    NOW,
    OLD_FEE,
    PROVISO,
    REFUSE,
    SNAP,
    SOONER,
    TAXI,
    THEN,
    claim,
    question,
    reply,
    result,
)

from inforce.measure import run as R
from inforce.measure.given import Call
from inforce.measure.material import Material
from inforce.measure.search import ROWS

MD_LISTS, MD_FEE, MD_JACKETS, MD_PROVISO, MD_TAXI, MD_ANSWERED = (f"rbi:md:10#{n:04d}" for n in range(1, 7))
OLD_LISTS, C_FEE, NEW = "rbi:nt:5#0001", "rbi:nt:5#0002", "rbi:nt:20#0002"
Q = [
    question("What does a mooring permit cost?", "trap", NOW, "rbi:md:10/0002", trap="rbi:nt:5/0002"),
    question("How soon is a complaint dealt with?", "trap", NOW, "rbi:nt:20/0002", trap="rbi:md:10/0006"),
    question("How long were passenger lists kept?", "in_force_temporal", THEN, "rbi:nt:5/0001"),
    question("What did a mooring permit cost?", "in_force_temporal", THEN, "rbi:nt:5/0002"),
    question("How often are life jackets looked at?", "single_fact", NOW, "rbi:md:10/0003"),
    question("What is the fine for sailing at night?", "unanswerable", NOW),
]


def words(text: str) -> str:
    """A rule without its number."""
    return text.split(". ", 1)[1] if text[0].isdigit() else text


# the passages that each side is shown, and what the model replies, in turn
PLAIN = [
    ([C_FEE, MD_FEE], [reply(claim(C_FEE, words(OLD_FEE), "It costs ₹300."))]),
    ([MD_ANSWERED, NEW], [reply(claim(MD_ANSWERED, words(ANSWERED), "Fifteen days, but this was replaced."),
                                claim(NEW, words(SOONER), "Seven days."))]),
    ([MD_LISTS], [reply(claim(MD_LISTS, LISTS, "Eighteen months."))]),
    ([MD_FEE], [reply(claim(MD_FEE, words(FEE), "It cost ₹500."))]),
    ([MD_JACKETS], [reply(claim(MD_JACKETS, words(JACKETS), "Every six months."))]),
    ([MD_TAXI], ["Sorry.", reply(claim(MD_TAXI, words(TAXI), "One for each passenger."))]),
]
OURS = [
    ([MD_FEE, MD_TAXI], [reply(claim(MD_FEE, words(FEE), "It costs ₹500."))]),
    ([MD_ANSWERED, NEW], [reply(claim(MD_ANSWERED, words(ANSWERED), "Fifteen days.")),
                          reply(claim(NEW, words(SOONER), "Seven days."))]),
    ([OLD_LISTS], [reply(claim(OLD_LISTS, LISTS, "Eighteen months."))]),
    ([MD_FEE, C_FEE], [reply(claim(MD_FEE, words(FEE), "It cost ₹500."))] * 2),
    ([MD_JACKETS, MD_PROVISO], [reply(
        claim(MD_JACKETS, words(JACKETS), "Every six months."), claim(MD_PROVISO, PROVISO, "Small ones: a year."),
        claim(MD_JACKETS, "the operator shall do so every single week", "Every week."))]),
    ([MD_TAXI], [REFUSE]),
]


class Script(System):
    def _reply_to(self, prompt: str) -> str:
        side = PLAIN if '"issued"' in prompt else OURS
        (n,) = [n for n, it in enumerate(Q) if it.question in prompt]
        return self.left[side is OURS, n].pop(0)

    def ask(self, prompt: str) -> tuple[str, Call]:
        self.asked.append(("", ""))
        return self._reply_to(prompt), Call(1000, 50, 10.0)


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    items = sorted(Q, key=lambda it: it.id)
    system = Script(items)
    system.left = {(ours, n): list(replies) for ours, side in ((False, PLAIN), (True, OURS))
                   for n, (_, replies) in enumerate(side)}

    def search(it, *_):
        plain, ours = (result(*side[Q.index(it)][0]) for side in (PLAIN, OURS))
        return {row: ours if row == "in_force" else plain for row in ROWS}

    tmp = tmp_path_factory.mktemp("six")
    with pytest.MonkeyPatch.context() as m:
        m.setattr(R, "search", search)
        m.setattr(R, "commit", lambda: "c" * 40)
        path = R.run(Material("invented", items, SNAP, GRAPH, index(paragraphs(SNAP))), system, "test",
                     kept_dir=tmp / "kept", out_dir=tmp / "out", say=lambda _: None)
    assert not any(system.left.values())  # every reply was asked for
    return json.loads(path.read_text())


def test_each_answer(got):
    def row(n: int, side: str, *names: str) -> list:
        return [got["counts"][Q[n].id][side][k] for k in names]

    three = ("did_not_apply", "quotes_old", "trap", "cites")
    assert [row(n, "plain", *three) for n in range(4)] == [
        [1, 1, 1, 0], [0, 0, 0, 1], [0, 1, None, 0], [1, 1, None, 0]]
    assert [row(n, "ours", *three) for n in range(4)] == [
        [0, 0, 0, 1], [0, 0, 0, 1], [0, 0, None, 1], [0, 0, None, 0]]
    assert [row(n, "ours", "not_in_force", "refused") for n in range(4)] == [
        [0, None], [1, None], [0, None], [2, "claims"]]
    assert row(4, "plain", "exceptions", "left_out", "leaves_out", "cites") == [1, 1, 1, 1]
    assert row(4, "ours", "exceptions", "left_out", "leaves_out", "cites", "dropped") == [1, 0, 0, 1, 1]
    assert row(5, "plain", "bad_replies", "refused", "refuses_rightly", "refuses_wrongly") == [1, None, 0, None]
    assert row(5, "ours", "bad_replies", "refused", "refuses_rightly", "cites") == [0, "model", 1, None]


HALF, LESS = (1 / 2, 0, 1), (-1 / 2, -1, 0)
NONE, BOTH, SAME = (0, 0, 0.8419), (1, 0.1581, 1), (0, -0.8419, 0.8419)


@pytest.mark.parametrize("name, figure, plain, ours, difference", [
    ("traps", "did_not_apply", HALF, NONE, HALF),  # Q1
    ("traps", "old_told", HALF, NONE, HALF),  # Q2
    ("traps", "quotes_old", HALF, NONE, HALF),
    ("traps", "trap", HALF, NONE, HALF),
    ("traps", "cites", HALF, BOTH, LESS),
    ("traps", "refuses_wrongly", NONE, NONE, SAME),
    ("past_dates", "did_not_apply", HALF, NONE, HALF),  # Q4
    ("past_dates", "old_told", NONE, NONE, SAME),
    ("past_dates", "quotes_old", BOTH, NONE, (1, 1 - 2 * 0.8419, 1)),  # Q3 too, in words that applied
    ("past_dates", "cites", NONE, HALF, LESS),
    ("past_dates", "refuses_wrongly", NONE, HALF, LESS),
])
def test_the_figures_on_traps_and_on_past_dates(got, name, figure, plain, ours, difference):
    table = got["tables"][name]
    assert table["questions"] == 2
    for side, want in (("plain", plain), ("ours", ours), ("difference", difference)):
        s = table["answers"][side][figure]
        assert (s["value"], s["lo"], s["hi"]) == pytest.approx(want, abs=1e-4), side
        assert s["n"] == 2
    if name == "past_dates":
        assert table["answers"]["plain"]["trap"]["n"] == 0


def test_the_other_two(got):
    table = got["tables"]["others"]
    assert table["questions"] == 2
    values = {side: {k: v["value"] for k, v in table["answers"][side].items()} for side in ("plain", "ours")}
    assert values["plain"] == {"did_not_apply": 0, "old_told": 0, "quotes_old": 0, "unknown": 0, "trap": None, "cites": 1,
                               "cites_all": 1, "leaves_out": 0.5, "refuses_rightly": 0, "refuses_wrongly": 0}
    assert values["ours"] == {**values["plain"], "leaves_out": 0, "refuses_rightly": 1}


def test_the_sums(got):
    names = ("claims", "dropped", "not_in_force", "bad_replies", "exceptions", "left_out", "read")
    traps, past, others = (got["tables"][t]["sums"] for t in ("traps", "past_dates", "others"))
    assert [traps["plain"][k] for k in names] == [3, 0, 0, 0, 0, 0, 4]
    assert [traps["ours"][k] for k in names] == [2, 0, 1, 0, 0, 0, 4]
    assert [past["plain"][k] for k in names] == [2, 0, 0, 0, 0, 0, 2]
    assert [past["ours"][k] for k in names] == [1, 0, 2, 0, 0, 0, 3]
    assert [others["plain"][k] for k in names] == [2, 0, 0, 1, 1, 1, 2]
    assert [others["ours"][k] for k in names] == [2, 1, 0, 0, 1, 0, 3]


def test_the_main_comparison(got):
    """Over the five questions that have an answer."""
    def three(s):
        return s["value"], s["lo"], s["hi"]

    main = got["main"]
    assert (main["n"], main["groups"], main["plain"], main["ours"]) == (5, 5, 2, 0)
    assert main["types"] == {"trap": 2, "in_force_temporal": 2, "single_fact": 1}
    assert three(main["difference"]) == pytest.approx((2 / 5, 0, 4 / 5))
    assert main["p"] == 0.5 and main["verdict"] == "not_shown" and main["least_to_show"] is None
    # plain cites what is needed for Q2 and Q5, ours for all but Q4, which it refuses
    assert main["answered"] == {"plain": 5, "ours": 4} and main["cited"] == {"plain": 2, "ours": 4}
    assert three(main["cites"]["plain"]) == pytest.approx((2 / 5, 0, 4 / 5))
    assert three(main["cites"]["ours"]) == pytest.approx((4 / 5, 2 / 5, 1))
    assert three(main["cites"]["difference"]) == pytest.approx((-2 / 5, -4 / 5, 0))
    assert three(main["refused_wrongly"]["plain"]) == pytest.approx((0, 0, 0.5218), abs=1e-4)
    assert three(main["refused_wrongly"]["ours"]) == pytest.approx((1 / 5, 0, 3 / 5))


def test_the_search(got):
    """Plain finds what is needed for Q1 and Q2 in the second place, and for Q3 and Q4 not at all. All
    its four questions have an old rule among the passages. Ours finds it for all of them, for Q1 and Q3
    first, and has an old rule there for Q2 and Q4."""
    def values(name: str, row: str) -> tuple:
        figures = got["tables"][name]["search"][row]["figures"]
        return tuple(figures[k]["value"] for k in ("all_at_5", "first", "old_at_5"))

    assert values("traps", "issued_by") == (1, 0.5, 1)
    assert values("past_dates", "issued_by") == (0, 0, 1)
    assert values("traps", "in_force") == values("past_dates", "in_force") == (1, 0.75, 0.5)
    less = got["tables"]["past_dates"]["search"]["in_force"]["less_above"]["first"]
    assert less["value"] == 0.75  # less the row above, which is that of plain
    assert got["tables"]["traps"]["search"]["keywords"]["less_above"] is None


def test_what_it_took(got):
    assert got["cost"]["plain"] == {"answers": 6, "calls": 7, "seconds": 70, "seconds_median": 10,
                                    "seconds_max": 20, "tokens_in": 7000, "tokens_out": 350,
                                    "tokens_in_max": 1000, "tokens_out_max": 50}
    assert got["cost"]["ours"]["calls"] == 8


def test_the_examples(got):
    def first(*fits: int) -> str:
        return min((Q[n].id for n in fits), key=lambda i: hashlib.sha256(f"4563:{i}".encode()).hexdigest())

    assert got["examples"] == {"only_plain": first(0, 3), "ours_worse": None, "neither": first(1, 4)}
