"""Stub ids and the node index the extractors resolve names against.

A name in the evidence (a ref, a link, a listing row) resolves, in this order, to a held
document, an existing stub or one of its aliases, or a new stub:

- a withdrawn-list row becomes a list stub, ``rbi:nt:<id>``/``rbi:md:<id>`` when it links a
  page and ``rbi:wd:<sha1(source|date|title|number)[:12]>`` when it does not. A list stub is
  made even when a held document has the same id, and readers of the graph let the Doc win;
- a ref that resolves to nothing becomes a ``ref`` stub ``rbi:ref:<canonical_ref>``. If the
  ref sits inside a link to a page we do not hold, that page is an alias of the ref stub,
  not a second node (PSL 2020 is one node, ``rbi:md:11959`` its alias);
- RBI spells one ref several ways ("DNBS.PD/CC.No.130/..." on its list, "DNBS (PD) CC No 130"
  or a bare "CC.No.130" in a page). A ref no node has exactly goes to the one node with the
  same serial, file code and year whose department code is the same letters, or ends with
  them (or the other way round). If two nodes fit, it goes to neither;
- some list rows give a date and a subject and no number. A ref nothing else has, cited with
  that date and nearly that subject, is matched to that row (``Nodes.settle``);
- a page linked under a ref that is already known becomes another name for that document, if
  every ref linking it names the same one;
- a linked page with no ref becomes a ``link`` stub, titled from the link text.

The first stub made for an id wins; a later list row with the same id is merged into it
(counted in ``merged_rows``), keeping the first title and the earliest date. The merged
row's own ref, if it is spelled differently, becomes an alias ``rbi:ref:<canonical>``. A stub
made from a name with no date takes the date of a later one that has it.

Which document a name means must not depend on which page is read first. The extractor first
collects every citation (``Mentions``), ``Nodes.settle`` decides what they all name, going
through them by what they say and never by where they stand, and only then are edges made.
"""

from __future__ import annotations

import dataclasses
import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from inforce.ingest.rbi_listings import ListingRow
from inforce.ingest.rbi_pages import DATE
from inforce.models import Doc, Stub, UnreadDoc
from inforce.refs import canonical_ref, find_ref_spans, find_refs


def wd_stub_id(source: str, day: date, title: str, ref: str | None) -> str:
    """The id of a withdrawn-list row with no page: ``rbi:wd:<sha1(source|date|title|number)[:12]>``.

    RBI issues one text to several kinds of lenders on one day, each time under another number, so
    the number belongs to what a circular is. Its letters and digits count, not how RBI spaces
    them; a row that has none does without."""
    number = re.sub(r"[^A-Z0-9]", "", (ref or "").upper())
    key = "|".join([source, day.isoformat(), title, *([number] if number else [])])
    return "rbi:wd:" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def row_node_id(row: ListingRow) -> str:
    """The node a listing row names: its page if it links one, else a ``rbi:wd:`` id."""
    if row.page_kind and row.page_id:
        return f"rbi:{row.page_kind}:{row.page_id}"
    return wd_stub_id(row.source, row.date, row.title, row.ref)


def _subject(title: str) -> set[str]:
    return set(re.findall(r"[a-z]{4,}", title.lower()))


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


MATCHED_BY = "date and subject"  # Evidence.matched_by, for a ref matched to such a list row
# The codes in the refs of each department RBI's lists name: those its numbered rows carry (a
# handful of strays apart), or, for a department whose rows have no numbers, its own code and
# those of the departments it replaced.
_DEPARTMENT_CODES = {
    "Department of Payment and Settlement Systems": {"DPSS"},
    "Department of Regulation": {
        "DOR", "DBR", "DBOD", "DNBR", "DNBS", "DCBR", "UBD", "RPCD", "DBS"},
    "Department of Supervision": {
        "DOS", "DBS", "DNBS", "DCBS", "DCBR", "UBD", "DBOD", "RPCD"},
    "Financial Inclusion and Development Department": {"FIDD", "RPCD"},
    "Department of Currency Management": {"DCM"},
    "Financial Markets Regulation Department": {"FMRD", "IDMD", "FMD"},
    "Foreign Exchange Department": {"FED"},
    "Department of Government and Bank Accounts": {"DGBA"},
}
_CODES = sorted(set().union(*_DEPARTMENT_CODES.values()), key=len, reverse=True)
_CODE = re.compile(rf"(?<![A-Z])({'|'.join(_CODES)})(?=NO\b|NO\.|[^A-Z]|$)")


def _of_department(key: str, department: str | None) -> bool:
    """False if ``key`` carries another department's code than ``department``'s; True if it
    carries one of its codes, or if either is not known."""
    codes = _DEPARTMENT_CODES.get(department or "")
    m = _CODE.search(key.split("/", 1)[0])
    return codes is None or m is None or m.group(1) in codes


@dataclass(frozen=True)
class Mention:
    """One citation: the refs of a document, maybe inside a link, or a link alone."""

    refs: tuple[str, ...]
    link: str | None
    title: str | None
    day: date | None

    @property
    def keys(self) -> list[str]:
        return list(dict.fromkeys(canonical_ref(r) for r in self.refs))


# What a title says besides a subject: "RBI circular ... dated March 31, 2021"
_NOT_SUBJECT = re.compile(
    rf"{DATE}|\b(?:rbi|master|circulars?|directions?|notifications?|dated|vide|no)\b",
    re.IGNORECASE)


def _titled(title: str | None) -> int:
    """How good a title is for a node: 2 a subject, 1 a subject with the number in it, 0
    nothing but the number and its date."""
    spans = find_ref_spans(title or "")
    rest = title or ""
    for a, b, _ in reversed(spans):
        rest = f"{rest[:a]} {rest[b:]}"
    words = re.findall(r"[^\W\d_]{3,}", _NOT_SUBJECT.sub(" ", rest))
    return 0 if len(words) < 2 else 1 if spans else 2


def _by_content(m: Mention) -> tuple:
    """An order of citations that is theirs alone: refs before bare links, a real subject
    before a repeated ref, a dated one before an undated one, the fuller ref before the
    shorter, a department's before the "RBI/" one."""
    fuller = [(k.startswith("RBI/"), -len(k), k) for k in m.keys]
    return (not m.refs, -_titled(m.title), m.day is None, m.link is None, fuller, m.refs,
            m.title or "", m.day or date.min, m.link or "")


def _same_ref(a: Mention, b: Mention) -> bool:
    """True if two citations share a ref, or have one ref in two spellings."""
    if set(a.keys) & set(b.keys):
        return True
    x, y = ([sp for k in m.keys if (sp := spelling(k))] for m in (a, b))
    return any(p[0] == q[0] and (p[1].endswith(q[1]) or q[1].endswith(p[1]))
               for p in x for q in y)


class Mentions:
    """Stands in for ``Nodes`` while the citations of all documents are collected."""

    def __init__(self, docs: Iterable[Doc]) -> None:
        self.docs = {d.doc_id: d for d in docs}
        self.stubs: dict[str, Stub] = {}
        self.found: list[Mention] = []

    def resolve(self, node_id: str) -> str | None:
        return node_id if node_id in self.docs else None

    def matched(self, node_id: str) -> bool:
        return False

    def page(self, kind: str, page_id: int, title: str, day: date | None) -> str:
        nid = f"rbi:{kind}:{page_id}"
        self.found.append(Mention((), nid, title, day))
        return nid

    def ref(self, refs: list[str], link: str | None, title: str | None,
            day: date | None) -> str:
        self.found.append(Mention(tuple(refs), link, title, day))
        return f"rbi:ref:{canonical_ref(refs[0])}"


class Nodes:
    """Held documents and stubs, with the alias and ref indexes used to resolve names."""

    def __init__(self, docs: Iterable[Doc], stubs: Iterable[Stub] = ()) -> None:
        self.docs: dict[str, Doc] = {d.doc_id: d for d in docs}
        self.stubs: dict[str, Stub] = {}
        self.alias: dict[str, str] = {}
        self.by_ref: dict[str, str] = {}
        self._spelled: dict[tuple[str, str, str], set[tuple[str, str]]] = {}
        # list stubs with neither a page nor a ref, by date, and the refs matched to one
        self._unnumbered: dict[date, list[str]] = {}
        self._row_of: dict[str, str] = {}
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

    def _also(self, nid: str, name: str) -> None:
        """Make ``name`` an alias of the stub ``nid``, unless it names something already."""
        stub = self.stubs.get(nid)
        if stub is not None and self.resolve(name) is None:
            self.stubs[nid] = dataclasses.replace(stub, aliases=[*stub.aliases, name])
            self.alias[name] = nid

    def _hit(self, nid: str, day: date | None) -> str:
        """``nid``, named again with the date ``day``. A cited stub made from a name with no
        date takes it; one that already has another date is marked (``Stub.dates_differ``)."""
        stub = self.stubs.get(nid)
        if day is None or stub is None or stub.date == day or stub.source not in CITED:
            return nid
        self.stubs[nid] = dataclasses.replace(
            stub, date=min(day, stub.date or day),
            dates_differ=stub.dates_differ or stub.date is not None)
        return nid

    def _add(self, stub: Stub) -> None:
        self.stubs[stub.doc_id] = stub
        if stub.ref:
            for key in ref_keys(stub.ref):
                self._index(key, stub.doc_id)
        for a in stub.aliases:
            self.alias.setdefault(a, stub.doc_id)

    def _names_another(self, row: ListingRow, nid: str) -> bool:
        """True if a row links the page of another circular than its own, so that its number is not one of that page:
        a list has "Opening of Current Accounts by Banks" of 2 July 2015 with a link to the master circular nt:9829
        of the day before. Neither the day is the page's then, nor a word of the subject, and the page doesn't have
        the number."""
        doc = self.docs.get(nid)
        if doc is None or not row.ref or row.date == doc.issued or _subject(row.title) & _subject(doc.title):
            return False
        return not {*ref_keys(row.ref)} & {canonical_ref(r) for p in doc.paragraphs for r in find_refs(p.text)}

    def list_row(self, row: ListingRow, first_seen: date | None) -> str:
        """The list stub for a withdrawn-list row (made, or merged into an existing one)."""
        nid = row_node_id(row)
        if self._names_another(row, nid):
            row = dataclasses.replace(row, ref=None)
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
                ref=row.ref or None,
                title=row.title,
                date=row.date,
                department=row.department,
                page_id=row.page_id,
                deferred=row.deferred,
                first_seen=first_seen,
                updated=UPDATED_TITLE.search(row.title) is not None,
            )
        )
        if not row.ref and row.page_id is None:
            self._unnumbered.setdefault(row.date, []).append(nid)
        return nid

    # ---- list rows that give no number

    def _fits(self, row: str, m: Mention) -> bool:
        stub = self.stubs[row]
        return (m.title is not None and m.day == stub.date and _like(m.title, stub.title)
                and all(_of_department(k, stub.department) for k in m.keys))

    def matched(self, node_id: str) -> bool:
        """True if ``node_id`` is a list row a ref was matched to by date and subject."""
        return node_id in self._row_of.values()

    def settle(self, mentions: Iterable[Mention]) -> None:
        """Decide what all of ``mentions`` name, before any edge is made. The outcome does
        not depend on their order.

        A ref nothing else has is a list row with no number if it is cited with the row's
        date and nearly its subject, no code in it is another department's, and nothing else
        fits: no second row for the ref, no second ref for the row (two spellings of one ref
        are one), and no circular we hold or RBI lists by number. RBI's list of circulars withdrawn by the Regulations Review Authority gives
        many payment circulars so, and md12156 lists the same ones by number.

        If the ref is cited with another date too, it may be two circulars. It then has a stub
        of its own, marked ``dates_differ``; only the citations that fit the row are the row."""
        ms = sorted(set(mentions), key=_by_content)
        self._match_rows(ms)
        for m in ms:
            if m.refs:
                self.ref(list(m.refs), m.link, m.title, m.day)
        self._link_names(ms)
        for m in ms:
            if not m.refs:
                self._page(m.link or "", m.title or "", m.day)

    def _match_rows(self, ms: list[Mention]) -> None:
        free = [m for m in ms if m.refs and self._known(m) is None]
        # every circular whose number is known counts too, cited or not: the row may be its
        known = [m for m in ms if m.refs and self._known(m) is not None]
        known += [Mention(tuple(d.refs), None, d.title, d.issued) for d in self.docs.values()]
        known += [Mention((t.ref,) if t.ref else (), None, t.title, t.date)
                  for t in self.stubs.values() if t.ref or t.page_id is not None]
        dated: dict[date, list[Mention]] = {}
        for m in known:
            if m.day is not None:
                dated.setdefault(m.day, []).append(m)
        claims: list[tuple[str, Mention]] = []
        for m in free:
            rows = [r for r in self._unnumbered.get(m.day, ()) if self._fits(r, m)] \
                if m.day is not None else []
            claims += [(r, m) for r in rows]
        for row in sorted({r for r, _ in claims}):
            mine = [m for r, m in claims if r == row]
            rivals = [m for r, m in claims if (r == row) != _same_ref(m, mine[0])]
            if rivals or any(self._fits(row, m) for m in dated.get(mine[0].day, ())):
                continue  # another circular for this row, or another row for this ref
            cited = [m for m in free if _same_ref(m, mine[0])]
            days = {m.day for m in cited if m.day is not None}
            keys = list(dict.fromkeys(k for m in cited for k in m.keys))
            names = [f"rbi:ref:{k}" for k in keys]
            for k in keys:
                self._row_of[k] = row
            if len(days) == 1:
                for k in keys:
                    self._index(k, row)
            else:
                first = cited[0].refs[0]
                self._add(Stub(
                    doc_id=names[0], source="ref", ref=first, title=first, date=min(days),
                    department=None, page_id=None, aliases=names[1:], dates_differ=True))
            self.stubs[row] = dataclasses.replace(self.stubs[row], aliases=names)
            for n in names:
                self.alias.setdefault(n, row)

    def _known(self, m: Mention) -> str | None:
        """What a ref, its link or another spelling of it already names, if anything."""
        for key in m.keys:
            hit = self.by_ref.get(key) or self.resolve(f"rbi:ref:{key}")
            if hit is not None:
                return hit
        hit = self.resolve(m.link) if m.link is not None else None
        return hit or next((h for h in map(self._other_spelling, m.keys) if h), None)

    def _link_names(self, ms: list[Mention]) -> None:
        """Keep a page linked under a ref that is already known as a name for its document,
        when the refs that link it all name that one."""
        named: dict[str, set[str]] = {}
        for m in ms:
            if m.refs and m.link is not None:
                node = self.ref(list(m.refs), m.link, m.title, m.day)
                named.setdefault(m.link, set()).add(node)
        for link, nodes in named.items():
            if self.resolve(link) is not None or len(nodes) > 1:
                continue
            node = nodes.pop()
            if node in self.stubs:
                self._also(node, link)
                continue
            # a held document has no aliases: a stub of the page's id carries its name
            doc = self.docs[node]
            self._add(Stub(doc_id=link, source="link", ref=None, title=doc.title,
                           date=doc.issued, department=None,
                           page_id=int(link.rsplit(":", 1)[1]), aliases=[node]))

    def page(self, kind: str, page_id: int, title: str, day: date | None) -> str:
        """A linked page: whatever it already resolves to, else a new ``link`` stub."""
        return self._page(f"rbi:{kind}:{page_id}", title, day)

    def _page(self, nid: str, title: str, day: date | None) -> str:
        hit = self.resolve(nid)
        if hit is not None:
            return self._hit(hit, day)
        self._add(
            Stub(
                doc_id=nid, source="link", ref=None, title=title, date=day, department=None,
                page_id=int(nid.rsplit(":", 1)[1]),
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
        m = Mention(tuple(refs), link, title, day)
        keys = m.keys
        for row in dict.fromkeys(self._row_of[k] for k in keys if k in self._row_of):
            if self._fits(row, m):
                return row
        for key in keys:
            hit = self.by_ref.get(key) or self.resolve(f"rbi:ref:{key}")
            if hit is not None:
                for other in keys:
                    if other not in self.by_ref and self._other_spelling(other) in (None, hit):
                        self._index(other, hit)
                        self._also(hit, f"rbi:ref:{other}")
                return self._hit(hit, day)
        if link is not None:
            hit = self.resolve(link)
            if hit is not None:
                for key in keys:
                    self._index(key, hit)
                    self._also(hit, f"rbi:ref:{key}")
                return self._hit(hit, day)
        for key in keys:
            hit = self._other_spelling(key)
            if hit is not None:
                self.by_ref[key] = hit
                self._also(hit, f"rbi:ref:{key}")
                return self._hit(hit, day)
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
