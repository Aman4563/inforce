"""The sentence a hit points to."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from inforce.pipeline.highlight import highlight

SHARED = Path(__file__).resolve().parents[1] / "shared"
CASES = json.loads((SHARED / "highlight_cases.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_highlight_cases(case):
    span = highlight(case["text"], case["terms"], case["idf"], case.get("skip", ()))
    assert span == (tuple(case["span"]) if case["span"] else None)
    if span is not None:
        quote = case["text"][span[0]:span[1]]
        assert quote == case["quote"]
        assert quote and quote in case["text"]


def test_a_term_given_twice_counts_once():
    text = "Gold gold. Gold loan."
    assert highlight(text, ["gold", "gold", "loan"], {"gold": 1.0, "loan": 0.5}) == (11, 21)
