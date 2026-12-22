"""The lines of an amendment that change nothing: its short title, when it commences, whose powers
it uses, and the sentence that opens the clauses.

A deletion is certain only if every other line of the page is known, since any line may limit it
("Clause (1) shall take effect on April 1, 2028", "This shall not apply to loans sanctioned
before ..."). Such lines cannot be listed, so it is the harmless ones that are: ``plain`` says yes
only to a sentence made up of the words below, once titles, notification numbers, dates and
"paragraph 4 above" are taken out. A word that is not here ("except", "not", "for", "only",
"notified", "months") or a number that is left makes it a line nobody has explained.
"""

from __future__ import annotations

import re
from datetime import date

from inforce.ingest.rbi_pages import DATE, parse_date

_WORDS = frozenset("""
a above accordingly aforesaid also amend amended amending amendment amendments amends an and another are
as at be been being below by called changes circular come comes commencement contained consequent consequential
corresponding date dated direction directions directs effect effected effective follow following
follows force forthwith framework from further given has have hereby herein hereinafter immediate
immediately in instructions into is issuance issue issued issues known made makes manner master
mentioned modification modifications modified modifies modify namely necessary notification
notifications of on order provided provisions referred regulatory revised said separately shall
short specified stand stands terms that the these this title to under various vide viz was will
with would
""".split())  # noqa: SIM905
_MODERN = re.compile(
    r"Reserve Bank of India\s*(?:of India\s*)?\((?:[^()]|\([^()]*\))+\)"
    r"[^().;]{0,12}(?:\(?\w*\s*Amendment\)?)?[^().;]{0,14}?\s*(?:Directions|Guidelines)"
    r"(?:,?\s*\d{4})?", re.IGNORECASE)
_OLDER = re.compile(
    r"(?<=the )(?:\"|')?(?:Non-Banking|Residuary|Miscellaneous|Infrastructure|Systemically|Core|"
    r"Mortgage|Securiti[sz]ation)\b[^.;]{4,160}?\(\s*Reserve\s+Bank\s*\)\s*Directions?,?\s*\d{4}",
    re.IGNORECASE)
_NUMBER = re.compile(
    r"\bNotification\s*(?:Nos?\b\s*\.?)?\s*D[A-Z]{2,4}\b(?:(?!dated)[^,;]){3,45}?\s*(?=dated|[,;]|$)",
    re.IGNORECASE)
_DEFINES = re.compile(
    r"\(?\s*here(?:in)?after\s+(?:referred|called)\b[^)]{0,60}?directions?['\"]?\s*\)?", re.IGNORECASE)
# "It has been decided to issue comprehensive instructions ... to all NBFCs, excluding ..." says
# whom the new text is for, and why there is an amendment, not what a clause leaves alone.
_TELLS = re.compile(
    r"\bthere\s+is\s+a\s+(?:felt\s+)?need\s+to\s+(?:further\s+)?amend\b|\bPlease\s+refer\s+to\b"
    r"|\bit\s+has\s+been\s+decided\s+to\s+issue\b|\bhad\s+(?:earlier\s+)?(?:issued|announced)\b",
    re.IGNORECASE)
_ORDERS = re.compile(r"\b(?:shall|will|must)\b", re.IGNORECASE)
_CROSS = re.compile(r"\bin\s+terms\s+of\s+para(?:graph)?\s+\d{1,2}\s+above\b", re.IGNORECASE)
_MARKER = re.compile(r"\s*(?:\d{1,2}\.?\s*)?(?:\(\w{1,5}\)|\d{1,2}[A-Z]?[.)]|[ivxl]{1,5}[.)])?\s*")
_ANY_DATE = re.compile(DATE, re.IGNORECASE)
# 13501: "The extant regulations governing agency business have been reviewed and, accordingly, the
# Master Direction shall be amended"; it then sends some instructions to other Directions.
_REVIEWED = re.compile(
    r"The extant regulations governing [\w ]+ have been reviewed and,?"
    r"|the regulatory instructions on [\w ]+ (?=shall be consolidated in\b)", re.IGNORECASE)
_CONSOLIDATED = re.compile(r"\bconsolidated in\b", re.IGNORECASE)
_POWERS = re.compile(
    r"(?:\b(?:the\s+)?Reserve\s+Bank\s+of\s+India\s*,?\s*(?:\([^()]{0,30}\)\s*)?,?\s*(?:having\s+)?)?"
    r"\b(?:exercise\s+of\s+(?:the\s+|all\s+)?powers|considered\s+it\s+necessary|being\s+satisfied"
    r"|having\s+satisfied)\b.*?\bhereby\b(?:\s*,?\s*in\s+exercise\s+of\b.*?\bdirects\b)?", re.IGNORECASE | re.DOTALL)
# What a sentence needs to set a rule or a limit. Without any of these it tells how the
# amendment came about; asked only of what stands above the amending statement.
_SETS_A_RULE = re.compile(
    r"\b(?:shall|will|may|must|should|would|can|only|except|excluding|unless|until|till|continu\w+"
    r"|appl(?:y|ies|icable|icability)|exempt\w*|effect\w*|forces?|limit\w*|govern(?:s|ed)?|retain\w*"
    r"|not|need|more|earlier|later|before)\b", re.IGNORECASE)
_SIGNED = re.compile(
    r"\s*(?:Yours\s+(?:faithfully|sincerely),?|(?:Sd/-\s*)?\(?[A-Z][\w. ]{2,40}\)?\s*\(?(?:Principal\s+)?(?:(?:Chief\s+)?"
    r"General\s+Manager|Executive\s+Director|Deputy\s+Governor)[\w -]*\)?)\s*")
_AT_ONCE = re.compile(
    r"\bimmediate\s+effect\b|\b(?:immediately|forthwith)\s*(?:[.,;:]|$)"
    r"|\bdate\s+of\s+(?:their\s+|its\s+)?(?:issue|issuance)\s*(?:[.,;:]|$"
    r"|of\s+(?:these|this|the\s+said)\s+(?:Amendment\s+)?Directions?\b)", re.IGNORECASE)
_STARTS = re.compile(r"\binto\s+(?:effect|force)\b|\btakes?\s+effect\b|\beffective\b", re.IGNORECASE)


def plain(sentence: str, effective: date | None = None) -> bool:
    """True if ``sentence`` says nothing but what the module docstring lists. ``effective``: a
    date after it is not plain, for part of the page may then start later. Nor is a line on the
    commencement that says neither a date nor "immediate"."""
    text = _POWERS.sub("", sentence, count=1)
    text = _MARKER.sub("", text, count=1)
    for known in (_MODERN, _OLDER, _NUMBER):
        text = known.sub(" ", text)
    text = _DEFINES.sub(" ", text)
    if _REVIEWED.search(text):
        text = _CONSOLIDATED.sub(" in ", _REVIEWED.sub(" ", text))
    if _STARTS.search(text) and not (_ANY_DATE.search(text) or _AT_ONCE.search(text)):
        return False  # it takes effect, and from when is not said
    for m in _ANY_DATE.finditer(text):
        try:
            if effective is not None and parse_date(m[0]) > effective:
                return False
        except ValueError:
            return False
    text = _CROSS.sub(" ", _ANY_DATE.sub(" ", text))
    return re.search(r"\d", text) is None and set(re.findall(r"[a-z]+", text.lower())) <= _WORDS


def background(sentence: str) -> bool:
    """True if ``sentence``, above the amending statement, sets no rule and no limit."""
    text = _MODERN.sub(" ", sentence)
    if _TELLS.search(text) and not _ORDERS.search(text):
        return True
    return _SETS_A_RULE.search(text) is None or (
        _POWERS.search(sentence) is None and re.match(
            r"\s*(?:\d\.\s*)?(?:Accordingly,\s*)?(?:on\s+a\s+review[^.]*)?in\s+exercise\s+of\b", sentence,
            re.IGNORECASE) is not None)


_LETTERHEAD = re.compile(
    r"\s*(?:RESERVE BANK OF INDIA|DEPARTMENT OF)[A-Z0-9 ,.&-]*\bCENTRAL OFFICE\b[A-Z0-9 ,.&-]*")


def signature(text: str) -> bool:
    """True for who signs, and for the address at the head of each notification of a page."""
    return _SIGNED.fullmatch(text) is not None or _LETTERHEAD.fullmatch(text) is not None


def at_once(sentence: str) -> bool:
    """True if ``sentence`` plainly says that the page takes effect on the day it is issued."""
    return _AT_ONCE.search(sentence) is not None and plain(sentence)
