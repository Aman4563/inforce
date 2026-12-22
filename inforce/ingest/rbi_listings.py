"""Parsers for the RBI listing pages: Master Directions, amendments, RSS and withdrawn lists.

The parsers are pure: they take the page text and return rows. Nothing here fetches.
Whitespace inside titles is collapsed to single spaces; the words themselves are untouched.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from typing import Literal

from selectolax.lexbor import LexborHTMLParser, LexborNode

Source = Literal["md", "amend", "rss", "wd_dor", "wd_rra", "wd_dos"]
PageKind = Literal["md", "nt"]

MD_LIST_ID = "rbi:list:md"

# Withdrawn lists, keyed by the verbatim <h3> heading (compared case-insensitively).
_WITHDRAWN_HEADINGS: dict[str, Source] = {
    "circulars withdrawn as per recommendations of rra 2.0": "wd_rra",
    "circulars withdrawn by the department of regulation": "wd_dor",
    "circulars withdrawn by the department of supervision": "wd_dos",
}
_WITHDRAWN_DEPARTMENT: dict[str, str] = {
    "wd_dor": "Department of Regulation",
    "wd_dos": "Department of Supervision",
}

_DATE_HEADER = re.compile(r"^[A-Z][a-z]{2} \d{1,2}, \d{4}$")
_ID = re.compile(r"[?&]id=(\d+)", re.IGNORECASE)
_WS = re.compile(r"\s+")


@dataclass(frozen=True)
class ListingRow:
    source: Source
    page_kind: PageKind | None
    page_id: int | None
    ref: str | None
    title: str
    date: date
    section: str | None = None
    department: str | None = None
    superseded: bool = False
    deferred: bool = False
    superseded_by: int | None = None


@dataclass(frozen=True)
class ListSnapshot:
    """One listing as evidence: the rows plus the verbatim text edges may quote.

    row_titles[i] is the verbatim (whitespace-collapsed) title cell of rows[i]. For the
    superseded Master Direction it includes the "[superseded by ...]" text. footnotes are
    the single-cell note rows of a list, such as the "@" repeal note.
    """

    list_id: str
    heading: str | None
    rows: list[ListingRow]
    row_titles: list[str]
    footnotes: list[str] = field(default_factory=list)


def _collapse(text: str) -> str:
    return _WS.sub(" ", text).strip()


def _page_ref(href: str | None) -> tuple[PageKind | None, int | None]:
    if not href:
        return None, None
    href = href.strip()
    m = _ID.search(href)
    if m is None:
        return None, None
    low = href.lower()
    if "notificationuser.aspx" in low:
        return "nt", int(m.group(1))
    if "bs_viewmasdirections.aspx" in low:
        return "md", int(m.group(1))
    return None, None


def _first_page_link(node: LexborNode) -> tuple[PageKind | None, int | None]:
    for a in node.css("a"):
        kind, pid = _page_ref(a.attributes.get("href"))
        if pid is not None:
            return kind, pid
    return None, None


def _parse_date(text: str) -> date:
    return datetime.strptime(_collapse(text), "%B %d, %Y").date()


def _parse_short_date(text: str) -> date:
    return datetime.strptime(_collapse(text), "%b %d, %Y").date()


# ---- Master Directions -------------------------------------------------------------


def _md_entries(html: str) -> list[tuple[ListingRow, str]]:
    tree = LexborHTMLParser(html)
    section: str | None = None
    day: date | None = None
    out: list[tuple[ListingRow, str]] = []
    for tr in tree.css("tr"):
        head = tr.css_first("td.tableheader")
        if head is not None:
            text = _collapse(head.text())
            if _DATE_HEADER.match(text):
                day = _parse_short_date(text)
            else:
                section = text
            continue
        cell = tr.css_first("td")
        links = [a for a in tr.css("a.link2") if _page_ref(a.attributes.get("href"))[0] == "md"]
        if cell is None or not links or day is None:
            continue
        cell_text = _collapse(cell.text())
        first = next((a for a in links if _collapse(a.text())), links[0])
        title = _collapse(first.text())
        _, page_id = _page_ref(first.attributes.get("href"))
        superseded = "[superseded by" in cell_text
        superseded_by = None
        if superseded:
            _, superseded_by = _page_ref(links[-1].attributes.get("href"))
        row = ListingRow(
            source="md",
            page_kind="md",
            page_id=page_id,
            ref=None,
            title=title,
            date=day,
            section=section,
            superseded=superseded,
            superseded_by=superseded_by,
        )
        out.append((row, cell_text))
    return out


def parse_md_listing(html: str) -> list[ListingRow]:
    return [row for row, _ in _md_entries(html)]


def md_list_snapshot(html: str) -> ListSnapshot:
    entries = _md_entries(html)
    return ListSnapshot(
        list_id=MD_LIST_ID,
        heading=None,
        rows=[r for r, _ in entries],
        row_titles=[t for _, t in entries],
    )


# ---- Amendment Directions ----------------------------------------------------------


def parse_amendments(html: str) -> list[ListingRow]:
    tree = LexborHTMLParser(html)
    day: date | None = None
    rows: list[ListingRow] = []
    for tr in tree.css("tr"):
        head = tr.css_first("td.tableheader")
        if head is not None:
            day = _parse_short_date(head.text())
            continue
        link = tr.css_first("a.link2")
        if link is None or day is None:
            continue
        kind, page_id = _page_ref(link.attributes.get("href"))
        rows.append(
            ListingRow(
                source="amend",
                page_kind=kind,
                page_id=page_id,
                ref=None,
                title=_collapse(link.text()),
                date=day,
            )
        )
    return rows


# ---- RSS ---------------------------------------------------------------------------


def parse_rss(xml: str) -> list[ListingRow]:
    root = ET.fromstring(xml.lstrip("﻿"))
    rows: list[ListingRow] = []
    for item in root.iter("item"):
        title = _collapse(item.findtext("title") or "")
        kind, page_id = _page_ref(item.findtext("link"))
        pub = parsedate_to_datetime(item.findtext("pubDate") or "")
        rows.append(
            ListingRow(
                source="rss",
                page_kind=kind,
                page_id=page_id,
                ref=None,
                title=title,
                date=pub.date(),
            )
        )
    return rows


# ---- Withdrawn circulars -----------------------------------------------------------


def _heading_source(heading: str) -> Source:
    key = _collapse(heading).casefold()
    try:
        return _WITHDRAWN_HEADINGS[key]
    except KeyError:
        raise ValueError(f"unknown withdrawn-list heading: {heading!r}") from None


def _withdrawn_tables(html: str) -> list[tuple[Source, str, LexborNode]]:
    tree = LexborHTMLParser(html)
    found: list[tuple[Source, str, LexborNode]] = []
    for h3 in tree.css("h3"):
        heading = _collapse(h3.text())
        table = h3.next
        while table is not None and table.tag != "table":
            table = table.next
        if table is None:
            raise ValueError(f"no table after heading {heading!r}")
        found.append((_heading_source(heading), heading, table))
    return found


def _parse_withdrawn_table(
    source: Source, table: LexborNode
) -> tuple[list[ListingRow], list[str], list[str]]:
    rows: list[ListingRow] = []
    titles: list[str] = []
    footnotes: list[str] = []
    for tr in table.css("tr"):
        if tr.css_first("th") is not None:
            continue
        cells = tr.css("td")
        if len(cells) == 1:
            footnotes.append(_collapse(cells[0].text()))
            continue
        if source == "wd_rra":
            when, subject, dept = cells
            ref = None
            title_cell = subject
            department: str | None = _collapse(dept.text())
            link_cell = subject
        else:
            _, ref_cell, title_cell, when = cells
            ref = _collapse(ref_cell.text()) or None
            department = _WITHDRAWN_DEPARTMENT[source]
            link_cell = ref_cell
        title = _collapse(title_cell.text())
        deferred = title.endswith("@")
        if deferred:
            title = title[:-1].rstrip()
        kind, page_id = _first_page_link(link_cell)
        rows.append(
            ListingRow(
                source=source,
                page_kind=kind,
                page_id=page_id,
                ref=ref,
                title=title,
                date=_parse_date(when.text()),
                department=department,
                deferred=deferred,
            )
        )
        titles.append(_collapse(title_cell.text()))
    return rows, titles, footnotes


def parse_withdrawn(html: str) -> list[ListingRow]:
    out: list[ListingRow] = []
    for source, _, table in _withdrawn_tables(html):
        out.extend(_parse_withdrawn_table(source, table)[0])
    return out


def withdrawn_snapshots(html: str) -> dict[str, ListSnapshot]:
    """One ListSnapshot per withdrawn list, keyed by source, with its footnotes."""
    snaps: dict[str, ListSnapshot] = {}
    for source, heading, table in _withdrawn_tables(html):
        rows, titles, notes = _parse_withdrawn_table(source, table)
        snaps[source] = ListSnapshot(
            list_id=f"rbi:list:{source}",
            heading=heading,
            rows=rows,
            row_titles=titles,
            footnotes=notes,
        )
    return snaps


def list_heading(html: str, source: str) -> str:
    """The verbatim <h3> text of a withdrawn list, for use as edge evidence."""
    for src, heading, _ in _withdrawn_tables(html):
        if src == source:
            return heading
    raise ValueError(f"no list for source {source!r}")
