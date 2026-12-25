"""At most how many tokens the browser's answer model counts in a text.

Its tokenizer is not installed with the project, so this counts from the characters, and at least as
many. A text is split as that tokenizer splits it: into words, digits, and runs of signs or spaces,
each of which it cuts into tokens by itself. ``prompt_tokens.txt`` lists the counts of the words and
signs that the collection uses. Any other piece counts by its bytes, since no token is shorter than
one, less one if it begins with a space and an ASCII letter or sign: there either the space or a token
behind it takes in more than one byte.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from tokenizers import Regex
from tokenizers.normalizers import NFC
from tokenizers.pre_tokenizers import Split

TABLE = Path(__file__).with_suffix(".txt")
PATTERN = (r"(?i:'s|'t|'re|'ve|'m|'ll|'d)|[^\r\n\p{L}\p{N}]?\p{L}+|\p{N}"
           r"| ?[^\s\p{L}\p{N}]+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+")
# the signs in front of a word for which its third count was taken
SIGNS = frozenset("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~\u20b9\u2022\u201c\u201d\u2018\u2019\u2013")
_normalize = NFC().normalize_str
_split = Split(Regex(PATTERN), "isolated").pre_tokenize_str


@lru_cache(maxsize=1)
def _table() -> tuple[dict[str, tuple[int, int, int]], dict[str, int]]:
    """The listed words, each with its count behind a space, alone, and at most behind a sign, less
    one for the sign; and the other listed pieces."""
    words: dict[str, tuple[int, int, int]] = {}
    pieces: dict[str, int] = {}
    for line in TABLE.read_text(encoding="utf-8").splitlines():
        if not line or line[0] == "#":
            continue
        piece, counts = line.rsplit(" ", 1)
        if line[0] == '"':
            pieces[json.loads(piece)] = int(counts)
        else:
            behind_space, alone, behind_sign = (int(c, 36) for c in counts)
            words[piece] = behind_space, alone, behind_sign
    return words, pieces


@lru_cache(maxsize=1 << 16)
def _at_most(piece: str) -> int:
    words, pieces = _table()
    if piece in pieces:
        return pieces[piece]
    if piece in words:
        return words[piece][1]
    size, first, rest = len(piece.encode("utf-8")), piece[0], piece[1:]
    if first == " " and rest:
        joins = rest[0].isascii() and rest[0].isprintable()
        return words[rest][0] if rest in words else size - joins
    # "\nThe" in JSON is a backslash, an "n" and the word
    signs = 1 if first == "n" or first in SIGNS else 0
    if first == "\\" and rest[:1] == "n" and rest not in words:
        signs, rest = 2, rest[1:]
    if signs and rest in words:
        return len(piece[:signs].encode("utf-8")) + words[rest][2]
    return size


def tokens_at_most(text: str) -> int:
    return sum(_at_most(piece) for piece, _ in _split(_normalize(text)))
