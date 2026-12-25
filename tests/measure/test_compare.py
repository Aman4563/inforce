"""Shares, differences and the one main comparison, against numbers worked out by hand.

A draw of n questions of which k have the value 1 gives a binomial number of ones. So the ends of the
interval that 10,000 draws estimate can be read off the binomial distribution."""

from __future__ import annotations

from itertools import product
from math import comb

import numpy as np
import pytest
from small import NOW, question

from inforce.measure.compare import (
    MAIN_TYPES,
    difference,
    exact_test,
    least_to_show,
    main_comparison,
    share,
)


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
    got = share([1] * ones + [0] * (n - ones))
    assert (got["value"], got["n"], got["exact"]) == (pytest.approx(ones / n), n, False)
    assert (got["lo"], got["hi"]) == pytest.approx((lo, hi))


@pytest.mark.parametrize("value, n, lo, hi", [
    (0, 12, 0, 0.265), (1, 12, 0.735, 1), (0, 40, 0, 0.088), (0, 1, 0, 0.975), (0.5, 12, 0.368, 0.632),
])
def test_where_all_are_alike_the_exact_interval_stands(value, n, lo, hi):
    got = share([value] * n)
    assert got["exact"] and got["value"] == value
    assert (got["lo"], got["hi"]) == pytest.approx((lo, hi), abs=6e-4)
    # the chance of seeing n alike is 2.5% if one in ``b`` is not
    b = 1 - 0.025 ** (1 / n)
    assert (1 - b) ** n == pytest.approx(0.025)


def test_questions_that_a_figure_does_not_concern_are_left_out():
    assert share([None, 1, None, 0])["n"] == 2
    assert share([None, None]) == {"value": None, "n": 0, "lo": None, "hi": None, "exact": False}
    got = difference([1, None, 1, 0], [0, 1, None, 0])
    assert (got["value"], got["n"]) == (0.5, 2)


def test_a_difference_keeps_the_two_values_of_a_question_together():
    a, b = [1, 1, 1, 0, 0, 0], [1, 1, 0, 0, 0, 0]  # they differ on one question of six
    got = difference(a, b)
    assert (got["value"], got["lo"], got["hi"]) == pytest.approx((1 / 6, 0, 3 / 6))
    assert binomial_quantiles(6, 1) == pytest.approx((0, 3 / 6))
    assert difference(b, a)["hi"] == pytest.approx(0)


def test_no_difference_at_all_is_not_certain_either():
    got = difference([1, 0] * 6, [1, 0] * 6)
    assert got["exact"] and got["value"] == 0
    assert (got["lo"], got["hi"]) == pytest.approx((-0.265, 0.265), abs=6e-4)
    got = difference([1] * 12, [0] * 12)
    assert (got["value"], got["hi"]) == (1, 1) and got["lo"] == pytest.approx(1 - 2 * 0.2646, abs=6e-4)


# ------------------------------------------------------------------ the exact test


@pytest.mark.parametrize("plain, ours, p", [
    (0, 0, 1), (1, 0, 1), (4, 0, 0.125), (5, 0, 0.0625), (6, 0, 0.03125), (7, 1, 0.0703125),
    (8, 1, 0.0390625), (0, 6, 0.03125), (3, 3, 1),
])
def test_the_exact_test_is_the_sign_test_where_no_rule_is_shared(plain, ours, p):
    diffs = [1] * plain + [-1] * ours + [0] * 4
    assert exact_test(diffs, list(range(len(diffs)))) == pytest.approx(p)


def test_questions_that_share_a_rule_stay_on_one_side():
    """Six to nothing, but two and two of the six share a rule: four groups, so 2 of 16."""
    diffs, groups = [1] * 6 + [0], ["a", "a", "b", "b", "c", "d", "e"]
    assert exact_test(diffs, groups) == pytest.approx(2 / 16)


def test_the_exact_test_counts_every_way_the_signs_can_fall():
    sums = [2, 1, 1, -1]
    ways = [abs(sum(s * x for s, x in zip(signs, sums, strict=True)))
            for signs in product((1, -1), repeat=4)]
    want = sum(w >= abs(sum(sums)) for w in ways) / 16
    assert exact_test([1, 1, 1, 1, -1], ["a", "a", "b", "c", "d"]) == pytest.approx(want)


def test_a_group_that_is_even_counts_for_neither_side():
    assert exact_test([1, -1, 1], ["a", "a", "b"]) == 1


# ------------------------------------------------------------------ the main comparison


def rows(values: list[int], cites: list[int] | None = None, refused: list[str | None] | None = None):
    n = len(values)
    return [{"did_not_apply": v, "cites": c, "refused": r} for v, c, r in
            zip(values, cites or [1] * n, refused or [None] * n, strict=True)]


def compared(plain: list[int], ours: list[int], groups: list | None = None, **kw):
    kinds = [MAIN_TYPES[n % 2] for n in range(len(plain))]
    items = [question(f"Question {n}?", k, NOW, "rbi:md:10/0002", group=groups[n] if groups else None)
             for n, k in enumerate(kinds)]
    sides = {"plain": rows(plain, **kw.get("plain_kw", {})), "ours": rows(ours, **kw.get("ours_kw", {}))}
    return main_comparison(items, {s: {it.id: r for it, r in zip(items, given, strict=True)}
                                   for s, given in sides.items()})


def test_six_to_nothing_of_twelve_shows_a_difference_and_five_does_not():
    got = compared([1] * 6 + [0] * 6, [0] * 12)
    assert (got["n"], got["plain"], got["ours"], got["verdict"]) == (12, 6, 0, "plain_worse")
    assert got["p"] == pytest.approx(0.03125) and got["difference"]["lo"] > 0
    got = compared([1] * 5 + [0] * 7, [0] * 12)
    assert got["difference"]["lo"] > 0  # the interval alone would call this one
    assert (got["p"], got["verdict"]) == (0.0625, "not_shown")
    assert compared([0] * 12, [1] * 6 + [0] * 6)["verdict"] == "ours_worse"


def test_a_low_p_alone_does_not_show_a_difference():
    """Both have to hold. With these numbers they always go together, so the interval is bent here."""
    from inforce.measure import compare

    assert compare._verdict({"lo": -0.01, "hi": 0.6, "value": 0.3}, 0.01) == "not_shown"
    assert compare._verdict({"lo": 0.01, "hi": 0.6, "value": 0.3}, 0.05) == "not_shown"
    assert compare._verdict({"lo": 0.01, "hi": 0.6, "value": 0.3}, 0.049) == "plain_worse"
    assert compare._verdict({"lo": -0.6, "hi": -0.01, "value": -0.3}, 0.049) == "ours_worse"


def test_rules_shared_by_questions_make_it_harder():
    values = [1] * 6 + [0] * 6
    alone = compared(values, [0] * 12)
    shared = compared(values, [0] * 12, groups=["g", "g", "h", "h", None, None] + [None] * 6)
    assert (alone["groups"], shared["groups"]) == (12, 10)
    assert shared["p"] == pytest.approx(2 / 16) and shared["verdict"] == "not_shown"


def test_only_past_dates_and_traps_are_compared():
    items = [question(f"Question {n}?", k, NOW, *([] if k == "unanswerable" else ["rbi:md:10/0002"]))
             for n, k in enumerate(["single_fact", "trap", "in_force_temporal", "unanswerable", "multi_hop"])]
    ones = {it.id: r for it, r in zip(items, rows([1] * 5), strict=True)}
    none = {it.id: r for it, r in zip(items, rows([0] * 5), strict=True)}
    got = main_comparison(items, {"plain": ones, "ours": none})
    assert (got["n"], got["plain"], got["ours"]) == (2, 2, 0)


def test_a_side_that_refuses_every_question_wins_nothing():
    silent = {"refused": ["model"] * 12, "cites": [0] * 12}
    got = compared([1] * 12, [0] * 12, ours_kw=silent)
    assert got["p"] < 0.001 and got["verdict"] == "refused_everything"
    assert got["refused_everything"] == ["ours"]
    one = {"refused": ["model"] * 11 + [None], "cites": [0] * 12}
    assert compared([1] * 12, [0] * 12, ours_kw=one)["verdict"] == "plain_worse"


def test_with_no_question_there_is_nothing_to_say():
    got = main_comparison([], {"plain": {}, "ours": {}})
    assert (got["n"], got["verdict"]) == (0, "no_questions")


def test_what_goes_with_the_verdict_is_on_the_same_questions():
    got = compared([1] * 6 + [0] * 6, [0] * 12, ours_kw={"cites": [1] * 9 + [0] * 3,
                                                         "refused": [None] * 10 + ["claims"] * 2})
    assert got["cites"]["plain"]["value"] == 1 and got["cites"]["ours"]["value"] == pytest.approx(0.75)
    assert got["cites"]["difference"]["value"] == pytest.approx(0.25)
    assert got["refused_wrongly"]["ours"]["value"] == pytest.approx(2 / 12)


@pytest.mark.parametrize("n, least", [(5, None), (6, 6), (12, 6), (18, 6)])
def test_how_many_questions_it_takes_at_least(n, least):
    assert least_to_show(n) == least
    if least:
        assert compared([1] * least + [0] * (n - least), [0] * n)["verdict"] == "plain_worse"
        assert compared([1] * (least - 1) + [0] * (n - least + 1), [0] * n)["verdict"] == "not_shown"


def test_the_draw_is_the_same_each_time():
    values = list(np.random.default_rng(1).integers(0, 2, 40))
    assert share(values) == share(values)
