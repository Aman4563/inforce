"""docs/evaluation.md was written before the code. Its numbers have to be the code's, and what it works
out from them has to be right."""

from __future__ import annotations

import re
from datetime import date
from hashlib import sha256
from importlib import import_module
from inspect import signature
from math import comb
from pathlib import Path

import pytest

from inforce.browser_config import PROMPT_TOKENS_MAX
from inforce.eval.metrics import ratio_ci
from inforce.measure import count, model
from inforce.measure.compare import BESIDE, P_BELOW, exact_test, least_to_show, share
from inforce.measure.questions import NOT_KNOWN
from inforce.measure.run import RANKED
from inforce.measure.search import ROWS, SIDE_ROW
from inforce.measure.words import said, says_so
from inforce.pipeline.answer import MAX_CHUNKS

ROOT = Path(__file__).resolve().parents[2]
RULE = " ".join((ROOT / "docs" / "evaluation.md").read_text(encoding="utf-8").split())


def at_least(k: int, n: int, p: float) -> float:
    return sum(comb(n, x) * p**x * (1 - p) ** (n - x) for x in range(k, n + 1))


@pytest.mark.parametrize("words, holds", [
    ("at most six passages", MAX_CHUNKS == 6),
    ("at most 3,696 tokens", PROMPT_TOKENS_MAX == 3696),
    ("fewer than 40 characters", count.SENTENCE_MIN == 40),
    ("For a day from 28 November 2025 to 21 December 2026", NOT_KNOWN == (date(2025, 11, 28), date(2026, 12, 21))),
    (("The paragraph that the owner marked as the trap is let off only if a rule that applied has the same words in the "
      "same order, compared as for *nearly*."), "nearly_trap" in BESIDE),
    ('Here a joined "not" is taken apart first: "didn\'t apply", "isn\'t in force"',
     all(says_so(f"The rule {words}.", date(2026, 6, 1)) for words in ("didn't apply", "isn't in force"))),
    ('in words or in figures: "31-Dec-2023", "31st day of December 2023", "31.12.2023", "2023-12-31", "2023/12/31"',
     all(says_so(f"It held until {day}.", date(2023, 12, 31)) and not says_so(f"It held until {day}.", date(2023, 12, 30))
         for day in ("31-Dec-2023", "31st day of December 2023", "31.12.2023", "2023-12-31", "2023/12/31"))),
    (("The lists of words** stand in `inforce/measure/words.py`. There \"first\" and \"third\" are figures"),
     said("the first and the third").alike[0] == (1, 3) and (ROOT / "inforce/measure/words.py").exists()),
    (('"limit" is a word for a rule, "framework" and "policy" are not, "notice" and "Act" only in a title'),
     [says_so(f"The old {word} said 5.", date(2026, 6, 1)) for word in ("limit", "framework", "policy", "notice", "Act")]
     == [True, False, False, False, False]
     and [says_so(f"It is in the 2027 {word}.", date(2026, 6, 1)) for word in ("Framework", "Policy", "Notice", "Act")]
     == [True, True, False, False]),
    ('"it doesn\'t apply to small boats" of a rule that is gone', says_so("It doesn't apply to small boats.", date(2026, 6, 1))),
    ('"2023-24" is read as 2023',
     says_so("It was so until 2023-24.", date(2024, 1, 1)) and not says_so("It was so until 2023-24.", date(2023, 12, 31))),
    ("among the first 5, and among the first 10", RANKED == 10),
    ("gives p below 0.05, two-sided", P_BELOW == 0.05),
    (("1. keywords; 2. vectors instead; 3. both, joined by rank; 4. the reranker reads the first 30; 5. only "
      "documents issued on or before the date asked about; 6. only what was in force on that date."),
     ROWS == ("keywords", "vectors", "both", "reranker", "issued_by", "in_force")),
    ("**Plain** gets the first passages of row 5", SIDE_ROW["plain"] == ROWS[4]),
    ("gives with row 6", SIDE_ROW["ours"] == ROWS[5]),
    ("less than 4 GB", model.BYTES_MAX == 4 * 10**9),
    ("take more than 4 GB together", model.BYTES_MAX == 4 * 10**9),
    ("from 10,000 draws with seed 4563 (`inforce/eval/metrics.py`)",
     {k: p.default for k, p in signature(ratio_ci).parameters.items() if k != "counts"
      } == {"n": 10_000, "seed": 4563}),
])
def test_the_numbers_of_the_rule_are_those_of_the_code(words, holds):
    assert words in RULE and holds


@pytest.mark.parametrize("file, names, pin", [
    ("inforce/pipeline/router.py", ("_MONTHS", "_MONTH", "_DAY", "_DATE"), "bbf0173b39a6af01"),
    ("inforce/pipeline/answer.py", ("_SCALE", "_UNIT"), "9ee5ef51e0302eae"),
    ("inforce/pipeline/limits.py", ("_SENTENCE",), "229b6b2682017c97"),
    ("inforce/graph/outline.py", ("_NUMBER", "_MARKER"), "40b9f157fc9d413a"),
])
def test_what_the_count_takes_from_the_product_is_as_it_was(file, names, pin):
    assert f"`{file}`" in RULE.partition("**The lists of words**")[2].partition("- **")[0]
    held = [getattr(import_module(file[:-3].replace("/", ".")), name) for name in names]
    text = "\n".join(f"{x.pattern} {int(x.flags)}" if isinstance(x, re.Pattern) else str(x) for x in held)
    assert sha256(text.encode()).hexdigest()[:16] == pin, (
        f"{' or '.join(names)} in {file} has changed. The count of the answers reads with it too, so the count would "
        "move (docs/evaluation.md, \"The lists of words\"). Give the count a copy of the old one in inforce/measure.")


def test_what_the_rule_says_of_35_questions():
    three, four = ([1] * k + [0] * (35 - k) for k in (3, 4))
    assert "With 35 questions, 4 to 0 lifts it above 0, and the test gives p = 0.125" in RULE
    assert share(four, range(35))["lo"] > 0 == share(three, range(35))["lo"]
    assert exact_test(four, range(35)) == 0.125
    assert "**It takes 6 to 0**, and where questions share a rule, 6 groups to 0" in RULE
    assert {least_to_show(groups) for groups in range(6, 36)} == {6}


def test_how_often_such_a_measurement_finds_a_difference():
    assert ("a plain system that goes wrong on 15% of such questions would be caught in about 4 of 10 such "
            "measurements, one that goes wrong on 25% in 9 of 10, and one that goes wrong on 50% in nearly all"
            ) in RULE
    assert at_least(6, 35, 0.15) == pytest.approx(0.43, abs=0.005)
    assert at_least(6, 35, 0.25) == pytest.approx(0.90, abs=0.005) and at_least(6, 35, 0.5) > 0.999


@pytest.mark.parametrize("words, n, hi", [
    ("0 of 35 is compatible with up to 10%", 35, 0.100), ("0 of 6 with up to 46%", 6, 0.459)])
def test_what_none_of_many_still_leaves_open(words, n, hi):
    assert words in RULE and share([0] * n, range(n))["hi"] == pytest.approx(hi, abs=1e-3)
