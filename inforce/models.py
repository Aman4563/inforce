"""Shared record types."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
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


DocKind = Literal["md", "nt"]
ParaKind = Literal["heading", "text", "table_row"]
ListedStatus = Literal["current", "superseded", "withdrawn"]


@dataclass(frozen=True)
class Link:
    """A link inside a paragraph to another RBI page we can name.

    target is ``rbi:md:<id>`` or ``rbi:nt:<id>``; start and end are offsets into the
    paragraph's own ``text`` (not ``Doc.text``), so ``paragraph.text[start:end] == text``.
    """

    target: str
    text: str
    start: int
    end: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Paragraph:
    """One block of a page: a heading, a text paragraph or a table row.

    text is normalised (inforce.textnorm). A table row is its non-empty cells joined with
    " | ". start and end are offsets into ``Doc.text``.
    """

    para_id: str
    doc_id: str
    ordinal: int
    number: str | None
    chapter: str | None
    section: str | None
    kind: ParaKind
    text: str
    start: int
    end: int
    links: list[Link] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Paragraph:
        links = [Link(**ln) for ln in data.get("links", [])]
        return cls(**{**data, "links": links})


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d is not None else None


def _date(s: str | None) -> date | None:
    return date.fromisoformat(s) if s is not None else None


@dataclass(frozen=True)
class Doc:
    """A parsed RBI page. ``text`` is its paragraphs joined by newlines."""

    doc_id: str
    kind: DocKind
    rbi_id: int
    refs: list[str]
    title: str
    issued: date
    effective: date | None
    version_date: date
    entity_types: list[str]
    listed_status: ListedStatus
    parent_ids: list[str]
    paragraphs: list[Paragraph] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.paragraphs)

    def to_dict(self, paragraphs: bool = True) -> dict[str, Any]:
        out: dict[str, Any] = {
            "doc_id": self.doc_id,
            "kind": self.kind,
            "rbi_id": self.rbi_id,
            "refs": list(self.refs),
            "title": self.title,
            "issued": _iso(self.issued),
            "effective": _iso(self.effective),
            "version_date": _iso(self.version_date),
            "entity_types": list(self.entity_types),
            "listed_status": self.listed_status,
            "parent_ids": list(self.parent_ids),
        }
        if paragraphs:
            out["paragraphs"] = [p.to_dict() for p in self.paragraphs]
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any], paragraphs: list[Paragraph] | None = None) -> Doc:
        fields = {k: v for k, v in data.items() if k != "paragraphs"}
        if paragraphs is None:
            paragraphs = [Paragraph.from_dict(p) for p in data.get("paragraphs", [])]
        return cls(
            **{
                **fields,
                "issued": _date(fields["issued"]),
                "effective": _date(fields["effective"]),
                "version_date": _date(fields["version_date"]),
                "paragraphs": paragraphs,
            }
        )
