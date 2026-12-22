from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from inforce.textnorm import find_normalized, normalize, normalize_with_map

CASES = json.loads(
    (Path(__file__).parent / "shared" / "normalize_cases.json").read_text(encoding="utf-8")
)
FIX = Path(__file__).parent / "fixtures" / "rbi"
WS = re.compile(r"[\t\n\v\f\r \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]")


def test_cases_file_covers_the_required_characters():
    assert len(CASES) >= 20
    inputs = "".join(c["input"] for c in CASES)
    for needed in ["\u2018", "\u201c", "\u2013", "\u2014", "\xa0", "\r\n", "\u200b", "\ufb01"]:
        assert needed in inputs, repr(needed)
    # invisible characters and the rarer primes: soft hyphen, bidi marks and isolates, reversed primes
    for needed in ["\xad", "\u200e", "\u200f", "\u202a", "\u2066", "\u2069", "\u2035", "\u2036"]:
        assert needed in inputs, repr(needed)
    assert any(c["input"] == c["expected"] == "₹1 crore" for c in CASES)
    assert any("    " in c["input"] for c in CASES)


@pytest.mark.parametrize("case", CASES, ids=[c["note"] for c in CASES])
def test_normalize_cases(case):
    assert normalize(case["input"]) == case["expected"]


def _check_map(s: str) -> None:
    """The map's contract: one implementation, valid source characters, monotone map."""
    norm, m = normalize_with_map(s)
    assert norm == normalize(s)
    assert len(m) == len(norm)
    assert m == sorted(m), "map must be non-decreasing"
    for i, ch in enumerate(norm):
        src = s[m[i]]
        if ch == " ":
            assert WS.fullmatch(src), (i, repr(src))
        else:
            assert ch in normalize(src), (i, ch, repr(src))


@pytest.mark.parametrize("case", CASES, ids=[c["note"] for c in CASES])
def test_normalize_map(case):
    _check_map(case["input"])


def _whole_spans(norm: str, m: list[int]):
    """Spans [a, b) that start and end on whole source characters and on non-spaces."""
    n = len(norm)
    starts = [a for a in range(n) if norm[a] != " " and (a == 0 or m[a - 1] != m[a])]
    ends = [b for b in range(1, n + 1) if norm[b - 1] != " " and (b == n or m[b] != m[b - 1])]
    for a in starts:
        for b in ends:
            if b > a:
                yield a, b


@pytest.mark.parametrize("case", CASES, ids=[c["note"] for c in CASES])
def test_highlight_span_lands_on_source(case):
    s = case["input"]
    norm, m = normalize_with_map(s)
    for a, b in _whole_spans(norm, m):
        assert normalize(s[m[a] : m[b - 1] + 1]) == norm[a:b], (a, b)


def test_combining_sequence_is_one_cluster():
    s = "cafe\u0301 \u2013 r\xe9sum\xe9"
    norm, m = normalize_with_map(s)
    assert norm == normalize(s) == "caf\xe9 - r\xe9sum\xe9"
    # the composed é maps to the base letter of its source cluster
    assert s[m[3]] == "e"
    assert m == sorted(m)
    for a, b in _whole_spans(norm, m):
        end = m[b - 1] + 1
        while end < len(s) and s[end] == "\u0301":  # a cluster ends after its marks
            end += 1
        assert normalize(s[m[a] : end]) == norm[a:b]


@pytest.mark.parametrize(
    "name", ["md12951.html", "md12957.html", "md12799.html", "n13755.html", "n13778.html"]
)
def test_map_on_whole_fixture(name):
    s = (FIX / name).read_text(encoding="utf-8")
    norm, m = normalize_with_map(s)
    assert norm == normalize(s)
    assert m == sorted(m)


# ------------------------------------------------------------------ find_normalized (M15)


def test_find_normalized_spans_land_on_source():
    text = "(1)  Para\u00a026 shall be \u201csubstituted\u201d; para 26 shall"
    spans = find_normalized("Para 26 shall", text)
    assert [text[a:b] for a, b in spans] == ["Para\u00a026 shall"]
    assert find_normalized('"substituted"', text) == [(text.index("\u201c"), text.index(";"))]
    assert len(find_normalized("26 shall", text)) == 2


def test_find_normalized_normalises_both_sides():
    text = "a |  | b"  # a table row with an empty cell is not stable under normalize
    assert find_normalized("a |  | b", text) == [(0, len(text))]
    assert find_normalized("a | | b", text) == [(0, len(text))]
    assert find_normalized("a | b", text) == []


def test_find_normalized_rejects_empty_and_missing():
    assert find_normalized("", "abc") == []
    assert find_normalized(" \u200b ", "abc") == []
    assert find_normalized("abd", "abc") == []
    assert find_normalized("fi", "\ufb01ne") == [(0, 1)]  # a ligature maps back whole
