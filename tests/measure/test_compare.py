"""Shares, differences and the one main comparison, against numbers worked out by hand.

A draw of n questions of which k have the value 1 gives a binomial number of ones. So the ends of the
interval that 10,000 draws estimate can be read off the binomial distribution. Questions that share a rule
are drawn together, so there n is the number of groups."""

from __future__ import annotations

from itertools import product
from math import comb

import numpy as np
import pytest
from small import NOW, question

from inforce.eval.gold import QUOTAS
from inforce.eval.metrics import bootstrap_ci
from inforce.measure.compare import (
    BESIDE,
    difference,
    exact_test,
    least_to_show,
    main_comparison,
    share,
)

ANSWERABLE = [t for t in QUOTAS if t != "unanswerable"]


def alone(n: int) -> list[int]:
    """The groups of ``n`` questions that share no rule."""
    return list(range(n))


def binomial_quantiles(n: int, k: int) -> tuple[float, float]:
    """The smallest shares of ones with at least 2.5% and 97.5% of all draws at or below them."""
    p, total, out = k / n, 0.0, []
    for x in range(n + 1):
        total += comb(n, x) * p**x * (1 - p) ** (n - x)
        out += [x / n] * sum(total >= q for q in (0.025, 0.975)[len(out) :])
    return out[0], out[1]


@pytest.mark.parametrize("ones, n, lo, hi", [
    (4, 6, 2 / 6, 1.0),   # P(at most 1) = 0.018, at most 2 = 0.100, at most 5 = 0.912
    (3, 6, 1 / 6, 5 / 6),  # P(0) = 0.016, at most 1 = 0.109, at most 4 = 0.891, at most 5 = 0.984
    (6, 12, 3 / 12, 9 / 12),
])
def test_a_share_with_its_interval(ones, n, lo, hi):
    assert binomial_quantiles(n, ones) == pytest.approx((lo, hi))
    got = share([1] * ones + [0] * (n - ones), alone(n))
    assert (got["value"], got["n"], got["exact"]) == (pytest.approx(ones / n), n, False)
    assert (got["lo"], got["hi"]) == pytest.approx((lo, hi))


@pytest.mark.parametrize("value, n, lo, hi", [
    (0, 12, 0, 0.265), (1, 12, 0.735, 1), (0, 40, 0, 0.088), (0, 1, 0, 0.975), (0.5, 12, 0.368, 0.632),
])
def test_where_all_are_alike_the_exact_interval_stands(value, n, lo, hi):
    got = share([value] * n, alone(n))
    assert got["exact"] and got["value"] == value
    assert (got["lo"], got["hi"]) == pytest.approx((lo, hi), abs=6e-4)
    # the chance of seeing n alike is 2.5% if one in ``b`` is not
    b = 1 - 0.025 ** (1 / n)
    assert (1 - b) ** n == pytest.approx(0.025)


# ------------------------------------------------------------------ questions that share a rule


def test_the_interval_draws_groups_and_not_questions():
    """Twelve questions in six pairs, three of them wrong: as wide as three of six and not as six of
    twelve."""
    values, pairs = [1, 1] * 3 + [0, 0] * 3, [n // 2 for n in range(12)]
    got = share(values, pairs)
    assert (got["value"], got["n"]) == (0.5, 12)
    assert (got["lo"], got["hi"]) == pytest.approx(binomial_quantiles(6, 3))
    assert binomial_quantiles(6, 3) != pytest.approx(binomial_quantiles(12, 6))
    less = difference(values, [0] * 12, pairs)
    assert (less["lo"], less["hi"]) == pytest.approx(binomial_quantiles(6, 3))


def test_a_group_counts_with_all_its_questions():
    """One group of three, all wrong, and two questions alone. Of the 27 draws of three groups 8 have no
    wrong one, and 1 has nothing else. So 0 is not ruled out, nor is 1."""
    got = share([1, 1, 1, 0, 0], ["g", "g", "g", "a", "b"])
    assert got["value"] == pytest.approx(3 / 5)  # of the questions, as it is printed
    assert (got["lo"], got["hi"]) == (0, 1)


def test_the_exact_interval_goes_by_the_groups_too():
    got = share([0] * 12, [n // 2 for n in range(12)])
    assert got["exact"] and got["n"] == 12 and got["hi"] == pytest.approx(1 - 0.025 ** (1 / 6))
    six_pairs = difference([1] * 12, [0] * 12, [n // 2 for n in range(12)])
    assert (six_pairs["lo"], six_pairs["hi"]) == pytest.approx((0.0814, 1), abs=1e-4)


def test_where_no_rule_is_shared_it_is_the_interval_of_single_questions():
    for seed in range(20):
        values = np.random.default_rng(seed).integers(0, 3, 30) / 2
        want, got = bootstrap_ci(values), share([float(v) for v in values], alone(30))
        assert (got["value"], got["lo"], got["hi"]) == pytest.approx((want["mean"], want["lo"], want["hi"]))


def test_questions_that_a_figure_does_not_concern_are_left_out():
    """Before the draw, so that none can draw only such questions."""
    assert share([None, 1, None, 0], "abcd") == share([1, 0], "bd")
    assert share([1, None, 0], "aab") == share([1, 0], "ab")
    assert share([None, None], "ab") == {"value": None, "n": 0, "lo": None, "hi": None, "exact": False}
    got = difference([1, None, 1, 0], [0, 1, None, 0], "abcd")
    assert (got["value"], got["n"]) == (0.5, 2)


def test_a_group_for_each_question_is_asked_for():
    with pytest.raises(ValueError):
        share([1, 0, 1], "ab")


def test_a_difference_keeps_the_two_values_of_a_question_together():
    a, b = [1, 1, 1, 0, 0, 0], [1, 1, 0, 0, 0, 0]  # they differ on one question of six
    got = difference(a, b, alone(6))
    assert (got["value"], got["lo"], got["hi"]) == pytest.approx((1 / 6, 0, 3 / 6))
    assert binomial_quantiles(6, 1) == pytest.approx((0, 3 / 6))
    assert difference(b, a, alone(6))["hi"] == pytest.approx(0)


def test_no_difference_at_all_is_not_certain_either():
    got = difference([1, 0] * 6, [1, 0] * 6, alone(12))
    assert got["exact"] and got["value"] == 0
    assert (got["lo"], got["hi"]) == pytest.approx((-0.265, 0.265), abs=6e-4)
    got = difference([1] * 12, [0] * 12, alone(12))
    assert (got["value"], got["hi"]) == (1, 1) and got["lo"] == pytest.approx(1 - 2 * 0.2646, abs=6e-4)


# ------------------------------------------------------------------ the exact test


@pytest.mark.parametrize("plain, ours, p", [
    (0, 0, 1), (1, 0, 1), (4, 0, 0.125), (5, 0, 0.0625), (6, 0, 0.03125), (7, 1, 0.0703125),
    (8, 1, 0.0390625), (0, 6, 0.03125), (3, 3, 1),
])
def test_the_exact_test_is_the_sign_test_where_no_rule_is_shared(plain, ours, p):
    diffs = [1] * plain + [-1] * ours + [0] * 4
    assert exact_test(diffs, alone(len(diffs))) == pytest.approx(p)


def test_questions_that_share_a_rule_stay_on_one_side():
    """Six to nothing, but two and two of the six share a rule: four groups, so 2 of 16."""
    diffs, groups = [1] * 6 + [0], ["a", "a", "b", "b", "c", "d", "e"]
    assert exact_test(diffs, groups) == pytest.approx(2 / 16)


def test_the_exact_test_counts_every_way_the_signs_can_fall():
    rng = np.random.default_rng(3)
    for _ in range(300):
        n = int(rng.integers(1, 14))
        diffs, groups = rng.integers(-1, 2, n).tolist(), rng.integers(0, 9, n).tolist()
        sums = [sum(d for d, g in zip(diffs, groups, strict=True) if g == k) for k in set(groups)]
        ways = [abs(sum(s * x for s, x in zip(signs, sums, strict=True)))
                for signs in product((1, -1), repeat=len(sums))]
        want = sum(w >= abs(sum(sums)) for w in ways) / len(ways)
        assert exact_test(diffs, groups) == pytest.approx(want), (diffs, groups)


def test_if_all_go_one_way_only_the_number_of_groups_counts():
    for groups in ("abcdef", "aabbccddeeff", "aaaaaaaabcdef"):
        assert exact_test([1] * len(groups), groups) == 2 / 2**6, groups


def test_as_many_groups_as_there_are_questions_can_be_counted_out():
    assert exact_test([1] * 60, alone(60)) == 2 / 2**60
    assert exact_test([1] * 20 + [-1] * 20, alone(40)) == pytest.approx(1)


def test_a_group_that_is_even_counts_for_neither_side():
    assert exact_test([1, -1, 1], ["a", "a", "b"]) == 1


# ------------------------------------------------------------------ the main comparison


def rows(values: list[int], cites: list[int] | None = None, refused: list[str | None] | None = None):
    n = len(values)
    return [{"did_not_apply": v, "cites": c, "refused": r, **dict.fromkeys(BESIDE, 0)} for v, c, r in
            zip(values, cites or [1] * n, refused or [None] * n, strict=True)]


def compared(plain: list[int], ours: list[int], groups: list | None = None, **kw):
    items = [question(f"Question {n}?", ANSWERABLE[n % 5], NOW, "rbi:md:10/0002",
                      group=groups[n] if groups else None) for n in range(len(plain))]
    sides = {"plain": rows(plain, **kw.get("plain_kw", {})), "ours": rows(ours, **kw.get("ours_kw", {}))}
    return main_comparison(items, {s: {it.id: r for it, r in zip(items, given, strict=True)}
                                   for s, given in sides.items()})


def test_six_to_nothing_of_35_shows_a_difference_and_five_does_not():
    got = compared([1] * 6 + [0] * 29, [0] * 35)
    assert (got["n"], got["plain"], got["ours"], got["verdict"]) == (35, 6, 0, "plain_worse")
    assert got["p"] == pytest.approx(0.03125) and got["difference"]["lo"] > 0
    got = compared([1] * 5 + [0] * 30, [0] * 35)
    assert got["difference"]["lo"] > 0  # the interval alone would call this one
    assert (got["p"], got["verdict"]) == (0.0625, "not_shown")
    assert compared([0] * 35, [1] * 6 + [0] * 29)["verdict"] == "ours_worse"


def test_a_low_p_alone_does_not_show_a_difference():
    """Both have to hold. With these numbers they always go together, so the interval is bent here."""
    from inforce.measure import compare

    assert compare._verdict({"lo": -0.01, "hi": 0.6, "value": 0.3}, 0.01) == "not_shown"
    assert compare._verdict({"lo": 0.01, "hi": 0.6, "value": 0.3}, 0.05) == "not_shown"
    assert compare._verdict({"lo": 0.01, "hi": 0.6, "value": 0.3}, 0.049) == "plain_worse"
    assert compare._verdict({"lo": -0.6, "hi": -0.01, "value": -0.3}, 0.049) == "ours_worse"


def test_rules_shared_by_questions_make_it_harder():
    values = [1] * 6 + [0] * 6
    single = compared(values, [0] * 12)
    shared = compared(values, [0] * 12, groups=["g", "g", "h", "h", None, None] + [None] * 6)
    assert (single["groups"], shared["groups"]) == (12, 10)
    assert shared["p"] == pytest.approx(2 / 16) and shared["verdict"] == "not_shown"
    assert shared["difference"]["lo"] < single["difference"]["lo"]


def test_it_is_over_every_question_that_has_an_answer():
    items = [question(f"Question {n}?", k, NOW, *([] if k == "unanswerable" else ["rbi:md:10/0002"]))
             for n, k in enumerate(QUOTAS)]
    ones = {it.id: r for it, r in zip(items, rows([1] * 6), strict=True)}
    none = {it.id: r for it, r in zip(items, rows([0] * 6), strict=True)}
    got = main_comparison(items, {"plain": ones, "ours": none})
    assert (got["n"], got["plain"], got["ours"]) == (5, 5, 0)
    assert got["types"] == dict.fromkeys(ANSWERABLE, 1)


@pytest.mark.parametrize("side", ["plain", "ours"])
@pytest.mark.parametrize("n, answered, claimed", [(12, 6, True), (12, 5, False), (35, 18, True), (35, 17, False),
                                                  (35, 0, False)])
def test_a_side_that_answers_fewer_than_half_wins_nothing(side, n, answered, claimed):
    quiet = {f"{side}_kw": {"refused": [None] * answered + ["model"] * (n - answered),
                            "cites": [1] * answered + [0] * (n - answered)}}
    worse = {"plain": ([0] * n, [1] * n, "ours_worse"), "ours": ([1] * n, [0] * n, "plain_worse")}[side]
    got = compared(*worse[:2], **quiet)
    assert got["p"] < 0.001
    assert got["verdict"] == (worse[2] if claimed else "too_few_answers")
    assert got["too_few_answers"] == ([] if claimed else [side])
    assert got["answered"] == {"plain": n, "ours": n, side: answered}
    assert got["cited"] == {"plain": n, "ours": n, side: answered}


def test_silence_is_judged_on_the_questions_of_the_comparison():
    """Refusing what the pages do not answer is right, and no answer that counts here."""
    items = [question(f"Question {n}?", "single_fact", NOW, "rbi:md:10/0002") for n in range(6)]
    items += [question(f"Nowhere {n}?", "unanswerable", NOW) for n in range(6)]
    plain = {it.id: r for it, r in zip(items, rows([1] * 6 + [0] * 6), strict=True)}
    for refused, few in (([None] * 6 + ["model"] * 6, []), (["model"] * 6 + [None] * 6, ["ours"])):
        ours = {it.id: r for it, r in zip(items, rows([0] * 12, refused=refused), strict=True)}
        assert main_comparison(items, {"plain": plain, "ours": ours})["too_few_answers"] == few


def test_on_the_questions_that_decide_it_the_silence_of_the_other_side_is_counted():
    """Answering half of all is enough to win, and the half left out can be the one where it matters."""
    got = compared([1] * 6 + [0] * 6, [0] * 12, ours_kw={"refused": ["model"] * 6 + [None] * 6})
    assert (got["verdict"], got["answered"]["ours"]) == ("plain_worse", 6)
    assert got["alone"] == {"plain": {"n": 6, "answered": 0}, "ours": {"n": 0, "answered": 0}}
    # both ways round, and a question on which both did so decides nothing
    got = compared([1, 1, 1, 1, 0, 0, 0], [0, 0, 0, 1, 1, 1, 0],
                   plain_kw={"refused": [None, None, None, None, "model", None, "model"]},
                   ours_kw={"refused": ["model", None, None, None, None, None, "claims"]})
    assert got["alone"] == {"plain": {"n": 3, "answered": 2}, "ours": {"n": 2, "answered": 1}}


def test_with_no_question_there_is_nothing_to_say():
    got = main_comparison([], {"plain": {}, "ours": {}})
    assert (got["n"], got["verdict"]) == (0, "no_questions")
    nowhere = [question("What is the fine?", "unanswerable", NOW)]
    got = main_comparison(nowhere, {s: {nowhere[0].id: rows([0])[0]} for s in ("plain", "ours")})
    assert (got["n"], got["verdict"]) == (0, "no_questions")


def test_what_goes_with_the_verdict_is_on_the_same_questions():
    got = compared([1] * 6 + [0] * 6, [0] * 12, ours_kw={"cites": [1] * 9 + [0] * 3,
                                                         "refused": [None] * 10 + ["claims"] * 2})
    assert got["cites"]["plain"]["value"] == 1 and got["cites"]["ours"]["value"] == pytest.approx(0.75)
    assert got["cites"]["difference"]["value"] == pytest.approx(0.25)
    assert got["refused_wrongly"]["ours"]["value"] == pytest.approx(2 / 12)
    assert (got["answered"], got["cited"]) == ({"plain": 12, "ours": 10}, {"plain": 12, "ours": 9})


def test_beside_it_stand_the_sums_over_the_same_questions():
    items = [question(f"Question {n}?", t, NOW, *(["rbi:md:10/0002"] if t != "unanswerable" else []))
             for n, t in enumerate([*ANSWERABLE, "unanswerable"])]
    given = {side: {it.id: {**r, **{k: times * 10**n for n, k in enumerate(BESIDE)}}
                    for it, r in zip(items, rows([0] * 6), strict=True)}
             for side, times in (("plain", 1), ("ours", 2))}
    assert main_comparison(items, given)["beside"] == {
        "plain": {k: 5 * 10**n for n, k in enumerate(BESIDE)},
        "ours": {k: 10 * 10**n for n, k in enumerate(BESIDE)}}


@pytest.mark.parametrize("groups, least", [(5, None), (6, 6), (12, 6), (35, 6), (60, 6)])
def test_how_many_groups_it_takes_at_least(groups, least):
    assert least_to_show(groups) == least
    if least:
        assert compared([1] * least + [0] * (groups - least), [0] * groups)["verdict"] == "plain_worse"
        fewer = compared([1] * (least - 1) + [0] * (groups - least + 1), [0] * groups)
        assert fewer["verdict"] == "not_shown"


def test_with_too_few_groups_no_outcome_can_show_a_difference():
    """Twelve questions that rest on five rules: twelve to nothing is five to nothing."""
    groups = ["a"] * 4 + ["b"] * 4 + ["c"] * 2 + ["d", "e"]
    got = compared([1] * 12, [0] * 12, groups=groups)
    assert (got["groups"], got["least_to_show"], got["verdict"]) == (5, None, "not_shown")
    assert got["p"] == pytest.approx(2 / 2**5)


def test_the_draw_is_the_same_each_time():
    values = list(np.random.default_rng(1).integers(0, 2, 40))
    assert share(values, alone(40)) == share(values, alone(40))
