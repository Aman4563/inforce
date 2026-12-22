"""Shared record types."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal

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
