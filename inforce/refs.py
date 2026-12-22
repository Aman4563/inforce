"""RBI reference numbers: finding them in text and reducing spellings to one canonical form.

Two shapes, as RBI prints them on circulars and lists:

- an RBI ref, ``RBI/2026-27/306`` or ``RBI/DOR/2025-26/353``;
- a department ref: a dotted prefix, a serial, a file code and a year, as in
  ``DOR.STR.REC.258/21-04-177/2026-27`` or ``FIDD.CO. Plan.BC.5/04.09.01/2020-21``.

``tests/shared/refs_cases.json`` is the shared contract for any port of this module.
"""

from __future__ import annotations

import re

from inforce.textnorm import WHITESPACE

# Whitespace is textnorm's explicit set of code points (the Unicode White_Space property),
# not Python's ``\s``, so a port matches it exactly. Inside a ref only one ASCII space
# ever joins two tokens; ``_W`` is for the stray spaces around a slash or a hyphen.
_W = "[" + "".join(f"\\u{ord(c):04x}" for c in WHITESPACE) + "]"

RBI_REF = re.compile(r"(?<![\w/])RBI/(?:[A-Z]+/)?\d{4}-\d{2,4}/\d+(?!\d)")
# The end of a department ref: "/<file code>/<year>", with the stray spaces and dots RBI
# sometimes leaves around a slash ("No.11 /04.09.001", "S725/ 04.09.001", "BC.4./21.06"),
# and a file code's letter suffix ("03.05.28(B)", "03.05.28-A").
_DEPT_TAIL = re.compile(
    rf"\.?{_W}?/{_W}?\d{{2}}[.-]\d{{2}}[.-]\d{{2,3}}(?:[.-]\d{{2,3}})?(?:\([A-Z]\)|-[A-Z])?"
    rf"{_W}?/{_W}?(?:19|20)\d{{2}}-{_W}?\d{{2,4}}(?![\d])"
)
# "No." before a department code ("Notification No.DOR.MRG.77/...") is not part of the ref.
_LEADING_NO = re.compile(r"[Nn][Oo]\.(?=[A-Za-z])")
# "No." opening the serial ("DBOD No.BP.BC.19", "CC No.340"): a space may join the code
# before it, and a ref that would start here has lost its code.
_SERIAL_NO = re.compile(r"[Nn][Oo][.:]")
_BARE_SERIAL = re.compile(r"[Nn][Oo][.:]? ?\d")
# "No. " (with one space) before the serial: "DPSS.CO.OSD. No. 1381/..."
_NO_SPACE = re.compile(r"[Nn][Oo][.:] $")


def _code(token: str) -> bool:
    """An upper-case department code token: "DBOD", "CC", "DNBS(PD)CC", "(PCB)CIR"."""
    return any(ch.isalpha() for ch in token) and not any(ch.islower() for ch in token)


# Characters of one token of a department ref's prefix ("DoR(NBFC)", "No:9", "(PD-MGC)C").
_TOKEN = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789()-:&")
_SEPARATORS = "./"
_WS = re.compile(f"{_W}+")
_LONG_YEAR = re.compile(r"(?<![\d.])((?:19|20)\d{2})-(?:19|20)(\d{2})(?![\d.])")


def canonical_ref(s: str) -> str:
    """One spelling per ref: no whitespace, upper case, no trailing dots; in a department
    ref the file code (the segment before the year) uses dots, not hyphens; and a year
    ``YYYY-YYYY`` is shortened to ``YYYY-YY``.

    ``FIDD.CO. Plan.BC.5/04.09.01/2020-21`` -> ``FIDD.CO.PLAN.BC.5/04.09.01/2020-21``;
    ``dor.str.rec.258/21-04-177/2026-2027.`` -> ``DOR.STR.REC.258/21.04.177/2026-27``.
    In the usual three-segment ref the file code is also the segment between the first and
    second "/"; in a ref with a slash in its prefix (``DoS.CO.PPG/SEC.13/11.01.005/...``)
    only the segment before the year is a file code.
    """
    c = _WS.sub("", s).upper().rstrip(".")
    if not c.startswith("RBI/"):
        parts = c.split("/")
        if len(parts) >= 3:
            parts[-2] = parts[-2].replace("-", ".")
            c = "/".join(parts)
    return _LONG_YEAR.sub(r"\1-\2", c)


def _token_start(text: str, end: int) -> int:
    i = end
    while i > 0 and text[i - 1] in _TOKEN:
        i -= 1
    return i


def _chained(text: str, start: int) -> bool:
    """True if the token starting at ``start`` follows a separator inside a ref."""
    return start > 0 and text[start - 1] in _SEPARATORS


def _prefix_start(text: str, end: int) -> int | None:
    """Where the department ref whose serial ends at ``end`` begins, scanning left.

    Tokens join across "." and "/". A space joins only inside a ref: after a dot whose
    token is itself chained (``FIDD.CO. Plan``, ``REC. 69``), after a word that follows a
    separator (``UBD.BPD.DIR No.3``), around a parenthesised token (``DNBR (PD) CC``,
    ``DOR (NBFC).CC``), or between an upper-case code and the "No." of its serial
    (``DBOD No.BP``). Prose before a ref ("vide circular ", "27. ", "Master Direction/")
    never joins. None if the ref would start at a bare "No.<serial>".
    """
    start = _token_start(text, end)
    if start == end:
        return None
    while start > 0:
        c = text[start - 1]
        if c in _SEPARATORS:
            k = start - 1
            if k > 0 and text[k - 1] in _SEPARATORS:
                k -= 1  # a stray dot before a slash ("PPG./SEC")
            t = _token_start(text, k)
            if t == k:
                break
            if c == "/" and not _chained(text, t) and not _code(text[t:k]):
                break  # a word joined by a slash: "Master Direction/DBR.FSD..."
            start = t
            continue
        if c != " " or start < 2:
            break
        before = text[start - 2]
        if text[start].isdigit() and _NO_SPACE.search(text, max(0, start - 4), start):
            start -= 4  # "No. 1381": the serial's "No." and one space
            continue
        if _SERIAL_NO.match(text, start):
            k = start - 2 if before == "." else start - 1  # "CC No." or "CC. No."
            t = _token_start(text, k)
            if t < k and _code(text[t:k]):
                start = t
                continue
        if text[start] == "(" and _closed(text, start) and before in _TOKEN:
            t = _token_start(text, start - 1)
            if text[t].isalpha():
                start = t  # the word before "(NBFC)" in "DOR (NBFC).CC"
                continue
        if before == ".":
            t = _token_start(text, start - 2)
            if t < start - 2 and _chained(text, t):
                start = t
                continue
            break
        if before not in _TOKEN:
            break
        t = _token_start(text, start - 1)
        token = text[t : start - 1]
        if token[:1].isalpha() and _chained(text, t):
            start = t
            continue
        if token.startswith("(") and token.endswith(")"):
            start = t
            if t >= 2 and text[t - 1] == " " and text[t - 2] in _TOKEN:
                start = _token_start(text, t - 1)  # the word before "(PD)"
            continue
        break
    while text[start] == "(" and not _closed(text, start):
        start += 1  # an opening bracket around the ref: "(DOR.FIN.REC.No.258/...)"
    if _LEADING_NO.match(text, start):
        start += 3
    if _BARE_SERIAL.match(text, start):
        return None  # the code before "No.17" was not found: never return a ref cut short
    return start


def _closed(text: str, start: int) -> bool:
    """True if the token starting at ``start`` with "(" closes its bracket."""
    end = start
    while end < len(text) and text[end] in _TOKEN:
        end += 1
    return ")" in text[start:end]


def find_ref_spans(text: str) -> list[tuple[int, int, str]]:
    """``(start, end, ref)`` for every ref in ``text``, in order; ``ref == text[start:end]``."""
    spans: list[tuple[int, int, str]] = []
    for m in RBI_REF.finditer(text):
        spans.append((m.start(), m.end(), m.group(0)))
    taken = [(a, b) for a, b, _ in spans]
    for m in _DEPT_TAIL.finditer(text):
        start = _prefix_start(text, m.start())
        if start is None or not text[start].isalpha():
            continue
        if any(a < m.end() and start < b for a, b in taken):
            continue
        spans.append((start, m.end(), text[start : m.end()]))
    return sorted(spans)


def find_refs(text: str) -> list[str]:
    """Every RBI or department ref in ``text``, verbatim as written, in order."""
    return [ref for _, _, ref in find_ref_spans(text)]
