"""The mass withdrawal of November 28, 2025: notice 13170 and the withdrawn lists.

The notice withdrew and repealed, with immediate effect, the Department of Regulation
circulars listed in its Annex. The Annex is a link to the Department of Regulation's withdrawn
list, so every row of that list dated before the notice is withdrawn by it. The list marks some
rows with "@", and its footnote says when those go: "@-circulars shall be repealed with effect
from January 01, 2026". Rows of other lists are withdrawn by the list itself, on a date the list
does not give. So are rows dated on the notice's own day or later: RBI issued on that day what
took the place of the circulars it withdrew, and put some of it on the list later.
"""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13170&Mode=0

from __future__ import annotations

import re
from datetime import date

from inforce.ingest.rbi_pages import DATE, parse_date
from inforce.models import Doc

WITHDRAWAL_NOTICE = "rbi:nt:13170"
WITHDRAWAL_DATE = date(2025, 11, 28)  # the notice's date; it covers the rows dated before it
DEFERRAL_DATE = date(2026, 1, 1)  # the "@" footnote's date on the list as fetched
DOR_LIST = "rbi:list:wd_dor"
DEFERRED_MARK = "@"  # the mark that ends a deferred row's title (inforce.ingest.rbi_listings)

# Paragraph 3 of the notice: "... 9445 circulars listed in the Annex, which are either ...,
# are withdrawn by the Reserve Bank with immediate effect and are hereby repealed." The
# quote is always this span of the parsed paragraph, never a literal typed here, so it is
# verbatim by construction; the count is read from the same span.
NOTICE_SENTENCE = re.compile(
    r"(\d[\d,]*) circulars listed in the Annex\b.*?\bhereby repealed\.", re.IGNORECASE
)


# The date a footnote sets, not any date it mentions ("circulars issued up to <date> shall
# be repealed with effect from <date>" sets the second).
_WITH_EFFECT_FROM = re.compile(
    rf"\b(?:with\s+effect\s+from|w\.e\.f\.?)\s+({DATE})", re.IGNORECASE
)


def footnote_date(footnote: str) -> date | None:
    """The date a footnote says its rows go ("... with effect from January 01, 2026"), or
    None if it gives no "with effect from" date."""
    m = _WITH_EFFECT_FROM.search(footnote)
    if m is None:
        return None
    try:
        return parse_date(m.group(1))
    except ValueError:
        return None


def under_notice(list_id: str, day: date) -> bool:
    """True if a row of ``list_id`` dated ``day`` is withdrawn by the notice."""
    return list_id == DOR_LIST and day < WITHDRAWAL_DATE


def notice_sentence(notice: Doc | None) -> tuple[str, int | None]:
    """The notice's own sentence, verbatim, and the number of circulars it counts."""
    for p in notice.paragraphs if notice is not None else ():
        m = NOTICE_SENTENCE.search(p.text)
        if m:
            return m.group(0), int(m.group(1).replace(",", ""))
    return "", None
