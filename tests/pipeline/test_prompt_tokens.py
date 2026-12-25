"""The upper bound for the tokens of a prompt. Every text is invented; the true counts in the shared
cases were made with the tokenizer of the browser's answer model, which is not installed here."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from inforce.pipeline.prompt_tokens import tokens_at_most

CASES = json.loads((Path(__file__).resolve().parents[1] / "shared" / "token_cases.json")
                   .read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", [*CASES["ordinary"], *CASES["unusual"]],
                         ids=lambda c: ascii(c["text"][:30]))
def test_never_fewer_than_the_model_counts(case):
    assert tokens_at_most(case["text"]) >= case["tokens"]


@pytest.mark.parametrize("case", CASES["ordinary"], ids=lambda c: ascii(c["text"][:30]))
def test_ordinary_text_is_counted_closely(case):
    assert tokens_at_most(case["text"]) <= 1.1 * case["tokens"]


def test_a_word_that_is_not_listed_counts_by_its_letters():
    assert tokens_at_most("zzyzxqv") == 7
    assert tokens_at_most("a zzyzxqv") == 1 + 7  # the space goes with the word


@pytest.mark.parametrize("sign", ["\x7f", "\u02fe"])
def test_a_space_counts_where_the_sign_behind_it_is_not_joined_to_it(sign):
    assert tokens_at_most(f" {sign}" * 3) == 3 * (1 + len(sign.encode("utf-8")))  # as the tokenizer counts


def test_a_letter_outside_ascii_counts_by_its_bytes():
    assert tokens_at_most("\u0915") == 3
