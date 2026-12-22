"""The search tokenizer, for the keyword index and its queries.

``tokenize`` normalises the text (inforce.textnorm), lower-cases it, takes every run of
``a-z`` and ``0-9``, keeps a run of two or more characters or of digits only ("26", "5"), and
drops the words in ``stopwords.txt``. There is no stemming.

``stopwords.txt`` is bm25s's English list, copied verbatim, one word a line.
Normalising and lower-casing follow the Unicode tables of the language that runs them, and
those are not the same version in Python and in each browser. Characters that a newer version
adds or changes may give other tokens there. ASCII text, and every character in the shared
cases, does not depend on it.

``tests/shared/tokenize_cases.json`` is the contract with the web app's copy.
"""

from __future__ import annotations

import re
from pathlib import Path

from inforce.textnorm import normalize

STOPWORDS_PATH = Path(__file__).resolve().parent / "stopwords.txt"
STOPWORDS = frozenset(STOPWORDS_PATH.read_text(encoding="utf-8").split())
_RUN = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return [
        t
        for t in _RUN.findall(normalize(text).lower())
        if (len(t) >= 2 or t.isdigit()) and t not in STOPWORDS
    ]


def query_terms(q: str) -> list[str]:
    """The distinct tokens of a query, sorted: the order in which their scores are summed."""
    return sorted(set(tokenize(q)))
