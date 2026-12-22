"""The sentence of a passage that best matches a question, as a slice of its text."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence

from inforce.index.tokenize import tokenize

_BREAK = re.compile(r"(?<=[.;:?])\s+|\n")


def highlight(
    text: str, terms: Iterable[str], idf: Mapping[str, float],
    skip: Sequence[tuple[int, int]] = (),
) -> tuple[int, int] | None:
    """``(start, end)`` of the best sentence of ``text``, or None if none holds a term.

    The text is split after ``. ; : ?`` and whitespace, and at each newline. A sentence scores
    the sum of ``idf`` over the distinct ``terms`` it holds, added in the order given; the
    earliest wins a tie. One that touches a ``skip`` span, ``[start, end)``, is passed over.
    ``tests/shared/highlight_cases.json`` is the contract with the web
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
        if score > best_score and not any(start < b and end > a for a, b in skip):
            best, best_score = (start, end), score
        start = after
    return best
