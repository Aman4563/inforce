"""Stub ids and the node index the extractors resolve names against.

A name in the evidence (a ref, a link, a listing row) resolves, in this order, to a held
document, an existing stub or one of its aliases, or a new stub:

- a withdrawn-list row becomes a list stub, ``rbi:nt:<id>``/``rbi:md:<id>`` when it links a
  page and ``rbi:wd:<sha1(source|date|title)[:12]>`` when it does not. A list stub is made
  even when a held document has the same id, and readers of the graph let the Doc win;
- a ref that resolves to nothing becomes a ``ref`` stub ``rbi:ref:<canonical_ref>``. If the
  ref sits inside a link to a page we do not hold, that page is an alias of the ref stub,
  not a second node (PSL 2020 is one node, ``rbi:md:11959`` its alias);
- RBI spells one ref several ways ("DNBS.PD/CC.No.130/..." on its list, "DNBS (PD) CC No 130"
  or a bare "CC.No.130" in a page). A ref no node has exactly goes to the one node with the
  same serial, file code and year whose department code is the same letters, or ends with
  them (or the other way round). If two nodes fit, it goes to neither;
- some list rows give a date and a subject and no number. A ref nothing has yet, named with
  that date and nearly that subject, is that row, if only one row fits;
- a linked page with no ref becomes a ``link`` stub, titled from the link text.

The first stub made for an id wins; a later list row with the same id is merged into it
(counted in ``merged_rows``), keeping the first title and the earliest date. The merged
row's own ref, if it is spelled differently, becomes an alias ``rbi:ref:<canonical>``. A stub
made from a name with no date takes the date of a later one that has it.
"""

from __future__ import annotations

import dataclasses
import hashlib
import re
from collections.abc import Iterable
from datetime import date

from inforce.ingest.rbi_listings import ListingRow
from inforce.models import Doc, Stub, UnreadDoc
from inforce.refs import canonical_ref, find_refs


def wd_stub_id(source: str, day: date, title: str) -> str:
    """The id of a withdrawn-list row with no page: ``rbi:wd:<sha1(source|date|title)[:12]>``."""
    key = f"{source}|{day.isoformat()}|{title}"
    return "rbi:wd:" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def row_node_id(row: ListingRow) -> str:
    """The node a listing row names: its page if it links one, else a ``rbi:wd:`` id."""
    if row.page_kind and row.page_id:
        return f"rbi:{row.page_kind}:{row.page_id}"
    return wd_stub_id(row.source, row.date, row.title)


def ref_keys(line: str) -> list[str]:
    """Canonical refs in a ref line, read through ``find_refs`` (a line may carry words, as
    md12799's "Master Directions FIDD.CO.PSD..." or a list's "Notification No.DOR..."),
    so they match refs found in body text; a line with no recognisable ref counts whole."""
    return [canonical_ref(r) for r in (find_refs(line) or [line])]


def doc_ref_keys(doc: Doc) -> list[str]:
    """Canonical refs of a held document, line by line."""
    return [key for line in doc.refs for key in ref_keys(line)]


CITED = ("link", "ref", "page")  # stubs that no withdrawn list names
# "(Updated as on 10-10-2024)", "(updated upto 11-04-2016)" at the end of a row's title
UPDATED_TITLE = re.compile(r"\bupdated\s+(?:as\s+on|up\s?to)\b", re.IGNORECASE)
_SPELLING = re.compile(r"(.*?)([A-Z]?\d+)\.?/([\d.]+(?:\([A-Z]\)|\.[A-Z])?)/(\d{4}-\d{2})")


def spelling(key: str) -> tuple[tuple[str, str, str], str] | None:
    """A canonical department ref as ``((serial, file code, year), code letters)``, so that
    spellings that differ in punctuation, or in "No.", compare equal; None for other refs."""
    m = _SPELLING.fullmatch(key)
    if m is None:
        return None
    code = re.sub(r"[^A-Z0-9]", "", re.sub(r"NO[.:]?$", "", m.group(1)))
    return ((m.group(2), m.group(3), m.group(4)), code) if code else None


def _like(a: str, b: str) -> bool:
    """True if two titles share at least 80% of the shorter one's words ("pre-paid" is
    "prepaid")."""
    x, y = (set(re.findall(r"[a-z0-9]{3,}", t.lower().replace("-", ""))) for t in (a, b))
    return bool(x and y) and len(x & y) >= 0.8 * min(len(x), len(y))


class Nodes:
    """Held documents and stubs, with the alias and ref indexes used to resolve names."""

    def __init__(self, docs: Iterable[Doc], stubs: Iterable[Stub] = ()) -> None:
        self.docs: dict[str, Doc] = {d.doc_id: d for d in docs}
        self.stubs: dict[str, Stub] = {}
        self.alias: dict[str, str] = {}
        self.by_ref: dict[str, str] = {}
        self._spelled: dict[tuple[str, str, str], set[tuple[str, str]]] = {}
        # list stubs with neither a page nor a ref, by date, and those a ref was joined to
        self._unnumbered: dict[date, list[str]] = {}
        self._joined: set[str] = set()
        self.merged_rows = 0
        # merged rows that disagree with the stub's first row (which wins)
        self.conflicts = {"deferred": 0, "source": 0}
        for d in sorted(self.docs.values(), key=lambda d: d.doc_id):
            for key in doc_ref_keys(d):
                self._index(key, d.doc_id)
        for s in stubs:
            self._add(s)

    def _index(self, key: str, node: str) -> None:
        self.by_ref.setdefault(key, node)
        sp = spelling(key)
        if sp is not None:
            self._spelled.setdefault(sp[0], set()).add((sp[1], node))

    # ---- lookups

    def _other_spelling(self, key: str) -> str | None:
        """The one node that has ``key`` in another spelling (see the module docstring)."""
        sp = spelling(key)
        if sp is None:
            return None
        found = {node for code, node in self._spelled.get(sp[0], ())
                 if code.endswith(sp[1]) or sp[1].endswith(code)}
        return found.pop() if len(found) == 1 else None

    def resolve(self, node_id: str) -> str | None:
        """The node an id names: a held document, a stub, or the stub it is an alias of."""
        if node_id in self.docs or node_id in self.stubs:
            return node_id
        return self.alias.get(node_id)

    def stub_list(self) -> list[Stub]:
        return sorted(self.stubs.values(), key=lambda s: s.doc_id)

    # ---- making stubs

    def unread(self, page: UnreadDoc) -> str:
        """Mark the node of a page we fetched and could not read, with why. It gets a
        ``page`` stub if nothing else names it; that stub has no date, since the page
        states none."""
        nid = self.resolve(page.doc_id)
        if nid in self.docs:
            return nid
        if nid is None:
            nid = page.doc_id
            self._add(
                Stub(
                    doc_id=nid, source="page", ref=None, title=page.title, date=None,
                    department=None, page_id=int(nid.rsplit(":", 1)[1]),
                )
            )
        self.stubs[nid] = dataclasses.replace(self.stubs[nid], page_state=page.state)
        return nid

    def mark_listed(self, node_id: str, day: date | None, listed_on: date | None) -> None:
        """Record that RBI's Master Directions listing, first seen on ``listed_on``, shows
        ``node_id`` as current. ``day``, the row's date, dates a stub that has none."""
        stub = self.stubs.get(self.resolve(node_id) or "")
        if stub is not None and stub.source in CITED:
            self.stubs[stub.doc_id] = dataclasses.replace(
                stub, listed_on=listed_on, date=stub.date or day)

    def _hit(self, nid: str, day: date | None, ref: str | None = None) -> str:
        """``nid``, named again with the date ``day``. A cited stub made from a name with no
        date takes it; one that already has another date is marked (``Stub.dates_differ``).

        A list row that a ref was joined to keeps the list's date. If the ref comes with
        another date, the ref gets a marked stub of its own: the row is one circular, and
        which one the number names is not known."""
        stub = self.stubs.get(nid)
        if day is None or stub is None or stub.date == day:
            return nid
        if stub.source not in CITED:
            if nid not in self._joined or ref is None:
                return nid
            key = canonical_ref(ref)
            sid = f"rbi:ref:{key}"
            self._add(
                Stub(
                    doc_id=sid, source="ref", ref=ref, title=ref, date=min(day, stub.date),
                    department=None, page_id=None, dates_differ=True,
                )
            )
            self.by_ref[key] = sid
            return sid
        if stub.date is None:
            self.stubs[nid] = dataclasses.replace(stub, date=day)
        else:
            self.stubs[nid] = dataclasses.replace(stub, date=min(day, stub.date),
                                                  dates_differ=True)
        return nid

    def _add(self, stub: Stub) -> None:
        self.stubs[stub.doc_id] = stub
        if stub.ref:
            for key in ref_keys(stub.ref):
                self._index(key, stub.doc_id)
        for a in stub.aliases:
            self.alias.setdefault(a, stub.doc_id)

    def list_row(self, row: ListingRow, first_seen: date | None) -> str:
        """The list stub for a withdrawn-list row (made, or merged into an existing one)."""
        nid = row_node_id(row)
        old = self.stubs.get(nid)
        if old is not None:
            self.merged_rows += 1
            self.conflicts["deferred"] += row.deferred != old.deferred
            self.conflicts["source"] += row.source != old.source
            first = old.date is None or row.date < old.date
            day = row.date if first else old.date
            updated = old.updated
            if first or row.date == old.date:  # on one date, the original version is enough
                now = UPDATED_TITLE.search(row.title) is not None
                updated = now if first else old.updated and now
            aliases = list(old.aliases)
            own = set(ref_keys(old.ref)) if old.ref else set()
            for key in ref_keys(row.ref) if row.ref else []:
                # another spelling of the same page ("DoR(NBFC).PD.003/..." and
                # "DNBR.PD.003/..."): a body ref in it must reach this node, not a new one
                self._index(key, nid)
                if key not in own and self.by_ref[key] == nid:
                    alias = f"rbi:ref:{key}"
                    if alias not in aliases:
                        aliases.append(alias)
                        self.alias.setdefault(alias, nid)
            self.stubs[nid] = dataclasses.replace(old, date=day, aliases=aliases,
                                                  updated=updated)
            return nid
        self._add(
            Stub(
                doc_id=nid,
                source=row.source,  # type: ignore[arg-type]  # a wd_* source
                ref=row.ref,
                title=row.title,
                date=row.date,
                department=row.department,
                page_id=row.page_id,
                deferred=row.deferred,
                first_seen=first_seen,
                updated=UPDATED_TITLE.search(row.title) is not None,
            )
        )
        if row.ref is None and row.page_id is None:
            self._unnumbered.setdefault(row.date, []).append(nid)
        return nid

    def _unnumbered_row(self, title: str | None, day: date | None) -> str | None:
        """The one list row with no page and no ref that has this date and nearly this title.
        RBI's list of circulars withdrawn by the Regulations Review Authority gives many
        payment circulars so, and md12156 lists the same ones by number."""
        if title is None or day is None:
            return None
        found = [n for n in self._unnumbered.get(day, ()) if _like(title, self.stubs[n].title)]
        return found[0] if len(found) == 1 else None

    def page(self, kind: str, page_id: int, title: str, day: date | None) -> str:
        """A linked page: whatever it already resolves to, else a new ``link`` stub."""
        nid = f"rbi:{kind}:{page_id}"
        hit = self.resolve(nid)
        if hit is not None:
            return self._hit(hit, day)
        self._add(
            Stub(
                doc_id=nid, source="link", ref=None, title=title, date=day, department=None,
                page_id=page_id,
            )
        )
        return nid

    def ref(
        self, refs: list[str], link: str | None, title: str | None, day: date | None
    ) -> str:
        """A document named by one or more refs (the same document), maybe inside a link.

        A ref that resolves wins; else a link target that resolves; else a new ``ref``
        stub for the first ref, with the link target and the other refs as aliases.
        """
        keys = list(dict.fromkeys(canonical_ref(r) for r in refs))
        for key in keys:
            hit = self.by_ref.get(key) or self.resolve(f"rbi:ref:{key}")
            if hit is not None:
                return self._hit(hit, day, key)
        if link is not None:
            hit = self.resolve(link)
            if hit is not None:
                for key in keys:
                    self.by_ref.setdefault(key, hit)
                return self._hit(hit, day)
        for key in keys:
            hit = self._other_spelling(key)
            if hit is not None:
                self.by_ref[key] = hit
                alias, stub = f"rbi:ref:{key}", self.stubs.get(hit)
                if stub is not None:
                    self.alias.setdefault(alias, hit)
                    self.stubs[hit] = dataclasses.replace(stub, aliases=[*stub.aliases, alias])
                return self._hit(hit, day)
        row = self._unnumbered_row(title, day)
        if row is not None:
            names = ([link] if link else []) + [f"rbi:ref:{k}" for k in keys]
            for key in keys:
                self._index(key, row)
            for a in names:
                self.alias.setdefault(a, row)
            self._joined.add(row)
            self.stubs[row] = dataclasses.replace(
                self.stubs[row], aliases=[*self.stubs[row].aliases, *names])
            return row
        sid = f"rbi:ref:{keys[0]}"
        aliases = ([link] if link else []) + [f"rbi:ref:{k}" for k in keys[1:]]
        self._add(
            Stub(
                doc_id=sid, source="ref", ref=refs[0], title=title or refs[0], date=day,
                department=None, page_id=None, aliases=aliases,
            )
        )
        for key in keys:
            self.by_ref[key] = sid
        return sid
