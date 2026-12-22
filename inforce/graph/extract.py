"""Explicit and withdrawn edges, read from held documents and the listing pages.

``extract(snap, rows)`` runs, in this order (the first edge with an id wins):

1. the withdrawn-list rows become list stubs, and each list records the node of each row;
2. per held document (sorted by id): AMENDS, SUPERSEDES, REPEALS (named in a repeal
   sentence, then each row of a "the following circulars ... stand repealed" list, see
   inforce.graph.repeal_lists), CONSOLIDATES, REFERS_TO;
3. per list row: WITHDRAWN_BY (by notice 13170 or by the list; see inforce.graph.withdrawal),
   and SUPERSEDES from the Master Directions listing's "[superseded by ...]" rows.

Every edge is then verified (inforce.graph.verify). Withdrawn-list edges have provenance
``withdrawn_no_successor``; all others are ``explicit``. ``observed`` is the evidence
text's version date for a document, and the listing page's ``first_seen`` for a list.

What cannot be resolved is reported in ``Extraction.unresolved``, never guessed: a clause
whose target paragraph or row is not found, a supersede or repeal sentence that names no
document (and a passive "have been superseded by these Directions", whose documents follow
in a table), a row of a repeal list that names no document by ref or link, a repeal list
whose sentence makes an exception ("are hereby repealed except for ..."), and a deferred row
the notice withdrew whose footnote has no date (that row falls back to the list's own edge,
date unknown).

A REPEALS edge from a repeal list quotes the row, and its ``Evidence.anchor`` is the
paragraph of the "following ... repealed" sentence, so the row can be shown under it.

``repeal_clauses(snap)`` finds the "existing Directions ... relating to <subject> ... stand
repealed" clauses that name no document. They are kept for owner review and never become
edges here.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date

from inforce.graph.edges import make_edge
from inforce.graph.repeal_lists import FOLLOWING_REPEALED, RepealList, repeal_lists
from inforce.graph.stubs import Nodes, doc_ref_keys, row_node_id
from inforce.graph.verify import SEP, Verifier
from inforce.graph.withdrawal import (
    NOTICE_SENTENCE,
    WITHDRAWAL_DATE,
    WITHDRAWAL_NOTICE,
    footnote_date,
    under_notice,
)
from inforce.ingest.rbi_listings import ListingRow
from inforce.ingest.rbi_pages import DATE, parse_date
from inforce.models import Doc, Edge, EdgeType, Evidence, Link, ListSnapshot, Paragraph
from inforce.refs import canonical_ref, find_ref_spans

WITHDRAWN_SOURCES = ("wd_rra", "wd_dor", "wd_dos")


@dataclass(frozen=True)
class RepealClause:
    doc_id: str
    para_id: str
    quote: str
    subject: str


@dataclass
class Extraction:
    """The edges, and what the build reports about them.

    ``notice`` counts the Department of Regulation rows assigned to notice 13170 against the
    count the notice states. ``conflicts`` counts rows that disagree with the row that won:
    a repeated edge with another ``effective``, and a merged stub row with another
    ``deferred`` mark or from another list.
    """

    edges: list[Edge]
    unresolved: list[dict[str, str]] = field(default_factory=list)
    notice: dict[str, object] = field(default_factory=dict)
    merged_rows: int = 0
    duplicate_edges: int = 0
    conflicts: dict[str, int] = field(default_factory=dict)


# ------------------------------------------------------------------ sentences

# Words whose trailing dot is not a sentence end even before a capital: titles before a name
# and labels before a number or a ref ("No. DOR...", "Ref. FIDD..."). Words that also end
# sentences ("Annex.", "Dept.", "Co.", "Ltd.", "Govt.") are not here: a sentence only ends
# before a capital, so before a number or a lower-case word they never split anyway.
_ABBREV = frozenset(
    {
        "no", "nos", "ref", "sr", "rs", "dr", "mr", "mrs", "ms", "shri", "smt", "viz", "vs",
        "pvt", "para", "paras", "sec", "cl", "art", "ch", "fig", "vol", "rev", "st",
    }
)
# A document part's label ends a sentence like any word: "listed in Annex I. The ..." (once
# each in md12937, md12938, md12942, md12951 and md12955), "Schedule B.", "Appendix II.".
# Read as an initial, "I." joined the next sentence.
_PART = frozenset({"annex", "annexure", "appendix", "schedule", "part", "chapter"})
_PART_LABEL = re.compile(r"^(?:[A-Z]|[IVXLC]{1,6})$")
# A paragraph's own number or label: "112.", "1.2", "27A.", "(a).", "iv.", "A."
_MARKER = re.compile(
    r"^\(?(?:\d{1,3}[A-Z]?(?:\.\d{1,3}[A-Z]?)*|[ivxlc]{1,6}|[A-Za-z])\)?\.?$"
)


def sentences(text: str) -> list[tuple[int, int]]:
    """``[start, end)`` of each sentence. A sentence ends at ``.``, ``?`` or ``!`` before a
    space and a capital or a quote, outside brackets, unless the dot ends an abbreviation,
    an initial (one letter, but not a part label as in ``Annex I.``), a ref segment
    (``FIDD.CO. Plan``) or a leading paragraph number (``112.``)."""
    out: list[tuple[int, int]] = []
    start = depth = 0
    n = len(text)
    for i, c in enumerate(text):
        if c in "([":
            depth += 1
        elif c in ")]":
            depth = max(0, depth - 1)
        elif c in ".?!" and depth == 0 and i + 2 < n and text[i + 1] == " ":
            nxt = text[i + 2]
            if not (nxt.isupper() or nxt == '"'):
                continue
            if c == ".":
                j = i
                while j > 0 and (text[j - 1].isalnum() or text[j - 1] == "."):
                    j -= 1
                word = text[j:i]
                if word.lower() in _ABBREV:
                    continue
                if len(word) == 1 and word.isalpha() and not _part_label(text, j, word):
                    continue  # an initial ("Shri A. Kumar")
                if "." in word or (j > 0 and text[j - 1] in "./"):
                    continue  # a ref segment or an initial run ("A.P.")
                if _MARKER.match(text[start : i + 1].strip()):
                    continue  # "112." or "(a)." opening the paragraph
            out.append((start, i + 1))
            start = i + 2
    if start < n and text[start:].strip():
        out.append((start, n))
    return [(a + (len(text[a:b]) - len(text[a:b].lstrip())), b) for a, b in out]


def _part_label(text: str, j: int, word: str) -> bool:
    """True if ``word``, at ``text[j:]``, labels a document part: "Annex I", "Part-C"."""
    if not _PART_LABEL.match(word) or j == 0 or text[j - 1] not in " -\u2013":
        return False
    before = text[: j - 1].rstrip().rsplit(None, 1)
    return bool(before) and before[-1].lower() in _PART


def _sentence_at(text: str, pos: int) -> tuple[int, int]:
    for a, b in sentences(text):
        if a <= pos < b:
            return a, b
    return 0, len(text)


def _quote(p: Paragraph, pos: int) -> str:
    """The evidence for a name at ``pos``: its sentence, or a table row's whole text."""
    if p.kind == "table_row":
        return p.text
    a, b = _sentence_at(p.text, pos)
    return p.text[a:b]


_DATED = re.compile(rf"\bdated\s+({DATE})", re.IGNORECASE)


def _dated(text: str) -> date | None:
    m = _DATED.search(text)
    try:
        return parse_date(m.group(1)) if m else None
    except ValueError:
        return None


def _link_over(p: Paragraph, start: int, end: int) -> Link | None:
    for ln in p.links:
        if ln.start <= start and end <= ln.end:
            return ln
    return None


def _effective(doc: Doc) -> date:
    return doc.effective or doc.issued


def _numbered(doc: Doc, number: str) -> Paragraph | None:
    """The paragraph numbered ``number``. Numbers repeat within a document (a cover letter's
    "2.", every "(1)"), so with several candidates the one inside a chapter is taken; if
    that is not unique either, None."""
    hits = [p for p in doc.paragraphs if p.number == number and p.kind != "table_row"]
    if len(hits) == 1:
        return hits[0]
    chaptered = [p for p in hits if p.chapter is not None]
    return chaptered[0] if len(chaptered) == 1 else None


def _page_parts(node_id: str) -> tuple[str, int] | None:
    parts = node_id.split(":")
    if len(parts) == 3 and parts[0] == "rbi" and parts[1] in ("md", "nt") and parts[2].isdigit():
        return parts[1], int(parts[2])
    return None


# ------------------------------------------------------------------ per-document extractors

_AMENDMENT_TITLE = re.compile(r"\bamendment\b", re.IGNORECASE)
_PARA_CLAUSE = re.compile(
    r"\bpara(?:graph)?\s+(\d{1,3}[A-Z]?(?:\.\d{1,3}[A-Z]?)*)(?:\s?\([^()\s]{1,6}\))*"
    r"\s+(?:of\s+the\s+(?:said\s+)?Directions?\s+)?shall\s+be\s+"
    r"(substituted|inserted|deleted|omitted)\b",
    re.IGNORECASE,
)
# Active forms only: in "X, since superseded by Y" the name after the verb is the newer
# document, and reading it as "this document supersedes Y" would reverse the edge.
# An amendment's own clause, "(2) Para 27 shall be substituted ...": never quoted text.
_CLAUSE_START = re.compile(
    r"\(\w{1,4}\)\s+para(?:graph)?\s+\d{1,3}[A-Z]?\b[^\"]*?\bshall\s+be\b", re.IGNORECASE
)
_SUPERSEDE = re.compile(
    r"\b(?:(?:shall|hereby|will|do|does)\s+)?supersedes?\b(?!\s+by\b)", re.IGNORECASE
)
# The passive form with this document as the superseder: "Following guidelines and circulars
# ... have been superseded by these Directions:" (md12616 section 9). The documents are in
# the table that follows, so the sentence is reported, never made an edge.
_SUPERSEDED_BY_THIS = re.compile(
    r"\b(?:is|are|was|were|has|have|had|stands?)\s+(?:been\s+)?(?:hereby\s+)?superseded\s+by"
    r"\s+(?:these|this|the\s+present)\b",
    re.IGNORECASE,
)
# "RBI may supersede the Board" (md13586) is a power over a body, not a document: a modal
# supersede whose object names no document is not reported.
_MAY = re.compile(r"\bmay\s+$", re.IGNORECASE)
_DOCUMENT_WORD = re.compile(
    r"\b(?:circulars?|directions?|instructions?|guidelines?|notifications?|regulations?)\b",
    re.IGNORECASE,
)
_STAND_REPEALED = re.compile(r"\bstands?\s+repealed\b", re.IGNORECASE)
_EXISTING = re.compile(r"\bexisting\b", re.IGNORECASE)
_RELATING = re.compile(
    r"\bexisting\b.*?\brelating\s+to\s+(?P<subject>.+?),?\s+stands?\s+repealed\b",
    re.IGNORECASE,
)
_CONSOLIDATED_HEADING = re.compile(r"\blist\s+of\b.*\bconsolidated\b", re.IGNORECASE)
_PARA_REF = re.compile(
    r"\bpara(?:graph)?s?\s+(\d{1,3}[A-Z]?(?:\.\d{1,3}[A-Z]?)*)(?:\s?\([^()\s]{1,6}\))*"
    r"\s+(?:of|in)\s+these\s+Directions\b",
    re.IGNORECASE,
)


class _DocPass:
    """The extractors for one held document."""

    def __init__(self, doc: Doc, nodes: Nodes, out: _Out) -> None:
        self.doc = doc
        self.nodes = nodes
        self.out = out
        self.own = set(doc_ref_keys(doc))
        self.named: set[tuple[str, int]] = set()  # ref spans already used as an edge's name
        self.lists: list[RepealList] = repeal_lists(doc)

    def edge(self, type: EdgeType, src: str, dst: str, quote: str, extractor: str,
             effective: date | None, anchor: str | None = None) -> None:
        if dst == self.doc.doc_id or dst == src:
            return
        self.out.add(
            make_edge(
                type, src, dst, effective=effective, observed=self.doc.version_date,
                provenance="explicit", evidence=Evidence(self.doc.doc_id, quote, anchor),
                extractor=extractor,
            )
        )

    def unresolved(self, kind: str, p: Paragraph, text: str) -> None:
        self.out.unresolved.append(
            {"kind": kind, "doc_id": self.doc.doc_id, "para_id": p.para_id, "text": text}
        )

    def run(self) -> None:
        self.amends()
        self.supersedes()
        self.repeals()
        listed = self.repeal_list_rows()
        rows = self.consolidates()
        self.refers_to(rows | listed)

    # ---- names in a span: refs (with the link they sit in) and links without a ref

    def names(self, p: Paragraph, lo: int, hi: int) -> Iterator[str]:
        seen: set[str] = set()
        ref_spans = [s for s in find_ref_spans(p.text) if lo <= s[0] and s[1] <= hi]
        for a, b, ref in ref_spans:
            if canonical_ref(ref) in self.own:
                continue
            ln = _link_over(p, a, b)
            title = ln.text if ln else ref
            day = _dated(ln.text) if ln else _dated(p.text[b : b + 40])
            node = self.nodes.ref([ref], ln.target if ln else None, title, day)
            self.named.add((p.para_id, a))
            if node not in seen:
                seen.add(node)
                yield node
        for ln in p.links:
            if not (lo <= ln.start and ln.end <= hi):
                continue
            if any(ln.start <= a and b <= ln.end for a, b, _ in ref_spans):
                continue  # named by its ref above
            parts = _page_parts(ln.target)
            if parts is None or ln.target == self.doc.doc_id:
                continue
            node = self.nodes.page(parts[0], parts[1], ln.text, _dated(ln.text))
            if node not in seen:
                seen.add(node)
                yield node

    # ---- AMENDS

    def amends(self) -> None:
        doc = self.doc
        if not doc.parent_ids or not _AMENDMENT_TITLE.search(doc.title):
            return  # parent_ids are trusted on amendments only (n13778 yields non-parents)
        parent = doc.parent_ids[0]
        clauses = 0
        in_quote = False
        opened: Paragraph | None = None
        for p in doc.paragraphs:
            for ln in p.links:
                if ln.target in doc.parent_ids:
                    parent = ln.target
            text = p.text.strip()
            if in_quote and _CLAUSE_START.match(text):
                # a clause of this document inside "quoted" text: a closing quote was lost
                self.unresolved("amends_quote", opened or p, (opened or p).text)
                in_quote = False
            elif in_quote or text.startswith('"'):
                if not in_quote:
                    opened = p
                in_quote = not (text.endswith('"') and (in_quote or len(text) > 1))
                continue  # replacement text being quoted, not a clause of this document
            for m in _PARA_CLAUSE.finditer(p.text):
                clauses += 1
                quote = _quote(p, m.start())
                number, verb = m.group(1), m.group(2).lower()
                target_doc = self.nodes.docs.get(parent)
                if target_doc is None:
                    self.unresolved("amends", p, quote)
                    self.edge("AMENDS", doc.doc_id, self._parent_node(parent, p), quote,
                              "amends_doc", _effective(doc))
                    continue
                target = _numbered(target_doc, number)
                if target is not None:
                    dst = target.para_id
                elif verb == "inserted":
                    dst = target_doc.doc_id  # a new paragraph: nothing to point at yet
                else:
                    self.unresolved("amends", p, quote)
                    continue
                self.edge("AMENDS", doc.doc_id, dst, quote, "amends_para", _effective(doc))
        if in_quote and opened is not None:
            # the quoted text never closed, so every clause after it was skipped
            self.unresolved("amends_quote", opened, opened.text)
        if clauses:
            return
        for parent in doc.parent_ids:
            for p in doc.paragraphs:
                ln = next((x for x in p.links if x.target == parent), None)
                if ln is not None:
                    self.edge("AMENDS", doc.doc_id, self._parent_node(parent, p),
                              _quote(p, ln.start), "amends_doc", _effective(doc))
                    break

    def _parent_node(self, parent: str, p: Paragraph) -> str:
        hit = self.nodes.resolve(parent)
        if hit is not None:
            return hit
        ln = next((x for x in p.links if x.target == parent), None)
        parts = _page_parts(parent)
        if parts is None:
            return parent
        title = ln.text if ln else parent
        return self.nodes.page(parts[0], parts[1], title, _dated(title))

    # ---- SUPERSEDES ("shall supersede ... (Ref. <ref>)")

    def supersedes(self) -> None:
        for p in self.doc.paragraphs:
            if p.kind == "table_row":
                continue
            for a, b in sentences(p.text):
                m = _SUPERSEDE.search(p.text, a, b)
                if m is None:
                    if _SUPERSEDED_BY_THIS.search(p.text, a, b):
                        self.unresolved("supersedes", p, p.text[a:b])
                    continue
                quote = p.text[a:b]
                named = list(self.names(p, m.end(), b))
                modal = _MAY.search(p.text, a, m.start()) is not None
                if not named and not (modal and not _DOCUMENT_WORD.search(p.text, m.end(), b)):
                    self.unresolved("supersedes", p, quote)  # "the regulations cited in para 1"
                for node in named:
                    self.edge("SUPERSEDES", self.doc.doc_id, node, quote, "supersedes_clause",
                              _effective(self.doc))

    # ---- REPEALS (a named document that "stand(s) repealed")

    def repeals(self) -> None:
        for p in self.doc.paragraphs:
            if p.kind == "table_row":
                continue
            for a, b in sentences(p.text):
                span = _repeal_span(p.text, a, b)
                if span is None:
                    continue
                named = list(self.names(p, *span))
                if (not named and _RELATING.search(p.text, a, b) is None
                        and not self._opens_list(p, a, b)):
                    # names nothing, and is not a "relating to <subject>" repeal clause or
                    # the sentence that opens a list of repealed circulars
                    self.unresolved("repeals", p, p.text[a:b])
                for node in named:
                    self.edge("REPEALS", self.doc.doc_id, node, p.text[a:b], "repeals_named",
                              _effective(self.doc))

    def _opens_list(self, p: Paragraph, a: int, b: int) -> bool:
        return (any(rl.intro.para_id == p.para_id for rl in self.lists)
                and FOLLOWING_REPEALED.search(p.text, a, b) is not None)

    # ---- REPEALS (each row of a "the following circulars ... stand repealed" list)

    def repeal_list_rows(self) -> set[str]:
        """REPEALS edges for the rows of this document's repeal lists; returns the rows used.
        A list whose sentence makes an exception is reported once, and its rows are left to
        the other extractors."""
        used: set[str] = set()
        for rl in self.lists:
            if rl.conditional:
                self.unresolved("repeals_list_conditional", rl.intro, rl.sentence)
                continue
            cols = _columns(rl.header.cells) if rl.header is not None else {}
            for item in rl.items:
                used.add(item.para_id)
                node = self._listed(item, rl.header, cols)
                if node is None:
                    self.unresolved("repeals_list", item, item.text)
                    continue
                self.edge("REPEALS", self.doc.doc_id, node, item.text, "repeals_list",
                          _effective(self.doc), anchor=rl.intro.para_id)
        return used

    def _listed(self, r: Paragraph, header: Paragraph | None, cols: dict[str, int]) -> str | None:
        """The document a repeal-list row names: by its ref (in the ref column, when the row
        lines up with the header), with the row's one page link as the ref's page; else by
        its page link alone; None if it names neither."""
        aligned = header is not None and len(r.cells) == len(header.cells)
        spans = find_ref_spans(r.text)
        spans = [s for s in spans if canonical_ref(s[2]) not in self.own]
        if aligned and "ref" in cols:
            lo, hi = _cell_bounds(r.cells)[cols["ref"]]
            spans = [s for s in spans if lo <= s[0] and s[1] <= hi] or spans
        pages = [ln for ln in r.links
                 if _page_parts(ln.target) is not None and ln.target != self.doc.doc_id]
        over = [ln for ln in pages if any(ln.start < b and a < ln.end for a, b, _ in spans)]
        link = over[0] if over else (pages[0] if len(pages) == 1 else None)
        if aligned and "title" in cols:
            title = r.cells[cols["title"]]
        elif link is not None:
            title = link.text
        else:
            title = r.text
        cells = [r.cells[cols["date"]]] if aligned and "date" in cols else r.cells
        day = next((d for d in map(_row_date, cells) if d is not None), None)
        day = day or _dated(link.text if link is not None else r.text)
        for a, _, _ in spans:
            self.named.add((r.para_id, a))
        if spans:
            return self.nodes.ref([x[2] for x in spans], link.target if link else None,
                                  title, day)
        if link is not None:
            kind, page_id = _page_parts(link.target)  # type: ignore[misc]
            return self.nodes.page(kind, page_id, link.text, day)
        return None

    # ---- CONSOLIDATES ("List of Circulars Consolidated" appendix rows)

    def consolidates(self) -> set[str]:
        doc, used = self.doc, set()
        paras = doc.paragraphs
        for i, head in enumerate(paras):
            if head.kind == "table_row" or not _CONSOLIDATED_HEADING.search(head.text):
                continue
            j = i + 1
            rows: list[Paragraph] = []
            while j < len(paras) and paras[j].kind == "table_row":
                rows.append(paras[j])
                j += 1
            if not rows:
                continue
            header = rows[0] if not find_ref_spans(rows[0].text) else None
            cols = _columns(header.cells) if header else {}
            for r in rows[1:] if header else rows:
                used.add(r.para_id)
                self._consolidated_row(r, header, cols)
        return used

    def _consolidated_row(self, r: Paragraph, header: Paragraph | None,
                          cols: dict[str, int]) -> None:
        aligned = header is not None and len(r.cells) == len(header.cells)
        bounds = _cell_bounds(r.cells)
        spans = find_ref_spans(r.text)
        if aligned and "ref" in cols:
            lo, hi = bounds[cols["ref"]]
            spans = [s for s in spans if lo <= s[0] and s[1] <= hi] or spans
        if not spans:
            self.unresolved("consolidates", r, r.text)
            return
        if aligned and "title" in cols:
            title = r.cells[cols["title"]]
        else:
            plain = [c for c in r.cells if not find_ref_spans(c) and not _is_date(c)]
            title = max(plain, key=len, default=spans[0][2])
        cells = [r.cells[cols["date"]]] if aligned and "date" in cols else r.cells
        day = next((d for d in map(_as_date, cells) if d is not None), None)
        ln = next((x for x in r.links if any(
            x.start < b and a < x.end for a, b, _ in spans)), None)
        node = self.nodes.ref([s[2] for s in spans], ln.target if ln else None, title, day)
        if node == self.doc.doc_id:
            return
        effective = _effective(self.doc)
        dst_date = self._node_date(node) or day
        if dst_date is not None and dst_date > effective:
            effective = dst_date  # an updated Direction consolidates a later amendment
        self.edge("CONSOLIDATES", self.doc.doc_id, node, r.text, "consolidates_appendix",
                  effective)

    def _node_date(self, node: str) -> date | None:
        if node in self.nodes.docs:
            return self.nodes.docs[node].issued
        stub = self.nodes.stubs.get(node)
        return stub.date if stub else None

    # ---- REFERS_TO (refs to other documents; "para N of these Directions")

    def refers_to(self, appendix_rows: set[str]) -> None:
        doc = self.doc
        for p in doc.paragraphs:
            if p.para_id in appendix_rows:
                continue
            for a, b, ref in find_ref_spans(p.text):
                if (p.para_id, a) in self.named or canonical_ref(ref) in self.own:
                    continue
                ln = _link_over(p, a, b)
                title = ln.text if ln else ref
                day = _dated(ln.text) if ln else _dated(p.text[b : b + 40])
                node = self.nodes.ref([ref], ln.target if ln else None, title, day)
                self.edge("REFERS_TO", p.para_id, node, _quote(p, a), "refers_to_ref", None)
            for m in _PARA_REF.finditer(p.text):
                target = _numbered(doc, m.group(1))
                if target is None:
                    self.unresolved("refers_to", p, _quote(p, m.start()))
                    continue
                if target.para_id != p.para_id:
                    self.edge("REFERS_TO", p.para_id, target.para_id, _quote(p, m.start()),
                              "refers_to_para", None)


def _repeal_span(text: str, a: int, b: int) -> tuple[int, int] | None:
    """Where the repeal sentence ``text[a:b]`` names what it repeals: after "existing", if it
    says so, and before "stand(s) repealed". A document named after the verb ("as
    communicated vide circular ...") is how the repeal was announced, not what it repeals."""
    m = _STAND_REPEALED.search(text, a, b)
    if m is None:
        return None
    e = _EXISTING.search(text, a, m.start())
    return (e.end() if e else a), m.start()


def _columns(cells: list[str]) -> dict[str, int]:
    """Columns of a consolidated-circulars table, from its header row. Cells spanning
    columns are not expanded by the parser, so callers use these only when a row has as
    many cells as the header."""
    cols: dict[str, int] = {}
    for i, c in enumerate(cells):
        low = c.lower()
        if "ref" not in cols and re.search(r"circular|notification|\bref", low):
            cols["ref"] = i
        elif "title" not in cols and re.search(r"subject|title", low):
            cols["title"] = i
        elif "date" not in cols and "date" in low:
            cols["date"] = i
    return cols


def _cell_bounds(cells: list[str]) -> list[tuple[int, int]]:
    out, at = [], 0
    for c in cells:
        out.append((at, at + len(c)))
        at += len(c) + len(SEP)
    return out


def _as_date(text: str) -> date | None:
    try:
        return parse_date(text) if _is_date(text) else None
    except ValueError:
        return None


_DOTTED = re.compile(r"\s*(\d{2})\.(\d{2})\.(\d{4})\s*")


def _row_date(text: str) -> date | None:
    """A date cell of a repeal list: "August 21, 2019", or day first as "14.06.2021"."""
    m = _DOTTED.fullmatch(text)
    if m is None:
        return _as_date(text)
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def _is_date(text: str) -> bool:
    return re.fullmatch(rf"\s*{DATE}\s*\.?", text, re.IGNORECASE) is not None


# ------------------------------------------------------------------ list edges


class _Out:
    def __init__(self) -> None:
        self.edges: dict[str, Edge] = {}
        self.duplicates = 0
        self.effective_conflicts = 0
        self.unresolved: list[dict[str, str]] = []

    def add(self, edge: Edge) -> None:
        old = self.edges.get(edge.edge_id)
        if old is None:
            self.edges[edge.edge_id] = edge
            return
        self.duplicates += 1
        if old.effective != edge.effective:
            self.effective_conflicts += 1  # the first edge's date wins; counted, not hidden


def _notice_sentence(notice: Doc | None) -> tuple[str, int | None]:
    if notice is None:
        return "", None
    for p in notice.paragraphs:
        m = NOTICE_SENTENCE.search(p.text)
        if m:
            return m.group(0), int(m.group(1).replace(",", ""))
    return "", None


def _footnote_for(title: str, footnotes: list[str]) -> str | None:
    return next((f for f in footnotes if f and title.endswith(f[0])), None)


def _withdrawn(lst: ListSnapshot, rows: list[ListingRow], ids: list[str], nodes: Nodes,
               out: _Out, notice: dict[str, object]) -> None:
    """One WITHDRAWN_BY edge per row (see inforce.graph.withdrawal).

    A row the notice withdrew is the notice's edge: dated the notice's date, quoting the
    notice; an "@" row instead takes the date of the list's "@" footnote and quotes the row
    with the footnote. If that footnote is missing or has no date, the row is reported and
    falls back to the list's own edge: still withdrawn, on a date unknown. Any other row, "@"
    or not, is the list's own edge, date unknown, quoting the heading and the row. Only rows
    that get the notice's edge count in ``notice``.
    """
    if lst.first_seen is None:
        raise ValueError(f"{lst.list_id}: first_seen is unknown, so edges have no observed")
    notice_quote = str(notice["quote"])
    for row, title, nid in zip(rows, lst.row_titles, ids, strict=True):
        row_quote = f"{lst.heading}{SEP}{title}"
        src, extractor = lst.list_id, "withdrawn_list"
        effective, ev = None, Evidence(lst.list_id, row_quote)
        if under_notice(lst.list_id, row.date):
            if row.deferred:
                foot = _footnote_for(title, lst.footnotes)
                day = footnote_date(foot) if foot else None
                if foot is None or day is None:
                    out.unresolved.append({"kind": "withdrawn_footnote", "doc_id": lst.list_id,
                                           "para_id": nid, "text": title})
                else:
                    src, extractor = WITHDRAWAL_NOTICE, "withdrawn_notice"
                    effective, ev = day, Evidence(lst.list_id, f"{row_quote}{SEP}{foot}")
            else:
                src, extractor = WITHDRAWAL_NOTICE, "withdrawn_notice"
                effective, ev = WITHDRAWAL_DATE, Evidence(WITHDRAWAL_NOTICE, notice_quote)
            if src == WITHDRAWAL_NOTICE:
                notice["rows"] += 1  # type: ignore[operator]
                notice["nodes"].add(nid)  # type: ignore[union-attr]
        out.add(
            make_edge(
                "WITHDRAWN_BY", src, nid, effective=effective, observed=lst.first_seen,
                provenance="withdrawn_no_successor", evidence=ev, extractor=extractor,
            )
        )


_SUPERSEDED_BY = re.compile(r"\[superseded by (.+?)\]", re.IGNORECASE)


def _listing_supersedes(lst: ListSnapshot, rows: list[ListingRow], nodes: Nodes,
                        out: _Out) -> None:
    for row, title in zip(rows, lst.row_titles, strict=True):
        if not (row.superseded and row.superseded_by and row.page_id):
            continue
        if lst.first_seen is None:
            raise ValueError(f"{lst.list_id}: first_seen is unknown, so edges have no observed")
        m = _SUPERSEDED_BY.search(title)
        newer = m.group(1) if m else f"rbi:md:{row.superseded_by}"
        src = nodes.page("md", row.superseded_by, newer, None)
        dst = nodes.page("md", row.page_id, row.title, row.date)
        src_doc = nodes.docs.get(src)
        out.add(
            make_edge(
                "SUPERSEDES", src, dst, effective=_effective(src_doc) if src_doc else None,
                observed=lst.first_seen, provenance="explicit",
                evidence=Evidence(lst.list_id, title), extractor="supersedes_listing",
            )
        )


# ------------------------------------------------------------------ entry points


def extract(snap, rows: list[ListingRow]) -> Extraction:
    """All explicit and withdrawn edges of ``snap``, verified (see the module docstring).

    ``rows`` are the parsed rows of the lists in ``snap.lists`` (withdrawn lists and the
    Master Directions listing), in each list's order; rows of other listings are ignored.
    ``snap.stubs`` is replaced by the stubs made here, and each list in ``snap.lists``
    becomes its evidence form: ``stub_ids`` filled, ``rows`` emptied.
    """
    docs = sorted(snap.docs, key=lambda d: d.doc_id)
    nodes = Nodes(docs)
    out = _Out()
    lists = {x.list_id: x for x in snap.lists}
    grouped: dict[str, list[ListingRow]] = {}
    for r in rows:
        if r.source in WITHDRAWN_SOURCES or r.source == "md":
            grouped.setdefault(r.source, []).append(r)
    for source, srows in grouped.items():
        lst = lists.get(f"rbi:list:{source}")
        if lst is None:
            raise ValueError(f"{len(srows)} {source} rows but no list rbi:list:{source}")
        if len(srows) != len(lst.row_titles):
            raise ValueError(
                f"{source}: {len(srows)} rows, but rbi:list:{source} has "
                f"{len(lst.row_titles)} row titles"
            )

    # 1. list stubs, in row order
    ids: dict[str, list[str]] = {}
    for source, srows in grouped.items():
        lst = lists[f"rbi:list:{source}"]
        if source == "md":
            ids[source] = [row_node_id(r) for r in srows]
        else:
            ids[source] = [nodes.list_row(r, lst.first_seen) for r in srows]

    # 2. held documents
    for doc in docs:
        _DocPass(doc, nodes, out).run()

    # 3. list edges
    quote, stated = _notice_sentence(nodes.docs.get(WITHDRAWAL_NOTICE))
    notice: dict[str, object] = {"quote": quote, "rows": 0, "nodes": set()}
    for source, srows in grouped.items():
        lst = lists[f"rbi:list:{source}"]
        if source == "md":
            _listing_supersedes(lst, srows, nodes, out)
        else:
            _withdrawn(lst, srows, ids[source], nodes, out, notice)

    snap.stubs = nodes.stub_list()
    snap.lists = sorted(
        (
            _evidence_form(x, grouped[x.list_id.removeprefix("rbi:list:")],
                           ids[x.list_id.removeprefix("rbi:list:")])
            if x.list_id.removeprefix("rbi:list:") in ids
            else x
            for x in snap.lists
        ),
        key=lambda x: x.list_id,
    )
    verifier = Verifier(snap)
    edges = sorted(
        (dataclasses.replace(e, verified=verifier.verify(e).ok) for e in out.edges.values()),
        key=lambda e: e.edge_id,
    )
    n_rows = int(notice["rows"])  # type: ignore[call-overload]
    return Extraction(
        edges=edges,
        unresolved=out.unresolved,
        notice={
            "notice": WITHDRAWAL_NOTICE,
            "cutoff": WITHDRAWAL_DATE.isoformat(),
            "rows": n_rows,
            "nodes": len(notice["nodes"]),  # type: ignore[arg-type]
            "stated": stated,
            "difference": n_rows - stated if stated is not None else None,
        },
        merged_rows=nodes.merged_rows,
        duplicate_edges=out.duplicates,
        conflicts={"effective": out.effective_conflicts, **nodes.conflicts},
    )


def _evidence_form(lst: ListSnapshot, rows: list[ListingRow], ids: list[str]) -> ListSnapshot:
    """``lst`` as evidence: the node, date and "[superseded by]" page of each row kept, the
    parsed rows dropped (each lives on as its stub)."""
    newer = [f"rbi:md:{r.superseded_by}" if r.superseded and r.superseded_by else None
             for r in rows]
    return dataclasses.replace(
        lst, rows=[], stub_ids=ids, row_dates=[r.date for r in rows],
        superseded_by=newer if any(newer) else [],
    )


def extract_explicit(snap, rows: list[ListingRow]) -> list[Edge]:
    """Only the edges: ``extract(snap, rows).edges``."""
    return extract(snap, rows).edges


def repeal_clauses(snap) -> list[RepealClause]:
    """Repeal clauses that name no document: "the existing Directions, instructions, and
    guidelines relating to <subject> ... stand repealed". They are kept for owner review,
    since what they repeal must be read from the subject; they never become edges here. A
    clause that names what it repeals is a REPEALS edge instead."""
    out: list[RepealClause] = []
    for doc in sorted(snap.docs, key=lambda d: d.doc_id):
        own = set(doc_ref_keys(doc))
        for p in doc.paragraphs:
            if p.kind == "table_row":
                continue
            for a, b in sentences(p.text):
                span = _repeal_span(p.text, a, b)
                if span is None or _names_in(p, doc, own, *span):
                    continue
                m = _RELATING.search(p.text, a, b)
                if m is None:
                    continue
                out.append(RepealClause(doc.doc_id, p.para_id, p.text[a:b],
                                        m.group("subject").strip()))
    return out


def _names_in(p: Paragraph, doc: Doc, own: set[str], lo: int, hi: int) -> bool:
    """True if ``p.text[lo:hi]`` names another document by ref or by link."""
    if any(lo <= a and b <= hi and canonical_ref(r) not in own
           for a, b, r in find_ref_spans(p.text)):
        return True
    return any(lo <= ln.start and ln.end <= hi and _page_parts(ln.target)
               and ln.target != doc.doc_id for ln in p.links)
