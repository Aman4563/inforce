"""What kind of question it is, and the references and date it names.

The rules are tried in this order:

| Route | Condition |
|---|---|
| ``lookup`` | it holds an RBI or department reference |
| ``temporal`` | it holds a date phrase |
| ``change_history`` | it holds a word of change ("amended", "previous", "withdrawn") |
| ``general`` | otherwise |

A date phrase is a month and year, with or without a day ("March 2026", "April 1, 2027"), or a
date in figures after "as on", "as of", "on", "before", "after", "since" or "from". Figures are
read day first ("01/04/2027" is 1 April), except "2027-04-01". A date that does not exist is not
a date phrase.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Literal

from inforce.refs import canonical_ref, find_ref_spans
from inforce.textnorm import normalize

Route = Literal["lookup", "temporal", "change_history", "general"]

_CHANGE = re.compile(
    r"\b(chang(e|ed)|amend(ed|ment|ments)?|replac(ed|es)|supersed(ed|es)|repeal(ed)?|history"
    r"|previous|earlier|withdrawn)\b", re.IGNORECASE)

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
          r"|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?")
_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
_YEAR = r"(?:19|20)\d{2}(?!\d)"
_WHEN = r"\b(?:as on|as of|on|before|after|since|from) (?:the )?"
# longest first at any place, so "31 February 2027" is never read as "February 2027"
_DATE = re.compile(
    rf"\b(?P<d1>{_DAY}) (?:of )?(?P<m1>{_MONTH}),? (?P<y1>{_YEAR})"
    rf"|\b(?P<m2>{_MONTH}) (?P<d2>{_DAY}),? (?P<y2>{_YEAR})"
    rf"|\b(?P<m3>{_MONTH}),? (?P<y3>{_YEAR})"
    rf"|{_WHEN}(?P<y4>{_YEAR})-(?P<m4>\d\d)-(?P<d4>\d\d)(?!\d)"
    rf"|{_WHEN}(?P<d5>\d{{1,2}})(?P<sep>[./-])(?P<m5>\d{{1,2}})(?P=sep)(?P<y5>{_YEAR})",
    re.IGNORECASE)
_RBI = re.compile(r"(?<![\w/])rbi/(?:[a-z]+/)?(?=\d)", re.IGNORECASE)


def query_refs(text: str) -> list[tuple[int, int, str]]:
    """``(start, end, canonical ref)`` of each reference in a question, in order. People type
    references in lower case, so "rbi/dor/" counts as "RBI/DOR/" here."""
    found = find_ref_spans(_RBI.sub(lambda m: m[0].upper(), text))  # the same length, so offsets hold
    return [(a, b, canonical_ref(ref)) for a, b, ref in found]


def extract_date(text: str) -> date | None:
    """The first date a question names, or None. A month and year stand for its first day."""
    for m in _DATE.finditer(normalize(text)):
        part = {k[0]: v for k, v in m.groupdict().items() if v is not None and k != "sep"}
        month = part["m"]
        number = int(month) if month.isdigit() else _MONTHS.index(month[:3].lower()) + 1
        day = int(re.match(r"\d+", part.get("d", "1"))[0])
        try:
            return date(int(part["y"]), number, day)
        except ValueError:
            continue
    return None


def route(text: str) -> Route:
    text = normalize(text)
    if query_refs(text):
        return "lookup"
    if extract_date(text) is not None:
        return "temporal"
    if _CHANGE.search(text):
        return "change_history"
    return "general"
