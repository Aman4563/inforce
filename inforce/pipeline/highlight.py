"""The sentence of a passage that best matches a question, as a slice of its text."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

from inforce.index.tokenize import tokenize

_BREAK = re.compile(r"(?<=[.;:?])\s+|\n")


def highlight(text: str, terms: Iterable[str], idf: Mapping[str, float]) -> tuple[int, int] | None:
    """``(start, end)`` of the best sentence of ``text``, or None if none holds a term.

    The text is split after ``. ; : ?`` and whitespace, and at each newline. A sentence scores
    the sum of ``idf`` over the distinct ``terms`` it holds, added in the order given; the
    earliest wins a tie. ``tests/shared/highlight_cases.json`` is the contract with the web
    app's copy.
    """
    terms = list(dict.fromkeys(terms))
    best: tuple[int, int] | None = None
    best_score = 0.0
    start = 0
    cuts = [(m.start(), m.end()) for m in _BREAK.finditer(text)]
    for end, after in [*cuts, (len(text), len(text))]:
        held = set(tokenize(text[start:end]))
        score = 0.0
        for t in terms:
            if t in held:
                score += idf.get(t, 0.0)
        if score > best_score:
            best, best_score = (start, end), score
        start = after
    return best
