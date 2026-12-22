"""Text normalisation for verbatim checks: one definition, shared with the web app.

``normalize`` applies, in order:

1. NFKC;
2. ``‘’‚‛′‵`` to ``'``, ``“”„‟″‶`` to ``"`` and ``‐‑‒–—―−`` to ``-``;
3. zero-width characters and invisible format characters removed: the soft hyphen, the
   bidirectional marks, embeddings, overrides and isolates, and the invisible operators;
4. every other Unicode whitespace character to a space;
5. runs of spaces collapsed, and the ends stripped.

Case and ``₹`` are kept. Because NFKC runs first, ``″`` (double prime) has already become
two primes by step 2, so it ends up as ``''``; so does ``‶`` (reversed double prime, two
reversed primes); and ``…`` becomes ``...``.

The character sets are explicit code points (not ``str.isspace``) so that the TypeScript
port matches them exactly; ``tests/shared/normalize_cases.json`` is the shared contract.
This is not ``rbi_listings.normalize_ws``, which only collapses whitespace in listing text.
"""

from __future__ import annotations

import re
import unicodedata

_PUNCT = str.maketrans(
    {
        **dict.fromkeys("\u2018\u2019\u201a\u201b\u2032\u2035", "'"),
        **dict.fromkeys("\u201c\u201d\u201e\u201f\u2033\u2036", '"'),
        **dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212", "-"),
    }
)
ZERO_WIDTH = "\u200b\u200c\u200d\u2060\ufeff\u180e"
# Invisible format characters: soft hyphen; Arabic letter mark; left-to-right and
# right-to-left marks; bidirectional embeddings and overrides (U+202A-U+202E); invisible
# operators (U+2061-U+2064); bidirectional isolates (U+2066-U+2069).
INVISIBLE = (
    "\xad\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2061\u2062\u2063\u2064"
    "\u2066\u2067\u2068\u2069"
)
_DROP = str.maketrans(dict.fromkeys(ZERO_WIDTH + INVISIBLE))
# The Unicode White_Space property.
WHITESPACE = (
    "\t\n\v\f\r \x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008"
    "\u2009\u200a\u2028\u2029\u202f\u205f\u3000"
)
_SPACE = str.maketrans(dict.fromkeys(WHITESPACE, " "))
_RUNS = re.compile(" {2,}")


def _steps_1_to_4(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    return s.translate(_PUNCT).translate(_DROP).translate(_SPACE)


def normalize(s: str) -> str:
    return _RUNS.sub(" ", _steps_1_to_4(s)).strip(" ")


def _clusters(s: str) -> list[tuple[int, int]]:
    """Split s into [start, end) pieces that NFKC can normalise one at a time.

    A combining mark always joins the piece before it. Any other non-ASCII character joins
    it too when NFKC would compose across the boundary (Hangul jamo, some Indic vowel
    signs). ASCII characters never compose with what precedes them.
    """
    bounds: list[tuple[int, int]] = []
    start = 0
    for i in range(1, len(s) + 1):
        if i == len(s):
            bounds.append((start, i))
            break
        c = s[i]
        if c < "\x80":
            bounds.append((start, i))
            start = i
            continue
        if unicodedata.combining(c):
            continue
        prev = s[start:i]
        nfkc = unicodedata.normalize
        if nfkc("NFKC", prev + c) != nfkc("NFKC", prev) + nfkc("NFKC", c):
            continue
        bounds.append((start, i))
        start = i
    return bounds if s else []


def normalize_with_map(s: str) -> tuple[str, list[int]]:
    """``normalize(s)`` plus ``map``: ``map[i]`` is the index in ``s`` of the source
    character of normalised character ``i``.

    Every character a source cluster produces maps to the cluster's first index (``ﬁ`` gives
    ``f`` and ``i``, both mapped to the ligature). A collapsed run of whitespace maps to its
    first character. ``map`` is non-decreasing, so a normalised span ``[a, b)`` that starts
    and ends on whole source characters highlights ``s[map[a] : map[b - 1] + 1]``.
    """
    chars: list[str] = []
    index: list[int] = []
    for start, end in _clusters(s):
        for ch in _steps_1_to_4(s[start:end]):
            chars.append(ch)
            index.append(start)
    out: list[str] = []
    out_map: list[int] = []
    for ch, i in zip(chars, index, strict=True):
        if ch == " " and (not out or out[-1] == " "):
            continue  # leading space, or a run being collapsed
        out.append(ch)
        out_map.append(i)
    if out and out[-1] == " ":
        out.pop()
        out_map.pop()
    return "".join(out), out_map



def find_normalized(quote: str, text: str) -> list[tuple[int, int]]:
    """Every place ``quote`` occurs in ``text`` once both are normalised: the one quote rule.

    Returns ``[start, end)`` spans into ``text`` itself, in order, mapped back through
    ``normalize_with_map``; each span starts and ends on whole source clusters (a ligature
    or a letter with its combining marks is never cut). Overlapping occurrences are all
    returned. A quote that normalises to nothing matches nowhere. Both sides go through the
    same ``normalize``, so a table row with an empty cell (``"a |  | b"``, which
    ``normalize`` turns into ``"a | | b"``) still matches itself.
    """
    needle = normalize(quote)
    if not needle:
        return []
    hay, index = normalize_with_map(text)
    spans: list[tuple[int, int]] = []
    ends: dict[int, int] | None = None
    at = hay.find(needle)
    while at != -1:
        if ends is None:
            ends = dict(_clusters(text))  # cluster start -> cluster end
        spans.append((index[at], ends[index[at + len(needle) - 1]]))
        at = hay.find(needle, at + 1)
    return spans
