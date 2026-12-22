"""Shared record types."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from inforce.ingest.rbi_listings import ListingRow

LockStatus = Literal["ok", "not_modified", "blocked", "gone", "not_html"]


@dataclass(frozen=True)
class LockEntry:
    """One line of corpus.lock: what was fetched for a document, and when."""

    doc_key: str
    url: str
    fetched_on: str
    first_seen: str
    raw_sha256: str | None
    content_sha256: str | None
    etag: str | None
    last_modified: str | None
    status: LockStatus

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LockEntry:
        return cls(**data)


@dataclass(frozen=True)
class ListSnapshot:
    """One listing as evidence: the rows plus the verbatim text edges may quote.

    row_titles[i] is the verbatim (whitespace-collapsed) title cell of rows[i]. For the
    superseded Master Direction it includes the "[superseded by ...]" text. footnotes are
    the non-empty single-cell note rows of a list, such as the "@" repeal note.
    """

    list_id: str
    heading: str | None
    rows: list[ListingRow]
    row_titles: list[str]
    footnotes: list[str] = field(default_factory=list)
