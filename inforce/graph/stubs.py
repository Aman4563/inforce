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
- a linked page with no ref becomes a ``link`` stub, titled from the link text.

The first stub made for an id wins; a later list row with the same id is merged into it
(counted in ``merged_rows``), keeping the first title and the earliest date. The merged
row's own ref, if it is spelled differently, becomes an alias ``rbi:ref:<canonical>``.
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
_SPELLING = re.compile(r"(.*?)([A-Z]?\d+)\.?/([\d.]+(?:\([A-Z]\)|\.[A-Z])?)/(\d{4}-\d{2})")


def spelling(key: str) -> tuple[tuple[str, str, str], str] | None:
    """A canonical department ref as ``((serial, file code, year), code letters)``, so that
    spellings that differ in punctuation, or in "No.", compare equal; None for other refs."""
    m = _SPELLING.fullmatch(key)
    if m is None:
        return None
    code = re.sub(r"[^A-Z0-9]", "", re.sub(r"NO[.:]?$", "", m.group(1)))
    return ((m.group(2), m.group(3), m.group(4)), code) if code else None


class Nodes:
    """Held documents and stubs, with the alias and ref indexes used to resolve names."""

    def __init__(self, docs: Iterable[Doc], stubs: Iterable[Stub] = ()) -> None:
        self.docs: dict[str, Doc] = {d.doc_id: d for d in docs}
        self.stubs: dict[str, Stub] = {}
        self.alias: dict[str, str] = {}
        self.by_ref: dict[str, str] = {}
        self._spelled: dict[tuple[str, str, str], set[tuple[str, str]]] = {}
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

    def mark_listed(self, node_id: str) -> None:
        """Record that RBI's Master Directions listing shows ``node_id`` as current."""
        stub = self.stubs.get(self.resolve(node_id) or "")
        if stub is not None and stub.source in CITED:
            self.stubs[stub.doc_id] = dataclasses.replace(stub, listed=True)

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
            day = row.date if old.date is None or row.date < old.date else old.date
            aliases = list(old.aliases)
            own = set(ref_keys(old.ref)) if old.ref else set()
            for key in ref_keys(row.ref) if row.ref else []:
                # another spelling of the same page ("DoR(NBFC).PD.003/..." and
                # "DNBR.PD.003/..."): a body ref in it must reach this node, not a new one
                if key not in own and self.by_ref.setdefault(key, nid) == nid:
                    alias = f"rbi:ref:{key}"
                    if alias not in aliases:
                        aliases.append(alias)
                        self.alias.setdefault(alias, nid)
            self.stubs[nid] = dataclasses.replace(old, date=day, aliases=aliases)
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
            )
        )
        return nid

    def page(self, kind: str, page_id: int, title: str, day: date | None) -> str:
        """A linked page: whatever it already resolves to, else a new ``link`` stub."""
        nid = f"rbi:{kind}:{page_id}"
        hit = self.resolve(nid)
        if hit is not None:
            return hit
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
                return hit
        if link is not None:
            hit = self.resolve(link)
            if hit is not None:
                for key in keys:
                    self.by_ref.setdefault(key, hit)
                return hit
        for key in keys:
            hit = self._other_spelling(key)
            if hit is not None:
                self.by_ref[key] = hit
                alias, stub = f"rbi:ref:{key}", self.stubs.get(hit)
                if stub is not None:
                    self.alias.setdefault(alias, hit)
                    self.stubs[hit] = dataclasses.replace(stub, aliases=[*stub.aliases, alias])
                return hit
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
