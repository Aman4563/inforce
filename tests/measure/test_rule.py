"""docs/evaluation.md was written before the code. Its numbers have to be the code's, and what it works
out from them has to be right."""

from __future__ import annotations

from math import comb
from pathlib import Path

import pytest

from inforce.browser_config import PROMPT_TOKENS_MAX
from inforce.measure import count, model
from inforce.measure.compare import MAIN_TYPES, P_BELOW, exact_test, least_to_show, share
from inforce.measure.run import RANKED
from inforce.measure.search import ROWS, SIDE_ROW
from inforce.pipeline.answer import MAX_CHUNKS

RULE = " ".join((Path(__file__).resolve().parents[2] / "docs" / "evaluation.md").read_text(encoding="utf-8")
                .split())


def at_least(k: int, n: int, p: float) -> float:
    return sum(comb(n, x) * p**x * (1 - p) ** (n - x) for x in range(k, n + 1))


@pytest.mark.parametrize("words, holds", [
    ("at most six passages", MAX_CHUNKS == 6),
    ("at most 3,696 tokens", PROMPT_TOKENS_MAX == 3696),
    ("fewer than 40 characters", count.SENTENCE_MIN == 40),
    ("among the first 5, and among the first 10", RANKED == 10),
    ("gives p below 0.05, two-sided", P_BELOW == 0.05),
    ("past dates and the traps", set(MAIN_TYPES) == {"in_force_temporal", "trap"}),
    (("1. keywords; 2. vectors instead; 3. both, joined by rank; 4. the reranker reads the first 30; 5. only "
      "documents issued on or before the date asked about; 6. only what was in force on that date."),
     ROWS == ("keywords", "vectors", "both", "reranker", "issued_by", "in_force")),
    ("**Plain** gets the first passages of row 5", SIDE_ROW["plain"] == ROWS[4]),
    ("gives with row 6", SIDE_ROW["ours"] == ROWS[5]),
    ("less than 4 GB", model.BYTES_MAX == 4 * 10**9),
    ("take more than 4 GB together", model.BYTES_MAX == 4 * 10**9),
    ("10,000 draws of the questions with seed 4563", True),
])
def test_the_numbers_of_the_rule_are_those_of_the_code(words, holds):
    assert words in RULE and holds


def test_what_the_rule_says_of_twelve_questions():
    four = [1] * 4 + [0] * 8
    assert "With 12 of them, 4 to 0 lifts the interval above 0, and the test gives p = 0.125" in RULE
    assert share(four)["lo"] > 0 and exact_test(four, range(12)) == 0.125
    assert "**It takes 6 to 0.**" in RULE and least_to_show(12) == 6


def test_how_often_such_a_measurement_finds_a_difference():
    assert "goes wrong on half of such questions would be caught in about 6 of 10 such measurements" in RULE
    assert at_least(6, 12, 0.5) == pytest.approx(0.61, abs=0.01)
    assert "one that goes wrong on three in four in nearly all" in RULE and at_least(6, 12, 0.75) > 0.98
    assert "one that goes wrong on a quarter in 1 of 20" in RULE
    assert at_least(6, 12, 0.25) == pytest.approx(1 / 20, abs=0.01)


@pytest.mark.parametrize("words, n, hi", [
    ("0 of 12 is compatible with up to 26%", 12, 0.265), ("0 of 40 with up to 9%", 40, 0.088)])
def test_what_none_of_many_still_leaves_open(words, n, hi):
    assert words in RULE and share([0] * n)["hi"] == pytest.approx(hi, abs=1e-3)
