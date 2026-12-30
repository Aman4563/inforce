"""Shared record types."""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=10622&Mode=0

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from inforce.ingest.rbi_listings import ListingRow

LockStatus = Literal["ok", "not_modified", "blocked", "gone", "not_html"]


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d is not None else None


def _date(s: str | None) -> date | None:
    return date.fromisoformat(s) if s is not None else None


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
    """One listing as evidence: its heading, the verbatim text of each row, its footnotes.

    One type serves both stages, so the parsed list and the evidence cannot drift apart:

    - The listing parsers fill ``rows`` (the parsed ``ListingRow`` of each row) and
      ``row_titles``: ``row_titles[i]`` is the verbatim (whitespace-collapsed) title cell of
      ``rows[i]``. For the superseded Master Direction it includes the "[superseded by ...]"
      text; for an "@" row it ends with the "@". ``footnotes`` are the non-empty
      single-cell note rows of a list, such as the "@" repeal note.
    - ``inforce graph build`` turns each row into a graph node and keeps the list as
      evidence in ``Snapshot.lists`` and ``lists.jsonl``: ``stub_ids[i]`` is the node row i
      names (a stub, or a held document with the same id), ``row_dates[i]`` its date cell,
      ``row_refs[i]`` the number that RBI gives there, if any, and ``superseded_by[i]`` the page
      its "[superseded by ...]" link names (empty when no row has one). ``rows`` is emptied,
      since every row now lives on as its stub.
      ``fetched_on`` and ``first_seen`` come from the listing page's lock entry;
      ``first_seen`` is every undated list edge's ``observed``, so a re-fetch of the page
      does not move it.

    ``list_id`` is ``rbi:list:wd_dor``, ``rbi:list:wd_rra``, ``rbi:list:wd_dos`` (graph
    nodes, one per withdrawn list) or ``rbi:list:md``. These are not the lock keys: the lock
    keeps one page for all three withdrawn lists, ``rbi:list:wd``. ``heading`` is the list's
    verbatim ``<h3>``, or None for the Master Directions listing.
    """

    list_id: str
    heading: str | None
    rows: list[ListingRow]
    row_titles: list[str]
    footnotes: list[str] = field(default_factory=list)
    fetched_on: date | None = None
    first_seen: date | None = None
    stub_ids: list[str] = field(default_factory=list)
    row_dates: list[date] = field(default_factory=list)
    superseded_by: list[str | None] = field(default_factory=list)
    row_refs: list[str | None] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """The evidence form; a list that still carries ``rows`` cannot be written."""
        if self.rows:
            raise ValueError(f"{self.list_id}: a list with parsed rows is not evidence yet")
        return {
            "list_id": self.list_id,
            "heading": self.heading,
            "row_titles": list(self.row_titles),
            "footnotes": list(self.footnotes),
            "fetched_on": _iso(self.fetched_on),
            "first_seen": _iso(self.first_seen),
            "stub_ids": list(self.stub_ids),
            "row_dates": [d.isoformat() for d in self.row_dates],
            "superseded_by": list(self.superseded_by),
            "row_refs": list(self.row_refs),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ListSnapshot:
        return cls(
            list_id=data["list_id"],
            heading=data["heading"],
            rows=[],
            row_titles=list(data["row_titles"]),
            footnotes=list(data["footnotes"]),
            fetched_on=_date(data["fetched_on"]),
            first_seen=_date(data["first_seen"]),
            stub_ids=list(data["stub_ids"]),
            row_dates=[date.fromisoformat(d) for d in data["row_dates"]],
            superseded_by=list(data["superseded_by"]),
            row_refs=list(data.get("row_refs", ())),  # a graph of before has none, and can be built again
        )


DocKind = Literal["md", "nt"]
# Why a page we fetched is not a Doc: it has no text, or no issue date could be read.
PageState = Literal["empty", "unparsed"]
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
class FootnoteMark:
    """A footnote mark in a paragraph: a superscript number or symbol ("3", "iv", "#", "@").

    start and end are offsets into the paragraph's own ``text``; the mark stays in the
    text. In a footnote paragraph the first mark is the footnote's own label.
    """

    text: str
    start: int
    end: int


@dataclass(frozen=True)
class Paragraph:
    """One block of a page: a heading, a text paragraph or a table row.

    text is normalised (inforce.textnorm). A table row's text is its ``cells`` joined with
    " | ", empty cells included so that every cell keeps its column (``"a |  | b"``); each
    cell is normalised, but the row text as a whole need not be (it may hold two spaces or
    end in one). ``cells`` is empty for any other kind. start and end are offsets into
    ``Doc.text``.

    ``images`` marks where an image stood, as offsets into ``text``: images carry no text,
    so none is put in it. An image in a block of its own is marked at the end of the
    paragraph before it (at 0 on the next one if it comes first). ``footnotes`` are the
    footnote marks in ``text`` (see FootnoteMark).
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
    cells: list[str] = field(default_factory=list)
    images: list[int] = field(default_factory=list)
    footnotes: list[FootnoteMark] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Paragraph:
        links = [Link(**ln) for ln in data.get("links", [])]
        footnotes = [FootnoteMark(**f) for f in data.get("footnotes", [])]
        return cls(**{**data, "links": links, "footnotes": footnotes})


@dataclass(frozen=True)
class Chunk:
    """A retrieval unit: a verbatim slice of a document's text (inforce.index.chunker).

    ``text == doc.text[start:end]`` always; the text is never modified or re-normalised.
    ``n`` counts from 1 within the document, like paragraph ordinals, and ``chunk_id`` is
    ``<doc_id>#<n:04d>``. ``para_ids`` are the paragraphs the slice touches, in order.
    ``tokens`` is the active embedder's token count of ``text`` without special tokens.
    ``breadcrumb`` is retrieval-only context, never rendered and never part of ``text``.
    ``marks`` are the footnote marks in the slice, as ``(start, end)`` offsets into ``text``; the
    index puts spaces round them (inforce.index.passages.index_text), and nothing shown does.
    """

    chunk_id: str
    doc_id: str
    n: int
    para_ids: list[str]
    text: str
    start: int
    end: int
    tokens: int
    breadcrumb: str
    marks: list[tuple[int, int]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Chunk:
        marks = [(a, b) for a, b in data.get("marks", [])]
        return cls(**{**data, "para_ids": list(data["para_ids"]), "marks": marks})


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


@dataclass(frozen=True)
class UnreadDoc:
    """A page we hold that is not a Doc: ``state`` "empty" (a title and no text) or
    "unparsed" (text, but no issue date could be read), with the page's title and why."""

    doc_id: str
    state: PageState
    title: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> UnreadDoc:
        return cls(**data)


# ------------------------------------------------------------------ graph

StubSource = Literal["wd_dor", "wd_rra", "wd_dos", "link", "ref", "page"]


@dataclass(frozen=True)
class Stub:
    """A graph node for a document we do not hold as a parsed page.

    ``doc_id`` is ``rbi:nt:<page_id>`` or ``rbi:md:<page_id>`` when the document has a page,
    ``rbi:wd:<sha1(source|date|title|number)[:12]>`` for a withdrawn-list row without one, and
    ``rbi:ref:<canonical_ref>`` for an explicit ref that resolves to nothing held.

    - ``source``: the withdrawn list it came from, ``link`` (a page linked from a held
      document's evidence, or from a listing row, and not held itself), ``ref``, or ``page``
      (a page we fetched and could not read, named by nothing else).
    - ``page_state``: why a page we fetched is a stub: "empty" or "unparsed" (UnreadDoc).
      None when we did not fetch it.
    - ``aliases``: other ids that name the same document, such as the page a ref sits in a
      link to: ``rbi:md:11959`` is an alias of the PSL 2020 ref stub, so the 2020
      Directions are one node whether named by ref or by page. Readers of the graph resolve
      an alias to its stub, and a held Doc wins over a stub with its id.
    - ``first_seen``: when the stub was first observed, for a list stub the listing page's
      ``first_seen``; edges from the list take it as ``observed``. None for link and ref
      stubs, which are known only through the document that names them.
    - ``listed_on``: for a cited page that RBI's Master Directions listing shows as current,
      the day we first saw it there. Without it, a link, ref or page stub is known only from
      a citation, and its status is "unknown" (inforce.graph.status).
    - When several list rows name one page (the DoR list has a row per version of a
      Direction), the stub keeps the first row's title and the earliest row's date.
    - ``updated``: that earliest row is an updated version ("... (Updated as on 10-10-2024)"),
      so ``date`` is not when the document started, only a day by which it existed.
    - ``dates_differ``: RBI's documents give this cited number two dates, so it may be two
      circulars. ``date`` is then the earlier one, and the status is "unknown" from it on.
    """

    doc_id: str
    source: StubSource
    ref: str | None
    title: str
    date: date | None
    department: str | None
    page_id: int | None
    deferred: bool = False
    aliases: list[str] = field(default_factory=list)
    first_seen: date | None = None
    page_state: PageState | None = None
    listed_on: date | None = None
    updated: bool = False
    dates_differ: bool = False

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["date"] = _iso(self.date)
        out["first_seen"] = _iso(self.first_seen)
        out["listed_on"] = _iso(self.listed_on)
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Stub:
        # "listed", an undated flag, is dropped: a rebuild sets "listed_on"
        data = {k: v for k, v in data.items() if k != "listed"}
        return cls(
            **{
                **data,
                "date": _date(data["date"]),
                "first_seen": _date(data["first_seen"]),
                "listed_on": _date(data.get("listed_on")),
                "aliases": list(data["aliases"]),
            }
        )


EdgeType = Literal[
    "SUPERSEDES", "REPEALS", "AMENDS", "CONSOLIDATES", "RESCINDS_FOR", "WITHDRAWN_BY",
    "REFERS_TO", "NEW_EDITION_OF", "MAY_REPEAL",
]
Provenance = Literal["explicit", "withdrawn_no_successor", "inferred"]
Review = Literal["none", "proposed", "confirmed", "rejected"]


@dataclass(frozen=True)
class Evidence:
    """Where an edge is stated: a verbatim quote from a held document, or from a list.

    For list evidence ``doc_id`` is the ``rbi:list:*`` id and the quote is
    ``"<heading> | <row title>"``, with ``" | <footnote>"`` after an "@" row the notice
    withdrew (inforce.graph.withdrawal); the Master Directions listing has no heading, so
    its quote is the row title alone. Such a
    quote joins separate pieces of the list page and is never shown as one RBI quote: the
    UI shows the heading and the row apart.

    ``anchor`` is optional: a paragraph id of ``doc_id`` the UI may point to besides the
    quote, such as the chapter heading under which a repealed document's content now sits,
    or the sentence that introduces a list whose row is quoted. It is a pointer, never part
    of the quote, and the verifier does not read it. An edge without one omits it when
    written.

    ``matched_by`` says how ``dst`` was found when the quote does not name it by a circular's
    number or a link. The match is ours, not RBI's, so it is shown with the evidence:
    "date and subject" for a row of a withdrawn list that gives only those; "title" or
    "notification number" for a text that the quote names so; "one of several" for a document
    that holds that text too, when RBI may mean another (inforce.graph.texts). Omitted when unset.
    """

    doc_id: str
    quote: str
    anchor: str | None = None
    matched_by: str | None = None


@dataclass(frozen=True)
class Edge:
    """A typed relation between two nodes (documents, paragraphs, stubs or lists).

    MAY_REPEAL is a repeal that does not settle the matter for everyone: it makes an
    exception, or its Directions bind some only from a later date, or it names a text that
    several documents hold. ``dst`` is then "unknown". So it is from the day of a NEW_EDITION_OF
    edge: ``src`` is the next yearly edition of the same text (inforce.graph.editions).

    ``src`` is always the acting or newer node and ``dst`` the affected or older one:
    WITHDRAWN_BY reads "dst was withdrawn by src". ``edge_id`` is
    ``sha1(type|src|dst|audience)[:16]`` (an absent audience is the empty string).
    ``effective`` is when the relation takes effect, if stated; ``observed`` is when it
    could first be seen (the evidence text's version date, or the list's first_seen).
    ``deemed_until``, on a repeal, is the date until which ``src`` itself says the circulars
    it repeals were in force ("deemed to have been in force prior to the coming into effect of
    these directions"). It is left out of the file when unset.
    """

    edge_id: str
    type: EdgeType
    src: str
    dst: str
    effective: date | None
    observed: date
    audience: str | None
    provenance: Provenance
    evidence: Evidence
    extractor: str
    verified: bool
    review: Review
    deemed_until: date | None = None

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["effective"] = _iso(self.effective)
        if self.deemed_until is None:
            del out["deemed_until"]
        else:
            out["deemed_until"] = self.deemed_until.isoformat()
        out["observed"] = self.observed.isoformat()
        if self.evidence.anchor is None:
            del out["evidence"]["anchor"]  # optional; absent rather than null
        if self.evidence.matched_by is None:
            del out["evidence"]["matched_by"]
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Edge:
        return cls(
            **{
                **data,
                "effective": _date(data["effective"]),
                "observed": date.fromisoformat(data["observed"]),
                "deemed_until": _date(data.get("deemed_until")),
                "evidence": Evidence(**data["evidence"]),
            }
        )
