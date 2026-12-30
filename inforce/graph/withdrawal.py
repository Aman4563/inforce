"""The mass withdrawal of November 28, 2025: notice 13170 and the withdrawn lists.

The notice withdrew and repealed, with immediate effect, the Department of Regulation
circulars listed in its Annex. The Annex is a link to the Department of Regulation's withdrawn
list, so every row of that list dated before the notice is withdrawn by it. The list marks some
rows with "@", and its footnote says when those go: "@-circulars shall be repealed with effect
from January 01, 2026". Rows of other lists are withdrawn by the list itself, on a date the list
does not give. So are rows dated on the notice's own day or later: RBI issued on that day what
took the place of the circulars it withdrew, and put some of it on the list later.

**A page of which the Annex names only a part.** RBI prints some circulars and the notifications that
they enclose on one page, and its lists name such a page by any of their numbers. The Annex has some
pages only by the number of a notification, and the list of the Department of Supervision has the same
page by the circular's own number, or by another notification. The notice then didn't withdraw what the page
is about, and doesn't end it (``named_in_part``).
"""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13170&Mode=0

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from datetime import date

from inforce.ingest.rbi_pages import DATE, parse_date
from inforce.models import Doc, ListSnapshot
from inforce.refs import canonical_ref

WITHDRAWAL_NOTICE = "rbi:nt:13170"
WITHDRAWAL_DATE = date(2025, 11, 28)  # the notice's date; it covers the rows dated before it
DEFERRAL_DATE = date(2026, 1, 1)  # the "@" footnote's date on the list as fetched
DOR_LIST = "rbi:list:wd_dor"
SUPERVISION_LIST = "rbi:list:wd_dos"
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


# what stands around the number itself in some of RBI's spellings of it
_AROUND = re.compile(r"NOTIFICATION|NOS?(?=[^A-Z]|$)")


def plain_number(ref: str) -> str:
    """The letters and digits of a number, less "Notification" and "No.": the same for each of RBI's
    spellings of it."""
    return re.sub(r"[^A-Z0-9]", "", _AROUND.sub("", canonical_ref(ref)))


def is_one_of(ref: str, numbers: Iterable[str]) -> bool:
    """True if ``ref`` is one of ``numbers``. Either of the two may have more before it, as in "Master Direction
    DNBR.PD.008/…" or in a number without its department."""
    given = plain_number(ref)
    return any(own.endswith(given) or given.endswith(own) for own in map(plain_number, numbers) if own and given)


Row = tuple[str, str, date, str | None]  # of a list of withdrawn circulars: the list, the node, the day, the number


def rows_of(lists: Iterable[ListSnapshot]) -> Iterator[Row]:
    """The rows of ``lists``, which are in their evidence form."""
    for x in lists:
        for row in zip(x.stub_ids, x.row_dates, x.row_refs, strict=False):
            yield (x.list_id, *row)


def named_in_part(rows: Iterable[Row], docs: Mapping[str, Doc]) -> dict[str, list[str]]:
    """The held pages of which the notice's Annex names only a part, each with the numbers that it names there.

    That is so only if the list of the Department of Supervision has the page too, so that something of it is
    left for that department to withdraw. A row of the Annex with one of the page's own numbers means the
    whole page, and so may one without a number."""
    annex: dict[str, list[str | None]] = {}
    supervision = set()
    for list_id, node, day, ref in rows:
        if list_id == SUPERVISION_LIST:
            supervision.add(node)
        elif under_notice(list_id, day):
            annex.setdefault(node, []).append(ref)
    out = {}
    for node, refs in annex.items():
        doc, given = docs.get(node), [r for r in refs if r]
        if node in supervision and doc is not None and doc.refs and len(given) == len(refs) and not any(
                is_one_of(r, doc.refs) for r in given):
            out[node] = _tidy(given)
    return out


def _tidy(refs: Iterable[str]) -> list[str]:
    """Each number once, without the soft hyphens and the blanks that RBI's lists have in some."""
    return list(dict.fromkeys(" ".join(r.replace("\u00ad", "").split()) for r in refs))


def listed_as(rows: Iterable[Row], numbers: Callable[[str], Sequence[str]]) -> dict[tuple[str, str], list[str]]:
    """By which numbers RBI's lists have a node, if none of them is one of the ``numbers`` that the node has here: by
    the list, or by the notice for its Annex, and the node. Most are notifications printed on its page."""
    named: dict[tuple[str, str], list[str]] = {}
    for list_id, node, day, ref in rows:
        if ref:
            source = WITHDRAWAL_NOTICE if under_notice(list_id, day) else list_id
            named.setdefault((source, node), []).append(ref)
    return {key: _tidy(refs) for key, refs in named.items() if (own := numbers(key[1]))
            and not any(is_one_of(r, own) for r in refs)}


def notice_sentence(notice: Doc | None) -> tuple[str, int | None]:
    """The notice's own sentence, verbatim, and the number of circulars it counts."""
    for p in notice.paragraphs if notice is not None else ():
        m = NOTICE_SENTENCE.search(p.text)
        if m:
            return m.group(0), int(m.group(1).replace(",", ""))
    return "", None
