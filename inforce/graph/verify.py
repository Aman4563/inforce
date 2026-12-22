"""The evidence verifier: every edge's quote must be in its source, and its ends must exist.

``verify(edge, snap)`` checks, and reports each failure as a reason:

1. ``src`` and ``dst`` resolve to a held document, one of its paragraphs, a stub (or a
   stub's alias) or a list;
2. the evidence:
   - from a document: the document is held and is ``src``'s own text, and the quote,
     normalised, is inside one paragraph, normalised (``textnorm.find_normalized``: both
     sides are normalised); inside ``src`` itself when ``src`` is a paragraph. A quote that
     crosses a table row's cells must cover whole cells, compared cell by cell, because a
     row with empty cells (``"a |  | b"``) is not stable under ``normalize``. An edge from
     notice 13170 that quotes the notice must name a Department of Regulation list row
     dated on or before the notice;
   - from a list: the quote is ``"<heading> | <row title>"`` (the row title alone for the
     headless Master Directions listing), compared with ``normalize_ws`` like all listing
     text. It joins separate pieces of the listing page, so it is shown as its parts
     (``split_list_quote``), never as one RBI quote. The heading must be the list's
     heading, the row title must be the title of a row of the list that names ``dst``, and
     for a stub made from list rows the stub's title must be the title of a row naming it.
     An "@" row may add ``" | <footnote>"``: a footnote of the list whose mark ends the row
     title, and then ``effective`` must be the footnote's date. ``src`` must be what the
     list says acts: the list itself; notice 13170, for a footnoted row dated on or before
     the notice; or, for a "[superseded by ...]" row of the Master Directions listing, the
     page it is superseded by;
3. ``effective``, if set, is not before ``dst``'s issue date (a paragraph's is its
   document's; a stub's is its date, when known).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from inforce.graph.withdrawal import (
    DOR_LIST,
    WITHDRAWAL_DATE,
    WITHDRAWAL_NOTICE,
    footnote_date,
    under_notice,
)
from inforce.ingest.rbi_listings import normalize_ws
from inforce.models import Doc, Edge, ListSnapshot, Paragraph, Stub
from inforce.textnorm import find_normalized, normalize

SEP = " | "


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    reasons: list[str] = field(default_factory=list)


def split_list_quote(quote: str, heading: str | None) -> tuple[str | None, str, str | None]:
    """``(heading, row title, footnote)`` of a list quote, for display: the UI shows the
    heading and the row apart, never the joined string as one RBI quote."""
    rest = quote
    if heading is not None and quote.startswith(heading + SEP):
        rest = quote[len(heading) + len(SEP) :]
    else:
        heading = None
    row, _, foot = rest.rpartition(SEP) if SEP in rest else (rest, "", "")
    return heading, row, foot or None


class Verifier:
    """Verifies many edges against one snapshot, with the lookups built once."""

    def __init__(self, snap) -> None:
        self.docs: dict[str, Doc] = {d.doc_id: d for d in snap.docs}
        self.paras: dict[str, Paragraph] = {
            p.para_id: p for d in snap.docs for p in d.paragraphs
        }
        self.stubs: dict[str, Stub] = {s.doc_id: s for s in snap.stubs}
        self.alias: dict[str, str] = {}
        for s in snap.stubs:
            for a in s.aliases:
                self.alias.setdefault(a, s.doc_id)
        self.lists: dict[str, ListSnapshot] = {x.list_id: x for x in snap.lists}
        self._norm: dict[str, list[str]] = {}
        self._rows: dict[str, dict[str, list[int]]] = {}
        self._titles: dict[str, set[str]] | None = None

    # ---- nodes

    def node(self, node_id: str) -> str | None:
        """The canonical id ``node_id`` names, or None if nothing known has it."""
        if node_id in self.docs or node_id in self.paras or node_id in self.lists:
            return node_id
        if node_id in self.stubs:
            return node_id
        return self.alias.get(node_id)

    def doc_of(self, node_id: str) -> str:
        p = self.paras.get(node_id)
        return p.doc_id if p is not None else node_id

    def issued(self, node_id: str) -> date | None:
        if node_id in self.paras:
            node_id = self.paras[node_id].doc_id
        if node_id in self.docs:
            return self.docs[node_id].issued
        if node_id in self.stubs:
            return self.stubs[node_id].date
        return None

    # ---- the checks

    def verify(self, edge: Edge) -> VerifyResult:
        reasons: list[str] = []
        src, dst = self.node(edge.src), self.node(edge.dst)
        if src is None:
            reasons.append(f"src {edge.src} is not a known document, paragraph, stub or list")
        if dst is None:
            reasons.append(f"dst {edge.dst} is not a known document, paragraph, stub or list")
        ev = edge.evidence
        if ev.doc_id in self.lists:
            reasons.extend(self._list_quote(edge, self.lists[ev.doc_id], src, dst))
        elif ev.doc_id in self.docs:
            if src is not None and self.doc_of(src) != ev.doc_id:
                reasons.append(f"evidence {ev.doc_id} is not the text of src {edge.src}")
            para = self.paras.get(src) if src is not None else None
            reasons.extend(self._doc_quote(ev.quote, self.docs[ev.doc_id], para))
            if (edge.type == "WITHDRAWN_BY" and src is not None and dst is not None
                    and src == self.node(WITHDRAWAL_NOTICE)):
                reasons.extend(self._withdrawn_by_notice(dst))
        else:
            reasons.append(f"evidence {ev.doc_id} is not a held document or list")
        if edge.effective is not None and dst is not None:
            issued = self.issued(dst)
            if issued is not None and edge.effective < issued:
                reasons.append(
                    f"effective {edge.effective} is before dst's issue date {issued}"
                )
        return VerifyResult(not reasons, reasons)

    def _normalised(self, doc: Doc) -> list[str]:
        out = self._norm.get(doc.doc_id)
        if out is None:
            out = self._norm[doc.doc_id] = [normalize(p.text) for p in doc.paragraphs]
        return out

    def _doc_quote(self, quote: str, doc: Doc, only: Paragraph | None = None) -> list[str]:
        """The quote must be inside one paragraph of ``doc``; inside ``only``, if given."""
        needle = normalize(quote)
        if not needle:
            return ["quote is empty"]
        for p, hay in zip(doc.paragraphs, self._normalised(doc), strict=True):
            if only is not None and p.para_id != only.para_id:
                continue
            if needle not in hay or not find_normalized(quote, p.text):
                continue
            if p.kind == "table_row" and "|" in needle and not _whole_cells(needle, p.cells):
                continue
            return []
        if only is not None:
            return [f"quote is not in src paragraph {only.para_id}"]
        return [f"quote is not in any one paragraph of {doc.doc_id}"]

    def _withdrawn_by_notice(self, dst: str) -> list[str]:
        """The notice withdrew only Department of Regulation rows dated on or before it."""
        lst = self.lists.get(DOR_LIST)
        rows = zip(lst.stub_ids, lst.row_dates, strict=False) if lst is not None else []
        if not any(self.node(sid) == dst and under_notice(DOR_LIST, day) for sid, day in rows):
            cutoff = WITHDRAWAL_DATE.isoformat()
            return [f"dst {dst} is not a row of {DOR_LIST} dated on or before {cutoff}"]
        return []

    def _row_index(self, lst: ListSnapshot) -> dict[str, list[int]]:
        idx = self._rows.get(lst.list_id)
        if idx is None:
            idx = {}
            for i, t in enumerate(lst.row_titles):
                idx.setdefault(normalize_ws(t), []).append(i)
            self._rows[lst.list_id] = idx
        return idx

    def _listed_titles(self) -> dict[str, set[str]]:
        """For each node, the titles (without a footnote mark) of the list rows naming it."""
        if self._titles is None:
            titles: dict[str, set[str]] = {}
            for lst in self.lists.values():
                marks = {f[0] for f in lst.footnotes if f}
                for t, sid in zip(lst.row_titles, lst.stub_ids, strict=False):
                    node = self.node(sid) or sid
                    t = normalize_ws(t)
                    if t and t[-1] in marks:
                        t = t[:-1].rstrip()
                    titles.setdefault(node, set()).add(t)
            self._titles = titles
        return self._titles

    def _list_quote(self, edge: Edge, lst: ListSnapshot, src: str | None,
                    dst: str | None) -> list[str]:
        quote = normalize_ws(edge.evidence.quote)
        rest = quote
        if lst.heading is not None:
            prefix = normalize_ws(lst.heading) + SEP
            if not quote.startswith(prefix):
                return [f"quote does not start with the heading of {lst.list_id}"]
            rest = quote[len(prefix) :]
        index = self._row_index(lst)
        title, foot = rest, None
        for f in lst.footnotes:
            f = normalize_ws(f)
            if f and rest.endswith(SEP + f) and rest[: -len(SEP + f)] in index:
                title, foot = rest[: -len(SEP + f)], f
                break
        rows = index.get(title)
        if not rows:
            return [f"quote's row title is not a row of {lst.list_id}"]
        if foot is not None and not title.endswith(foot[0]):
            return [f"footnote {foot!r} does not belong to the quoted row"]
        if not lst.stub_ids:
            return [f"{lst.list_id} records no node for its rows"]
        if dst is None:
            return []  # already reported
        hits = [i for i in rows if i < len(lst.stub_ids) and self.node(lst.stub_ids[i]) == dst]
        if not hits:
            return [f"the quoted row of {lst.list_id} does not name dst {edge.dst}"]
        stub = self.stubs.get(dst)
        made_from_rows = stub is not None and stub.source.startswith("wd_")
        if made_from_rows and normalize_ws(stub.title) not in self._listed_titles().get(dst, ()):
            return [f"stub title of {dst} is not the title of a row naming it"]
        reasons = []
        if foot is not None:
            day = footnote_date(foot)
            if day is None:
                reasons.append(f"footnote {foot!r} gives no date")
            elif edge.effective != day:
                reasons.append(f"effective {edge.effective} is not the footnote's date {day}")
        if src is None:
            return reasons  # already reported
        if src == self.node(WITHDRAWAL_NOTICE):
            if foot is None:
                reasons.append("an edge from the notice that quotes a list must quote "
                               + "the list's footnote")
            dates = [lst.row_dates[i] for i in hits if i < len(lst.row_dates)]
            if not any(under_notice(lst.list_id, d) for d in dates):
                reasons.append(f"the quoted row is not a row of {DOR_LIST} dated on or before "
                               f"{WITHDRAWAL_DATE.isoformat()}")
        elif lst.list_id == "rbi:list:md":
            newer = {self.node(lst.superseded_by[i]) for i in hits
                     if i < len(lst.superseded_by) and lst.superseded_by[i]}
            if src not in newer:
                reasons.append(f"src {edge.src} is not the page the quoted row is superseded by")
        elif src != lst.list_id:
            reasons.append(f"src {edge.src} is neither {lst.list_id} nor the notice")
        return reasons


def _whole_cells(needle: str, cells: list[str]) -> bool:
    """True if a normalised quote that crosses cells covers a run of whole cells."""
    parts = [c.strip() for c in needle.split("|")]
    norm = [normalize(c) for c in cells]
    n = len(parts)
    return any(norm[i : i + n] == parts for i in range(len(norm) - n + 1))


def verify(edge: Edge, snap) -> VerifyResult:
    """Verify one edge against a snapshot (see the module docstring)."""
    return Verifier(snap).verify(edge)
