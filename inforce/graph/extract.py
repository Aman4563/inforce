"""Explicit and withdrawn edges, read from held documents and the listing pages.

``extract(snap, rows)`` runs, in this order (the first edge with an id wins):

1. the withdrawn-list rows become list stubs, and each list records the node of each row;
   then every citation in every document is collected and what each names is settled, so
   that nothing depends on the order the documents are read in (inforce.graph.stubs);
2. per held document: AMENDS, SUPERSEDES, REPEALS (named in a repeal
   sentence, then each row of a "the following circulars ... stand repealed" list, see
   inforce.graph.repeal_lists), SUPERSEDES from the table under "the following circulars ...
   have been superseded by these Directions", CONSOLIDATES, REFERS_TO;
3. for each clause of step 2 that names a text by its title or by a notification's number: a
   link to the document that issued the text, and MAY_REPEAL for every other one that holds
   it (inforce.graph.texts); REPEALS for the few rules that a language model has read a clause
   on their subject to mean (inforce.graph.subjects); and AMENDS for each document of which a row
   of a repeal list ends only a part;
4. per list row: WITHDRAWN_BY (by notice 13170 or by the list; see inforce.graph.withdrawal),
   and SUPERSEDES from the Master Directions listing's "[superseded by ...]" rows;
5. for each edition of a yearly text that another follows: NEW_EDITION_OF from the next one
   (inforce.graph.editions).

Every edge is then verified (inforce.graph.verify). Withdrawn-list edges have provenance
``withdrawn_no_successor``; all others are ``explicit``. ``observed`` is the evidence
text's version date for a document, and the listing page's ``first_seen`` for a list.

What cannot be resolved is reported in ``Extraction.unresolved``, never guessed: a clause
whose target paragraph or row is not found, a supersede or repeal sentence that names no
document, or one that no known document holds, a list of circulars consolidated only
"partially" or "to the extent" they apply (they keep their own status), a row of a repeal list
that names no document by ref, link, title or notification number, a repeal list whose sentence
makes an exception ("are hereby repealed except for ..."; its rows also become MAY_REPEAL edges,
as does a named repeal with an exception), a repeal of only part of a document ("Paragraph 60 and
Annex XVII of the Master Direction ...", in a list or a sentence; nothing marks the part itself as
gone), and a deferred row the notice
withdrew whose footnote has no date (that row falls back to the list's own edge, date unknown).

A REPEALS edge from a repeal list quotes the row, and its ``Evidence.anchor`` is the
paragraph of the "following ... repealed" sentence, so the row can be shown under it.
Where the repealing Directions bind some only from a later date, REPEALS has that date and a
MAY_REPEAL edge covers the time from their commencement. Where the text says the repealed
circulars were deemed in force until then, both carry that date (``deemed_until``).

An updated page shows its repeal list as it now stands, so a row can be newer than the
Directions. If a held amendment dated on the page's version date repeals the same circular,
the repeal has the amendment's date. If the page marks its repeal section as amended and no
held amendment dates the row, the row is reported and no date is asserted for it.

``inforce.graph.clauses.repeal_clauses(snap)`` finds the "existing Directions ... relating to
<subject> ... stand repealed" clauses that name no document. They are kept for owner review
and become no edges here, but for those with a line in ``inforce.graph.subjects``.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date

from inforce.graph.amend_clauses import (
    ACTIVE,
    Effect,
    Part,
    Reading,
    clauses_of,
    context_of,
    leading_number,
    named_parts,
    only_adds,
    read_clause,
)
from inforce.graph.amendments import (
    AMENDMENT_TITLE,
    IN_THE_FOLLOWING,
    NOT_SAID,
    STATEMENT,
    Directions,
    Statement,
    Target,
    date_in_doubt,
    endnotes,
    headed_target,
    is_header,
    later_dates,
    limited,
    listed_titles,
    looks_like_one,
    mentioned,
    named_in,
    outside_quotes,
    restarts,
    statements,
    suggestions,
    sure_header,
    target_of,
    unexplained,
)
from inforce.graph.changes import printed_number
from inforce.graph.clauses import (
    OTHER_REPEAL,
    RELATING,
    SUPERSEDED_BY_THIS,
    amendments_of,
    consolidated_lists,
    deemed_in_force,
    full_effect,
    in_effect,
    names_in,
    page_parts,
    repeal_object,
    repeal_span,
    row_date,
    row_refs,
    sentence_at,
    sentences,
    superseded_span,
    wording_date,
)
from inforce.graph.edges import make_edge
from inforce.graph.editions import next_editions, titled_as
from inforce.graph.later import unread_clauses
from inforce.graph.repeal_lists import (
    ENDS_PART,
    FOLLOWING_REPEALED,
    RepealList,
    bundle_scope,
    partial_scope,
    repeal_exception,
    repeal_lists,
    superseded_lists,
)
from inforce.graph.stubs import MATCHED_BY, Mentions, Nodes, doc_ref_keys, row_node_id
from inforce.graph.subjects import BY_SUBJECT, ends, lost
from inforce.graph.texts import (
    BY_NUMBER,
    BY_TITLE,
    ONE_OF_SEVERAL,
    Name,
    Texts,
    heading_over,
    headings,
    is_print,
    named_texts,
    row_texts,
    with_numbers,
)
from inforce.graph.verify import SEP, Verifier
from inforce.graph.withdrawal import (
    WITHDRAWAL_DATE,
    WITHDRAWAL_NOTICE,
    footnote_date,
    named_in_part,
    notice_sentence,
    under_notice,
)
from inforce.ingest.rbi_listings import ListingRow
from inforce.ingest.rbi_pages import DATE, parse_date
from inforce.models import Doc, Edge, EdgeType, Evidence, Link, ListSnapshot, Paragraph
from inforce.refs import canonical_ref, find_ref_spans

WITHDRAWN_SOURCES = ("wd_rra", "wd_dor", "wd_dos")


@dataclass
class Extraction:
    """The edges, and what the build reports about them.

    ``notice`` counts the Department of Regulation rows assigned to notice 13170 against the
    count the notice states. ``conflicts`` counts rows that disagree with the row that won:
    a repeated edge with another ``effective``, and a merged stub row with another
    ``deferred`` mark or from another list. ``amendments`` has one entry for each document that
    looks like an amendment: its targets, with the rule and the signs that name each, the
    paragraphs changed, and what is not settled. ``endnotes`` lists the endnotes of held
    documents that name an amendment with no edge to them.
    """

    edges: list[Edge]
    unresolved: list[dict[str, str]] = field(default_factory=list)
    notice: dict[str, object] = field(default_factory=dict)
    merged_rows: int = 0
    duplicate_edges: int = 0
    conflicts: dict[str, int] = field(default_factory=dict)
    amendments: list[dict] = field(default_factory=list)
    endnotes: list[dict[str, str | None]] = field(default_factory=list)


def _quote(p: Paragraph, pos: int) -> str:
    """The evidence for a name at ``pos``: its sentence, or a table row's whole text."""
    if p.kind == "table_row":
        return p.text
    a, b = sentence_at(p.text, pos)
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


def _numbered(doc: Doc, number: str) -> Paragraph | None:
    """The paragraph numbered ``number``. Numbers repeat within a document (a cover letter's
    "2.", every "(1)"), so with several candidates the one inside a chapter is taken; if
    that is not unique either, None."""
    hits = [p for p in doc.paragraphs if p.number == number and p.kind != "table_row"]
    if len(hits) == 1:
        return hits[0]
    chaptered = [p for p in hits if p.chapter is not None]
    return chaptered[0] if len(chaptered) == 1 else None


# ------------------------------------------------------------------ per-document extractors

# Why a repeal or supersession makes no plain link, by the last word of what it is reported as.
_WHY = {
    "repeals": "it names no document in a way that is read",
    "supersedes": "it names no document in a way that is read",
    "list": "the row names no document in a way that is read",
    "partial": "only a part of a document ends, or of a page that may hold more",
    "conditional": "it does not plainly end what it names for everyone",
    "amended": "an amendment that is not held may have added rows to the list",
}
# "RBI may supersede the Board" (md13586) is a power over a body, not a document: a modal
# supersede whose object names no document is not reported.
_MAY = re.compile(r"\bmay\s+\w+$", re.IGNORECASE)
_IN_ITS_LIST = re.compile(r"\bin\s+(?:the\s+)?(?:chapter|annex\w*|appendix|schedule)\b", re.IGNORECASE)
_DOCUMENT_WORD = re.compile(
    r"\b(?:circulars?|directions?|instructions?|guidelines?|notifications?|regulations?)\b",
    re.IGNORECASE,
)
_PARA_REF = re.compile(
    r"\bpara(?:graph)?s?\s+(\d{1,3}[A-Z]?(?:\.\d{1,3}[A-Z]?)*)(?:\s?\([^()\s]{1,6}\))*"
    r"\s+(?:of|in)\s+these\s+Directions\b",
    re.IGNORECASE,
)


@dataclass
class _Work:
    """What one amendment does to one document, while its clauses are read."""

    target: Target
    statement: Statement
    at: int  # the paragraph that names the target
    # paragraph id: its number, the effect, the clause and where that stands
    changes: dict[str, tuple[str, Effect, str, int]] = field(default_factory=dict)
    added: list[str] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)
    read: bool = False


_Works = dict[tuple[str, date], _Work]  # by the document, and the date its statement gives


_QUOTED = re.compile(r'"[^"]*(?:"|$)')
_ABOUT_ABOVE = re.compile(r"\s*(?:\d+\.\s*)?consequent", re.IGNORECASE)


def _changes_something(text: str) -> bool:
    return any(read_clause(text[a:b]) is not None or named_parts(text[a:b])
               for a, b in sentences(text))


def _more_follows(text: str) -> bool:
    """True if there is more after a clause than new text, or other clauses that only add some
    elsewhere: "Further, the following paragraphs shall be inserted after paragraph 100"."""
    rest = _QUOTED.sub("", text)
    return any(rest[a:b].strip(" .;:,-") and not only_adds(rest[a:b]) for a, b in sentences(rest))


def _amending_at(text: str) -> int:
    m = STATEMENT.search(text)
    return m.start() if m else 0


def inserted_among(doc: Doc, part: Part, covered: list[Paragraph]) -> bool:
    """True if a paragraph with no number of its own on the page begins like one of the range."""
    ids = {p.para_id for p in covered}
    at = [i for i, p in enumerate(doc.paragraphs) if p.para_id in ids]
    return any(p.number is None and p.kind != "table_row" and (n := printed_number(p)) is not None
               and part.covers(n) for p in doc.paragraphs[min(at) : max(at)])


def held_paragraphs(doc: Doc, part: Part) -> list[Paragraph]:
    """The held paragraphs ``part`` covers, or none if it, or either end of a range, is not
    there once and only once."""
    first = _numbered(doc, part.first)
    if part.last is None or first is None:
        return [first] if first is not None else []
    last = _numbered(doc, part.last)
    if last is None:
        return []
    numbers = dict.fromkeys(p.number for p in doc.paragraphs
                            if p.number and p.kind != "table_row" and part.covers(p.number))
    covered = [_numbered(doc, n) for n in numbers]
    return [] if None in covered else covered  # type: ignore[return-value]


def _amend_new_text(out: _Out) -> None:
    """An amendment may change a paragraph for which an earlier one, not yet in the held wording,
    puts new text: 13493 replaces paragraphs 98 and 99 from 1 January 2027, and 13672 deletes 98
    to 100 on that day. The earlier page's new text then never holds, or holds only until the
    later date, so the later amendment gets an edge to it too."""
    for later, node, work in out.works:
        for earlier, other, old in out.works:
            if other != node or later.doc_id == earlier.doc_id or (
                    (later.issued, later.rbi_id) <= (earlier.issued, earlier.rbi_id)
                    or work.statement.effective < old.statement.effective):
                continue
            plain = outside_quotes(earlier.paragraphs)
            for number, effect, quote, _ in work.changes.values():
                at = next((c[3] for c in old.changes.values()
                           if c[0] == number and c[1] == "replaced"), None)
                if at is None or effect == "amended":
                    continue
                for p, own in zip(earlier.paragraphs[at + 1 :], plain[at + 1 :], strict=True):
                    if own:
                        break
                    if leading_number(p) == number:
                        out.add(make_edge(
                            "AMENDS", later.doc_id, p.para_id, effective=work.statement.effective,
                            observed=later.version_date, provenance="explicit",
                            evidence=Evidence(later.doc_id, quote),
                            extractor=f"amends_{work.target.rule}"))


def _log_endnotes(docs: list[Doc], out: _Out) -> None:
    """A held Direction's endnotes name the amendments that changed it, some of which say only
    that they amend another ("consequent to ..."). The change is in the held wording, so it is
    logged, not made an edge: one sign names it, and nothing it would change is still to come."""
    linked = {(e.src, e.dst.split("/")[0]) for e in out.edges.values() if e.type == "AMENDS"}
    for d in sorted(docs, key=lambda d: d.doc_id):
        for p, named in endnotes(d):
            for amendment in named or [None]:
                if (amendment, d.doc_id) not in linked:
                    out.endnotes.append({"target": d.doc_id, "amendment": amendment,
                                         "para_id": p.para_id, "text": p.text})
                    out.unresolved.append({"kind": "amends_note", "doc_id": amendment or d.doc_id,
                                           "para_id": p.para_id, "text": p.text})


class _DocPass:
    """The extractors for one held document."""

    def __init__(self, doc: Doc, nodes: Nodes | Mentions, out: _Out) -> None:
        self.doc = doc
        self.nodes = nodes
        self.out = out
        self.own = set(doc_ref_keys(doc))
        self.named: set[tuple[str, int]] = set()  # ref spans already used as an edge's name
        self.lists: list[RepealList] = repeal_lists(doc)
        self.superseded: list[RepealList] = superseded_lists(doc)
        self.deemed = in_effect(doc) if deemed_in_force(doc) is not None else None

    def edge(self, type: EdgeType, src: str, dst: str, quote: str, extractor: str,
             effective: date | None, anchor: str | None = None,
             deemed_until: date | None = None) -> None:
        if dst == self.doc.doc_id or dst == src:
            return
        self.out.add(
            make_edge(
                type, src, dst, effective=effective, observed=self.doc.version_date,
                provenance="explicit", evidence=Evidence(
                    self.doc.doc_id, quote, anchor,
                    MATCHED_BY if self.nodes.matched(dst) else None),
                extractor=extractor, deemed_until=deemed_until,
            )
        )

    def unresolved(self, kind: str, p: Paragraph, text: str) -> None:
        why = _WHY.get(kind.rsplit("_", 1)[-1] if kind.startswith(("repeals", "supersedes")) else "")
        self.out.unresolved.append(
            {"kind": kind, "doc_id": self.doc.doc_id, "para_id": p.para_id, "text": text}
            | ({"reason": why} if why else {}))

    def run(self) -> None:
        self.amends()
        self.supersedes()
        self.repeals()
        listed = self.repeal_list_rows() | self.superseded_rows()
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
            parts = page_parts(ln.target)
            if parts is None or ln.target == self.doc.doc_id:
                continue
            node = self.nodes.page(parts[0], parts[1], ln.text, _dated(ln.text))
            if node not in seen:
                seen.add(node)
                yield node

    # ---- AMENDS

    def amends(self) -> None:
        """One edge for each paragraph the clauses change, and one to the whole document if text
        is only added or a clause does not say what it changes (see inforce.graph.amendments
        for the target, inforce.graph.amend_clauses for the clauses)."""
        doc, known = self.doc, self.out.known
        if known is None or not looks_like_one(doc):
            return
        entry = {"doc_id": doc.doc_id, "title": doc.title, "issued": doc.issued.isoformat(),
                 "targets": [], "unresolved": []}
        self.out.amendments.append(entry)
        plain = outside_quotes(doc.paragraphs)
        works: _Works = {}
        found = statements(doc)
        decided = self.out.decided.get(doc.doc_id)
        if decided is not None:
            entry["decided"] = decided
        used: set[str] = set()
        for st in found:
            t = target_of(doc, st, known)
            picked = [n for n in decided or () if n in t.unsure]
            if t.node is None and len(picked) == 1:  # a person chose one of those it may be
                used.add(picked[0])
                t = Target(picked[0], "person", t.signs)
            if t.node is not None:
                works.setdefault((t.node, st.effective), _Work(t, st, st.at))
                self._assumed(entry, st, t.node)
            elif decided != []:
                self._no_target(entry, doc.paragraphs[st.at], t.reason,
                                t.unsure or (() if "not held" in (t.reason or "")
                                             else tuple(suggestions(doc, known))))
            self._clauses(st, t, plain, works, entry)
        for node in decided or ():
            if node not in used:
                said = mentioned(doc, known).get(node)
                at = next((i for i, p in enumerate(doc.paragraphs) if p is said),
                          found[0].at if found else 0)
                t = Target(node, "person", ())
                works.setdefault((node, in_effect(doc)), _Work(
                    t, Statement(at, at, (), in_effect(doc), False), at))
        if not found and decided is None:
            title = AMENDMENT_TITLE.search(doc.title) is not None
            self._no_target(entry, doc.paragraphs[0], "no sentence of it says what it amends"
                            if title else "it is worded like an amendment in places, and no "
                            "sentence says what it amends", tuple(suggestions(doc, known)))
        for (node, _), work in works.items():
            self._amend_edges(node, work, entry)

    def _assumed(self, entry: dict, st: Statement, node: str) -> None:
        """Log a date that no words of the page give, and whether that leaves a doubt."""
        if not st.assumed:
            return
        target = self.nodes.docs.get(node)
        later = later_dates(self.doc, st.effective)
        row = {"date": st.effective.isoformat(), "later": [d.isoformat() for d in later],
               "warns": [node] if target is not None and date_in_doubt(
                   self.doc, st.effective, target) else []}
        if row not in entry.setdefault("dates_assumed", []):
            entry["dates_assumed"].append(row)

    def _no_target(self, entry: dict, p: Paragraph, reason: str, unsure: tuple[str, ...]) -> None:
        entry["unresolved"].append({"para_id": p.para_id, "reason": reason,
                                    "suggested": list(unsure)})
        self.unresolved("amends_target", p, f"{reason}: {self.doc.title}")

    def _clauses(self, st: Statement, target: Target, plain: list[bool],
                 works: _Works, entry: dict) -> None:
        """Read the clauses the statement ``st`` governs into ``works``."""
        when = st.effective
        doc = self.doc
        context: str | None = None
        opened: Paragraph | None = None
        strange = {i for i, _ in unexplained(doc)}
        first = statements(doc)[0].at
        above = [x for x in unexplained(doc) if x[0] <= first][:1]
        logged: int | None = None  # the last line of a run that nothing explains: one entry
        for i in range(st.at, st.end):
            p = doc.paragraphs[i]
            if not plain[i]:
                opened = opened or p
                continue
            if opened is not None and (restarts(p.text) and self._unclosed(opened, i)):
                # a clause of this document inside "quoted" text: a closing quote was lost
                self._lost_quote(works.get((target.node or "", when)), opened)
            opened = None
            if i in strange and i > first:
                if logged is None or logged < i - 1:
                    self._read(works.get((target.node or "", when)), Reading("unclear"), p.text, i)
                logged = i
            if p.kind == "table_row" or (
                    _ABOUT_ABOVE.match(p.text) and i not in strange and not is_header(p)):
                continue
            own = named_in(doc, p, self.out.known)
            node = target.node
            if own is None and i > st.at:
                own = headed_target(doc, i, self.out.known)
                headed = own is not None
            else:
                headed = False
            if own is not None and i > st.at and own.node != target.node:
                if own.node is None:
                    # new text that names a document not held, or a clause under it: there is
                    # nothing to suggest to a person, so the document only warns
                    nameless = headed and not own.unsure and own.reason == NOT_SAID and not (
                        sure_header(p) and is_header(p))
                    changes = _changes_something(p.text)
                    if not nameless and (not headed or is_header(p) or changes):
                        self._no_target(entry, p, own.reason, own.unsure)
                    if own.reason == NOT_SAID and (nameless or changes):
                        self._read(works.get((target.node or "", when)), Reading("unclear"), p.text, i)
                    continue
                node = own.node
                works.setdefault((node, when), _Work(own, st, i))
            line = context_of(p.text)
            if line is not None:
                context = line
                self._read(works.get((node or "", when)), Reading("paragraphs", (Part(line, None, True),)),
                           p.text, i)
                continue
            spans = [(a + x, a + y, b) for a, b in sentences(p.text)
                     for x, y in clauses_of(p.text[a:b])]
            for a, end, b in spans:
                quote = p.text[a:end].strip()
                reading = read_clause(quote, context)
                if i == st.at and reading is not None and not ACTIVE.search(quote):
                    continue
                if IN_THE_FOLLOWING.search(quote):
                    continue
                if reading is None and own is not None and not headed:
                    reading = Reading("paragraphs", tuple(
                        dataclasses.replace(x, sub=True) for x in named_parts(quote)))
                if reading is None or (reading.kind == "paragraphs" and not reading.parts):
                    if named_parts(quote):  # what it says of them is not known here
                        self._read(works.get((node or "", when)), Reading("unclear"), quote, i)
                    continue
                if named_parts(quote):
                    context = None
                if reading.effect != "amended" and _more_follows(p.text[b:]):
                    # "... shall be deleted. The proviso shall continue to apply.": what follows
                    # may set a limit, so it is quoted too, and the change is one of a part
                    quote = p.text[a:]
                    reading = dataclasses.replace(reading, effect="amended")
                if reading.effect != "amended" and limited(doc, i):
                    reading = dataclasses.replace(reading, effect="amended")
                    if above:  # a line of the opening, or the statement, may be what limits it: the document warns
                        self._read(works.get((node or "", when)), Reading("unclear"), above.pop()[1], i)
                self._read(works.get((node or "", when)), reading, quote, i)
        if opened is not None and self._unclosed(opened, st.end):
            # the quoted text never closed, so every clause after it was skipped
            self._lost_quote(works.get((target.node or "", when)), opened)

    def _lost_quote(self, work: _Work | None, opened: Paragraph) -> None:
        """New text whose closing quotation mark is missing: a clause may stand inside it."""
        self.unresolved("amends_quote", opened, opened.text)
        if work is not None:
            work.read = True
            work.unread.append(opened.text)

    def _unclosed(self, opened: Paragraph, end: int) -> bool:
        paras = self.doc.paragraphs
        at = next(i for i, p in enumerate(paras) if p.para_id == opened.para_id)
        return sum(p.text.count('"') for p in paras[at:end]) % 2 == 1

    def _read(self, work: _Work | None, reading: Reading, quote: str, at: int) -> None:
        if work is None:
            return
        work.read = True
        p = self.doc.paragraphs[at]
        target = self.nodes.docs.get(work.target.node or "")
        if reading.kind in ("addition", "heading"):
            work.added.append(quote)
            if target is not None and work.statement.effective > wording_date(target) and any(
                    held_paragraphs(target, x) for x in reading.parts):
                work.unread.append(quote)  # the number is taken: the new text may replace a rule
            return
        if target is None:
            if reading.kind == "unclear":
                self.unresolved("amends", p, quote)
            return  # no text of it is held, so there is no paragraph to point at
        if reading.kind == "unclear":
            work.unread.append(quote)
            self.unresolved("amends", p, quote)
            return
        for part in reading.parts:
            covered = held_paragraphs(target, part)
            if not covered:
                work.unread.append(quote)
                self.unresolved("amends", p, quote)
            if part.last is not None and covered and inserted_among(target, part, covered):
                work.unread.append(quote)  # "9[64A. ..." has no number of its own on the page
                self.unresolved("amends", p, quote)
            for q in covered:
                effect = reading.effect if not part.sub else "amended"
                old = work.changes.get(q.para_id)
                if old is None or (old[1] == "amended" and effect != "amended"):
                    work.changes[q.para_id] = (q.number or "", effect, quote, at)

    def _amend_edges(self, node: str, work: _Work, entry: dict) -> None:
        doc, rule = self.doc, f"amends_{work.target.rule}"
        when = work.statement.effective
        if node not in self.nodes.docs:
            parts = page_parts(node)
            if parts is not None:
                p = doc.paragraphs[work.at]
                ln = next((x for q, _, _ in work.statement.said or ((p, 0, 0),) for x in q.links
                           if x.target == node), None)
                node = self.nodes.page(*parts, ln.text if ln else node,
                                       _dated(ln.text) if ln else None)
        for para_id, (_, _, quote, _) in work.changes.items():
            self.edge("AMENDS", doc.doc_id, para_id, quote, rule, when)
        if work.unread or not work.read or not (work.changes or work.added):
            said = doc.paragraphs[work.at]
            known = [q for q in work.unread if read_clause(q) is not None and not only_adds(q)]
            quote = known[0] if known else _quote(said, _amending_at(said.text))
            self.edge("AMENDS", doc.doc_id, node, quote, rule, when)
        elif work.added:
            self.edge("AMENDS", doc.doc_id, node, work.added[0], rule, when)
        self.out.works.append((doc, node, work))
        target = self.nodes.docs.get(node)
        entry["targets"].append({
            "target": node, "rule": work.target.rule, "signs": list(work.target.signs),
            "effective": when.isoformat(), "held": target is not None,
            "in_held_wording": target is not None and when <= wording_date(target),
            "paragraphs": {n: effect for n, effect, _, _ in work.changes.values()},
            "adds": list(dict.fromkeys(work.added)), "not_identified": list(dict.fromkeys(work.unread)),
        })

    # ---- SUPERSEDES ("shall supersede ... (Ref. <ref>)")

    def supersedes(self) -> None:
        for p in self.doc.paragraphs:
            if p.kind == "table_row":
                continue
            for a, b in sentences(p.text):
                span = superseded_span(p.text, a, b)
                if span is None:
                    if (SUPERSEDED_BY_THIS.search(p.text, a, b)
                            and not any(rl.intro is p for rl in self.superseded)):
                        self.unresolved("supersedes", p, p.text[a:b])
                    continue
                quote, old = p.text[a:b], p.text[span[0]:span[1]]
                listed = _IN_ITS_LIST.search(old) if self.lists else None
                texts = named_texts(old[:listed.end()] if listed else old)
                if ((texts or names_in(p, self.doc, self.own, *span))
                        and partial_scope(old) is not None):
                    self.unresolved("supersedes_partial", p, quote)
                    continue
                named = list(self.names(p, *span))
                modal = _MAY.search(p.text, a, span[0]) is not None
                if texts:  # a page of several notifications does not end with one of them
                    named = [n for n in named if not self._several(n)]
                printed = is_print(self.doc) or heading_over(self.doc, p) is not None
                if texts or (named and printed):
                    self.texts("SUPERSEDES", p, quote, texts, known=bool(named),
                               nodes=named if printed else [])
                elif not named and not listed and not (modal and not _DOCUMENT_WORD.search(old)):
                    self.unresolved("supersedes", p, quote)  # "the regulations cited in para 1"
                for node in [] if printed else named:
                    self.edge("SUPERSEDES", self.doc.doc_id, node, quote, "supersedes_clause",
                              in_effect(self.doc))

    # ---- REPEALS (a named document that "stand(s) repealed")

    def repeals(self) -> None:
        for p in self.doc.paragraphs:
            if p.kind == "table_row":
                continue
            for a, b in sentences(p.text):
                span = repeal_span(p.text, a, b)
                if span is None:
                    if (OTHER_REPEAL.search(p.text, a, b) and not self._opens_list(p, a, b)
                            and self.doc.doc_id != WITHDRAWAL_NOTICE):
                        limited = repeal_exception(p.text[a:b], in_effect(self.doc)) is not None
                        self.unresolved("repeals_conditional" if limited else "repeals", p,
                                        p.text[a:b])
                        if limited:
                            self._may_repeal_named(p, a, b)
                    continue
                texts = named_texts(p.text[span[0]:span[1]])
                if texts or names_in(p, self.doc, self.own, *span):
                    # "Paragraph 4 of circular X stands repealed" leaves X in force, and
                    # "X stands repealed except ..." repeals it for some only
                    if partial_scope(p.text[span[0]:span[1]]) is not None:
                        self.unresolved("repeals_partial", p, p.text[a:b])
                        continue
                    if repeal_exception(p.text[a:b], in_effect(self.doc)) is not None:
                        self.unresolved("repeals_conditional", p, p.text[a:b])
                        self._may_repeal_named(p, a, b)
                        if texts:
                            self.texts("REPEALS", p, p.text[a:b], texts, limited=True, known=True)
                        continue
                named = list(self.names(p, *span))
                if texts:
                    self.texts("REPEALS", p, p.text[a:b], texts, known=bool(named))
                elif (not named and RELATING.search(p.text, a, b) is None
                        and not self._opens_list(p, a, b)):
                    # names nothing, and is not a "relating to <subject>" repeal clause or
                    # the sentence that opens a list of repealed circulars
                    self.unresolved("repeals", p, p.text[a:b])
                for node in named:
                    self._repeal(node, p.text[a:b], "repeals_named")

    def _repeal(self, node: str, quote: str, extractor: str, anchor: str | None = None,
                limited: bool = False, stated_by: date | None = None) -> None:
        """A repeal of ``node``: MAY_REPEAL if it is ``limited`` by an exception; else
        REPEALS from the date it binds everyone (and is known to be stated, ``stated_by``),
        and MAY_REPEAL for the time before that."""
        start = in_effect(self.doc)
        full = max(full_effect(self.doc), stated_by or start)
        if limited or full > start:
            self.edge("MAY_REPEAL", self.doc.doc_id, node, quote, extractor, start, anchor,
                      self.deemed)
        if not limited:
            self.edge("REPEALS", self.doc.doc_id, node, quote, extractor, full, anchor,
                      self.deemed)

    def _may_repeal_named(self, p: Paragraph, a: int, b: int) -> None:
        span = repeal_object(p.text, a, b)
        if partial_scope(p.text[span[0]:span[1]]) is None:
            for node in list(self.names(p, *span)):
                self._repeal(node, p.text[a:b], "repeals_named", limited=True)

    def _opens_list(self, p: Paragraph, a: int, b: int) -> bool:
        if any((p.para_id, p.text[a:b]) in rl.openers for rl in self.lists):
            return True
        return (any(rl.intro.para_id == p.para_id for rl in self.lists)
                and FOLLOWING_REPEALED.search(p.text, a, b) is not None)

    # ---- REPEALS (each row of a "the following circulars ... stand repealed" list)

    def repeal_list_rows(self) -> set[str]:
        """REPEALS edges for the rows of this document's repeal lists; returns the rows used.
        A list whose sentence makes an exception is reported once, and its rows become
        MAY_REPEAL edges. A row that repeals only part of a document is reported.

        A list whose section an endnote marks as amended may have gained rows since the
        document took effect. If the amendment is held, ``_date_added_rows`` dates the rows it
        added. If not, the list is reported, and its repeals count from the held version."""
        used: set[str] = set()
        for rl in self.lists:
            if rl.conditional:
                self.unresolved("repeals_list_conditional", rl.intro, rl.sentence)
            stated_by = None
            if rl.amended and not amendments_of(self.doc, self.nodes.docs.values()):
                stated_by = self.doc.version_date
                self.unresolved("repeals_list_amended", rl.intro, rl.sentence)
            cols = _columns(rl.header.cells) if rl.header is not None else {}
            for item in rl.items:
                if rl.scope(item) is not None:
                    self.unresolved("repeals_list_partial", item, item.text)
                    continue  # the document stays; its refs are left to refers_to
                used.add(item.para_id)
                texts = row_texts(item)
                if self._one_notification(item):
                    self.unresolved("repeals_list_partial", item, item.text)
                    node, known = None, True
                else:
                    node, known = self._listed(item, rl.header, cols), False
                    if node is None and not texts:
                        self.unresolved("repeals_list", item, item.text)
                if node is None:
                    if texts:
                        self.texts("REPEALS", item, item.text, texts, rl.intro.para_id,
                                   rl.conditional, known, stated_by)
                    continue
                self._repeal(node, item.text, "repeals_list", rl.intro.para_id,
                             limited=rl.conditional, stated_by=stated_by)
        return used

    # ---- SUPERSEDES (each row of a table of circulars "superseded by these Directions")

    def superseded_rows(self) -> set[str]:
        """SUPERSEDES edges for the rows of a superseded-circulars table; returns the rows
        used. A list with an exception, a row naming part of a document and a row naming
        nothing are reported and make no edge."""
        used: set[str] = set()
        for rl in self.superseded:
            if rl.conditional:
                self.unresolved("supersedes_list_conditional", rl.intro, rl.sentence)
                continue
            cols = _columns(rl.header.cells) if rl.header is not None else {}
            for item in rl.items:
                if rl.scope(item) is not None:
                    self.unresolved("supersedes_partial", item, item.text)
                    continue
                used.add(item.para_id)
                node = self._listed(item, rl.header, cols)
                if node is None:
                    self.unresolved("supersedes", item, item.text)
                    continue
                self.edge("SUPERSEDES", self.doc.doc_id, node, item.text, "supersedes_list",
                          in_effect(self.doc), rl.intro.para_id)
        return used

    def _one_notification(self, r: Paragraph) -> bool:
        """True if the row links a page that may hold more than the notification it names.
        Checked before a node is made: a page with no edge would read as in force."""
        pages = [ln.target for ln in r.links if page_parts(ln.target) is not None]
        return any(bundle_scope(r.text, self.nodes.docs.get(self.nodes.resolve(t) or t))
                   is not None for t in pages)

    def _several(self, node: str) -> bool:
        doc = self.nodes.docs.get(node)
        return doc is not None and len({n.number for _, n in headings(doc)}) > 1

    def texts(self, type: EdgeType, p: Paragraph, quote: str, names: list[Name],
              anchor: str | None = None, limited: bool = False, known: bool = False,
              stated_by: date | None = None, nodes: Iterable[str] = ()) -> None:
        self.out.texts.append(_TextClause(type, self.doc, p, quote, tuple(names), anchor, limited,
                                          known, stated_by, tuple(nodes)))

    def _listed(self, r: Paragraph, header: Paragraph | None, cols: dict[str, int]) -> str | None:
        """The document a repeal-list row names: by its ref (in the ref column, when the row
        lines up with the header), with the row's one page link as the ref's page; else by
        its page link alone; None if it names neither."""
        aligned = header is not None and len(r.cells) == len(header.cells)
        spans = row_refs(r)
        spans = [s for s in spans if canonical_ref(s[2]) not in self.own]
        if aligned and "ref" in cols:
            lo, hi = _cell_bounds(r.cells)[cols["ref"]]
            spans = [s for s in spans if lo <= s[0] and s[1] <= hi] or spans
        pages = [ln for ln in r.links
                 if page_parts(ln.target) is not None and ln.target != self.doc.doc_id]
        over = [ln for ln in pages if any(ln.start < b and a < ln.end for a, b, _ in spans)]
        link = over[0] if over else (pages[0] if len(pages) == 1 else None)
        if aligned and "title" in cols:
            title = r.cells[cols["title"]]
        elif link is not None:
            title = link.text
        else:
            title = r.text
        cells = [r.cells[cols["date"]]] if aligned and "date" in cols else r.cells
        day = next((d for d in map(row_date, cells) if d is not None), None)
        day = day or _dated(link.text if link is not None else r.text)
        for a, _, _ in spans:
            self.named.add((r.para_id, a))
        if spans:
            return self.nodes.ref([x[2] for x in spans], link.target if link else None,
                                  title, day)
        if link is not None:
            kind, page_id = page_parts(link.target)  # type: ignore[misc]
            return self.nodes.page(kind, page_id, link.text, day)
        return None

    # ---- CONSOLIDATES ("List of Circulars Consolidated" appendix rows)

    def consolidates(self) -> set[str]:
        """Edges for the rows of each consolidated list; returns the rows used. A list that
        is consolidated only in part is reported: its circulars stay in force for the rest."""
        used: set[str] = set()
        for head, _ in consolidated_lists(self.doc, partly=True):
            self.unresolved("consolidates_partial", head, head.text)
        for _, rows in consolidated_lists(self.doc):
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
        spans = row_refs(r)
        if aligned and "ref" in cols:
            lo, hi = bounds[cols["ref"]]
            spans = [s for s in spans if lo <= s[0] and s[1] <= hi] or spans
        if not spans:
            self.unresolved("consolidates", r, r.text)
            return
        if aligned and "title" in cols:
            title = r.cells[cols["title"]]
        else:
            plain = [c for c in r.cells if not find_ref_spans(c) and row_date(c) is None]
            title = max(plain, key=len, default=spans[0][2])
        cells = [r.cells[cols["date"]]] if aligned and "date" in cols else r.cells
        day = next((d for d in map(row_date, cells) if d is not None), None)
        ln = next((x for x in r.links if any(
            x.start < b and a < x.end for a, b, _ in spans)), None)
        node = self.nodes.ref([s[2] for s in spans], ln.target if ln else None, title, day)
        if node == self.doc.doc_id:
            return
        effective = in_effect(self.doc)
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


# ------------------------------------------------------------------ list edges


@dataclass(frozen=True)
class _TextClause:
    """A clause that ends texts it names by title or by a notification's number. What they are is
    looked up once every document is known. It is ``limited`` if it makes an exception, and
    ``known`` if it is reported already or also names a document by ref or link. ``nodes`` are
    those documents, if the clause stands in a notification that the page prints."""

    type: EdgeType
    doc: Doc
    para: Paragraph
    quote: str
    names: tuple[Name, ...]
    anchor: str | None
    limited: bool
    known: bool
    stated_by: date | None
    nodes: tuple[str, ...]


class _Out:
    def __init__(self) -> None:
        self.edges: dict[str, Edge] = {}
        self.duplicates = 0
        self.effective_conflicts = 0
        self.unresolved: list[dict[str, str]] = []
        self.known: Directions | None = None  # set once all documents and lists are known
        self.decided: dict[str, list[str]] = {}
        self.amendments: list[dict] = []
        self.works: list[tuple[Doc, str, _Work]] = []
        self.texts: list[_TextClause] = []
        self.endnotes: list[dict[str, str | None]] = []

    def add(self, edge: Edge) -> None:
        old = self.edges.get(edge.edge_id)
        if old is None:
            self.edges[edge.edge_id] = edge
            return
        self.duplicates += 1
        if old.effective != edge.effective:
            self.effective_conflicts += 1  # the first edge's date wins; counted, not hidden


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
    that get the notice's edge count in ``notice``, and those that name what an earlier row
    named: by its page (a circular and the notification under it), or as the same entry twice.

    A row by which the notice withdrew only a part of a held page (``notice["in_part"]``, see
    ``named_in_part``) counts there too, but makes no edge: the notice does not end that page.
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
                if nid in notice["nodes"]:  # type: ignore[operator]
                    notice["same_page" if row.page_id else "same_entry"] += 1  # type: ignore[operator]
                notice["nodes"].add(nid)  # type: ignore[union-attr]
                if nid in notice["in_part"]:  # type: ignore[operator]
                    continue
        out.add(
            make_edge(
                "WITHDRAWN_BY", src, nid, effective=effective, observed=lst.first_seen,
                provenance="withdrawn_no_successor", evidence=ev, extractor=extractor,
            )
        )


_SUPERSEDED_BY = re.compile(r"\[superseded by (.+?)\]", re.IGNORECASE)


def _listing_supersedes(lst: ListSnapshot, rows: list[ListingRow], nodes: Nodes | Mentions,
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
                "SUPERSEDES", src, dst, effective=in_effect(src_doc) if src_doc else None,
                observed=lst.first_seen, provenance="explicit",
                evidence=Evidence(lst.list_id, title), extractor="supersedes_listing",
            )
        )


def _end_texts(known: Texts, out: _Out) -> None:
    """The edges of each clause that names texts by title or number (inforce.graph.texts): one
    that ends the document that issued the text, one for each other row of a list with its number
    and day, and an open question, MAY_REPEAL with ``matched_by`` "one of several", for each other
    document that holds it. A text that nothing
    known holds is reported with the reason. A print repeats what its notification says, so of
    several prints only the oldest speaks, and it counts from the day of the notification. So do
    the links that RBI put into a print."""
    said: set[tuple[object, EdgeType, Name | str | None]] = set()
    clauses = [(known.said_on(c.doc, c.para), in_effect(c.doc), c.doc.doc_id, c.para.ordinal, i, c)
               for i, c in enumerate(out.texts)]
    for on, _, _, _, _, c in sorted(clauses, key=lambda x: x[:5]):
        over = known.printed(c.doc, c.para)
        speaker = over.key if over is not None else c.doc.doc_id
        for own, name in zip(c.names, with_numbers(c.doc, c.names), strict=True):
            if (speaker, c.type, name) in said or known.own(name, c.doc.doc_id):
                continue  # or it is what the page itself is called
            one, others = known.find(name, on, c.doc.doc_id)
            said |= {(speaker, c.type, name), (speaker, c.type, one)}
            if one is None and not others and not c.known:
                out.unresolved.append({
                    "kind": f"{c.type.lower()}_list" if c.anchor else c.type.lower(),
                    "doc_id": c.doc.doc_id, "para_id": c.para.para_id, "text": c.quote,
                    "reason": f"no known document holds {name}" if name.number
                    else "no known document has this title"})
            same = known.same_entries(one, others)
            for node in others:
                if node not in same:
                    _end_text(out, c, "MAY_REPEAL", node, on, ONE_OF_SEVERAL)
            how = BY_NUMBER if own.number else BY_TITLE
            full = on if over is not None else max(on, full_effect(c.doc), c.stated_by or on)
            for node in [one, *same] if one is not None else ():
                if c.type == "SUPERSEDES":
                    _end_text(out, c, "SUPERSEDES", node, on, how)
                    continue
                if c.limited or full > on:
                    _end_text(out, c, "MAY_REPEAL", node, on, how)
                if not c.limited:
                    _end_text(out, c, "REPEALS", node, full, how)
        for node in c.nodes:
            if (speaker, c.type, node) not in said:
                said.add((speaker, c.type, node))
                _end_text(out, c, c.type, node, on, None)


def _end_text(out: _Out, c: _TextClause, type: EdgeType, node: str, on: date, how: str | None
              ) -> None:
    deemed = (in_effect(c.doc) if type != "SUPERSEDES" and how != ONE_OF_SEVERAL
              and deemed_in_force(c.doc) is not None else None)
    edge = make_edge(type, c.doc.doc_id, node, effective=on, observed=c.doc.version_date,
                     provenance="explicit", evidence=Evidence(c.doc.doc_id, c.quote, c.anchor, how),
                     extractor=f"{c.type.lower()}_text", deemed_until=deemed)
    if edge.edge_id not in out.edges:  # else it is named by its number too, or in an older clause
        out.add(edge)


def _end_subjects(nodes: Nodes, listed: set[str], out: _Out) -> None:
    """The end of each rule that a language model has read a clause on its subject to mean, and a
    report of each such reading that no longer stands (inforce.graph.subjects). ``listed``: the rules
    on RBI's lists of withdrawn circulars."""
    for x in ends(nodes.docs, nodes.stubs, listed):
        doc = nodes.docs[x.line.said_in]
        out.add(make_edge(
            "REPEALS", doc.doc_id, x.line.rule, effective=in_effect(doc), observed=doc.version_date, audience=x.audience,
            provenance="explicit", evidence=Evidence(doc.doc_id, x.clause.quote, matched_by=BY_SUBJECT),
            extractor="repeals_subject"))
    out.unresolved += [{"kind": "repeals_subject", "doc_id": x.said_in, "para_id": x.rule, "text": x.clue}
                       for x in lost(nodes.docs, nodes.stubs, listed)]


def _end_parts(docs: list[Doc], known: Texts, nodes: Nodes, out: _Out) -> None:
    """An AMENDS edge to each document of which a row of a repeal list ends only a part: to the one
    that the row names by its number, else by its link."""
    for doc in docs:
        for rl in repeal_lists(doc):
            for row in () if rl.conditional or rl.amended else rl.items:
                if rl.scope(row) is None:
                    continue
                named = {nodes.by_ref.get(canonical_ref(ref)) for _, _, ref in row_refs(row)} - {None}
                named = (named or {known.page(ln.target) for ln in row.links}) - {None, doc.doc_id}
                if len(named) == 1:
                    node = str(named.pop())
                    how = MATCHED_BY if nodes.matched(node) else None
                    out.add(make_edge(
                        "AMENDS", doc.doc_id, node, effective=in_effect(doc), observed=doc.version_date,
                        provenance="explicit", evidence=Evidence(doc.doc_id, row.text, rl.intro.para_id, how),
                        extractor=ENDS_PART))


def _follow_editions(known: Texts, lists: dict[str, ListSnapshot], ids: dict[str, list[str]],
                     out: _Out) -> None:
    """A NEW_EDITION_OF edge from each edition of a yearly text to the one before it
    (inforce.graph.editions). The evidence is the title that the newer one bears."""
    for new, old in next_editions(known):
        doc = known.docs.get(new.node)
        if doc is not None:
            where, quote, seen = doc.doc_id, titled_as(doc, old), doc.version_date
            if quote is None:
                out.unresolved.append({
                    "kind": "edition", "doc_id": doc.doc_id, "para_id": old.node, "text": doc.title,
                    "reason": "nothing at the top of the page shows the title that they share"})
                continue
        else:
            stub = known.stubs[new.node]
            lst = lists[f"rbi:list:{stub.source}"]
            title = next(t for t, i in zip(lst.row_titles, ids[stub.source], strict=True)
                         if i == new.node)
            where, quote, seen = lst.list_id, f"{lst.heading}{SEP}{title}", lst.first_seen
            assert seen is not None  # _withdrawn asks for it
        out.add(make_edge("NEW_EDITION_OF", new.node, old.node, effective=new.day, observed=seen,
                          provenance="explicit", evidence=Evidence(where, quote, matched_by=BY_TITLE),
                          extractor="edition"))


def _date_added_rows(docs: list[Doc], out: _Out) -> None:
    """Date the repeals an amendment added to an updated page. The page lists the circular
    with those of its first version (nt:12300, in effect from 2022-07-01), and a held
    amendment dated on the page's ``version_date`` repeals it too (nt:12620, 2024-03-07): the
    repeal then holds from the amendment's date."""
    repealed: dict[str, set[str]] = {}
    for e in out.edges.values():
        if e.type == "REPEALS":
            repealed.setdefault(e.src, set()).add(e.dst)
    for doc in docs:
        amendments = amendments_of(doc, docs) if doc.doc_id in repealed else []
        for e in list(out.edges.values()) if amendments else ():
            if e.type == "REPEALS" and e.src == doc.doc_id:
                added = [in_effect(a) for a in amendments
                         if e.dst in repealed.get(a.doc_id, ())]
                if added:
                    out.edges[e.edge_id] = dataclasses.replace(e, effective=min(added))


# ------------------------------------------------------------------ entry points


def extract(snap, rows: list[ListingRow],
            decided: dict[str, list[str]] | None = None) -> Extraction:
    """All explicit and withdrawn edges of ``snap``, verified (see the module docstring).

    ``rows`` are the parsed rows of the lists in ``snap.lists`` (withdrawn lists and the
    Master Directions listing), in each list's order; rows of other listings are ignored.
    ``snap.stubs`` is replaced by the stubs made here, and each list in ``snap.lists``
    becomes its evidence form: ``stub_ids`` filled, ``rows`` emptied. ``decided`` is what a
    person read some amendments to amend (inforce.graph.amendment_list).
    """
    docs = list(snap.docs)  # in any order: nothing below may depend on it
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

    # 2. what every citation names, whatever order the documents come in
    mentions = Mentions(docs)
    for doc in docs:
        _DocPass(doc, mentions, _Out()).run()
    if "md" in grouped:
        _listing_supersedes(lists["rbi:list:md"], grouped["md"], mentions, _Out())
    nodes.settle(mentions.found)

    # held documents
    out.known = Directions(nodes.docs, dict(nodes.stubs), listed_titles(
        (n, t) for n, t in zip(ids.get("md", ()), lists["rbi:list:md"].row_titles, strict=True))
        if "md" in grouped else [])
    out.decided = dict(decided or {})
    for doc in docs:
        _DocPass(doc, nodes, out).run()
    known = Texts(nodes.docs, nodes.stubs.values())
    _end_texts(known, out)
    _end_subjects(nodes, {i for s in WITHDRAWN_SOURCES for i in ids.get(s, ())}, out)
    _end_parts(docs, known, nodes, out)
    _amend_new_text(out)
    _log_endnotes(docs, out)
    _date_added_rows(docs, out)
    out.unresolved += [{"kind": "begins_later", "doc_id": doc_id, "para_id": para, "text": text}
                       for doc_id, para, text in unread_clauses(docs, stubs=nodes.stubs.values())]

    # 3. list edges
    quote, stated = notice_sentence(nodes.docs.get(WITHDRAWAL_NOTICE))
    notice: dict[str, object] = {
        "quote": quote, "rows": 0, "same_page": 0, "same_entry": 0, "nodes": set(),
        "in_part": named_in_part(
            ((f"rbi:list:{source}", node, row.date, row.ref) for source, srows in grouped.items()
             for node, row in zip(ids[source], srows, strict=True)), nodes.docs)}
    for source, srows in grouped.items():
        lst = lists[f"rbi:list:{source}"]
        if source == "md":
            _listing_supersedes(lst, srows, nodes, out)
        else:
            _withdrawn(lst, srows, ids[source], nodes, out, notice)
    _follow_editions(known, lists, ids, out)

    # 4. pages we fetched and could not read
    for page in snap.unread:
        nodes.unread(page)

    # 5. cited pages that RBI lists as current
    for row in grouped.get("md", ()):
        if row.page_id and not row.superseded:
            nodes.mark_listed(f"rbi:md:{row.page_id}", row.date, lists["rbi:list:md"].first_seen)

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
        unresolved=sorted(out.unresolved, key=lambda u: u["doc_id"]),
        notice={
            "notice": WITHDRAWAL_NOTICE,
            "cutoff": WITHDRAWAL_DATE.isoformat(),
            "rows": n_rows,
            "same_page": notice["same_page"],
            "same_entry": notice["same_entry"],
            "nodes": len(notice["nodes"]),  # type: ignore[arg-type]
            "in_part": sorted(notice["in_part"]),  # type: ignore[call-overload]
            "stated": stated,
            "difference": n_rows - stated if stated is not None else None,
        },
        merged_rows=nodes.merged_rows,
        duplicate_edges=out.duplicates,
        conflicts={"effective": out.effective_conflicts, **nodes.conflicts},
        amendments=sorted(out.amendments, key=lambda a: (a["issued"], a["doc_id"])),
        endnotes=out.endnotes,
    )


def _evidence_form(lst: ListSnapshot, rows: list[ListingRow], ids: list[str]) -> ListSnapshot:
    """``lst`` as evidence: the node, date, number and "[superseded by]" page of each row kept, the
    parsed rows dropped (each lives on as its stub)."""
    newer = [f"rbi:md:{r.superseded_by}" if r.superseded and r.superseded_by else None
             for r in rows]
    return dataclasses.replace(
        lst, rows=[], stub_ids=ids, row_dates=[r.date for r in rows], row_refs=[r.ref for r in rows],
        superseded_by=newer if any(newer) else [],
    )


def extract_explicit(snap, rows: list[ListingRow]) -> list[Edge]:
    """Only the edges: ``extract(snap, rows).edges``."""
    return extract(snap, rows).edges
