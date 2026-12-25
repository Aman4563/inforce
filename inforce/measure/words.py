"""What the words of a claim and of a rule say, by the lists of docs/evaluation.md. No model is asked, so
each can be wrong, and the document says which way.

``says_so``: a claim's own words say that the rule did not apply. ``near``: two sentences, read by
``said``, say the same in nearly the same words.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Iterator
from datetime import date
from fractions import Fraction
from typing import NamedTuple

from inforce.pipeline.answer import _SCALE, _UNIT
from inforce.pipeline.router import _DATE, _DAY, _MONTH, extract_date
from inforce.textnorm import normalize

_NOT = ((re.compile(r"\bcan(?:'|no)t\b"), "can not"), (re.compile(r"\bwon't\b"), "will not"),
        (re.compile(r"\bshan't\b"), "shall not"), (re.compile(r"n't\b"), " not"))


def _apart(text: str) -> str:
    """``text`` in small letters, with each joined "not" taken apart: "isn't" is "is not"."""
    text = text.lower()
    for form, words in _NOT:
        text = form.sub(words, text)
    return text


# ------------------------------------------------------------------ that a rule did not apply

_RULE = (r"(?:rules?|circulars?|(?:master\s+)?directions?|regulations?|instructions?|guidelines?"
         r"|provisions?|paragraphs?|versions?|requirements?|norms?|limits?|orders?|notifications?)")
# with a joined "not" taken apart
_SAYS_NOT = re.compile(r"\b(?:not (?:yet )?(?:in (?:force|effect)|effective|applicable)|(?:did|does|do) not (?:yet )?apply)\b")
_SAYS_SO = re.compile(
    r"\b(?:no\s+longer"
    r"|repealed|superseded|expired|lapsed|ceased"
    r"|(?:is|are|was|were|been)\s+(?:\w+\s+)?(?:withdrawn|replaced|deleted)"
    r"|previously|formerly|used\s+to"
    rf"|(?:earlier|previous|former|old)\s+{_RULE}"
    r"|(?:will|shall)\s+(?:come\s+into\s+(?:force|effect)|take\s+effect))\b", re.IGNORECASE)
# a date behind the first says so if it is over, one behind the second if it is still to come
_ENDED = re.compile(r"\b(until|till|up to|before) (?:the )?", re.IGNORECASE)
_BEGINS = re.compile(
    r"\b(?:(?:effective|in(?:to)? force|into effect|(?:tak(?:e|es|en|ing)|took) effect) on"
    r"|from|since|in|as of|effective) (?:the )?", re.IGNORECASE)
_YEAR = re.compile(r"(?<![\d,.])(?:19|20)\d\d(?![\d,.]*\d)")
# forms of a date that the search does not read, and how it reads the same: 31-Dec-2023, 31st day of December
# 2023 and 2023/12/31
_FORMS = ((re.compile(rf"\b(\d\d?)-({_MONTH})-(?=\d{{4}})", re.IGNORECASE), r"\1 \2 "),
          (re.compile(rf"\b({_DAY}) day of (?={_MONTH})", re.IGNORECASE), r"\1 "),
          (re.compile(r"\b(\d{4})/(\d\d?)/(\d\d?)(?!\d)"), lambda m: f"{m[1]}-{int(m[2]):02}-{int(m[3]):02}"))
_AMOUNT = re.compile(rf" ?(?:%|/-|per\b|(?:{_SCALE}|{_UNIT})(?!\w))", re.IGNORECASE)  # behind a number
_TITLE = re.compile(  # behind a date: "2027 Master Directions"
    rf" (?:(?:[A-Z][\w&'-]*|\([^)]*\)|of|on|and|for) )*(?i:{_RULE}|acts?|amendments?|notices?|schemes?)\b")


def says_so(text: str, as_of: date) -> bool:
    """Whether a claim's own words say that the rule did not apply on ``as_of``."""
    text = normalize(text)
    if _SAYS_NOT.search(_apart(text)) or _SAYS_SO.search(text):
        return True
    for form, plain in _FORMS:
        text = form.sub(plain, text)
    for m in _ENDED.finditer(text):
        if (day := _day_at(text, m.end())) and (day.first if m[1].lower() == "before" else day.over) <= as_of:
            return True
    return any((day := _day_at(text, m.end())) and day.first > as_of and not _TITLE.match(text, day.end)
               for m in _BEGINS.finditer(text))


class _Day(NamedTuple):
    """A date in a text, or a year alone: its first day, the day from which it is over, and where in the
    text it ends."""

    first: date
    over: date
    end: int


def _day_at(text: str, at: int) -> _Day | None:
    """The date or the year that stands in ``text`` at ``at``. A month stands for its first day."""
    for before in ("", "on "):  # the search reads a date in figures only behind such a word
        if m := _DATE.match(before + text[at:]):
            day = extract_date(m[0])
            return _Day(day, day, at + m.end() - len(before)) if day else None
    if (m := _YEAR.match(text, at)) and not is_amount(text, m.end()):
        year = int(m[0])
        return _Day(date(year, 1, 1), date(year + 1, 1, 1), m.end())
    return None


def is_amount(text: str, end: int) -> bool:
    """Whether the number that ends in ``text`` at ``end`` has a unit: "2000 rupees", "2.5 per cent"."""
    return _AMOUNT.match(text, end) is not None


# ------------------------------------------------------------------ nearly the same

TURNING = ("not", "no", "never", "nor", "neither", "nothing", "only", "except", "unless", "without")
_TOKEN = re.compile(r"[^\W\d_]+|(\d+(?:,\d{2,3})*(?:\.\d+)?)(?:(?:st|nd|rd|th)\b)?")
_VALUES = {w: step * n for step, first, words in (
    (1, 0, ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
            "sixteen seventeen eighteen nineteen")),
    (1, 0, ("zeroth first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth "
            "thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth")),
    (10, 2, "twenty thirty forty fifty sixty seventy eighty ninety"),
    (10, 2, "twentieth thirtieth fortieth fiftieth sixtieth seventieth eightieth ninetieth"),
) for n, w in enumerate(words.split(), first)}
_SCALES = {w: 10**n for n, words in (
    (2, "hundred hundreds hundredth"), (3, "thousand thousands thousandth"), (5, "lakh lakhs lac lacs"),
    (6, "million millions mn"), (7, "crore crores cr"), (9, "billion billions bn"), (12, "trillion trillions"),
) for w in words.split()}
# What makes one number, with a letter for each word and "_" before one that only a space or a hyphen parts
# from the last: a figure (f), one to nine (u), another number below twenty (o), a ten (t), a scale (s), "and" (a).
_ONE_NUMBER = re.compile(r"[fuots](?:_s|(?<=s)_f|(?<=s)(?:_a)?_[uot]|(?<=t)_u)*")


class Said(NamedTuple):
    """What a sentence says. ``words`` are in small letters, and a number is one of them. ``alike`` is what
    has to be equal in two that are nearly the same: the figures in order, and how often each of ``TURNING``
    stands there."""

    words: tuple[str, ...]
    alike: tuple[tuple[Fraction, ...], tuple[int, ...]]


def said(text: str) -> Said:
    found = list(_words(_apart(normalize(text))))
    words = tuple(w if isinstance(w, str) else f"#{w}" for w in found)
    return Said(words, (tuple(w for w in found if not isinstance(w, str)), tuple(words.count(w) for w in TURNING)))


def near(a: Said, b: Said) -> bool:
    """Whether the two say nearly the same: at least 9 of 10 words are."""
    both = len(a.words) + len(b.words)
    if a.alike != b.alike or 20 * min(len(a.words), len(b.words)) < 9 * both:
        return False
    return 20 * sum((Counter(a.words) & Counter(b.words)).values()) >= 9 * both


def _words(text: str) -> Iterator[str | Fraction]:
    """The words of ``text``, and for each number its value: "one hundred and twenty" and "5 lakh" are one."""
    tokens = list(_TOKEN.finditer(text))
    row, at, done = "", 0, 0
    for m in tokens:
        row += ("_" if text[at : m.start()] in ("", " ", "-") else ".") + _kind(m)
        at = m.end()
    for run in _ONE_NUMBER.finditer(row):
        first, last = run.start() // 2, run.end() // 2
        yield from (m[0] for m in tokens[done:first])
        yield _worth(tokens[first:last])
        done = last
    yield from (m[0] for m in tokens[done:])


def _kind(m: re.Match[str]) -> str:
    value = _VALUES.get(m[0])
    if m[1]:
        return "f"
    if value is None:
        return "s" if m[0] in _SCALES else "a" if m[0] == "and" else "w"
    return "u" if 0 < value < 10 else "o" if value < 20 else "t"


def _worth(number: Iterable[re.Match[str]]) -> Fraction:
    whole, part = Fraction(0), None  # what stands before the last scale, and behind it
    for m in number:
        if (size := _SCALES.get(m[0])) is None:
            if m[0] != "and":
                part = (part or 0) + (Fraction(m[1].replace(",", "")) if m[1] else _VALUES[m[0]])
        elif size == 100:
            part = (part or 1) * size
        elif part is None and whole:
            whole *= size  # "1 lakh crore"
        else:
            whole, part = whole + (part or 1) * size, None
    return whole + (part or 0)


__all__ = ["TURNING", "Said", "is_amount", "near", "said", "says_so"]
