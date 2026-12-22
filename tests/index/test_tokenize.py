"""The search tokenizer. tests/shared/tokenize_cases.json is the contract with the web app's
copy; its expected tokens are written by hand, not taken from the code."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from inforce.index.chunker import load_tokenizer
from inforce.index.passages import index_chunks, index_text
from inforce.index.tokenize import STOPWORDS, query_terms, tokenize
from inforce.store import SNAPSHOT_DIR, read_snapshot

ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / SNAPSHOT_DIR
SHARED = Path(__file__).resolve().parents[1] / "shared"
CASES = json.loads((SHARED / "tokenize_cases.json").read_text(encoding="utf-8"))


def test_enough_cases():
    assert len(CASES) >= 30
    assert len({c["note"] for c in CASES}) == len(CASES)


@pytest.mark.parametrize("case", CASES, ids=[c["note"] for c in CASES])
def test_tokenize_cases(case):
    assert tokenize(case["text"]) == case["tokens"]


def in_node(texts: list[str]) -> list[list[str]]:
    p = subprocess.run(["node", str(ROOT / "tests" / "node" / "tokenize.mjs")],
                       input=json.dumps(texts), capture_output=True, text=True, check=True)
    return json.loads(p.stdout)


def test_node_gives_the_same_tokens():
    assert in_node([c["text"] for c in CASES]) == [c["tokens"] for c in CASES]


def test_node_gives_the_same_tokens_on_the_local_corpus():
    if not (LOCAL / "docs.jsonl").exists():
        pytest.skip("the parsed corpus is not in the repo: `inforce parse` writes it locally")
    chunks = index_chunks(read_snapshot(LOCAL), load_tokenizer())
    texts = [index_text(c, "breadcrumb") for c in chunks]
    assert in_node(texts) == [tokenize(t) for t in texts]


@pytest.mark.parametrize("asked", ["100000", "1,00,000", "100,000", "₹1,00,000/-"])
def test_an_amount_is_one_term_however_it_is_typed(asked):
    assert query_terms(asked) == ["100000"]


def test_stopwords_are_the_bm25s_english_list_verbatim():
    from bm25s.stopwords import STOPWORDS_EN

    path = Path(__file__).resolve().parents[2] / "inforce" / "index" / "stopwords.txt"
    assert path.read_text(encoding="utf-8").splitlines() == list(STOPWORDS_EN)
    assert STOPWORDS == frozenset(STOPWORDS_EN)


def test_query_terms_are_sorted_and_unique():
    assert query_terms("Loan to value: the loan, 26 and 5") == ["26", "5", "loan", "value"]
    assert query_terms("of the") == []
