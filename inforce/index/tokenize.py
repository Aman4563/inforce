"""The search tokenizer, for the keyword index and its queries.

``tokenize`` normalises the text (inforce.textnorm), lower-cases it, joins the digits of an
amount across its commas, takes every run of ``a-z`` and ``0-9``, keeps a run of two or more
characters or of digits only ("26", "5"), and drops the words in ``stopwords.txt``. There is no
stemming.

**Commas in amounts.** "1,00,000", "100,000" and "100000" are one token, "100000". A comma goes
only where the whole number is grouped in one of two ways:

- Indian: one or two digits, any number of groups of two, then a group of three;
- Western: one to three digits, then one or more groups of three.

"3,456" fits both, so it is one number. A list of two numbers looks the same if the second has
three digits and no space comes before it, and is then joined by mistake; RBI's pages have
amounts in this form and no such list. "26, 27", "3,4", "10,11,12" and "29,2008" fit neither, and
stay apart. Nothing is joined either

- if a letter or digit touches the number, or a comma and a digit follow it;
- if a digit and one of ``. , /`` come before it, or a slash and a digit after it: it is then
  part of a reference, a date, or a decimal.

Digits are ``0-9`` only.

``stopwords.txt`` is bm25s's English list, copied verbatim, one word a line.
Normalising and lower-casing follow the Unicode tables of the language that runs them, and
those are not the same version in Python and in each browser. Characters that a newer version
adds or changes may give other tokens there. ASCII text, and every character in the shared
cases, does not depend on it.

``tests/shared/tokenize_cases.json`` is the contract with the web app's copy, and
``tests/node/tokenize.mjs`` is checked against it.
"""

from __future__ import annotations

import re
from pathlib import Path

from inforce.textnorm import normalize

STOPWORDS_PATH = Path(__file__).resolve().parent / "stopwords.txt"
STOPWORDS = frozenset(STOPWORDS_PATH.read_text(encoding="utf-8").split())
_RUN = re.compile(r"[a-z0-9]+")
_AMOUNT = re.compile(
    r"(?<![0-9a-z])(?<![0-9][.,/])"
    r"(?:[0-9]{1,2}(?:,[0-9]{2})*,[0-9]{3}|[0-9]{1,3}(?:,[0-9]{3})+)"
    r"(?![0-9a-z])(?![,/][0-9])"
)


def tokenize(text: str) -> list[str]:
    text = _AMOUNT.sub(lambda m: m[0].replace(",", ""), normalize(text).lower())
    return [
        t
        for t in _RUN.findall(text)
        if (len(t) >= 2 or t.isdigit()) and t not in STOPWORDS
    ]


def query_terms(q: str) -> list[str]:
    """The distinct tokens of a query, sorted: the order in which their scores are summed."""
    return sorted(set(tokenize(q)))
