"""The in-force calculator: a node's status on a date, and what replaced it.

``Graph(snap)`` reads the held documents, the stubs and the edges of a snapshot. Every date
is an argument; nothing here reads today's date.

**Nodes.** A node is a held document, one of its paragraphs, or a stub. ``resolve`` maps any
id that names one to its canonical id, by table lookup only (ref-stub ids contain "/", so a
"/" does not mark a paragraph):

- a held document's id is itself, and wins over a stub with the same id (a Direction can be a
  held page and a row of a withdrawn list at once);
- a stub resolves to a held document that is one of its aliases or carries its ref (the
  stub was made by a build that did not hold the page); otherwise to itself;
- an alias resolves as its stub does (``rbi:md:11959`` names the PSL 2020 ref stub);
- ``rbi:ref:<canonical ref>`` resolves to a held document carrying that ref.

Refs join nodes only when ``find_refs`` recognises them, which needs a year. A ref line with
none, such as "A.P. (DIR Series) Circular No. 31", joins nothing: that number comes back
every year, and the withdrawn lists hold thousands of such lines.

**One page, two ids.** RBI numbers notifications and Master Directions in one series, so
``rbi:md:N`` and ``rbi:nt:N`` are one page. If both are nodes and their titles agree, both
ids stay but they share one start and every edge into either, so their statuses are equal on
every date. ``page_pairs`` lists such pairs, and any with unlike titles, which are not joined.

**Which edges count.** An edge into the node *qualifies* if it is verified, its review is not
"rejected", and, if it is inferred, its review is "confirmed". A verified inferred edge that
is neither confirmed nor rejected is only listed in ``possible``: it never changes a status.
REPEALS sets "repealed", WITHDRAWN_BY "withdrawn", SUPERSEDES and CONSOLIDATES "superseded",
MAY_REPEAL and NEW_EDITION_OF "unknown", and RESCINDS_FOR "repealed" for its audience only. An
edge with an audience counts only when the query names that audience; with no audience asked, an
audience edge in force by then adds a note ("rescinded for nbfc") instead. AMENDS never changes a
document's status.

**An edge's date** is its ``effective`` date. A list edge may have none (the withdrawn lists
give no dates): then its date is ``observed``, when the list was first seen to carry it, and
the note "<withdrawal> date not stated; on RBI's list by <observed>" says so, naming the
edge's kind. A CONSOLIDATES date is the earliest the consolidation can hold, which is the
consolidated circular's own date when that is later than the consolidating Direction's.

**status_on(node, on, audience)**, in order:

1. ``on`` before the node's start (a document's effective date, else its issue date; a
   stub's date, unless that is an updated version's; or the first day that inforce.graph.later has
   for it): ``not_yet_effective``; else, if RBI's
   documents give the node's number two dates, it may be two circulars: ``unknown``;
2. else the earliest qualifying edge dated on or before ``on`` decides; on the same date
   REPEALS (and RESCINDS_FOR) outranks WITHDRAWN_BY, which outranks SUPERSEDES,
   CONSOLIDATES and AMENDS; then the lower edge id;
3. else, if a qualifying edge with no date was first seen after ``on``, the node may already
   have gone, and if a MAY_REPEAL edge is dated on or before ``on``, it is repealed for some
   only or not yet for all, or, if its ``matched_by`` is "one of several", RBI ended a text
   that this node holds and others hold too: ``unknown``. So it is if a NEW_EDITION_OF edge is
   dated on or before ``on``: a later edition of the same yearly text is out, and RBI does not
   say when this one stopped applying. The edge with no date asks nothing before the first July 1
   after the node's issue (``asked_from``), when RBI collected its circulars anew. And it asks nothing
   if RBI itself dates the end: a REPEALS or SUPERSEDES edge that names the node by its title or its
   notification number, or by its subject as a language model read it, dated after ``on`` and no later
   than the day on which the list was first seen;
4. else ``unknown`` if nothing shows that the node was in force on ``on``:
   - it is known only from a citation (a link, ref or unread page stub that RBI's listing of
     current Directions does not show), and no edge has a ``deemed_until`` after ``on``. A
     later repeal alone does not show it: something else may have ended the circular first.
     ``deemed_until`` is the date until which the repealing document itself says that what it
     repeals was in force;
   - or its start is not known, and ``on`` is before the first day RBI is known to have shown
     it (the date of an updated version on a withdrawn list, or the day the listing of
     current Directions was first seen);
5. else ``in_force``. If only RBI's great notice is known to have ended the node, on a later day, and
   ``on`` is not before the day that inforce.graph.late_end gives, a note says that it may not have
   applied any more: "RBI withdrew it only from <day>, with thousands of others, ...". RBI had not
   withdrawn it yet, so the status stays.

**Of a stub** only the day of its issue is known, unless another document says when it began. So
soon after it the rule may not have begun, and the status does not say so: ``may_begin_later`` does.

A paragraph that would be in force or unknown is ``not_yet_effective`` on a date before the one
the page's own endnotes, or a later document that the paragraph names, give its wording
(inforce.graph.endnotes, ``page_dates``): it was added or changed later.

A paragraph has its document's start and edges, plus the AMENDS edges that target it. An
AMENDS edge dated on or before the held version's date (``clauses.wording_date``) is already in
the held wording, so it is ignored. So is one whose document was itself withdrawn, repealed or
superseded before that date: it never took effect. Any other counts from its date, by what
``paragraph_changes`` says of this very paragraph, a sub-paragraph included: deleted or replaced
text is superseded, and text changed in part keeps the status it has, with a note. If every edge that did so by ``on`` is an amendment that has itself ended by then, nothing
says whether the paragraph came back, and it is ``unknown``. When the document went first, the
paragraph goes with it.

**The wording note.** When the held text was changed after ``on`` (and the node was in force at some
point), the note "wording as updated on <day>; we don't have the text that applied on <on>; it may
differ" says that the text shown is not the text of that day. The day is the version's date, or
the latest that an endnote, a "dated ..." in the text or a named later document shows: RBI may
update a page without saying so at its top. A text that has not changed since its issue is that of
an earlier day too, on which the rule applied already.

**StatusResult.** ``since`` is the date the status holds from: the deciding edge's date, the
start for ``in_force`` (None for a stub with no date), and None for ``not_yet_effective`` and
``unknown``. ``by`` is the deciding edge, or for ``unknown`` the undated, MAY_REPEAL and
NEW_EDITION_OF edges that make it unknown (none in steps 1 and 4). ``pending`` lists the
qualifying edges dated after ``on``, earliest first, without those that only open a question ("one
of several", and a later edition): they are not known to end this node on any day.
``possible`` lists the unconfirmed inferred edges. All three hold edge ids.

**successors(node, on)** are the documents that replaced the node: the sources of its
qualifying SUPERSEDES, CONSOLIDATES and REPEALS edges (for a paragraph, also of the AMENDS
edges that superseded it or changed a part of it) that are dated on or before ``on`` and whose source document is in
force on ``on``. A paragraph source stands for its document. An audience edge replaces
nothing for everyone, so it is left out. A number with two dates has no successors.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
from functools import cached_property
from typing import Any, Literal

from inforce.graph.amend_clauses import Effect, annex_named, only_adds, paragraphs_named
from inforce.graph.amendments import (
    AMENDMENT_LIST,
    UNSETTLED_LIST,
    date_in_doubt,
    not_held,
    not_noted,
)
from inforce.graph.changes import ParagraphChange, holds_annex, paragraph_changes
from inforce.graph.clauses import consolidated_lists, in_effect, row_refs, same_title, wording_date
from inforce.graph.endnotes import page_dates
from inforce.graph.late_end import next_july, question_from
from inforce.graph.later import (
    Early,
    First,
    Later,
    Wait,
    early_starts,
    first_days,
    later_days,
    longest_wait,
    years_after,
)
from inforce.graph.repeal_lists import ENDS_PART, ended_part, only_or_part, repeal_lists
from inforce.graph.stubs import CITED
from inforce.graph.subjects import BY_SUBJECT
from inforce.graph.texts import BY_NUMBER, BY_TITLE, ONE_OF_SEVERAL, Texts
from inforce.graph.withdrawal import Row, listed_as, named_in_part, rows_of
from inforce.models import Doc, Edge, Stub
from inforce.refs import canonical_ref, find_refs
from inforce.store import Snapshot

Status = Literal["in_force", "not_yet_effective", "superseded", "repealed", "withdrawn", "unknown"]

_STATUS_OF: dict[str, Status] = {
    "REPEALS": "repealed",
    "RESCINDS_FOR": "repealed",
    "WITHDRAWN_BY": "withdrawn",
    "SUPERSEDES": "superseded",
    "CONSOLIDATES": "superseded",
    "MAY_REPEAL": "unknown",
    "NEW_EDITION_OF": "unknown",
}
# Same-day order: the strongest change decides.
_RANK: dict[str, int] = {"repealed": 0, "withdrawn": 1, "superseded": 2}
# The kind of change, for the note on an undated edge and on an audience edge.
_NOUN = {
    "REPEALS": "repeal", "RESCINDS_FOR": "rescission", "WITHDRAWN_BY": "withdrawal",
    "SUPERSEDES": "supersession", "CONSOLIDATES": "consolidation", "AMENDS": "amendment",
    "MAY_REPEAL": "repeal", "NEW_EDITION_OF": "new edition",
}
_VERB = {
    "REPEALS": "repealed", "RESCINDS_FOR": "rescinded", "WITHDRAWN_BY": "withdrawn",
    "SUPERSEDES": "superseded", "CONSOLIDATES": "superseded", "AMENDS": "amended",
    "MAY_REPEAL": "repealed with an exception", "NEW_EDITION_OF": "followed by a new edition",
}
_REPLACING = ("SUPERSEDES", "CONSOLIDATES", "REPEALS")
_REF = "rbi:ref:"
_ENDED_NOTE = ("the amendment that ended it was withdrawn or replaced from {}; what applies since "
               "is not known")
_LATER_NOTE = ("added or changed later: by the page's endnotes or a document it names, not in "
               "force before {}")
_WORDING_NOTE = ("wording as updated on {}; we don't have the text that applied on {}; it may "
                 "differ")
_PART_NOTE = "changed in part by {} from {}; the rest may still hold"
_DOUBT_NOTE = "a repeal is stated in part, with an exception or from a later date; read the passage"
_SEVERAL_NOTE = ("a repeal names a text that several documents hold, this one among them; it is not "
                 "known if this one still applies")
_EDITION_NOTE = "a later edition exists: {}; RBI does not say when this one stopped applying"
_LATE_END_NOTE = ("RBI withdrew it only from {}, with thousands of others, and says that some of them had "
                  "become obsolete before; it may not have applied any more on this date")
_CITED_NOTE = "known only from a citation; RBI's page or list entry for it is not held"
_START_NOTE = "its start is not known"
_TWO_DATES_NOTE = "RBI's documents give this number two dates; it may be two circulars"


@dataclass(frozen=True)
class StatusResult:
    """A node's status on a date (see the module docstring)."""

    status: Status
    since: date | None
    by: list[str]
    pending: list[str]
    possible: list[str]
    notes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "since": self.since.isoformat() if self.since is not None else None,
            "by": list(self.by),
            "pending": list(self.pending),
            "possible": list(self.possible),
            "notes": list(self.notes),
        }


def qualifies(e: Edge) -> bool:
    """True if ``e`` may change a status: verified, not rejected, and confirmed if inferred."""
    if not e.verified or e.review == "rejected":
        return False
    return e.provenance != "inferred" or e.review == "confirmed"


def _counts(e: Edge) -> bool:
    """True if the edge counts for everyone."""
    return qualifies(e) and e.audience is None


def is_possible(e: Edge) -> bool:
    """True if ``e`` is a verified inferred edge still awaiting the owner's review."""
    return e.verified and e.provenance == "inferred" and e.review not in ("confirmed", "rejected")


def only_asks(e: Edge) -> bool:
    """True if ``e`` opens a question on its day, and nothing says that it ends this very node."""
    return e.type == "NEW_EDITION_OF" or _of_several(e)


def _of_several(e: Edge) -> bool:
    return e.type == "MAY_REPEAL" and e.evidence.matched_by == ONE_OF_SEVERAL


def _dates(end: Edge, row: Edge) -> bool:
    """True if ``end`` says when the node ended that ``row``, a list's, gives without a day: it
    names this very text, and the list came no earlier. A repeal by a circular's number does not
    say it: those stand in long lists, which may name what had gone before."""
    return (end.type in ("REPEALS", "SUPERSEDES") and end.effective is not None
            and end.evidence.matched_by in (BY_TITLE, BY_NUMBER, BY_SUBJECT)
            and end.effective <= row.observed)


def _undated(edges: list[Edge]) -> list[Edge]:
    """Those of ``edges``, all into one node, that say it ended, give no day, and leave that open."""
    return [e for e in edges if e.effective is None and not any(_dates(x, e) for x in edges)]


def edge_date(e: Edge) -> date:
    """``effective``, or for an edge with no stated date, ``observed``."""
    return e.effective if e.effective is not None else e.observed


def ref_keys(line: str) -> list[str]:
    """The canonical refs ``find_refs`` recognises in ``line``; a line with none gives none."""
    return [canonical_ref(r) for r in find_refs(line)]


def _undated_note(e: Edge) -> str:
    return f"{_NOUN[e.type]} date not stated; on RBI's list by {e.observed.isoformat()}"


def page_pairs(graph: Graph) -> list[dict[str, Any]]:
    """Each RBI page that is two nodes, ``rbi:md:N`` and ``rbi:nt:N``: whether they are joined,
    and the first date their statuses differ (None for a joined pair, by construction; the
    check is made all the same)."""
    out = []
    for md, nt in graph.numbered_twice():
        days = {d for n in (md, nt) for d in
                (*graph._start(n), *(x for e, _ in graph._edges(n)
                                     for x in (edge_date(e), e.deemed_until))) if d is not None}
        points = sorted({p for d in days for p in (d - timedelta(1), d)} | {date.max})
        bad = next((p for p in points
                    if graph.status_on(md, p).status != graph.status_on(nt, p).status), None)
        out.append({"md": md, "nt": nt, "joined": graph._twin.get(md) == nt,
                    "disagree_on": bad.isoformat() if bad else None})
    return out


@dataclass(frozen=True)
class DocumentAmendment:
    """``by`` amends the document from ``effective``, and we cannot say what that does to the
    text shown. ``why``:

    - ``paragraphs``: the held wording does not have the change yet, and we could not tell which
      paragraphs it changes: any may be one of them. ``names``: what its clause names, if the
      document's text is not held;
    - ``date``: the page does not plainly say when it takes effect, so the held wording may or may
      not have the change, and nothing it changes is shown as gone;
    - ``wording``: it took effect by the date of the held wording, whose endnotes name other
      amendments and not this one;
    - ``annex``: it changes ``names``, an annex that is not on the page we hold;
    - ``page``: RBI lists it as an amendment of this document, and its page is not held. There is
      no edge, and ``effective`` is the date in the list;
    - ``target``: this may be the document it amends, and that is left for a person to settle.
      There is no edge.

    ``in_effect`` is False while that is still to come on the date asked about."""

    by: str
    effective: date
    in_effect: bool
    edge_id: str | None
    ended: date | None = None  # by the date asked about, when ``by`` was withdrawn or replaced
    why: Literal["paragraphs", "date", "wording", "annex", "page", "target"] = "paragraphs"
    names: str | None = None

    @property
    def note(self) -> str:
        verb = "amended" if self.in_effect else "upcoming: to be amended"
        text = f"{verb} by {self.by} from {self.effective.isoformat()}; "
        if self.why == "annex":
            text = (f"{self.by} changes {self.names} from {self.effective.isoformat()}; "
                    f"{self.names} is not held here")
        elif self.why == "page":
            text = (f"{self.by} of {self.effective.isoformat()} amends this document, and its page "
                    "is not held; what it changes, and from when, is not known")
        elif self.why == "target":
            text = (f"{self.by} may amend this document from {self.effective.isoformat()}; what it "
                    "amends is not settled")
        elif self.why == "wording":
            text = (f"{self.by} amends this document from {self.effective.isoformat()}, and no "
                    "endnote of it says so; the wording held may not have the change")
        elif self.why == "date":
            text = (f"amended by {self.by}; its date of effect is not certain "
                    f"({self.effective.isoformat()} or later), so the wording held may not have "
                    "the change")
        elif self.names is not None:
            text += f"it names {self.names}, and that text is not held"
        else:
            text += "paragraphs not identified"
        return text if self.ended is None else (
            f"{text}; {self.by} was withdrawn or replaced from {self.ended.isoformat()}, and what "
            "applies since is not known")

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "effective": self.effective.isoformat(), "note": self.note,
                "ended": self.ended.isoformat() if self.ended is not None else None}


class Graph:
    """Statuses and successors over one snapshot's documents, stubs and edges."""

    def __init__(self, snap: Snapshot, effects: dict[str, dict[str, Effect]] | None = None
                 ) -> None:
        """``effects`` is for a snapshot without its texts: what each AMENDS edge of a held
        paragraph does to it and to those that belong to it (inforce.graph.changes), by edge id."""
        self.effects = effects
        self.docs: dict[str, Doc] = {d.doc_id: d for d in snap.docs}
        self._para_doc: dict[str, str] = {
            p.para_id: d.doc_id for d in snap.docs for p in d.paragraphs
        }
        self._by_ref: dict[str, str] = {}
        for d in sorted(snap.docs, key=lambda d: d.doc_id):
            for key in (k for line in d.refs for k in ref_keys(line)):
                self._by_ref.setdefault(key, d.doc_id)
        stubs = sorted(snap.stubs, key=lambda s: s.doc_id)
        self.stubs: dict[str, Stub] = {s.doc_id: s for s in stubs if s.doc_id not in self.docs}
        self._stub_to: dict[str, str] = {s.doc_id: self._stub_target(s) for s in stubs}
        self._alias: dict[str, str] = {}
        for s in stubs:
            for a in s.aliases:
                self._alias.setdefault(a, s.doc_id)

        ids = [e.edge_id for e in snap.edges]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate edge ids")
        self._lists = list(snap.lists)
        self._unsettled_list = [x for x in snap.lists if x.list_id == UNSETTLED_LIST]
        self._amendment_list = [x for x in snap.lists if x.list_id == AMENDMENT_LIST]
        self._by_id: dict[str, Edge] = {e.edge_id: e for e in snap.edges}
        self._twin: dict[str, str] = {}
        for md, nt in self.numbered_twice():
            if self.same_page(md, nt):
                self._twin[md], self._twin[nt] = nt, md
        self._into: dict[str, list[Edge]] = {}
        self._refers: dict[str, list[Edge]] = {}
        for e in sorted(snap.edges, key=lambda e: e.edge_id):
            dst = self.resolve(e.dst)
            if dst is None:
                continue
            if e.type == "REFERS_TO" and qualifies(e):
                self._refers.setdefault(self.resolve(e.src) or e.src, []).append(e)
            twin = self._twin.get(dst)
            if twin is not None and self.resolve(e.src) == twin:
                continue  # a page does not replace itself
            self._into.setdefault(dst, []).append(e)
            if twin is not None:
                self._into.setdefault(twin, []).append(e)

    # ---- nodes

    def title(self, doc_id: str) -> str:
        """The title of a node that is a document."""
        return (self.docs.get(doc_id) or self.stubs[doc_id]).title

    def same_page(self, md: str, nt: str) -> bool:
        """True if the titles of two nodes with one page number agree."""
        return same_title(self.title(md), self.title(nt))

    def wording_date(self, doc_id: str) -> date:
        """The date up to which the held wording of ``doc_id`` has its amendments."""
        return wording_date(self.docs[doc_id])

    def only_adds(self, e: Edge) -> bool:
        """True if the amendment ``e`` leaves every paragraph held as it is."""
        return only_adds(e.evidence.quote)

    def part_ended(self, e: Edge) -> str | None:
        """What the amendment ``e`` ends, if it is a row that repeals a part of a document."""
        return ended_part(e.evidence.quote) if e.extractor == ENDS_PART else None

    def maybe_in_part(self, e: Edge) -> bool:
        """True if ``e`` leaves a rule open only because RBI's list is one of circulars "or part thereof": it has no
        exception and no later day, and doesn't say which of them end in part."""
        return e.type == "MAY_REPEAL" and (e.src, e.evidence.anchor) in self._or_part

    @cached_property
    def _or_part(self) -> set[tuple[str, str | None]]:
        """The lists of circulars "or part thereof" that a document repeals: it, and the paragraph that does so."""
        held = {e.src: self.docs[e.src] for e in self._by_id.values() if e.type == "MAY_REPEAL" and e.src in self.docs}
        return {(i, x.intro.para_id) for i, doc in held.items() for x in repeal_lists(doc)
                if only_or_part(x.sentence, in_effect(doc))}

    @cached_property
    def partly_taken_in(self) -> dict[str, list[str]]:
        """By rule, the held documents that say they took in a part of it: "List of Circulars partially
        consolidated". The rest still holds, so this is no link that ends it."""
        out: dict[str, set[str]] = {}
        for i, doc in self.docs.items():
            for _, rows in consolidated_lists(doc, partly=True):
                for ref in (r for p in rows for _, _, r in row_refs(p)):
                    node = self.resolve(_REF + canonical_ref(ref))
                    if node is not None and node != i:
                        out.setdefault(node, set()).add(i)
        return {node: sorted(by) for node, by in out.items()}

    def numbered_twice(self) -> list[tuple[str, str]]:
        """The distinct nodes that ``rbi:md:N`` and ``rbi:nt:N`` name, for each such N."""
        out = []
        for i in sorted({*self.docs, *self._stub_to, *self._alias}):
            if i.startswith("rbi:md:"):
                md, nt = self.resolve(i), self.resolve("rbi:nt:" + i.removeprefix("rbi:md:"))
                if nt is not None and md != nt:
                    out.append((md, nt))
        return out

    def _stub_target(self, s: Stub) -> str:
        if s.doc_id in self.docs:
            return s.doc_id
        for a in s.aliases:
            if a in self.docs:
                return a
        keys = ref_keys(s.ref) if s.ref else []
        named = [x.removeprefix(_REF) for x in (s.doc_id, *s.aliases) if x.startswith(_REF)]
        keys += [k for k in named if k in ref_keys(k)]
        for key in keys:
            if key in self._by_ref:
                return self._by_ref[key]
        return s.doc_id

    def resolve(self, node_id: str) -> str | None:
        """The canonical id of the node ``node_id`` names, or None if it names none."""
        if node_id in self.docs or node_id in self._para_doc:
            return node_id
        if node_id in self._stub_to:
            return self._stub_to[node_id]
        if node_id in self._alias:
            return self._stub_to[self._alias[node_id]]
        if node_id.startswith(_REF):
            return self._by_ref.get(node_id.removeprefix(_REF))
        return None

    def doc_of(self, node_id: str) -> str:
        """The document node of ``node_id``: a paragraph's document, else the node itself."""
        nid = self._node(node_id)
        return self._para_doc.get(nid, nid)

    def _node(self, node_id: str) -> str:
        nid = self.resolve(node_id)
        if nid is None:
            raise KeyError(f"{node_id} names no held document, paragraph or stub")
        return nid

    def _ids(self, doc_id: str) -> list[str]:
        return [i for i in (doc_id, self._twin.get(doc_id)) if i is not None]

    @cached_property
    def firsts(self) -> dict[str, First]:
        """See inforce.graph.later: by document, a first day that it takes a reader to find."""
        return first_days(self.docs.values(), stubs=self.stubs.values())

    @cached_property
    def later(self) -> dict[str, list[Later]]:
        """See inforce.graph.later: by document, whom or what it reaches only after it began."""
        return later_days(self.docs.values(), stubs=self.stubs.values())

    @cached_property
    def early(self) -> dict[str, Early]:
        """See inforce.graph.later: by held document, that a firm may begin with it before its first day."""
        return early_starts(self.docs.values())

    def _listed(self) -> list[Row]:
        return [(source, self.resolve(node) or node, day, ref) for source, node, day, ref in rows_of(self._lists)]

    @cached_property
    def withdrawn_part(self) -> dict[str, list[str]]:
        """See inforce.graph.withdrawal, ``named_in_part``: by held document, what RBI's great notice withdrew of
        it, by its numbers, if that was only a part."""
        return named_in_part(self._listed(), self.docs)

    @cached_property
    def listed_as(self) -> dict[tuple[str, str], list[str]]:
        """See inforce.graph.withdrawal: by the source of a withdrawal and its document, the numbers by which RBI's
        list has it, if it has none of the document's own."""
        return listed_as(self._listed(), self._numbers)

    def _numbers(self, node: str) -> list[str]:
        """The numbers by which a node is known here: those of its page, or that of its row and others with a year."""
        if node in self.docs:
            return self.docs[node].refs
        stub = self.stubs.get(node)
        if stub is None or not stub.ref:
            return []
        return [stub.ref, *(key for a in stub.aliases if a.startswith(_REF) for key in ref_keys(a.removeprefix(_REF)))]

    @cached_property
    def wait(self) -> Wait:
        """See inforce.graph.later: how long after their issue the held rules began."""
        return longest_wait(self.docs.values())

    def _start(self, doc_id: str) -> tuple[date | None, date | None]:
        """When ``doc_id`` starts, and, if that is not known, the first day RBI is known to
        have shown it: the date of an updated version, or the listing of current Directions."""
        ids = self._ids(doc_id)
        read = {i: self.firsts[i].day for i in ids if i in self.firsts}
        held = [self.docs[i] for i in ids if i in self.docs]
        if held:
            return min(read.get(d.doc_id) or d.effective or d.issued for d in held), None
        days = [day for day in read.values() if day is not None]
        return (min(days), None) if days else self._issued(ids)

    def _issued(self, ids: list[str]) -> tuple[date | None, date | None]:
        """The day of issue of a stub with the ``ids``, and, if that is not known, the first day RBI
        is known to have shown it."""
        stubs = [self.stubs[i] for i in ids]
        start = min((s.date for s in stubs if s.date and not s.updated), default=None)
        updated = [s.date for s in stubs if s.date and s.updated]
        if start is not None and all(start <= d for d in updated):
            return start, None
        return None, min((*updated, *(s.listed_on for s in stubs if s.listed_on)), default=None)

    def issue_day(self, doc_id: str) -> date | None:
        """The day of a document's issue. Of a row that gives only that of an update, that one."""
        ids = self._ids(doc_id)
        held = [self.docs[i].issued for i in ids if i in self.docs]
        if held:
            return min(held)
        issued, shown = self._issued(ids)
        return issued or shown

    def may_begin_later(self, doc_id: str, on: date) -> bool:
        """True if ``on`` is not before the day of issue of ``doc_id``, nothing here says when it
        began, and that is still open: a held rule took as long to begin (inforce.graph.later)."""
        ids = self._ids(doc_id)
        held = [i for i in ids if i in self.docs]
        issued = self.issue_day(doc_id) if held else self._issued(ids)[0]
        is_open = (any(i in self.firsts and self.firsts[i].event for i in held) if held
                   else not any(i in self.firsts or i in self.later for i in ids))
        return is_open and issued is not None and issued <= on < years_after(issued, self.wait.years)

    def _two_dates(self, doc_id: str) -> bool:
        return any(i in self.stubs and self.stubs[i].dates_differ for i in self._ids(doc_id))

    def _cited_only(self, doc_id: str) -> bool:
        """True if neither a held page nor a list of RBI's names ``doc_id``."""
        return all(i in self.stubs and self.stubs[i].source in CITED
                   and self.stubs[i].listed_on is None for i in self._ids(doc_id))

    def _edges(self, nid: str) -> list[tuple[Edge, Status]]:
        """The edges that can set the status of node ``nid``, each with the status it sets:
        the document's status edges, and for a paragraph also those that target it, AMENDS
        included unless the held wording already has the change."""
        doc_id = self._para_doc.get(nid, nid)
        out = [(e, _STATUS_OF[e.type]) for e in self._into.get(doc_id, ())
               if e.type in _STATUS_OF]
        if nid != doc_id:
            out += [(e, _STATUS_OF[e.type]) for e in self._into.get(nid, ())
                    if e.type in _STATUS_OF]
            out += [(e, "superseded") for e in self._amending(nid) if not _counts(e)]
            out += [(self._by_id[c.edge_id], "superseded")
                    for c in self.paragraph_changes.get(nid, ()) if c.effect != "amended"]
        return out

    def known_ends(self, doc_id: str) -> list[Edge]:
        """The edges that say when a document ended, for everyone. One that asks whether it did, or that
        nothing confirms, is none."""
        return [e for e, st in self._edges(doc_id) if st != "unknown" and _counts(e)]

    def next_turn(self, doc_id: str, after: date) -> date:
        """The next day on which an edge ends a document or asks whether it ended, or ``date.max``."""
        counted = [e for e, _ in self._edges(doc_id) if _counts(e)]
        days = [*map(edge_date, counted), *(self.asked_from(doc_id, e) for e in _undated(counted))]
        return min((day for day in days if day > after), default=date.max)

    @cached_property
    def last_amended(self) -> dict[str, date]:
        """By document, the day on which the last amendment of it that is linked was issued: RBI had the
        document in use on that day. A row of a repeal list that ends a part of a document doesn't show
        it. Such lists may name what had ended before."""
        out: dict[str, date] = {}
        for e in self._by_id.values():
            src, dst = self.resolve(e.src), self.resolve(e.dst)
            if e.type != "AMENDS" or not _counts(e) or src is None or dst is None or self.part_ended(e) is not None:
                continue
            day, own = self.issue_day(self.doc_of(src)), self._ids(self.doc_of(dst))
            for i in own if day is not None and self.doc_of(src) not in own else ():
                out[i] = max(day, out.get(i, day))
        return out

    def in_use(self, doc_id: str) -> date | None:
        """The last day on which RBI is known to have had a document in use, as it issued it or amended it."""
        days = [day for day in (self.issue_day(doc_id), self.last_amended.get(doc_id)) if day is not None]
        return max(days, default=None)

    def asked_from(self, doc_id: str, row: Edge) -> date:
        """The day from which ``row``, which says that a document ended and gives no day, leaves it open
        whether the document still applied: the first July 1 after it was last in use (``in_use``). If the
        row was seen before that July 1, it is the day after its last amendment, and any day if there is
        none, as if the issue is not known."""
        used, amended = self.in_use(doc_id), self.last_amended.get(doc_id)
        if used is not None and (july := next_july(used)) <= row.observed:
            return july
        return amended + timedelta(1) if amended is not None else date.min

    def amended_documents(self) -> dict[str, set[str]]:
        """By document, the others that it amends, by an edge that counts for everyone."""
        out: dict[str, set[str]] = {}
        for e in self._by_id.values():
            src, dst = self.resolve(e.src), self.resolve(e.dst)
            if e.type == "AMENDS" and _counts(e) and src is not None and dst is not None:
                own = self._ids(self.doc_of(src))
                for i in own if self.doc_of(dst) not in own else ():
                    out.setdefault(i, set()).add(self.doc_of(dst))
        return out

    def printed_amendments(self) -> dict[str, set[str]]:
        """By document, the prints that name it in a note on a change (``Texts.noted``): so its text was
        a part of the rules on the day of each."""
        noted = Texts(self.docs, self.stubs.values()).noted()
        return {i: prints for node, prints in noted.items() for i in self._ids(node)}

    def _amending(self, para_id: str) -> list[Edge]:
        """The AMENDS edges that name the paragraph, except those the held wording already has
        and those that never took effect."""
        version = self.wording_date(self._para_doc[para_id])
        return [e for e in self._into.get(para_id, ()) if e.type == "AMENDS"
                and edge_date(e) > version and not self._never_applied(e)]

    def _in_part(self, nid: str) -> list[tuple[Edge, date | None]]:
        """The amendments that change the paragraph in part, each with when it ended."""
        return [(self._by_id[c.edge_id], c.by_ended) for c in self.paragraph_changes.get(nid, ())
                if c.effect == "amended"] if nid in self._para_doc else []

    def _ended(self, node_id: str) -> date | None:
        """When the document of ``node_id`` was withdrawn, repealed or superseded, if ever."""
        if self.resolve(node_id) is None:
            return None
        last = self.bare_status(self.doc_of(node_id), date.max)
        return last.since if last.status in _RANK else None

    def _never_applied(self, amends: Edge) -> bool:
        ended = self._ended(amends.src)
        return ended is not None and ended < edge_date(amends)

    # ---- status

    @cached_property
    def _page_dates(self) -> tuple[dict[str, date], dict[str, date]]:
        return page_dates(self.docs)

    @cached_property
    def added_later(self) -> dict[str, date]:
        """See inforce.graph.endnotes, ``page_dates``: of every held page."""
        return self._page_dates[0]

    @cached_property
    def last_endnote(self) -> dict[str, date]:
        """See inforce.graph.endnotes, ``page_dates``: by held document, the last change that
        its page shows, in a note or in its text."""
        return self._page_dates[1]

    @cached_property
    def question_from(self) -> dict[str, date]:
        """See inforce.graph.late_end: by document, from which day it is open whether it still applied."""
        return question_from(self)

    def added_after(self, para_id: str, on: date) -> date | None:
        """The date of ``para_id``'s wording by what its page shows, if it is after ``on``."""
        day = self.added_later.get(para_id)
        return day if day is not None and on < day else None

    def status_on(self, node_id: str, on: date, audience: str | None = None) -> StatusResult:
        """The status of ``node_id`` on ``on`` (see the module docstring). Raises KeyError
        if the id names no held document, paragraph or stub."""
        return self._status(node_id, on, audience, self.question_from)

    def bare_status(self, node_id: str, on: date) -> StatusResult:
        """``status_on`` without the note on a late end, which is worked out from this."""
        return self._status(node_id, on, None, {})

    def _status(self, node_id: str, on: date, audience: str | None,
                questions: dict[str, date]) -> StatusResult:
        nid = self._node(node_id)
        doc_id = self._para_doc.get(nid, nid)
        start, shown = self._start(doc_id)
        notes: list[str] = []
        applied: list[tuple[Edge, Status]] = []
        possible: list[str] = []
        for e, st in self._edges(nid):
            in_scope = e.audience is None or e.audience == audience
            if is_possible(e):
                if in_scope or audience is None:
                    possible.append(e.edge_id)
                continue
            if not qualifies(e):
                continue
            if not in_scope:
                if audience is None and edge_date(e) <= on:
                    notes.append(f"{_VERB[e.type]} for {e.audience}")
                continue
            applied.append((e, st))

        part = self._in_part(nid)
        pending = [e.edge_id for e in sorted([e for e, _ in applied] + [e for e, _ in part],
                                             key=lambda e: (edge_date(e), e.edge_id))
                   if e.effective is not None and e.effective > on and not only_asks(e)]
        part = [(e, ended) for e, ended in part if edge_date(e) <= on]
        gone = {e.edge_id: ended for e, ended in part if ended is not None and ended <= on}
        by: list[str] = []
        since: date | None = None
        if start is not None and on < start:
            status: Status = "not_yet_effective"
        elif self._two_dates(doc_id):
            status = "unknown"
            notes.append(_TWO_DATES_NOTE)
        else:
            dated = [(edge_date(e), _RANK[st], e.edge_id, e, st) for e, st in applied
                     if edge_date(e) <= on and st != "unknown"]
            doubts = sorted((e for e, st in applied if st == "unknown" and edge_date(e) <= on),
                            key=lambda e: e.edge_id)
            undated = sorted((e for e in _undated([e for e, _ in applied])
                              if self.asked_from(doc_id, e) <= on < e.observed), key=lambda e: e.edge_id)
            if dated:
                since, _, _, first, status = min(dated, key=lambda x: x[:3])
                by = [first.edge_id]
                if first.effective is None:
                    notes.append(_undated_note(first))
                ended = [self._ended(e.src) if e.type == "AMENDS" else None
                         for _, _, _, e, _ in dated]
                known = [d for d in ended if d is not None and d <= on]
                if len(known) == len(dated):
                    status, since = "unknown", None
                    by = sorted(e.edge_id for _, _, _, e, _ in dated)
                    notes.append(_ENDED_NOTE.format(max(known).isoformat()))
            elif gone:
                status, by = "unknown", sorted(gone)
                notes.append(_ENDED_NOTE.format(max(gone.values()).isoformat()))
            elif undated or doubts:
                status = "unknown"
                by = sorted({e.edge_id for e in (*undated, *doubts)})
                notes.extend(_undated_note(e) for e in undated)
                if not all(only_asks(e) for e in doubts):
                    notes.append(_DOUBT_NOTE)
                if any(_of_several(e) for e in doubts):
                    notes.append(_SEVERAL_NOTE)
                notes.extend(_EDITION_NOTE.format(self.doc_of(e.src)) for e in doubts
                             if e.type == "NEW_EDITION_OF")
            else:
                cited = self._cited_only(doc_id)
                deemed = max((e.deemed_until for e, _ in applied
                              if e.deemed_until is not None and on < e.deemed_until),
                             default=None)
                if cited and deemed is None:
                    status = "unknown"
                    notes.append(_CITED_NOTE)
                elif start is None and (shown is None or on < shown):
                    status = "unknown"
                    notes.append(_START_NOTE + (f"; first shown on {shown.isoformat()}"
                                                if shown is not None else ""))
                else:
                    status, since = "in_force", start
                    if cited:
                        notes.append("the document that ends it says it was in force until "
                                     f"{deemed.isoformat()}")

        later = self.added_after(nid, on)
        if later is not None and status in ("in_force", "unknown"):
            status, since, by = "not_yet_effective", None, []
            notes.append(_LATER_NOTE.format(later.isoformat()))

        if status == "in_force" and doc_id in questions and questions[doc_id] <= on:
            notes.append(_LATE_END_NOTE.format(self._ended(doc_id)))
        notes += [_PART_NOTE.format(self.doc_of(e.src), edge_date(e).isoformat())
                  for e, _ in part if status == "in_force"]
        doc = self.docs.get(doc_id)
        if doc is not None and status != "not_yet_effective":
            updated = max(doc.version_date, self.last_endnote.get(doc_id, doc.version_date))
            if on < updated and updated > doc.issued:
                notes.append(_WORDING_NOTE.format(updated.isoformat(), on.isoformat()))
        return StatusResult(status=status, since=since, by=by, pending=pending,
                            possible=sorted(possible), notes=list(dict.fromkeys(notes)))

    # ---- successors

    def successor_edges(self, node_id: str, on: date) -> list[Edge]:
        """The qualifying edges by which ``node_id`` was replaced by ``on``, from sources in
        force on ``on``, ordered by source document, then edge id. Each keeps its own src
        (a paragraph, if the evidence is one), for callers that point at the passage."""
        nid = self._node(node_id)
        if self._two_dates(self._para_doc.get(nid, nid)):
            return []  # which of the two circulars an edge replaced is not known
        out: list[tuple[str, str, Edge]] = []
        for e in dict.fromkeys([e for e, _ in self._edges(nid)]
                               + [e for e, _ in self._in_part(nid)]):
            if e.type not in _REPLACING and e.type != "AMENDS":
                continue
            if not qualifies(e) or e.audience is not None or edge_date(e) > on:
                continue
            src = self.resolve(e.src)
            if src is None:
                continue
            src_doc = self._para_doc.get(src, src)
            if self.status_on(src_doc, on).status == "in_force":
                out.append((src_doc, e.edge_id, e))
        return [e for _, _, e in sorted(out, key=lambda x: x[:2])]

    def successors(self, node_id: str, on: date) -> list[str]:
        """The documents that replaced ``node_id`` by ``on`` and are in force on ``on``."""
        return sorted({self.doc_of(e.src) for e in self.successor_edges(node_id, on)})

    # ---- changes of one paragraph

    def amendments(self) -> list[tuple[str, Edge, date, date | None]]:
        """Every AMENDS edge that counts and names a held paragraph whose wording does not have
        the change yet: the paragraph's id, the edge, its date, and when the amending document
        itself ended, if it did."""
        return [(nid, e, edge_date(e), self._ended(e.src)) for nid in sorted(self._into)
                if nid in self._para_doc for e in self._amending(nid) if _counts(e)]

    @cached_property
    def paragraph_changes(self) -> dict[str, list[ParagraphChange]]:
        """See inforce.graph.changes."""
        return paragraph_changes(self)

    def unread_amendments(self, doc_id: str) -> list[tuple[Edge, date, date | None]]:
        """The amendments of ``doc_id`` that the held wording does not have yet and that do not
        say, in a way we can read, which paragraphs they change; by date, then edge id. Each has
        its date, and when the amending document itself ended, if it did; one that ended before
        its date is left out. Any paragraph may be one of those changed. An amendment that only
        adds text is not in the list. Of a document known only from a list or a link there is
        no wording to compare, so every such amendment of it counts."""
        nid = self._node(doc_id)
        doc = self.docs.get(nid)
        if doc is None and nid not in self.stubs:
            return []  # a paragraph
        out = [(e, edge_date(e), self._ended(e.src)) for e in self._into.get(nid, ())
               if e.type == "AMENDS" and qualifies(e) and e.audience is None
               and (doc is None or edge_date(e) > self.wording_date(nid)) and not self._never_applied(e)
               and not self.only_adds(e)]
        return sorted(out, key=lambda x: (x[1], x[0].edge_id))

    def document_amendments(self, doc_id: str, on: date) -> list[DocumentAmendment]:
        """``unread_amendments`` as they stand on ``on``: a warning for the whole document. For
        one whose text is not held, amendments that have ended by then are left out."""
        held = self._node(doc_id) in self.docs
        return [
            replace(x, in_effect=x.effective <= on,
                    ended=x.ended if x.ended is not None and x.ended <= on else None)
            for x in self.every_document_amendment(doc_id)
            if held or x.ended is None or x.ended > on]

    def every_document_amendment(self, doc_id: str) -> list[DocumentAmendment]:
        """``document_amendments`` for no date in particular: ``in_effect`` is True, and
        ``ended`` is when the amendment ended, if it ever did."""
        nid = self._node(doc_id)
        held = nid in self.docs
        found = [(*x, "paragraphs", None if held else paragraphs_named(x[0].evidence.quote))
                 for x in self.unread_amendments(doc_id)]
        if held:
            found += self._doubtful(nid)
        return self._unseen.get(nid, []) + [
            DocumentAmendment(self.doc_of(e.src), when, True, e.edge_id, ended, why, names)
            for e, when, ended, why, names in sorted(found, key=lambda x: (x[1], x[0].edge_id))]

    @cached_property
    def _unseen(self) -> dict[str, list[DocumentAmendment]]:
        out: dict[str, list[DocumentAmendment]] = {}
        for x in self._amendment_list:
            for node, target, _, day in not_held(
                    self.docs, zip(x.stub_ids, x.row_titles, x.row_dates, strict=True)):
                out.setdefault(target, []).append(
                    DocumentAmendment(node, day, True, None, None, "page"))
        for x in self._unsettled_list:
            for node, target, day in zip(x.stub_ids, x.row_titles, x.row_dates, strict=True):
                out.setdefault(target, []).append(
                    DocumentAmendment(node, day, True, None, None, "target"))
        return out

    def _doubtful(self, doc_id: str) -> list[tuple[Edge, date, date | None, str, str | None]]:
        """The amendments of a held document whose date is in doubt or that its endnotes leave out
        (one edge of each), and those of an annex that is not on its page."""
        out: list[tuple[Edge, date, date | None, str, str | None]] = []
        doc, wording = self.docs[doc_id], self.wording_date(doc_id)
        seen: set[tuple[str, date]] = set()
        for nid in (doc_id, *(p.para_id for p in doc.paragraphs)):
            for e in self._into.get(nid, ()):
                if e.type != "AMENDS" or not _counts(e) or self._never_applied(e) or (
                        self.doc_of(e.src), edge_date(e)) in seen:
                    continue
                when = edge_date(e)
                source = self.docs.get(self.doc_of(e.src))
                annex = annex_named(e.evidence.quote) if nid == doc_id else None
                if annex is not None and not holds_annex(doc, annex):
                    out.append((e, when, self._ended(e.src), "annex", annex))
                    continue
                if source is None:
                    continue
                seen.add((self.doc_of(e.src), when))  # the answer is the same for its other edges
                if date_in_doubt(source, when, doc):
                    why = "date"
                elif when <= wording and not_noted(source, doc):
                    why = "wording"
                else:
                    continue
                out.append((e, when, self._ended(e.src), why, None))
        return out

    # ---- references

    def references(self, node_id: str) -> list[Edge]:
        """The qualifying REFERS_TO edges from this very node (a document's are not those of its
        paragraphs) to a node we know, by edge id. A reference changes no status."""
        return list(self._refers.get(self._node(node_id), ()))
