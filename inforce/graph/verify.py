"""The evidence verifier: every edge's quote must be in its source, and its ends must exist.

``verify(edge, snap)`` checks, and reports each failure as a reason:

1. ``src`` and ``dst`` resolve to a held document, one of its paragraphs, a stub (or a
   stub's alias) or a list;
2. the evidence:
   - from a document: the document is held and is ``src``'s own text, and the quote,
     normalised, is inside one paragraph, normalised (``textnorm.find_normalized``: both
     sides are normalised); inside ``src`` itself when ``src`` is a paragraph. A quote that
     crosses a table row's cells must cover whole cells, compared cell by cell, because a
     row with empty cells (``"a |  | b"``) is not stable under ``normalize``. A
     WITHDRAWN_BY edge from notice 13170 that quotes the notice must name a Department of
     Regulation list row dated before the notice whose title does not end in the "@"
     mark (an "@" row's edge quotes the list's footnote instead), and its ``effective``
     must be the notice's date;
   - from a list: the quote is ``"<heading> | <row title>"`` (the row title alone for the
     headless Master Directions listing), compared with ``normalize_ws`` like all listing
     text. It joins separate pieces of the listing page, so it is shown as its parts
     (``split_list_quote``), never as one RBI quote. The heading must be the list's
     heading, the row title must be the title of a row of the list that names ``dst``, and
     for a stub made from list rows the stub's title must be the title of a row naming it.
     An "@" row may add ``" | <footnote>"``: a footnote of the list whose mark ends the row
     title. ``src`` must be what the list says acts, and ``effective`` what it says about
     the date:
     - notice 13170, for a row dated before the notice, quoted with its footnote;
       ``effective`` is the footnote's date. The footnote dates only the notice's rows, so
       no other edge may quote it;
     - for a "[superseded by ...]" row of the Master Directions listing, the page it is
       superseded by; ``effective`` is that page's (its effective date, else its issue
       date), or None if the page is not held;
     - otherwise the list itself, which gives no date: ``effective`` is None;
3. ``effective``, if set, is not before ``dst``'s issue date (a paragraph's is its
   document's; a stub's is its date, when known; an updated version's date is not one). A
   repeal or supersession also cannot take effect before the Directions that state it, nor
   before the amendment that added it;
4. the quote supports the claim, not merely exists:
   - a document quote starts and ends on word boundaries ("igital lending" is refused);
   - an AMENDS edge into a paragraph quotes a sentence that names that paragraph's number, by
     itself or in a range;
   - a list backs only what it states: a withdrawn list WITHDRAWN_BY, the Master
     Directions listing SUPERSEDES;
   - a WITHDRAWN_BY or REPEALS edge from notice 13170 quotes its withdrawal sentence
     (``NOTICE_SENTENCE``), not another of its paragraphs, and a REPEALS edge from it names
     a circular the notice lists: a Department of Regulation row dated before it;
   - a NEW_EDITION_OF edge quotes the title of ``src``, at the top of its page or in its row,
     and ``dst`` bears that title too. Which edition of the text is the next after ``dst`` is worked
     out again (inforce.graph.editions), and ``effective`` is its day;
   - every other quote, except a REFERS_TO edge's, names ``dst`` and says how the two are
     related:
     - REPEALS, RESCINDS_FOR: ``dst`` is named (by a ref or a link inside the quote) as what
       is repealed, so not after "stand repealed", and the quote states a repeal or is a row
       of a list of circulars introduced as repealed (inforce.graph.repeal_lists);
     - MAY_REPEAL: as REPEALS, but the repeal makes an exception, or its Directions bind some
       only from a later date, which a REPEALS edge may not precede;
     - WITHDRAWN_BY: it names ``dst`` and says something is withdrawn;
     - SUPERSEDES: it names ``dst`` after "supersede" or "in supersession of", or before "is
       superseded by these ...", or is a row of the table under "the following ... have been
       superseded by these Directions";
     - CONSOLIDATES: it is a row naming ``dst`` in a "List of Circulars Consolidated", or
       names it and says it is consolidated, and not only "partially" or "to the extent";
     - AMENDS into a document: it says something is amended, substituted, inserted or
       deleted. For any AMENDS, ``src``'s amending statement must be about ``dst``'s document
       by a sign other than the one that made the edge (``_amend_support``). A row of a repeal
       list that ends only a part of a document amends that, from the day of its list;
   - a repeal, withdrawal or supersession must be of the whole document, for everyone: a row
     or sentence scoped to a paragraph, annex, chapter or the like, or one that makes an
     exception, backs none of them, even if the quote leaves the scope out;
   - an inferred edge carries content forward from a repeal clause: it is SUPERSEDES, its
     ``src`` is the paragraph of one of ``clauses.repeal_clauses``, its quote lies in that
     clause and includes the clause's subject and its verb, and its ``effective`` is that
     document's effective date, else its issue date.

   ``Evidence.matched_by`` says how the quote means ``dst`` when it does not name it by a ref or
   a link, and is None when it does:
     - "date and subject": exactly when a document's edge ends at a list row with no number;
     - "title", "notification number": the quote names a text, and ``dst`` is the one document
       that issued it (inforce.graph.texts), or a row of a list with that one's number and day.
       Which one is worked out again from the quote, so the link falls once a second document fits,
       and ``dst``'s own number or title must be there;
     - "one of several", on a MAY_REPEAL edge only: ``dst`` holds the named text too, but RBI
       may mean another document. That is its reason, so it needs no exception and no later date.
     Such a clause counts from the day of the notification that it is printed in.
     - "subject", on a REPEALS edge only: the quote names a subject, and a language model has read
       that it means ``dst``. That reading must have its line in inforce.graph.subjects, and all that
       such a line needs must still be there. The quote must be the whole clause that the line means,
       the day that of ``src``, and the audience that of the clause.
   A NEW_EDITION_OF edge always says "title": that is all that the two are matched by.

   ``Evidence.anchor`` is a pointer for the UI and is never read here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from functools import cached_property

from inforce.graph.amend_clauses import leading_number, named_parts
from inforce.graph.amendments import (
    Directions,
    Target,
    confirming,
    governing,
    headed_target,
    list_header,
    listed_titles,
    named_in,
    outside_quotes,
    statements,
    suggestions,
    target_of,
)
from inforce.graph.clauses import (
    PARTLY,
    SUPERSEDED_BY_THIS,
    RepealClause,
    amendments_of,
    consolidated_lists,
    deemed_in_force,
    doc_clauses,
    full_effect,
    in_effect,
    repeal_object,
    row_refs,
    sentences,
    superseded_span,
)
from inforce.graph.editions import names, next_editions
from inforce.graph.repeal_lists import (
    RepealList,
    bundle_scope,
    partial_scope,
    repeal_exception,
    repeal_lists,
    superseded_lists,
)
from inforce.graph.stubs import MATCHED_BY, doc_ref_keys, ref_keys
from inforce.graph.subjects import BY_SUBJECT, Ended, ends, listed_rules
from inforce.graph.texts import (
    BY_NUMBER,
    BY_TITLE,
    METHODS,
    ONE_OF_SEVERAL,
    Holder,
    Name,
    Texts,
    named_texts,
    row_texts,
    top,
    with_numbers,
    words,
)
from inforce.graph.withdrawal import (
    DEFERRED_MARK,
    DOR_LIST,
    NOTICE_SENTENCE,
    WITHDRAWAL_DATE,
    WITHDRAWAL_NOTICE,
    footnote_date,
    named_in_part,
    rows_of,
    under_notice,
)
from inforce.ingest.rbi_listings import normalize_ws
from inforce.models import Doc, Edge, ListSnapshot, Paragraph, Stub
from inforce.refs import canonical_ref
from inforce.textnorm import find_normalized, normalize

SEP = " | "
MD_LISTING = "rbi:list:md"
_REF = "rbi:ref:"

Span = tuple[int, int]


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
        self._notice_nodes_cache: tuple[set[str], set[str]] | None = None
        # (paragraph, quote) -> spans; the notice's sentence backs thousands of edges
        self._spans: dict[tuple[str, str], list[Span]] = {}
        self._refs: dict[str, set[str]] | None = None
        self._repeal_items: dict[str, dict[str, RepealList]] = {}
        self._superseded_items: dict[str, dict[str, RepealList]] = {}
        self._consolidated: dict[tuple[str, bool], set[str]] = {}
        self._clauses: dict[str, list[RepealClause]] = {}
        self._directions: Directions | None = None

    @cached_property
    def texts(self) -> Texts:
        return Texts(self.docs, self.stubs.values())

    @cached_property
    def withdrawn_part(self) -> dict[str, list[str]]:
        """The held pages of which the notice withdrew only a part (inforce.graph.withdrawal)."""
        return named_in_part(rows_of(self.lists.values()), self.docs)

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
            stub = self.stubs[node_id]
            return None if stub.updated else stub.date  # an updated version's date is later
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
        if edge.type == "NEW_EDITION_OF":
            if src is not None and dst is not None:
                reasons.extend(self._new_edition(edge, src, dst))
        elif ev.doc_id in self.lists:
            reasons.extend(self._list_quote(edge, self.lists[ev.doc_id], src, dst))
            reasons.extend(_list_backs(edge.type, ev.doc_id))
        elif ev.doc_id in self.docs:
            if src is not None and self.doc_of(src) != ev.doc_id:
                reasons.append(f"evidence {ev.doc_id} is not the text of src {edge.src}")
            para = self.paras.get(src) if src is not None else None
            found, why = self._doc_quote(ev.quote, self.docs[ev.doc_id], para)
            reasons.extend(why)
            if (edge.type == "WITHDRAWN_BY" and src is not None and dst is not None
                    and src == self.node(WITHDRAWAL_NOTICE)):
                reasons.extend(self._withdrawn_by_notice(edge, dst))
            if found and src is not None and dst is not None:
                reasons.extend(self._doc_support(edge, src, dst, found))
        else:
            reasons.append(f"evidence {ev.doc_id} is not a held document or list")
        if edge.provenance == "inferred":
            reasons.extend(self._inferred(edge, src))
        reasons.extend(self._match(edge))
        if edge.effective is not None and dst is not None:
            issued = self.issued(dst)
            if issued is not None and edge.effective < issued:
                reasons.append(
                    f"effective {edge.effective} is before dst's issue date {issued}"
                )
        return VerifyResult(not reasons, reasons)

    def match_method(self, edge: Edge) -> str | None:
        """What the ``matched_by`` of ``edge``'s evidence must be. A document names circulars
        by number, so if ``dst`` is a list row with none that has a number for an alias, the
        match was made by date and subject. A text named by title or by a notification's number
        has methods of its own, which ``_text_named`` checks. Any other edge needs None."""
        if edge.type == "NEW_EDITION_OF":
            return BY_TITLE
        if edge.evidence.matched_by in METHODS and self._of_text(edge):
            return edge.evidence.matched_by
        if edge.evidence.matched_by == BY_SUBJECT and self._read_clause(edge) is not None:
            return BY_SUBJECT
        stub = self.stubs.get(self.node(edge.dst) or "")
        if (edge.provenance == "explicit" and edge.evidence.doc_id in self.docs
                and stub is not None and stub.source.startswith("wd_") and stub.ref is None
                and stub.page_id is None and stub.aliases):
            return MATCHED_BY
        return None

    def _of_text(self, edge: Edge) -> bool:
        """True if ``edge`` can end a text that a held document names by title or number."""
        how = edge.evidence.matched_by
        return (how in METHODS and edge.provenance == "explicit" and edge.evidence.doc_id in self.docs
                and edge.type in (("MAY_REPEAL",) if how == ONE_OF_SEVERAL
                                  else ("REPEALS", "MAY_REPEAL", "SUPERSEDES")))

    def _read_clause(self, edge: Edge) -> Ended | None:
        """The clause that was read to end ``dst``, if ``edge`` can say that."""
        if edge.type != "REPEALS" or edge.provenance != "explicit":
            return None
        return self._read_ends.get((edge.evidence.doc_id, self.node(edge.dst) or ""))

    @cached_property
    def _read_ends(self) -> dict[tuple[str, str], Ended]:
        found = ends(self.docs, self.stubs, listed_rules(self.lists.values()))
        return {(x.line.said_in, x.line.rule): x for x in found}

    def _match(self, edge: Edge) -> list[str]:
        needed = self.match_method(edge)
        if edge.evidence.matched_by == needed:
            return []
        if edge.type == "NEW_EDITION_OF":
            return ["two editions are matched by their title, and evidence must say so"]
        if needed is None:
            return [(f"evidence says matched_by {edge.evidence.matched_by!r}, but dst "
                     f"{edge.dst} is not a list row matched to a number")]
        return [(f"dst {edge.dst} is a list row with no number: evidence must say matched_by "
                 f"{needed!r}")]

    def _normalised(self, doc: Doc) -> list[str]:
        out = self._norm.get(doc.doc_id)
        if out is None:
            out = self._norm[doc.doc_id] = [normalize(p.text) for p in doc.paragraphs]
        return out

    def _doc_quote(self, quote: str, doc: Doc, only: Paragraph | None = None
                   ) -> tuple[list[tuple[Paragraph, Span]], list[str]]:
        """Where the quote is, inside one paragraph of ``doc`` (inside ``only``, if given) and
        starting and ending on word boundaries, as ``(paragraph, span)`` pairs; and the
        reasons it fails, if it is nowhere."""
        needle = normalize(quote)
        if not needle:
            return [], ["quote is empty"]
        found: list[tuple[Paragraph, Span]] = []
        inside_word = False
        for p, hay in zip(doc.paragraphs, self._normalised(doc), strict=True):
            if only is not None and p.para_id != only.para_id:
                continue
            if needle not in hay:
                continue
            spans = self._spans_in(quote, p)
            if not spans:
                continue
            if p.kind == "table_row" and "|" in needle and not _whole_cells(needle, p.cells):
                continue
            bounded = [sp for sp in spans if _on_word_bounds(p.text, *sp)]
            inside_word = inside_word or not bounded
            found.extend((p, sp) for sp in bounded)
        if found:
            return found, []
        if inside_word:
            return [], ["quote starts or ends inside a word"]
        if only is not None:
            return [], [f"quote is not in src paragraph {only.para_id}"]
        return [], [f"quote is not in any one paragraph of {doc.doc_id}"]

    def _spans_in(self, quote: str, p: Paragraph) -> list[Span]:
        key = (p.para_id, quote)
        spans = self._spans.get(key)
        if spans is None:
            spans = self._spans[key] = find_normalized(quote, p.text)
        return spans

    # ---- support: the quote must back the claim

    def _doc_support(self, edge: Edge, src: str, dst: str,
                     found: list[tuple[Paragraph, Span]]) -> list[str]:
        notice = self.node(WITHDRAWAL_NOTICE)
        from_notice = notice is not None and self.doc_of(src) == notice
        if edge.provenance == "inferred":
            return []  # it names a subject, not dst; see _inferred
        if edge.type in ("WITHDRAWN_BY", "REPEALS") and from_notice:
            return self._notice_support(edge, dst)
        if edge.type == "AMENDS":
            return self._amend_support(edge, src, dst, found)
        if edge.type == "REFERS_TO":
            return []  # changes no status; the quote's place is all that is checked

        source = self.docs[edge.evidence.doc_id]
        reasons = self._deemed(edge, source)
        if self._of_text(edge):
            return reasons + self._text_support(edge, source, dst, found)
        read = self._read_clause(edge) if edge.evidence.matched_by == BY_SUBJECT else None
        if read is not None:
            if normalize(edge.evidence.quote) != normalize(read.clause.quote):
                reasons.append(f"the quote is not the clause that was read to end dst {edge.dst}")
            if edge.audience != read.audience:
                reasons.append(f"audience {edge.audience!r} is not whom the clause ends dst for ({read.audience!r})")
            if edge.effective != in_effect(source):
                reasons.append(f"effective {edge.effective} is not the day of {source.doc_id} ({in_effect(source)})")
            return reasons + self._limits(edge, source, dst, found)
        said = min(self.texts.said_on(source, p) for p, _ in found)
        if edge.effective is not None and edge.effective < said:
            reasons.append(f"effective {edge.effective} is before {source.doc_id} is in effect "
                           f"({said})")
        related = [self._relation(edge.type, p, sp) for p, sp in found]
        if not any(related):
            reasons.append(_UNRELATED.get(edge.type, "the quote does not say how src and dst "
                                          "are related"))
        named = [self._related(edge.type, p, sp) for p, sp in found]
        if not any(dst in self._named(p, part) for (p, _), parts in zip(found, named, strict=True)
                   for part in parts):
            reasons.append(f"the quote does not name dst {edge.dst}")
        if edge.type == "CONSOLIDATES":
            if all(self._partly_consolidated(p, sp) for p, sp in found):
                reasons.append(f"dst {edge.dst} is consolidated only in part, so it stays in "
                               "force for the rest")
            return reasons
        return reasons + self._limits(edge, source, dst, found)

    @cached_property
    def _next(self) -> dict[tuple[str, str], date]:
        """The day of each edition that follows another, by the two."""
        return {(new.node, old.node): new.day for new, old in next_editions(self.texts)}

    def _new_edition(self, edge: Edge, src: str, dst: str) -> list[str]:
        """``src`` must be the next edition after ``dst`` of a text whose title it shows."""
        ev, lst = edge.evidence, self.lists.get(edge.evidence.doc_id)
        if lst is not None:
            _, title, _ = split_list_quote(ev.quote, lst.heading)
            rows = self._row_index(lst).get(normalize_ws(title), [])
            shown = lst.heading is not None and ev.quote == f"{lst.heading}{SEP}{title}" and any(
                self.node(lst.stub_ids[i]) == src for i in rows)
        else:
            page = self.docs.get(src)
            shown = page is not None and ev.doc_id == src and any(
                p in top(page) for p, _ in self._doc_quote(ev.quote, page)[0])
        if not shown:
            return [f"the quote is not a title that src {edge.src} bears"]
        reasons = []
        day = self._next.get((src, dst))
        if day is None:
            reasons.append(f"src {edge.src} is not the next edition known after dst {edge.dst}")
        elif edge.effective != day:
            reasons.append(f"effective {edge.effective} is not the day of src {edge.src} ({day})")
        holder = self.texts.holder(dst)
        if holder is None or not any(_bears(ev.quote, t) for t in (*holder.titles, *names(holder.title))):
            reasons.append(f"the title in the quote is not that of dst {edge.dst}")
        return reasons

    def _limits(self, edge: Edge, source: Doc, dst: str, found: list[tuple[Paragraph, Span]]
                ) -> list[str]:
        """A repeal or supersession must be of the whole document, and for everyone from its
        day; MAY_REPEAL is for one that is not."""
        reasons = []
        # which of the notifications on a page a number means is _text_named's to say
        page = None if edge.evidence.matched_by in METHODS else dst
        limits = [self._repeal_limit(edge.type, p, sp, page) for p, sp in found]
        later = self._binds_later(source.doc_id)
        added = [self._added(p, dst) for p, _ in found]
        stated_by = None if None in added else min(added, default=None)
        if edge.type == "MAY_REPEAL":
            if any(part for part, _ in limits):
                reasons.append(next(why for part, why in limits if part))
            elif (later is None and not any(why for _, why in limits)
                    and not (stated_by is not None and edge.effective is not None
                             and edge.effective < stated_by)):
                reasons.append("the repeal is stated without an exception or a later date, so "
                               "it is REPEALS, not MAY_REPEAL")
        elif edge.type in ("REPEALS", "RESCINDS_FOR", "WITHDRAWN_BY", "SUPERSEDES"):
            if all(why for _, why in limits):
                reasons.append(limits[0][1])
            if (edge.type == "REPEALS" and later is not None and edge.effective is not None
                    and edge.effective < later):
                reasons.append(f"{source.doc_id} is not in effect for everyone before {later}")
            if (edge.type == "REPEALS" and stated_by is not None and edge.effective is not None
                    and edge.effective < stated_by):
                reasons.append(f"the repeal was added on {stated_by} or cannot be shown to be "
                               "older")
        return reasons

    def _text_support(self, edge: Edge, source: Doc, dst: str,
                      found: list[tuple[Paragraph, Span]]) -> list[str]:
        """For a text that the quote names by title or by a notification's number."""
        several = edge.evidence.matched_by == ONE_OF_SEVERAL
        # an open question can come from "in supersession of" as well as from a repeal
        types = ("REPEALS", "SUPERSEDES") if several else (edge.type,)
        stated = [(t, p, sp) for t in types for p, sp in found if self._relation(t, p, sp)]
        if not stated:
            return [_UNRELATED[edge.type]]
        reasons = self._text_named(edge, source, dst, stated)
        said = min(self.texts.said_on(source, p) for _, p, _ in stated)
        if edge.effective is None or edge.effective < said:
            reasons.append(f"effective {edge.effective} is before the clause was made ({said})")
        if several:
            parts = [self._repeal_limit(t, p, sp, None) for t, p, sp in stated]
            return reasons + ([parts[0][1]] if all(part for part, _ in parts) else [])
        if all(self.texts.printed(source, p) is not None for _, p, _ in stated):
            limits = [self._repeal_limit(edge.type, p, sp, None)[1] for _, p, sp in stated]
            return reasons + ([limits[0]] if all(limits) else [])
        return reasons + self._limits(edge, source, dst, [(p, sp) for _, p, sp in stated])

    def _text_named(self, edge: Edge, source: Doc, dst: str,
                    stated: list[tuple[str, Paragraph, Span]]) -> list[str]:
        """What the quote names must lead to ``dst`` in the way that ``matched_by`` says, and
        the number or title of ``dst``, or of a print with the same title, must stand in it."""
        how, meant, shown = edge.evidence.matched_by, set(), False
        holder = self.texts.holder(dst)
        bundle = holder is not None and holder.several
        alike = [] if holder is None else [holder, *(
            h for h in self.texts.prints if any(h.titles[0].same_title(t) for t in holder.titles))]
        for type, p, span in stated:
            for part in self._related(type, p, span):
                if dst in self._named(p, part) and not (bundle and how == ONE_OF_SEVERAL):
                    return [f"the quote names dst {edge.dst} by a ref or a link, not by {how}"]
                said = p.text[part[0]:part[1]]
                own = row_texts(p) if p.kind == "table_row" else named_texts(said)
                for written, name in zip(own, with_numbers(source, own), strict=True):
                    one, others = self.texts.find(
                        name, self.texts.said_on(source, p), source.doc_id)
                    if dst == one or dst in self.texts.same_entries(one, others):
                        meant.add(BY_NUMBER if written.number else BY_TITLE)
                    elif dst in others:
                        meant.add(ONE_OF_SEVERAL)
                shown = shown or any(_shows(said, h) for h in alike)
        if how not in meant or (how == ONE_OF_SEVERAL and len(meant) > 1):
            return [f"the quote does not mean dst {edge.dst} by {how}"
                    + (f", but by {' and '.join(sorted(meant - {how}))}" if meant - {how} else "")]
        return [] if shown else [f"neither the number nor the title of dst {edge.dst} is in the quote"]

    def _deemed(self, edge: Edge, source: Doc) -> list[str]:
        """``deemed_until`` is the day ``source`` took effect, and needs its sentence."""
        if edge.deemed_until is None:
            return []
        if (edge.type in ("REPEALS", "MAY_REPEAL") and deemed_in_force(source) is not None
                and edge.deemed_until == in_effect(source)):
            return []
        return [(f"{source.doc_id} does not say that dst is deemed to have been in force until "
                f"{edge.deemed_until}")]

    def _added(self, p: Paragraph, dst: str) -> date | None:
        """When the list row ``p`` was added to its page, if after the page took effect: the
        date of the held amendment that repeals ``dst`` too, or, if the list's section is
        marked as amended and no amendment is held, the page's version date."""
        rl = self._listed_items(p.doc_id).get(p.para_id)
        if rl is None:
            return None
        doc = self.docs[p.doc_id]
        amendments = amendments_of(doc, self.docs.values())
        for a in amendments:
            if any(dst in self._named(q, (0, len(q.text)))
                   for q in a.paragraphs if q.para_id in self._listed_items(a.doc_id)):
                return in_effect(a)
        return doc.version_date if rl.amended and not amendments else None

    def _binds_later(self, src: str) -> date | None:
        """The later date from which ``src``'s document binds everyone, if it gives one."""
        doc = self.docs.get(self.doc_of(src))
        full = full_effect(doc) if doc is not None else None
        return full if full is not None and full > in_effect(doc) else None

    def _notice_support(self, edge: Edge, dst: str) -> list[str]:
        reasons = self._whole_page(dst)
        if NOTICE_SENTENCE.search(normalize(edge.evidence.quote)) is None:
            reasons.append(f"a {edge.type} edge from the notice must quote its withdrawal "
                           "sentence (\"... circulars listed in the Annex ... hereby "
                           "repealed.\"), not another of its paragraphs")
        plain, marked = self._notice_nodes()
        if edge.type == "REPEALS" and dst not in plain and dst not in marked:
            reasons.append(f"notice 13170 repeals only the circulars in its Annex, the rows of "
                           f"{DOR_LIST} dated before {WITHDRAWAL_DATE.isoformat()}; dst "
                           f"{edge.dst} is not one")
        return reasons

    def _amend_support(self, edge: Edge, src: str, dst: str,
                       found: list[tuple[Paragraph, Span]]) -> list[str]:
        """The quote amends something, and the page itself says that this is ``dst``. What made
        the edge is not asked again: ``Edge.extractor`` keeps the rule, and a sign the rule does
        not read must name ``dst`` too (inforce.graph.amendments). A link in "Please refer to
        ..." is no sign. For a paragraph, all this is asked of its document."""
        reasons = []
        para = self.paras.get(dst)
        if para is not None:
            reasons += _names_paragraph(edge.evidence.quote, para)
        doc = self.docs[self.doc_of(src)]
        if any(self._ends_part(dst, p, sp) for p, sp in found):
            on = in_effect(doc)
            return [] if edge.effective == on else [
                f"effective {edge.effective} is not the day of {doc.doc_id} ({on})"]
        person = edge.extractor == "amends_person"  # who read the page, and says that it amends
        if para is None and not person and not _AMEND.search(edge.evidence.quote) and not any(
                list_header(doc, p) for p, _ in found):
            reasons.append("the quote does not say anything is amended")
        target = self.doc_of(dst)
        if self._directions is None:
            md = self.lists.get("rbi:list:md")
            self._directions = Directions(self.docs, self.stubs, listed_titles(
                zip(md.stub_ids, md.row_titles, strict=True)) if md is not None else [])
        known = self._directions
        rule = (edge.extractor.removeprefix("amends_") if edge.extractor.startswith("amends_")
                else None)
        why = ""
        for p, _ in found:
            near = self._amended_at(doc, p)
            if rule in (None, "person") and any(target in t.unsure for t in near):
                return reasons  # a person chose one of those the page may mean
            named = [t for t in near if t.node is not None]
            if any(t.node == target and confirming(t.signs, rule) for t in named):
                return reasons
            if any(t.node == target or (t.signs and target in t.unsure and len(t.unsure) == 1)
                   for t in near):
                why = f"only the rule that made the edge ({rule}) names {target}"
            elif para is not None and any(
                    self._replaces(target, t.node, para, doc) for t in named):
                return reasons
        if rule in (None, "person") and target in suggestions(doc, known):
            return reasons
        reasons.append(why or f"{doc.doc_id} does not say that it amends {target}")
        return reasons

    def _ends_part(self, dst: str, p: Paragraph, span: Span) -> bool:
        """True if ``p`` is a row of a repeal list that ends a part of ``dst``, named by its number or
        by a link, and not all of it."""
        rl = self._listed_items(p.doc_id).get(p.para_id)
        if rl is None or rl.conditional or rl.amended or rl.scope(p) is None:
            return False
        return dst in self._named(p, span) or any(self.texts.page(ln.target) == dst for ln in p.links)

    def _amended_at(self, doc: Doc, p: Paragraph) -> list[Target]:
        """What the paragraph ``p`` of ``doc`` amends: the Directions it names, else those of the
        statement that governs it."""
        assert self._directions is not None
        at = next((i for i, q in enumerate(doc.paragraphs) if q is p), None)
        if at is None:
            return []  # the quote is not of this document
        own = named_in(doc, p, self._directions) or headed_target(doc, at, self._directions)
        st = governing(doc, at)
        out = [own] if own is not None else []
        return out + ([target_of(doc, st, self._directions)] if st is not None else [])

    def _replaces(self, earlier: str, amended: str | None, para: Paragraph, doc: Doc) -> bool:
        """True if ``earlier`` is an amendment of ``amended`` too, no newer than ``doc``, and
        ``para`` is new text it quotes."""
        page = self.docs.get(earlier)
        assert self._directions is not None
        if page is None or page.issued > doc.issued or not any(
                target_of(page, st, self._directions).node == amended for st in statements(page)):
            return False
        own = outside_quotes(page.paragraphs)
        return not own[next(i for i, q in enumerate(page.paragraphs) if q is para)]

    def _relation(self, type: str, p: Paragraph, span: Span) -> bool:
        """True if ``p.text[span]`` says ``src`` has a ``type`` relation to something."""
        text = p.text[span[0] : span[1]]
        if type == "WITHDRAWN_BY":
            return _WITHDRAW.search(text) is not None
        if type in ("REPEALS", "RESCINDS_FOR", "MAY_REPEAL"):
            return (_REPEAL.search(text) is not None
                    or p.para_id in self._listed_items(p.doc_id))
        if type == "CONSOLIDATES":
            return (_CONSOLIDATE.search(text) is not None
                    or p.para_id in self._consolidated_rows(p.doc_id))
        if type == "SUPERSEDES":
            return bool(_supersession(text)) or p.para_id in self._superseded_rows(p.doc_id)
        return False

    def _related(self, type: str, p: Paragraph, span: Span) -> list[Span]:
        """The parts of ``p.text[span]`` that can name the ``dst`` of a ``type`` edge: what
        is repealed stands before "stand repealed", what is superseded after "supersede"."""
        start, end = span
        if type == "SUPERSEDES":
            parts = _supersession(p.text[start:end])
            return [(start + a, start + b) for a, b in parts] or [span]
        if type not in ("REPEALS", "MAY_REPEAL") or p.kind == "table_row":
            return [span]
        out = []
        for a, b in sentences(p.text):
            if a < end and start < b:
                lo, hi = repeal_object(p.text, a, b) or (a, b)
                if max(lo, start) < min(hi, end):
                    out.append((max(lo, start), min(hi, end)))
        return out

    def _consolidated_rows(self, doc_id: str, partly: bool = False) -> set[str]:
        rows = self._consolidated.get((doc_id, partly))
        if rows is None:
            rows = self._consolidated[doc_id, partly] = {
                p.para_id for _, table in consolidated_lists(self.docs[doc_id], partly)
                for p in table
            }
        return rows

    def _partly_consolidated(self, p: Paragraph, span: Span) -> bool:
        """True if ``p`` is a row of a list consolidated in part, or if a sentence the quote
        touches says that what it names is."""
        if p.kind == "table_row":
            return p.para_id in self._consolidated_rows(p.doc_id, partly=True)
        return any(PARTLY.search(p.text, a, b) for a, b in sentences(p.text)
                   if a < span[1] and span[0] < b)

    def _repeal_limit(self, type: str, p: Paragraph, span: Span, dst: str | None
                      ) -> tuple[bool, str | None]:
        """Whether the passage around a repeal's quote repeals only part of a document, and
        why it does not repeal a whole one for everyone, or None. It reads the whole row (with
        its list's sentence) or the whole sentences the quote touches, so a quote cannot leave
        the limit out. ``dst`` is None if which notification of a page a row means is not asked."""
        items = self._superseded_rows if type == "SUPERSEDES" else self._listed_items
        rl = items(p.doc_id).get(p.para_id)
        if rl is not None:
            sentence = rl.sentence
            scope = rl.scope(p) or (
                bundle_scope(p.text, self.docs.get(dst)) if dst is not None else None)
        else:
            touched = [(a, b) for a, b in sentences(p.text) if a < span[1] and span[0] < b]
            if type == "SUPERSEDES":  # around it stand the powers used and the new text
                touched = [superseded_span(p.text, a, b) or (a, b) for a, b in touched]
            sentence = " ".join(p.text[a:b] for a, b in touched)
            scope = partial_scope(_VERB_ENDS.split(sentence)[0])
        if scope is not None:
            return True, f"the passage repeals only part of a document ({scope}), not all of it"
        word = repeal_exception(sentence, in_effect(self.docs[p.doc_id]))
        if word is not None:
            return False, (f"the repeal makes an exception ({word!r}), so it does not hold for "
                           "everyone")
        if rl is not None and rl.conditional:
            return False, "no sentence of the document repeals the circulars this list names"
        return False, None

    def _named(self, p: Paragraph, span: Span) -> set[str]:
        """The nodes a ref or a link inside ``p.text[span]`` names."""
        start, end = span
        out: set[str] = set()
        refs = self._ref_index()
        for a, b, ref in row_refs(p):
            if a < start or b > end:
                continue
            key = canonical_ref(ref)
            out |= refs.get(key, set())
            hit = self.node(_REF + key)
            if hit is not None:
                out.add(hit)
        for ln in p.links:
            if ln.start < end and start < ln.end:
                hit = self.node(ln.target)
                if hit is not None:
                    out.add(hit)
        return out

    def _ref_index(self) -> dict[str, set[str]]:
        """Each canonical ref, with every node that carries it. Built once."""
        if self._refs is None:
            refs: dict[str, set[str]] = {}
            for d in self.docs.values():
                for key in doc_ref_keys(d):
                    refs.setdefault(key, set()).add(d.doc_id)
            for st in self.stubs.values():
                keys = ref_keys(st.ref) if st.ref else []
                keys += [x.removeprefix(_REF) for x in (st.doc_id, *st.aliases)
                         if x.startswith(_REF)]
                for key in keys:
                    refs.setdefault(key, set()).add(self.node(st.doc_id) or st.doc_id)
            self._refs = refs
        return self._refs

    def _listed_items(self, doc_id: str) -> dict[str, RepealList]:
        """The rows of ``doc_id``'s lists of repealed circulars, by paragraph id."""
        items = self._repeal_items.get(doc_id)
        if items is None:
            items = self._repeal_items[doc_id] = {
                p.para_id: rl for rl in repeal_lists(self.docs[doc_id]) for p in rl.items
            }
        return items

    def _superseded_rows(self, doc_id: str) -> dict[str, RepealList]:
        """The rows of ``doc_id``'s tables of superseded circulars, by paragraph id."""
        items = self._superseded_items.get(doc_id)
        if items is None:
            items = self._superseded_items[doc_id] = {
                p.para_id: rl for rl in superseded_lists(self.docs[doc_id]) for p in rl.items
            }
        return items

    def _inferred(self, edge: Edge, src: str | None) -> list[str]:
        """An inferred edge carries content forward from a repeal clause."""
        reasons = []
        if edge.type != "SUPERSEDES":
            reasons.append(f"an inferred edge carries content forward, so it is SUPERSEDES, "
                           f"not {edge.type}")
        if edge.evidence.doc_id in self.lists:
            reasons.append("an inferred edge quotes the document that carries the content "
                           "forward, not a list")
        elif not _CLAUSE_VERB.search(normalize(edge.evidence.quote)):
            reasons.append("an inferred edge quotes the clause that repeals or supersedes; "
                           "the quote does neither")
        if src is None:
            return reasons
        if src not in self.paras:
            reasons.append(f"an inferred edge's src must be the paragraph of its clause, not "
                           f"{edge.src}")
        else:
            reasons.extend(self._clause_quote(edge, src))
        doc = self.docs.get(self.doc_of(src))
        if doc is not None and edge.effective != (doc.effective or doc.issued):
            reasons.append(f"effective {edge.effective} is not "
                           f"{(doc.effective or doc.issued).isoformat()}, the effective or "
                           f"issue date of {doc.doc_id}")
        return reasons

    def _clause_quote(self, edge: Edge, src: str) -> list[str]:
        """The quote must lie in one of ``src``'s repeal clauses and include its subject,
        the only thing in the clause that says what it repeals."""
        doc_id = self.paras[src].doc_id
        clauses = self._clauses.get(doc_id)
        if clauses is None:
            clauses = self._clauses[doc_id] = doc_clauses(self.docs[doc_id])
        clauses = [c for c in clauses if c.para_id == src]
        if not clauses:
            return [("an inferred edge's src must be a repeal clause (\"the existing Directions "
                    f"... relating to <subject> ... stand repealed\"); {src} is not one")]
        quote = normalize(edge.evidence.quote)
        inside = [c for c in clauses if quote in normalize(c.quote)]
        if not inside:
            return ["an inferred edge's quote must lie inside the repeal clause of its src"]
        if any(normalize(c.subject) in quote for c in inside):
            return []
        return [(f"an inferred edge's quote must include the clause's subject "
                f"(\"{inside[0].subject}\")")]

    def _whole_page(self, dst: str) -> list[str]:
        if dst not in self.withdrawn_part:
            return []
        return [f"the notice names only a part of {dst} ({', '.join(self.withdrawn_part[dst])}), so it doesn't end it"]

    def _notice_nodes(self) -> tuple[set[str], set[str]]:
        """The nodes named by Department of Regulation rows dated before the notice:
        ``(plain, marked)``, by whether the row's title ends in the "@" mark. Built once."""
        if self._notice_nodes_cache is None:
            plain: set[str] = set()
            marked: set[str] = set()
            lst = self.lists.get(DOR_LIST)
            if lst is not None:
                for t, sid, day in zip(lst.row_titles, lst.stub_ids, lst.row_dates,
                                       strict=False):
                    if under_notice(DOR_LIST, day):
                        node = self.node(sid) or sid
                        (marked if t.rstrip().endswith(DEFERRED_MARK) else plain).add(node)
            self._notice_nodes_cache = (plain, marked)
        return self._notice_nodes_cache

    def _withdrawn_by_notice(self, edge: Edge, dst: str) -> list[str]:
        """The notice withdrew Department of Regulation rows dated before it, on its own
        date; an "@" row's date is the list's footnote's, so its edge quotes that."""
        plain, marked = self._notice_nodes()
        reasons = []
        if dst not in plain:
            cutoff = WITHDRAWAL_DATE.isoformat()
            if dst in marked:
                reasons.append(f"the row of {DOR_LIST} naming dst {dst} ends in "
                               f"{DEFERRED_MARK!r}: its edge must quote the list's footnote")
            else:
                reasons.append(f"dst {dst} is not a row of {DOR_LIST} dated before {cutoff}")
        if edge.effective != WITHDRAWAL_DATE:
            reasons.append(f"effective {edge.effective} is not the notice's date "
                           f"{WITHDRAWAL_DATE.isoformat()}")
        return reasons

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
                # the listing parser drops "@" from a row's title even with no footnote
                marks = {f[0] for f in lst.footnotes if f} | {DEFERRED_MARK}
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
            reasons += self._whole_page(dst)
            if foot is None:
                reasons.append("an edge from the notice that quotes a list must quote "
                               + "the list's footnote")
            dates = [lst.row_dates[i] for i in hits if i < len(lst.row_dates)]
            if not any(under_notice(lst.list_id, d) for d in dates):
                reasons.append(f"the quoted row is not a row of {DOR_LIST} dated before "
                               f"{WITHDRAWAL_DATE.isoformat()}")
            return reasons
        if foot is not None:
            reasons.append(f"the footnote dates only the notice's rows; src {edge.src} is "
                           "not the notice")
        if lst.list_id == MD_LISTING:
            newer = {self.node(lst.superseded_by[i]) for i in hits
                     if i < len(lst.superseded_by) and lst.superseded_by[i]}
            if src not in newer:
                reasons.append(f"src {edge.src} is not the page the quoted row is superseded by")
            held = self.docs.get(src)
            expected = (held.effective or held.issued) if held is not None else None
            if edge.effective != expected:
                reasons.append(f"effective {edge.effective} is not {expected}, the date of the "
                               "page the row is superseded by")
        elif src != lst.list_id:
            reasons.append(f"src {edge.src} is neither {lst.list_id} nor the notice")
        elif foot is None and edge.effective is not None:
            reasons.append(f"effective {edge.effective}: {lst.list_id} gives no date for its "
                           "rows")
        return reasons


_WITHDRAW = re.compile(r"\bwithdraw", re.IGNORECASE)
_REPEAL = re.compile(r"\brepeal", re.IGNORECASE)
_CONSOLIDATE = re.compile(r"\bconsolidat", re.IGNORECASE)
_AMEND = re.compile(r"\b(?:amend|substitut|insert|delet|omit|modif|replac|renam|added\b|included\b)", re.IGNORECASE)
# where a repeal or withdrawal sentence stops naming what it acts on
_VERB_ENDS = re.compile(
    r"\bstands?\s+(?:hereby\s+)?(?:repealed|withdrawn)\b", re.IGNORECASE
)
_UNRELATED = {
    "WITHDRAWN_BY": "the quote does not say anything is withdrawn",
    "REPEALS": "the quote neither states a repeal nor is a row of a list of circulars "
               "introduced as repealed",
    "MAY_REPEAL": "the quote neither states a repeal nor is a row of a list of circulars "
                  "introduced as repealed",
    "SUPERSEDES": "the quote does not say src supersedes anything",
    "CONSOLIDATES": "the quote does not say dst is consolidated",
}
_CLAUSE_VERB = re.compile(r"\brepeal|\bsupersed", re.IGNORECASE)
_NUM = r"\d{1,3}[A-Z]?(?:\.\d{1,3}[A-Z]?)*"
# "para 26", "Paragraph 27A", "paras 5, 6 and 7", "Paragraph 26 & 27"
_PARA_NAMES = re.compile(
    rf"\bpara(?:graph)?s?\s+({_NUM}(?:\s*(?:,|and|&)\s*{_NUM})*)", re.IGNORECASE
)


def _supersession(text: str) -> list[Span]:
    """The parts of ``text`` that say what is superseded: after "supersede(s)" or "in
    supersession of", or before "is superseded by these ..."."""
    out: list[Span] = []
    for a, b in sentences(text) or [(0, len(text))]:
        span = superseded_span(text, a, b)
        if span is not None:
            out.append(span)
            continue
        m = SUPERSEDED_BY_THIS.search(text, a, b)
        if m is not None:
            out.append((a, m.start()))
    return out


def _shows(quote: str, holder: Holder) -> bool:
    """True if ``quote`` has a number of ``holder``, letter by letter and with its year, or every
    word of a title of it. This does not read the quote as the extractor does."""
    letters = _squash(quote)
    years = set(re.findall(r"(?<!\d)\d\d(?!\d)|(?<!\d)(?:19|20)\d\d(?!\d)", quote))
    for n in holder.numbers:
        if (re.search(rf"{_squash(n.number or '')}(?:P?CGM|GM|DG|ED)", letters)
                and years & {str(n.year), str(n.year)[2:]}):
            return True
    said = set(words(quote))
    return any(set(t.title) <= said and str(t.year) in years for t in holder.titles)


def _bears(quote: str, title: Name) -> bool:
    """True if ``quote`` has every word of ``title``, and no other year for its Directions."""
    years = set(re.findall(r"(?i:directions?),?\s+((?:19|20)\d\d)", quote))
    return set(title.title) <= set(words(quote)) and (
        title.year is None or not years or str(title.year) in years)


def _squash(text: str) -> str:
    return re.sub(r"PD|COC|NO(?=\d)|(?<=[A-Z])0+(?=\d)", "", re.sub(r"[^A-Z0-9]", "", text.upper()))


def _on_word_bounds(text: str, start: int, end: int) -> bool:
    """False if ``text[start:end]`` starts or ends inside a word."""
    if 0 < start < len(text) and text[start - 1].isalnum() and text[start].isalnum():
        return False
    return not (0 < end < len(text) and text[end - 1].isalnum() and text[end].isalnum())


def paragraph_numbers(text: str) -> set[str]:
    """The paragraph numbers ``text`` names ("para 26", "paras 5 and 6"), lower-cased."""
    out: set[str] = set()
    for m in _PARA_NAMES.finditer(normalize(text)):
        out.update(n.lower() for n in re.findall(_NUM, m.group(1), re.IGNORECASE))
    return out


def _names_paragraph(quote: str, para: Paragraph) -> list[str]:
    named = paragraph_numbers(quote)
    number = leading_number(para)
    if number is not None and (number.lower() in named
                               or any(x.covers(number) for x in named_parts(quote))):
        return []
    if not named:
        return [f"the quote names no paragraph, but dst is para {para.number} ({para.para_id})"]
    return [f"the quote names para {', '.join(sorted(named))}, not dst's para {para.number}"]


def _list_backs(type: str, list_id: str) -> list[str]:
    """A list states one relation: a withdrawn list withdrawals, the Master Directions
    listing supersessions ("[superseded by ...]")."""
    states = "SUPERSEDES" if list_id == MD_LISTING else "WITHDRAWN_BY"
    if type == states:
        return []
    return [f"{list_id} states {states} only; it cannot back a {type} edge"]


def _whole_cells(needle: str, cells: list[str]) -> bool:
    """True if a normalised quote that crosses cells covers a run of whole cells."""
    parts = [c.strip() for c in needle.split("|")]
    norm = [normalize(c) for c in cells]
    n = len(parts)
    return any(norm[i : i + n] == parts for i in range(len(norm) - n + 1))


def verify(edge: Edge, snap) -> VerifyResult:
    """Verify one edge against a snapshot (see the module docstring)."""
    return Verifier(snap).verify(edge)
