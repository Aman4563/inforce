"""Shared inputs for the graph tests: parsed fixture pages and the fixture listings."""

from __future__ import annotations

import dataclasses
import re
from datetime import date
from functools import cache
from pathlib import Path

from inforce.graph.clauses import repeal_clauses
from inforce.graph.edges import make_edge
from inforce.graph.extract import extract_explicit
from inforce.graph.stubs import wd_stub_id
from inforce.graph.verify import Verifier
from inforce.ingest.rbi_listings import ListingRow, md_list_snapshot, withdrawn_snapshots
from inforce.ingest.rbi_pages import parse_page
from inforce.ingest.scope import MD_URL, NT_URL, PageTarget
from inforce.models import Doc, Edge, Evidence, FootnoteMark, ListSnapshot, Paragraph, Stub
from inforce.store import Snapshot

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "rbi"

# The listing pages were first fetched on 2026-12-22 (corpus.lock). A test input: it is the
# first_seen the graph build would read from the lock, and so every undated edge's observed.
LISTED_ON = date(2026, 12, 22)

TARGETS = {
    "md12951": PageTarget("rbi:md:12951", MD_URL.format(id=12951), "md_current", ["nbfc"]),
    "md12957": PageTarget("rbi:md:12957", MD_URL.format(id=12957), "md_current", ["nbfc"]),
    "md12965": PageTarget("rbi:md:12965", MD_URL.format(id=12965), "md_current", ["nbfc"]),
    "md12799": PageTarget("rbi:md:12799", MD_URL.format(id=12799), "md_current", []),
    "md12938": PageTarget("rbi:md:12938", MD_URL.format(id=12938), "md_current", []),
    "n13755": PageTarget("rbi:nt:13755", NT_URL.format(id=13755), "amendment", ["nbfc"]),
    "n13778": PageTarget("rbi:nt:13778", NT_URL.format(id=13778), "rss", []),
    "n13170": PageTarget("rbi:nt:13170", NT_URL.format(id=13170), "pinned", []),
}
# Pages for single tests, not part of ALL: md12616's para 4 supersedes "the regulations cited
# in para 1" without naming them, and its section 9 says circulars "have been superseded by
# these Directions" over a table that names them.
EXTRA = {
    "md12616": PageTarget("rbi:md:12616", MD_URL.format(id=12616), "md_current", []),
    # "the following circulars ... stand repealed" and the list after it: a table naming
    # each circular by ref inside a link, one row naming none (md13374); dd.mm.yyyy dates,
    # links in the subject column and a press release (md13502); lettered paragraphs under
    # a sentence that makes an exception (md12896)
    "md13374": PageTarget("rbi:md:13374", MD_URL.format(id=13374), "md_current", ["payments"]),
    "md13502": PageTarget("rbi:md:13502", MD_URL.format(id=13502), "md_current", ["payments"]),
    "md12896": PageTarget("rbi:md:12896", MD_URL.format(id=12896), "md_current", ["payments"]),
    # lists whose rows are scoped: "Paragraph 60 and Annex XVII of the Master Direction ..."
    # under "The following circular/paragraph stands repealed" (n12620), and a subject
    # "Para 5 and 6 of Prepaid Payment Instruments ..." between two whole circulars (md13761)
    "n12620": PageTarget("rbi:nt:12620", NT_URL.format(id=12620), "amendment", ["nbfc"]),
    "md13761": PageTarget("rbi:md:13761", MD_URL.format(id=13761), "md_current", ["payments"]),
    # a list that names one notification of a page holding several
    "md10563": PageTarget("rbi:md:10563", MD_URL.format(id=10563), "md_current", ["nbfc"]),
    "n224": PageTarget("rbi:nt:224", NT_URL.format(id=224), "repealed_direction", ["nbfc"]),
    # repeal lists in an annex, or under "the list of circulars ... that are repealed"
    "md12898": PageTarget("rbi:md:12898", MD_URL.format(id=12898), "md_current", ["payments"]),
    "md13751": PageTarget("rbi:md:13751", MD_URL.format(id=13751), "md_current", ["payments"]),
    "n12848": PageTarget("rbi:nt:12848", NT_URL.format(id=12848), "repealed_direction", ["nbfc"]),
    "md12896_annex": PageTarget("rbi:md:12896", MD_URL.format(id=12896), "md_current",
                                ["payments"]),
    # Annex-1's Table 1, consolidated, and Table 2, "partially consolidated (to the extent ...)"
    "md12156": PageTarget("rbi:md:12156", MD_URL.format(id=12156), "md_current", ["payments"]),
    # "stand subsumed in these Directions and repealed"
    "md13752": PageTarget("rbi:md:13752", MD_URL.format(id=13752), "md_current", ["payments"]),
    # an updated page whose repeal section is marked as amended; n12620 is the amendment
    "n12300": PageTarget("rbi:nt:12300", NT_URL.format(id=12300), "repealed_direction", ["nbfc"]),
}
ALL = tuple(TARGETS)


@cache
def parse(name: str) -> Doc:
    target = TARGETS.get(name) or EXTRA[name]
    return parse_page((FIX / f"{name}.html").read_text(encoding="utf-8"), target)


def fixture_lists() -> list[ListSnapshot]:
    """The three withdrawn lists and the Master Directions listing, as parsed (with rows)."""
    wd = withdrawn_snapshots((FIX / "withdrawn.html").read_text(encoding="utf-8"))
    md = md_list_snapshot((FIX / "md_list.html").read_text(encoding="utf-8"))
    return [
        dataclasses.replace(s, fetched_on=LISTED_ON, first_seen=LISTED_ON)
        for s in (wd["wd_rra"], wd["wd_dor"], wd["wd_dos"], md)
    ]


def rows_of(lists: list[ListSnapshot]) -> list[ListingRow]:
    return [r for s in lists for r in s.rows]


def build(*names: str, lists: bool = True, docs: list[Doc] | None = None):
    """A snapshot of the named fixture pages (plus ``docs``) and its explicit edges."""
    parsed = fixture_lists() if lists else []
    snap = Snapshot(docs=[parse(n) for n in names] + list(docs or []), lists=parsed)
    edges = extract_explicit(snap, rows_of(parsed))
    return snap, edges


def by(edges: list[Edge], **kw) -> list[Edge]:
    return [e for e in edges if all(getattr(e, k) == v for k, v in kw.items())]


def stub(snap: Snapshot, doc_id: str):
    hits = [s for s in snap.stubs if s.doc_id == doc_id]
    assert len(hits) == 1, (doc_id, hits)
    return hits[0]


def numbered(doc: Doc, number: str):
    hits = [p for p in doc.paragraphs if p.number == number]
    assert len(hits) == 1, (number, [p.text[:40] for p in hits])
    return hits[0]


def dor_list(rows: list[ListingRow], footnotes: list[str] | None = None) -> ListSnapshot:
    """A constructed Department of Regulation withdrawn list holding ``rows``. As on the
    real page, an "@" row's title cell ends with the "@" its parsed title leaves out."""
    return ListSnapshot(
        list_id="rbi:list:wd_dor", heading=DOR_HEADING, rows=rows,
        row_titles=[r.title + ("@" if r.deferred else "") for r in rows],
        footnotes=list(footnotes or []),
        fetched_on=LISTED_ON, first_seen=LISTED_ON,
    )


DOR_HEADING = "Circulars Withdrawn by the Department of Regulation"
DEFERRAL_NOTE = "@-circulars shall be repealed with effect from January 01, 2026"


def dor_row(page_id: int, day: date, title: str, *, deferred: bool = False,
            source: str = "wd_dor") -> ListingRow:
    """A constructed withdrawn-list row naming notification page ``page_id``."""
    return ListingRow(
        source=source, page_kind="nt", page_id=page_id, ref=f"DOR.X.{page_id}/01.01.001/2025-26",
        title=title, date=day, department="Department of Regulation", deferred=deferred,
    )


def invented(doc_id: str, *blocks: str, title: str = "Invented Directions, 2031",
             issued: date = date(2031, 1, 1), effective: date | None = None,
             version: date | None = None, refs: tuple[str, ...] = ()) -> Doc:
    """A made-up page: no text in it is RBI's. A block that begins with "# " is a heading, one
    that begins with "| " a row of a table. "^1^" in a text is a footnote mark."""
    paras, at = [], 0
    for n, block in enumerate(blocks, 1):
        kind = {"# ": "heading", "| ": "table_row"}.get(block[:2], "text")
        text, marks = block.removeprefix("# ").removeprefix("| "), []
        while (m := re.search(r"\^(\w+)\^", text)) is not None:
            text = text[:m.start()] + m[1] + text[m.end():]
            marks.append(FootnoteMark(m[1], m.start(), m.start() + len(m[1])))
        number = re.match(r"(\d+[A-Z]?)\.\s", text)
        paras.append(Paragraph(
            para_id=f"{doc_id}/{n:04d}", doc_id=doc_id, ordinal=n, number=number and number[1],
            chapter=None, section=None, kind=kind, text=text, start=at,  # type: ignore[arg-type]
            end=at + len(text), footnotes=marks,
            cells=[c.strip() for c in text.split("|")] if kind == "table_row" else []))
        at += len(text) + 1
    _, kind, number = doc_id.split(":")
    return Doc(
        doc_id=doc_id, kind=kind, rbi_id=int(number), refs=list(refs),  # type: ignore[arg-type]
        title=title, issued=issued, effective=effective, version_date=version or issued,
        entity_types=[], listed_status="current", parent_ids=[], paragraphs=paras)


# A test input: the day the owner reviewed an inferred edge, which is its observed date.
REVIEWED_ON = date(2026, 12, 22)
DL, SBR = "rbi:nt:12848", "rbi:nt:12550"  # Digital Lending (row 44), Scale Based Regulation (45)


def carried_forward(snap: Snapshot, review: str, which: str = "dl") -> Edge:
    """The inferred SUPERSEDES edge an owner proposes, and may confirm, for a withdrawn
    Direction whose content now lives in a consolidated one. ``snap`` must hold md12957 and
    md12965. The src is the successor's repeal clause paragraph and the quote the clause
    sentence, as ``repeal_clauses`` finds it; ``effective`` is the successor's effective or
    issue date, ``observed`` the review date, and ``verified`` is the verifier's.

    - ``"dl"``: Digital Lending, repealed "relating to credit facilities" by md12957
      para 112; its content is now "Chapter III - Digital Lending" of md12957, the
      edge's ``anchor``;
    - ``"sbr"``: Scale Based Regulation, repealed "relating to" its subject by md12965
      para 69.
    """
    doc_id, dst = ("rbi:md:12957", DL) if which == "dl" else ("rbi:md:12965", SBR)
    doc = snap.doc(doc_id)
    clause = next(c for c in repeal_clauses(snap) if c.doc_id == doc_id)
    anchor = None
    if which == "dl":
        anchor = next(p.para_id for p in doc.paragraphs
                      if p.text == "Chapter III - Digital Lending")
    e = make_edge(
        "SUPERSEDES", clause.para_id, dst, effective=doc.effective or doc.issued,
        observed=REVIEWED_ON, provenance="inferred",
        evidence=Evidence(doc_id, clause.quote, anchor=anchor),
        extractor="owner_review", review=review,  # type: ignore[arg-type]
    )
    return dataclasses.replace(e, verified=Verifier(snap).verify(e).ok)


# Constructed edges and stubs test rules that no fixture page shows. They are made up, their
# evidence quote is not RBI text, and they are never displayed.
CONSTRUCTED = "constructed"


def constructed_edge(type: str, src: str, dst: str, effective: date | None,
                     observed: date | None = None, audience: str | None = None) -> Edge:
    """A made-up edge that counts: explicit, verified, with no review."""
    seen = observed or effective or LISTED_ON
    return make_edge(
        type, src, dst, effective=effective, observed=seen,  # type: ignore[arg-type]
        audience=audience, provenance="explicit",
        evidence=Evidence(src, "constructed; not RBI text"), extractor=CONSTRUCTED,
        verified=True,
    )


def constructed_list_stub(ref: str, day: date, title: str, source: str = "wd_rra") -> Stub:
    """A made-up withdrawn-list row with no page, carrying the ref line ``ref``."""
    return Stub(
        doc_id=wd_stub_id(source, day, title, ref), source=source, ref=ref,  # type: ignore[arg-type]
        title=title, date=day, department=None, page_id=None, first_seen=LISTED_ON,
    )
