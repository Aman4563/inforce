"""Where RBI text in this repository comes from, and how each copy says so."""

from __future__ import annotations

import re

from inforce.ingest.fetch import RBI_LISTINGS
from inforce.ingest.scope import MD_URL, NT_URL

LISTS = {"rbi:list:wd_rra": "wd", "rbi:list:wd_dor": "wd", "rbi:list:wd_dos": "wd"}
ADDRESS = re.compile(r"https://(?:www\.)?rbi\.org\.in/[^\s\"'`<>,)|]*[^\s\"'`<>,)|.]")


def address(doc_id: str) -> str:
    """The address of an RBI page or list: "rbi:nt:13755", "rbi:list:wd_dor"."""
    if doc_id in LISTS:
        return RBI_LISTINGS[LISTS[doc_id]]
    _, kind, number = doc_id.split(":")
    return {"md": MD_URL, "nt": NT_URL}[kind].format(id=number)


def credit(*where: str) -> str:
    """The credit an excerpt carries. ``where``: document ids, or addresses."""
    pages = [w if w.startswith("https:") else address(w) for w in where]
    return ("Source: Reserve Bank of India. Excerpt, text unchanged; not endorsed by RBI. "
            + ", ".join(dict.fromkeys(pages)))


def credited(text: str) -> set[str]:
    """The RBI addresses ``text`` credits; none if it does not name RBI as the source."""
    if not re.search(r"Source: Reserve Bank of India\b", text):
        return set()
    return {a.replace("&amp;", "&") for a in ADDRESS.findall(text)}
