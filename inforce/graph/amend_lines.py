"""The lines of an amendment that change nothing: its short title, when it commences, whose powers
it uses, and the sentence that opens the clauses.

A deletion is certain only if every other line of the page is known, since any line may limit it
("Clause (1) shall take effect on April 1, 2028", "This shall not apply to loans sanctioned
before ..."). Such lines cannot be listed, so it is the harmless ones that are: ``plain`` says yes
only to a sentence made up of the words below, once titles, notification numbers, dates and
"paragraph 4 above" are taken out. A word that is not here ("except", "not", "for", "only",
"notified", "months") or a number that is left makes it a line nobody has explained.

Above the amending statement RBI also says why it amends. There ``background`` accepts the kinds of
sentence listed at ``_KINDS``, and ``addressed`` the lines of a letter's head. Any other line may set
a limit too ("The deletion of paragraph 160 is for Upper Layer HFCs."), so it is not explained.
"""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13501&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13542&Mode=0

from __future__ import annotations

import re
from datetime import date

from inforce.ingest.rbi_pages import DATE, parse_date

_WORDS = frozenset("""
a above accordingly aforesaid also amend amended amending amendment amendments amends an and are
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
_CROSS = re.compile(r"\bin\s+terms\s+of\s+para(?:graph)?\s+\d{1,2}\s+above\b", re.IGNORECASE)
_MARKER = re.compile(r"\s*(?:\d{1,2}\.?\s*)?(?:\(\w{1,5}\)|\d{1,2}[A-Z]?[.)]|[ivxl]{1,5}[.)])?\s*")
_ANY_DATE = re.compile(DATE, re.IGNORECASE)
# 13501: "The extant regulations governing agency business have been reviewed and, accordingly, the
# Master Direction shall be amended"; it then sends some instructions to other Directions.
_REVIEWED = re.compile(
    r"The extant regulations governing [\w ]+ have been reviewed and,?"
    r"|the regulatory instructions on [\w ]+ (?=shall be consolidated in\b)", re.IGNORECASE)
# 13493: "another Amendment Direction, viz., <title>, is being issued separately"
_SISTER = re.compile(r"\banother(?=\s+Amendment\s+Direction\b)", re.IGNORECASE)
_CONSOLIDATED = re.compile(r"\bconsolidated in\b", re.IGNORECASE)
_POWERS = re.compile(
    r"(?:\b(?:the\s+)?Reserve\s+Bank\s+of\s+India\s*,?\s*(?:\([^()]{0,30}\)\s*)?,?\s*(?:having\s+)?)?"
    r"\b(?:exercise\s+of\s+(?:the\s+|all\s+)?powers|considered\s+it\s+necessary|being\s+satisfied"
    r"|having\s+satisfied)\b.*?\bhereby\b(?:\s*,?\s*in\s+exercise\s+of\b.*?\bdirects\b)?", re.IGNORECASE | re.DOTALL)
# The kinds of sentence that tell how an amendment came about, each as RBI words it. A "?" group
# holds what only that kind may say; the rest of the sentence must pass ``_MAY_LIMIT``.
_TITLE = r"(?:the\s+)?(?:Master\s+Direction\s*-?\s*)?<title>"
_KINDS = tuple(re.compile(r"(?:\d{1,2}\.\s*)?" + kind + r"[\s.]*", re.IGNORECASE) for kind in (
    # "Please refer to <title>", "... to paragraphs 92 and 93 of <title>, which inter alia specify"
    (r"Please\s+refer\s+to\s+(?P<rest>(?:(?!\b(?:which|that|who|whose|for|if|where|when|is|are|was"
    r"|were|to)\b)[^;:])+(?:,\s*which\s+(?:inter\s+alia\s+)?specify\s+[^;:]+)?)"),
    # "Certain instructions on <subject> have been issued to NBFCs under <title>"
    r"Certain\s+instructions\s+on\s+(?P<rest>[^;:]+?\s+have\s+been\s+issued\s+to\s+[^;:,]+)",
    r"(?:The\s+)?Reserve\s+Bank\s+had\s+earlier\s+issued\s+instructions\s+on\s+(?P<rest>[^;:]+)",
    rf"(?:The\s+)?Reserve\s+Bank\s+ha[ds]\s+issued\s+{_TITLE}(?P<rest>[^;:]*)",
    # "it has been decided to issue comprehensive instructions on <subject> to all NBFCs, excluding
    # ...": whom the new text is for, not what a clause leaves alone
    (r"(?:The\s+extant\s+instructions\s+have\s+since\s+been\s+reviewed\s+and\s+)?it\s+has\s+been"
    r"\s+decided\s+to\s+issue\s+(?:comprehensive\s+)?instructions\s+on\s+(?P<rest>[^;:]+?\s+to"
    r"\s+all\s+[^;:,]+)(?:,\s*(?:including\s+[\w ]+\s+but\s+)?excluding\s+(?P<whom>[^;:]+))?"),
    # "there is a felt need to amend these instructions", "... to amend the Directions based on a
    # review of regulations applicable to NBFCs in the Upper Layer": what was reviewed
    (r"(?:Upon\s+a\s+review\s+and\s+to\s+ensure\s+(?P<why>[^;:]+?),\s*)?there\s+is\s+a\s+(?:felt\s+)?"
    r"need\s+to\s+(?:further\s+)?amend\s+(?:the\s+same|these\s+instructions|the\s+Directions)\b"
    r"(?:\s+based\s+on\s+a\s+review\s+of\s+(?P<reviewed>(?:instructions|regulations)\s[^;:]*))?"
    r"(?P<rest>[^;:]*)"),
))
# "On a review, and in exercise of the powers ..., the Reserve Bank ... hereby issues ..."
_ISSUES = re.compile(
    r"(?:\d{1,2}\.\s*)?(?:Accordingly,\s*)?(?:on\s+a\s+review,?\s*(?:and\s+)?)?(?:in\s+)?,?\s*"
    r"issues\s+(?:to\s+every\s+\w+\s+)?the\s+(?:following\s+)?Amendment\s+Directions"
    r"(?:\s+hereinafter\s+specified)?[\s.]*", re.IGNORECASE)
# What none of these kinds needs, and a limit may: whom, when, or what is done to a paragraph.
_MAY_LIMIT = re.compile(
    r"\b(?:shall|will|may|must|should|would|can|only|except|exclud\w+|unless|until|till|continu\w+"
    r"|appl(?:y|ies|ying|icable|icability)|exempt\w*|effect\w*|forces?|limit\w*|govern(?:s|ed)?|retain\w*"
    r"|keep\w*|not|need|more|earlier|later|before|after|delet\w+|omi(?:t|ssion)\w*|substitut\w+"
    r"|replac\w+|withdr\w+|repeal\w*|insert\w*|modif\w+|changes?|clauses?|layers?|provided"
    r"|deposit[- ]taking)\b", re.IGNORECASE)
_NO_CUSTOMERS = re.compile(r"\bnot\s+having\s+any\s+customer\s+interface\b", re.IGNORECASE)
_OF_WHOM = re.compile(r"\bapplicable\s+to\b|\blayers?\b", re.IGNORECASE)
_PLACES = re.compile(r"\bparagraphs?\b", re.IGNORECASE)
# "All Housing Finance Companies (HFCs)", "Dear Sir / Madam,"
_ADDRESSED = re.compile(
    r"(?:To,?\s*)?All\s+(?:(?!deletions?\b|amendments?\b)[\w-]+\s+){1,5}(?:Companies|Dealers)"
    r"(?:\s*\([\w -]+\))?|(?:(?:dear|madam|sirs?)\b[\s/,]*)+", re.IGNORECASE)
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
    text = _SISTER.sub(" ", _DEFINES.sub(" ", text))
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
    """True if ``sentence``, above the amending statement, is of a kind known to set no limit: one
    of ``_KINDS``, or the powers used."""
    if _ISSUES.fullmatch(_POWERS.sub("", sentence, count=1)) and _POWERS.search(sentence):
        return True
    text = _DEFINES.sub(" ", _ANY_DATE.sub(" ", _MODERN.sub("<title>", sentence)))
    for kind in _KINDS:
        m = kind.fullmatch(text)
        if m is not None:
            said = " ".join(x or "" for x in m.groupdict().values())
            for part, known in (("whom", _NO_CUSTOMERS), ("reviewed", _OF_WHOM)):
                if m.groupdict().get(part):
                    said = said.replace(m[part], known.sub(" ", m[part]))
            return _MAY_LIMIT.search(said) is None and not (
                "decided" in text and _PLACES.search(said))
    return False


def addressed(text: str) -> bool:
    """True for whom a letter is to, and how it greets them."""
    return _ADDRESSED.fullmatch(text.strip()) is not None


_LETTERHEAD = re.compile(
    r"\s*(?:RESERVE BANK OF INDIA|DEPARTMENT OF)[A-Z0-9 ,.&-]*\bCENTRAL OFFICE\b[A-Z0-9 ,.&-]*")


def signature(text: str) -> bool:
    """True for who signs, and for the address at the head of each notification of a page."""
    return _SIGNED.fullmatch(text) is not None or _LETTERHEAD.fullmatch(text) is not None


def at_once(sentence: str) -> bool:
    """True if ``sentence`` plainly says that the page takes effect on the day it is issued."""
    return _AT_ONCE.search(sentence) is not None and plain(sentence)
