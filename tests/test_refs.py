from __future__ import annotations

import json
from pathlib import Path

import pytest

from inforce.refs import canonical_ref, find_refs

CASES = json.loads(
    (Path(__file__).parent / "shared" / "refs_cases.json").read_text(encoding="utf-8")
)


def test_cases_file_describes_itself():
    assert CASES["description"]
    assert set(CASES) == {"description", "source", "canonical", "equal", "differ", "find_refs"}


@pytest.mark.parametrize("case", CASES["canonical"], ids=lambda c: c["input"])
def test_canonical_ref(case):
    assert canonical_ref(case["input"]) == case["canonical"]


def test_refs_cases():
    for group in CASES["equal"]:
        assert len({canonical_ref(r) for r in group}) == 1, group
    for a, b in CASES["differ"]:
        assert canonical_ref(a) != canonical_ref(b), (a, b)


@pytest.mark.parametrize("case", CASES["find_refs"], ids=lambda c: c["text"][:40])
def test_find_refs(case):
    assert find_refs(case["text"]) == case["refs"]


def test_canonical_is_idempotent():
    for case in CASES["canonical"]:
        once = canonical_ref(case["input"])
        assert canonical_ref(once) == once


def test_found_refs_are_verbatim_substrings():
    for case in CASES["find_refs"]:
        for ref in find_refs(case["text"]):
            assert ref in case["text"]


def test_whitespace_is_textnorms_set():
    # The same explicit code points as textnorm, so a port can match them exactly.
    from inforce import refs, textnorm

    assert refs.WHITESPACE == textnorm.WHITESPACE
    assert canonical_ref("A.B.1/01.01.001/2020-21\u001f") != "A.B.1/01.01.001/2020-21"
