"""The NBFC and payments lens, and which listed pages to fetch for it."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from inforce.ingest.rbi_listings import ListingRow

LENS_SECTIONS = {
    "Non-Banking Financial Companies": "nbfc",
    "Payment and Settlement System": "payments",
}

LENS_TITLE = re.compile(
    r"non-banking|nbfc|housing finance|core investment|microfinance|account aggregator"
    r"|peer to peer|p2p|mortgage guarantee|primary dealer|digital lending|scale based"
    r"|prepaid payment|\bppis?\b|payment system|payment aggregator|payment gateway"
    r"|payment and settlement|\bcards?\b|tokeni[sz]ation|\bupi\b|\bneft\b|\brtgs\b"
    r"|bharat bill|white label atm|cross-border payment",
    re.IGNORECASE,
)

_NBFC_TITLE = re.compile(
    r"non-banking|nbfc|housing finance|core investment|microfinance|account aggregator"
    r"|peer to peer|p2p|mortgage guarantee|primary dealer|digital lending|scale based",
    re.IGNORECASE,
)
_PAYMENTS_TITLE = re.compile(
    r"prepaid payment|\bppis?\b|payment system|payment aggregator|payment gateway"
    r"|payment and settlement|\bcards?\b|tokeni[sz]ation|\bupi\b|\bneft\b|\brtgs\b"
    r"|bharat bill|white label atm|cross-border payment",
    re.IGNORECASE,
)

PINNED = ("rbi:nt:13170",)  # the mass-withdrawal notice that every R10 edge cites

Reason = Literal["md_current", "md_superseded", "amendment", "rss", "repealed_direction", "pinned"]

MD_URL = "https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id={id}"
NT_URL = "https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id={id}&Mode=0"


@dataclass(frozen=True)
class PageTarget:
    doc_id: str
    url: str
    reason: Reason
    entity_types: list[str]


def _target(kind: str, page_id: int, reason: Reason, entity_types: list[str]) -> PageTarget:
    url = (MD_URL if kind == "md" else NT_URL).format(id=page_id)
    return PageTarget(f"rbi:{kind}:{page_id}", url, reason, entity_types)


def _title_entities(title: str) -> list[str]:
    types = []
    if _NBFC_TITLE.search(title):
        types.append("nbfc")
    if _PAYMENTS_TITLE.search(title):
        types.append("payments")
    return types


def select_pages(rows: list[ListingRow]) -> list[PageTarget]:
    """Pages to fetch for the lens, one target per document, in rule order."""
    chosen: dict[str, PageTarget] = {}

    def add(t: PageTarget) -> None:
        chosen.setdefault(t.doc_id, t)

    for r in rows:  # 1. Master Directions in the lens sections
        if r.source == "md" and r.page_id and r.section in LENS_SECTIONS:
            reason: Reason = "md_superseded" if r.superseded else "md_current"
            add(_target("md", r.page_id, reason, [LENS_SECTIONS[r.section]]))
    for r in rows:  # 2. amendments, 3. RSS items, by title
        if (
            r.source in ("amend", "rss")
            and r.page_kind
            and r.page_id
            and LENS_TITLE.search(r.title)
        ):
            reason = "amendment" if r.source == "amend" else "rss"
            add(_target(r.page_kind, r.page_id, reason, _title_entities(r.title)))
    for r in rows:  # 4. withdrawn Directions that have a page
        if (
            r.source.startswith("wd_")
            and r.page_kind
            and r.page_id
            and "Direction" in r.title
            and LENS_TITLE.search(r.title)
        ):
            add(_target(r.page_kind, r.page_id, "repealed_direction", _title_entities(r.title)))
    for doc_id in PINNED:  # 5. pinned, whatever the lens says
        _, kind, ident = doc_id.split(":")
        chosen[doc_id] = _target(kind, int(ident), "pinned", [])
    return list(chosen.values())
