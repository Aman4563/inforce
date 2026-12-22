"""The search tokenizer. tests/shared/tokenize_cases.json is the contract with the web app's
copy; its expected tokens are written by hand, not taken from the code."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from inforce.index.tokenize import STOPWORDS, query_terms, tokenize

SHARED = Path(__file__).resolve().parents[1] / "shared"
CASES = json.loads((SHARED / "tokenize_cases.json").read_text(encoding="utf-8"))


def test_enough_cases():
    assert len(CASES) >= 30
    assert len({c["note"] for c in CASES}) == len(CASES)


@pytest.mark.parametrize("case", CASES, ids=[c["note"] for c in CASES])
def test_tokenize_cases(case):
    assert tokenize(case["text"]) == case["tokens"]


def test_stopwords_are_the_bm25s_english_list_verbatim():
    from bm25s.stopwords import STOPWORDS_EN

    path = Path(__file__).resolve().parents[2] / "inforce" / "index" / "stopwords.txt"
    assert path.read_text(encoding="utf-8").splitlines() == list(STOPWORDS_EN)
    assert STOPWORDS == frozenset(STOPWORDS_EN)


def test_query_terms_are_sorted_and_unique():
    assert query_terms("Loan to value: the loan, 26 and 5") == ["26", "5", "loan", "value"]
    assert query_terms("of the") == []
