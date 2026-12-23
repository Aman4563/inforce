"""Which document an amendment amends, and what says so.

RBI words this in several ways, and "Please refer to ..." is not one of them: that sentence may
name a sister amendment issued the same day. So the target is read from the **amending
statement**: "These Amendment Directions modify the <title> Directions, 2025 as under", or in
older notifications "hereby directs that the said directions contained in Notification No.
DFC.119/DG(SPT)-98 dated January 31, 1998 shall stand amended". If it says only "the Directions",
the sentence that defines those words is read with it ("... Directions, 2025 (hereinafter
referred to as 'the Directions')"). A page may hold several notifications, each with a statement
of its own (``statements``).

**Signs.** Each fact that names a document is a sign, and stands on its own:

- ``title``: the amendment's own title without the words that make it an amendment;
- ``named``: the title of the Directions written in the statement;
- ``number``: the notification number written in the statement;
- ``dated``: that number's date is the document's date of issue;
- ``link``: the page the statement links, one sign whatever its text says. A link to another
  amendment is never a sign;
- ``note``: the document's own endnotes say that this amendment changed it ("1 Inserted with
  effect from July 1, 2026, vide ...").

**Rules**, in order: the title (``title``, else ``named``), the number, the link. The first that
names a document makes the edge, and is kept in ``Edge.extractor``. Titles must be equal once
case, spaces and punctuation are gone; words in common are not enough, since "Credit Risk
Management" and "Concentration Risk Management" are two Directions. There is no target, only a
reason, when

- two signs name different documents, or one names several. Titles are looked up among the held
  Directions, RBI's list of Master Directions and its lists of withdrawn circulars;
- nothing names a document we hold or have on a list of RBI's. A linked page that is not held
  counts if the link's title is the amendment's own;
  RBI's withdrawn lists have many rows of one title, each with a number of its own. So a title
  written next to a number is compared with the document of that number, and if they agree the
  edge is one of the number, which the title confirms;
- only one sign names it. Nothing else would confirm the edge, and the rule that made an edge
  may not vouch for it. The verifier (inforce.graph.verify) asks for a second sign of its own.
"""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=224&Mode=0

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date
from itertools import combinations

from inforce.graph.amend_clauses import (
    ACTIVE,
    clauses_of,
    conflict,
    context_of,
    known_clause,
    named_parts,
    read_clause,
)
from inforce.graph.amend_lines import at_once, plain
from inforce.graph.clauses import in_effect, page_parts, sentences
from inforce.ingest.rbi_pages import DATE, parse_date
from inforce.models import Doc, Paragraph, Stub

_SAID = {"title": "own title", "named": "title in the text", "number": "number", "link": "link"}
RULES = {"title": "title", "named": "title", "number": "number", "link": "link"}
AMENDMENT_TITLE = re.compile(r"\bamendments?\b", re.IGNORECASE)
STATEMENT = re.compile(
    r"\b(?:these|the)\s+(?:amendment\s+)?directions\s+(?:shall\s+)?(?:modif(?:y|ies)|amend)\b"
    r"|\bdirections(?:,\s*\d{4})?\s+are\s+amended\s+as\b"
    r"|\bdirects?\s+that\s+the\b.*\bdirections\b.*\bamended\b"
    r"|\bamend\s+the\b.*\bdirections\b[^.]*\bas\s+(?:specified\s+below|follows)\b"
    r"|\bhereby,?\s+(?:amends\b|makes\s+the\s+following\s+amendments\b)", re.IGNORECASE | re.DOTALL)
_DEFINED = re.compile(
    r"\bhere(?:in)?after\s+(?:referred|called)\b[^)]*\bdirections?\b", re.IGNORECASE)
_MODERN = re.compile(
    r"Reserve Bank of India\s*(?:of India\s*)?\((?P<name>(?:[^()]|\([^()]*\))+)\)"
    r"(?P<rest>[^().;]{0,12}(?:\(?\w*\s*Amendment\)?)?[^().;]{0,14}?)\s*(?:Directions|Guidelines)"
    r"(?:,\s*(?P<year>\d{4}))?", re.IGNORECASE)
_OLDER = re.compile(
    r"(?:\bamend(?:ing)?\s+(?:the\s+)?|^)(?P<name>(?:(?!\bamend).){6,160}?)\s*\(\s*Reserve\s+Bank\s*\)"
    r"\s*Directions?,?\s*(?P<year>\d{4})", re.IGNORECASE)
_PLAIN = re.compile(r"(?:^|')(?P<name>[A-Z][^']{6,120}?)\s*Directions,\s*(?P<year>\d{4})")
_LEAD = re.compile(
    r"^[\s\"']*(?:amendments?\s+to\s+(?:the\s+)?)?(?:the\s+)?(?:master\s+directions?\s*-?\s*)?",
    re.IGNORECASE)
# a row of a withdrawn list: "Amended upto 30.06.2005 - Schedule : <title>"
_ROW = re.compile(r"^\s*amended\s+up\s?to\s+[\d.\- ]*\d\s*[-:]\s*(?:(?:schedules?|master\s+circular)"
                  r"\s*[-:]\s*)?", re.IGNORECASE)
_SHORT = (("RNBC", "Residuary Non-Banking Companies"), ("NBFC", "Non-Banking Financial Companies"))
_CALLED = re.compile(r"\b(?:shall|may)\s+be\s+(?:known|called|cited)\b(?:\s+as)?", re.IGNORECASE)
# an endnote on a past change: "1 Inserted with effect from ...", also "8 Paras 15A and 15B
# inserted vide circular ..." and, with the space lost, "49Inserted vide Notification ..."
NOTE = re.compile(
    r"\d{1,3}\s*(?:I?nserted|Substituted|Deleted|Omitted|Added|Amended|Modified|Replaced|Introduced"
    r"|Repealed)\b|\d{1,3}\s*[A-Z][^.]{0,120}\b(?:inserted|substituted|deleted|omitted|introduced"
    r"|renumbered)\b[^.]{0,40}\bvide\b")
_AMENDING = re.compile(
    r"\(?\b(?:(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+)?amendment\b\)?",
    re.IGNORECASE)
_NUMBER = re.compile(
    r"\bNotification\s*(?:Nos?\b\s*\.?)?\s*(?P<no>D[A-Z]{2,4}\b(?:(?!dated)[^,;]){3,45}?)"
    rf"\s*(?:dated\s+(?:the\s+)?(?P<day>{DATE})?|[,;]|$)", re.IGNORECASE)
_NO = re.compile(r"\bNos?\b\.?|\bNotification\b|[^A-Za-z0-9]", re.IGNORECASE)
_ANY_DATE = re.compile(DATE, re.IGNORECASE)
_FROM = re.compile(rf"\bwith\s+effect\s+from\s+({DATE})", re.IGNORECASE)
# Wording a page may use when it amends something, whatever it says about what.
_LIKE_A_CLAUSE = re.compile(
    r"\bpara(?:graph)?s?\b[^.]{0,60}\bshall\s+(?:be|stand)\s+"
    r"(?:substituted|deleted|omitted|replaced|inserted|amended|modified)"
    r"|\bfollowing\b[^.]{0,30}shall\s+be\s+(?:inserted|substituted)", re.IGNORECASE)


@dataclass(frozen=True)
class Statement:
    """An amending statement, and the paragraphs it governs: ``doc.paragraphs[at:end]``."""

    at: int
    end: int
    said: tuple[tuple[Paragraph, int, int], ...]  # where the amended document is named
    effective: date
    alone: bool  # the page has no other, so the page's own title is about this one
    # no plain line of the page says from when: ``effective`` is its own date, or one that is
    # given with more ("January 1, 2027, except clause 4(2), ...")
    assumed: bool = False


@dataclass(frozen=True)
class Target:
    """``node`` is None if the target is not settled, and ``reason`` says why. ``unsure`` lists
    what the signs did name, for a person to look at."""

    node: str | None
    rule: str | None
    signs: tuple[str, ...]
    reason: str = ""
    unsure: tuple[str, ...] = ()


def title_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def direction_title(text: str) -> tuple[str, str | None, bool] | None:
    """The first Directions named in ``text``: its key, its year, and if it is an amendment."""
    for pattern in (_MODERN, _OLDER, _PLAIN):
        m = pattern.search(text)
        if m is not None:
            rest = m.groupdict().get("rest") or ""
            name = _LEAD.sub("", m["name"]) + _AMENDING.sub("", rest)
            return title_key(name), m["year"], AMENDMENT_TITLE.search(rest) is not None
    return None


def row_title(title: str) -> str | None:
    """The key of the Directions that a row of a withdrawn list names, however it does."""
    text = _ROW.sub("", title)
    for short, long in _SHORT:
        text = re.sub(rf"\b{short}\b", long, text)
    return own_title(text)


def titles_of(doc: Doc) -> set[str]:
    """The key of ``doc``'s title, and of the one it gives itself ("shall be known as ...")."""
    out = {own_title(doc.title)}
    for p in doc.paragraphs[:40]:
        m = _CALLED.search(p.text)
        found = direction_title(p.text[m.end():]) if m else None
        out.add(found[0] if found is not None and not found[2] else None)
    return {k for k in out if k}


def own_title(title: str) -> str | None:
    """The key of what an amendment's title says it amends, or a Direction's own."""
    found = direction_title(re.sub(r"Directions,\s*Amendment", "Amendment", title))
    return found[0] if found else None


def number_key(text: str) -> str:
    """A notification number without its punctuation: "DFC.119/DG(SPT)-98" and "DFC. 119
    /DG(SPT)/98" are one. Nothing else is evened out: "DNBC.39" is not "DFC.39"."""
    return _NO.sub("", text).upper()


def _numbers(text: str) -> list[tuple[str, date | None]]:
    out = []
    for m in _NUMBER.finditer(text):
        try:
            day = parse_date(m["day"]) if m["day"] else None
        except ValueError:
            day = None
        out.append((number_key(m["no"]), day))
    return out


_OPENS = re.compile(r"[:\u2013-]\s*$")


def _announced(opener: str, text: str) -> bool:
    """True if ``text``, printed without quotation marks, begins as the clause above it says that
    the new text does: with its number, or as the proviso, explanation or note it adds. A number up
    to 10 may be that of the page's own next line."""
    if text.count('"') % 2:
        return False
    for word, begins in (("proviso", "Provided "), ("explanation", "Explanation"), ("note", "Note")):
        if text.startswith(begins) and re.search(rf"\b{word}\b", opener, re.IGNORECASE):
            return True
    m = re.match(r"(\d{1,3})([A-Z]{0,2})(?:\.|\s*\()", text)
    return m is not None and (int(m[1]) > 10 or m[2] != "") and any(
        x.first == m[1] + m[2] for x in named_parts(opener))


def outside_quotes(paragraphs: list[Paragraph]) -> list[bool]:
    """For each paragraph, whether it is the page's own words, not new text it quotes."""
    out, quoted = [], False
    opener = ""  # the clause that announces what comes next: "Paragraph 8A shall be inserted as under:"
    for p in paragraphs:
        text = p.text.strip()
        if quoted and restarts(text):
            quoted = False
        if not quoted and opener and _announced(opener, text):
            out.append(False)
            continue
        out.append(not quoted and not text.startswith('"'))
        opener = text if out[-1] and _OPENS.search(text) and any(
            read_clause(text[a:b]) for a, b in sentences(text)) else ""
        if not out[-1] and text.count('"') % 2:  # a quotation inside one paragraph changes nothing
            quoted = not quoted
    return out


# An amendment's own clause, "(2) Para 27 shall be substituted ...": never quoted text. If one
# stands inside a quote, the quote's closing mark was lost.
_RESTART = re.compile(
    r"\(\w{1,4}\)\s+para(?:graph)?\s+\d{1,3}[A-Z]?\b[^\"]*?\bshall\s+be\b", re.IGNORECASE)


def restarts(text: str) -> bool:
    return _RESTART.match(text) is not None or STATEMENT.search(text) is not None


def statements(doc: Doc) -> list[Statement]:
    """The amending statements of ``doc``, in order. None if it amends nothing."""
    paras = doc.paragraphs
    plain_ = outside_quotes(paras)
    at = [i for i, p in enumerate(paras)
          if plain_[i] and p.kind != "table_row" and STATEMENT.search(p.text)
          and not p.text.lstrip().lower().startswith(("consequent", "the above"))]
    out = []
    given = doc.effective is not None and any(
        doc.effective in dates_in(p.text[a:b]) and _BINDS.search(p.text[a:b])
        and plain(p.text[a:b], doc.effective)
        for p, own in zip(paras, plain_, strict=True) if own and p.kind != "table_row"
        for a, b in sentences(p.text))
    for n, i in enumerate(at):
        p = paras[i]
        said = [(p, 0, len(p.text))]
        if direction_title(p.text) is None and not _numbers(p.text):
            said = _defined(paras[: i]) or said
        m = _FROM.search(p.text)
        out.append(Statement(
            i, at[n + 1] if n + 1 < len(at) else len(paras), tuple(said),
            parse_date(m[1]) if m else in_effect(doc), len(at) == 1,
            m is None and not given))
    return out


_NEAR = 90  # characters


def later_dates(doc: Doc, after: date) -> list[date]:
    """The dates after ``after`` that the page gives near "applicable", "effect" or "force", in
    its own words. They are only logged: a page may word a later start in other ways."""
    found: set[date] = set()
    for p in own_words(doc):
        for m in _ANY_DATE.finditer(p.text) if p is not None and p.kind != "table_row" else ():
            if _BINDS.search(p.text[max(0, m.start() - _NEAR) : m.end() + _NEAR]):
                found |= {d for d in dates_in(m[0]) if d > after}
    return sorted(found)


def undated(doc: Doc, st: Statement) -> bool:
    """True if no plain line of the page says when the changes of ``st`` take effect: neither a
    date, nor "immediate", nor its date of issue."""
    return st.assumed and not any(
        at_once(p.text[a:b], linked_page(st) if p is doc.paragraphs[st.at] else None)
        for p in own_words(doc) if p is not None and p.kind != "table_row"
        for a, b in sentences(p.text))


def date_in_doubt(doc: Doc, effective: date, target: Doc) -> bool:
    """True if what ``doc`` changes in ``target`` from ``effective`` may start later (``undated``).
    An endnote of ``target`` that names ``doc`` settles it: the change is in the wording."""
    return any(s.effective == effective and undated(doc, s) for s in statements(doc)
               ) and not notes_name(target, doc.doc_id)


def not_noted(doc: Doc, target: Doc) -> bool:
    """True if ``target`` has endnotes that name the amendments it has, and none names ``doc``."""
    return any(named for _, named in endnotes(target)) and not notes_name(target, doc.doc_id)


_HEADER = re.compile(r"[:,\-\u2013]\s*$|\bfollowing\b|\bas\s+(?:under|below|follows)\b", re.IGNORECASE)
# what such a line says besides the title: a change, or nothing at all
_CHANGES = re.compile(
    r"\b(?:chang|amend|modif|substitut|insert|delet|replac)|^\s*(?:\(?\w{1,5}[.)]\s*)?in\b",
    re.IGNORECASE)
# a title that is only cited: "as defined in <title>", "shall comply with <title>"
_CITED = re.compile(
    r"\b(?:defined|specified|prescribed|provided|contained|given|laid\s+down|mentioned)\s+(?:in|under)"
    r"\s+(?:the\s+)?$|\b(?:in\s+terms\s+of|as\s+per|under|in\s+accordance\s+with|compl\w+\s+with"
    r"|(?:paragraphs?|chapter|section|annex)\b[^.]{0,60}\bof)\s+(?:the\s+)?$", re.IGNORECASE)
_TOP = re.compile(r"\s*(\d{1,2})\.\s")


def header_over(doc: Doc, at: int) -> tuple[Paragraph | None, bool]:
    """The line above the paragraph at ``at`` that names other Directions for the clauses under
    it ("5. In the <title> Directions, 2025, the following changes shall be made:"), and
    whether it still governs: not once a number of its own level ("6.") has come."""
    st = governing(doc, at)
    if st is None:
        return None, False
    own = own_words(doc)
    for i in range(at, st.at, -1):
        p = own[i]
        if p is None or not is_header(p):
            continue
        level = _TOP.match(p.text)
        between = [q for q in own[i + 1 : at + 1] if q is not None]
        return p, not (level and any(_TOP.match(q.text) for q in between))
    return None, False


_SAYS = re.compile(r"\b(?:shall|will|would|is|are|was|were|has|have)\b", re.IGNORECASE)


def is_header(p: Paragraph) -> bool:
    """True if ``p`` names other Directions, says nothing of them that is known here, and does not
    only cite them: the clauses under it may be of those Directions."""
    found = direction_title(p.text)
    if found is None or found[2] or p.kind == "table_row":
        return False
    m = _MODERN.search(p.text)
    changes = _CHANGES.search(p.text) is not None and _HEADER.search(p.text) is not None
    return ((m is None or changes or _CITED.search(p.text[: m.start()]) is None)
            and IN_THE_FOLLOWING.search(p.text) is None and STATEMENT.search(p.text) is None
            and not (_SAYS.search(p.text) and _HEADER.search(p.text) is None
                     and all(plain(p.text[a:b]) for a, b in sentences(p.text)))
            and not any(read_clause(p.text[a:b]) for a, b in sentences(p.text)))


def sure_header(p: Paragraph) -> bool:
    """True if ``p`` says itself that what follows changes the Directions it names, or is only
    their title."""
    m = _MODERN.search(p.text)
    alone = m is not None and len(p.text) - (m.end() - m.start()) < 12
    return alone or (_CHANGES.search(p.text) is not None and (
        _HEADER.search(p.text) is not None or not p.text.rstrip().endswith(".")))


NOT_SAID = "a line above names other Directions, and it is not clear if this clause is of them"


def listed_titles(rows: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    """The pages of RBI's list of Master Directions, each with its title there, for
    ``Directions.listed``. A list keeps them as ``stub_ids`` and ``row_titles``."""
    return [(node, title) for node, title in rows if node and title]


def headed_target(doc: Doc, at: int, known: Directions) -> Target | None:
    """What the clause at ``at`` amends by the line above it (``header_over``), or None if there
    is no such line."""
    p, governs = header_over(doc, at)
    if p is None:
        return None
    t = _settle(doc, ((p, 0, len(p.text)),), known, None)
    if governs and (sure_header(p) or (t.node is None and t.unsure)):
        return t
    return Target(None, None, (), NOT_SAID, t.unsure or ((t.node,) if t.node else ()))


def _defined(before: list[Paragraph]) -> list[tuple[Paragraph, int, int]]:
    """The sentence that says which Directions "the Directions" are."""
    for p in before:
        m = _DEFINED.search(p.text)
        if m is not None:
            a = max((a for a, b in sentences(p.text) if a <= m.start()), default=0)
            return [(p, a, m.start())]
    return []


IN_THE_FOLLOWING = re.compile(r"\bin\s+the\s+following\s+directions\b", re.IGNORECASE)
_ITEM = re.compile(r"\s*\([ivxl]+\)\s", re.IGNORECASE)


def looks_like_one(doc: Doc) -> bool:
    """True if ``doc`` may be an amendment: by its title, by a statement, or because a line of
    its own reads like a clause. Wider than what is linked, so nothing goes unnoticed."""
    if AMENDMENT_TITLE.search(doc.title) or statements(doc):
        return True
    return any(_LIKE_A_CLAUSE.search(p.text) for p in doc.paragraphs)


@dataclass
class Directions:
    """What an amendment can name: the held documents, and the rows of RBI's lists. ``listed``
    holds the pages of RBI's list of Master Directions, each with its title there."""

    docs: dict[str, Doc]
    stubs: dict[str, Stub] = field(default_factory=dict)
    listed: list[tuple[str, str]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.by_title: dict[str, list[tuple[str, str]]] = {}  # id and title
        self.by_number: dict[str, list[str]] = {}
        for d in sorted(self.docs.values(), key=lambda d: d.doc_id):
            if not AMENDMENT_TITLE.search(d.title) and d.title.lower().startswith(
                    ("reserve bank of india", "master direction")):
                key = own_title(d.title)
                if key:
                    self.by_title.setdefault(key, []).append((d.doc_id, d.title))
            for line in d.refs:
                if line.lower().startswith("notification"):
                    self.by_number.setdefault(number_key(line), []).append(d.doc_id)
        for s in sorted(self.stubs.values(), key=lambda s: s.doc_id):
            if s.ref and s.ref.lower().startswith("notification"):
                self.by_number.setdefault(number_key(s.ref), []).append(s.doc_id)
        rows = [(s.doc_id, s.title) for s in self.stubs.values() if s.source.startswith("wd_")]
        for node, title in sorted({*rows, *self.listed}):
            key = row_title(title or "")
            if key and self.held(node) not in self.docs:
                self.by_title.setdefault(key, []).append((node, title))

    def bears(self, number: str, key: str) -> bool:
        """True if a document with that number has the title ``key``, by its page or by a row."""
        ids = self.by_number.get(number, ())
        return any(key in titles_of(self.docs[i]) for i in ids if i in self.docs) or any(
            row_title(self.stubs[i].title or "") == key for i in ids if i in self.stubs)

    def held(self, node: str) -> str:
        """``node``, or the held document that is the same RBI page under its other id."""
        parts = page_parts(node)
        if node not in self.docs and parts is not None:
            other = f"rbi:{'nt' if parts[0] == 'md' else 'md'}:{parts[1]}"
            return other if other in self.docs else node
        return node

    def day(self, node: str) -> date | None:
        d = self.docs.get(node)
        return d.issued if d is not None else self.stubs[node].date if node in self.stubs else None

    def titled(self, key: str | None, year: str | None = None) -> set[str]:
        ids = {i for i, title in self.by_title.get(key or "", ())
               if year is None or _year(title) in (None, year)}
        return {i for i in ids if not (i.startswith("rbi:nt:")
                                       and i.replace(":nt:", ":md:") in ids)}

    def numbered(self, number: str) -> set[str]:
        """The held document with that number, else the rows of RBI's lists that have it."""
        ids = {self.held(i) for i in self.by_number.get(number, ())}
        return {i for i in ids if i in self.docs} or ids


def _year(title: str) -> str | None:
    found = direction_title(title)
    return found[1] if found else None


def endnotes(doc: Doc) -> list[tuple[Paragraph, list[str]]]:
    """The endnotes of ``doc`` on its past changes, each with the pages it names as their source."""
    return [(p, [ln.target for ln in p.links if page_parts(ln.target) is not None])
            for p in doc.paragraphs if p.number is None and NOTE.match(p.text)]


AMENDMENT_LIST = "rbi:list:amend"
# amendments we could not link, each with a held document it may amend: not a list of RBI's
UNSETTLED_LIST = "rbi:list:amend_unsettled"


def not_held(docs: dict[str, Doc], rows: Iterable[tuple[str, str, date]]
             ) -> list[tuple[str, str, str, date]]:
    """The amendments in RBI's own list (each a page id, title and date) whose page is not held
    and whose title is that of a held Direction: page id, the Direction, title and date. One that
    an endnote of the Direction names is in its wording, and is left out."""
    known = Directions(docs)
    return [(node, target, title, day) for node, title, day in rows if known.held(node) not in docs
            for target in sorted(known.titled(own_title(title)))
            if not notes_name(docs[target], node)]


def notes_name(target: Doc, amendment: str) -> bool:
    """True if an endnote of ``target`` says that ``amendment`` changed it."""
    return any(amendment in named for _, named in endnotes(target))


def target_of(doc: Doc, st: Statement, known: Directions) -> Target:
    """What the statement ``st`` of ``doc`` amends (see the module docstring)."""
    return _settle(doc, st.said, known, own_title(doc.title) if st.alone
                   and AMENDMENT_TITLE.search(doc.title) else None)


def list_header(doc: Doc, p: Paragraph) -> Paragraph | None:
    """The clause ``p`` is an item of: "The words ... in the following Directions shall be
    replaced by ...:", then "(iii) <title> Directions, 2025, under paragraph 3(3)(v);"."""
    if _ITEM.match(p.text) is None:
        return None
    at = next(i for i, q in enumerate(doc.paragraphs) if q is p)
    for q in reversed(doc.paragraphs[:at]):
        if IN_THE_FOLLOWING.search(q.text):
            return q
        if _ITEM.match(q.text) is None:
            return None
    return None


def named_in(doc: Doc, p: Paragraph, known: Directions) -> Target | None:
    """The Directions a clause names for itself ("... in Table 2 under paragraph 9(iii) of the
    <title> Directions, 2025"), which need not be those of the statement. None if it names none,
    or if ``p`` is no clause: new text may well cite a paragraph of another Direction."""
    found = direction_title(p.text)
    if found is None or found[2] or not named_parts(p.text):
        return None
    if list_header(doc, p) is None and not any(
            read_clause(p.text[a:b]) for a, b in sentences(p.text)):
        return None
    return _settle(doc, ((p, 0, len(p.text)),), known, None)


def _settle(doc: Doc, said: Iterable[tuple[Paragraph, int, int]], known: Directions,
            own: str | None) -> Target:
    signs: dict[str, set[str]] = {}
    absent: list[str] = []
    checked = False  # the title was only compared with that of the number's document
    if own is not None:
        signs["title"] = known.titled(own)
    days: list[tuple[str, date]] = []
    for p, lo, hi in said:
        text = p.text[lo:hi]
        found = direction_title(text)
        if found is not None and not found[2]:
            signs["named"] = known.titled(found[0], found[1])
        numbers = _numbers(text)
        if "named" in signs and numbers:
            # later rows of RBI's lists have the title too, each with a number of its own
            key = found[0]  # type: ignore[index]
            agree = [n for n, _ in numbers if known.bears(n, key)]
            if agree:
                checked = signs["named"] != set().union(*(known.numbered(n) for n in agree))
                signs["named"] = set().union(*(known.numbered(n) for n in agree))
        for number, day in numbers:
            nodes = known.numbered(number)
            if not nodes:
                absent.append(f"notification number {number}")
            signs.setdefault("number", set()).update(nodes)
            days += [(n, day) for n in nodes if day is not None]
        for ln in p.links:
            if page_parts(ln.target) is None or not (lo <= ln.start and ln.end <= hi):
                continue
            node = known.held(ln.target)
            title = direction_title(ln.text)
            if node == doc.doc_id or (title is not None and title[2]) or (
                    node in known.docs and AMENDMENT_TITLE.search(known.docs[node].title)):
                continue
            if node not in known.docs and (own is None or title is None or title[0] != own):
                absent.append(f"linked page {node}")
                continue
            signs.setdefault("link", set()).add(node)
    signs = {k: v for k, v in signs.items() if v}
    alone = [k for k, v in signs.items() if len(v) == 1 and not (k == "named" and checked)]
    # a title two Directions share ("Core Investment Companies", of 2016 and of 2025) is a sign
    # of the one that every other sign fits too
    both = set.intersection(*signs.values()) if signs else set()
    if len(both) == 1 and any(len(v) == 1 for v in signs.values()):
        signs = {k: both for k in sorted(signs, key=lambda k: len(signs[k]) > 1)}
    unsure = tuple(sorted(set().union(*signs.values()))) if signs else ()
    if not signs:
        why = "; ".join(dict.fromkeys(absent))
        return Target(None, None, (), f"the target is not held: {why}" if why else
                      "nothing in it names the document it amends")
    if any(a.isdisjoint(b) for a, b in combinations(signs.values(), 2)):
        return Target(None, None, tuple(signs), "its signs disagree: " + ", ".join(
            f"{_SAID[k]} {' or '.join(sorted(v))}" for k, v in signs.items()), unsure)
    if any(len(v) > 1 for v in signs.values()):
        several = next(k for k, v in signs.items() if len(v) > 1)
        return Target(None, None, tuple(signs), f"its {_SAID[several]} fits several documents",
                      unsure)
    node = unsure[0]
    dated = [day for n, day in days if n == node]
    if dated and any(day != known.day(node) for day in dated):
        return Target(None, None, tuple(signs), "the number and its date do not fit", unsure)
    names = list(signs)
    if dated:
        names.append("dated")
    if node in known.docs and notes_name(known.docs[node], doc.doc_id):
        names.append("note")
    order = ("title", "named", "number", "link")
    rule = next((RULES[k] for k in order if k in alone), None) or next(
        RULES[k] for k in order if k in signs)
    if not confirming(names, rule):
        return Target(None, None, tuple(names), f"only its {_SAID[names[0]]} names a document", unsure)
    return Target(node, rule, tuple(names))


def confirming(signs: Iterable[str], rule: str | None) -> list[str]:
    """The signs that are not the one ``rule`` itself reads."""
    signs = list(signs)
    used = next((s for s in ("title", "named", "number", "link")
                 if s in signs and RULES[s] == rule), None)
    return [s for s in signs if s != used]


def governing(doc: Doc, at: int) -> Statement | None:
    """The statement that governs the paragraph at ``at``: the last one up to it, or the only one
    of the page, which governs what stands above it too ("shall come into effect from ...")."""
    found = statements(doc)
    if len(found) == 1:
        return found[0]
    return next((s for s in reversed(found) if s.at <= at), None)


_ABOVE = re.compile(
    r"\babove\b|\bafore(?:said|mentioned)\b|\bthese\s+(?:amendment\s+)?directions\b"
    r"|\b(?:these|said)\s+(?:amendment|change|deletion|substitution|modification)s?\b",
    re.IGNORECASE)
_BINDS = re.compile(r"\b(?:force|effect|effective|appl\w+)\b", re.IGNORECASE)


def limited(doc: Doc, at: int) -> bool:
    """True if what the clause at ``at`` does is not certain: a line of the page is not explained
    (``unexplained``), or nothing says when it takes effect."""
    st = governing(doc, at)
    if st is None:
        return True  # no sentence of the page says what this clause is of
    return undated(doc, st) or next(unexplained(doc), None) is not None


def unexplained(doc: Doc) -> Iterator[tuple[int, str]]:
    """The sentences of the page's own words that are not known to be harmless, each with the
    place of its paragraph: all but the plain lines (inforce.graph.amend_lines) and, from the first
    amending statement on, the clauses that are read. If one clause takes a paragraph away, every
    other must be of a known form, and none may say anything else of that paragraph."""
    found = statements(doc)
    if not found:
        return
    page = only_page(doc)
    own = {st.at: linked_page(st) for st in found}
    read: list[tuple[int, str, list[str]]] = []  # each sentence that is read, with its clauses
    strange: list[tuple[int, str]] = []
    for i, p in enumerate(own_words(doc)):
        if p is None:
            continue
        if p.kind == "table_row":
            strange.append((i, p.text))
            continue
        if i > found[0].at:
            if context_of(p.text):
                read.append((i, p.text, []))
                continue
            if list_header(doc, p) and direction_title(p.text):
                if not known_clause(p.text):
                    strange.append((i, p.text))
                continue
        when = (governing(doc, i) or found[0]).effective
        amends = page or own.get(i)
        if plain(p.text, when, amends):
            continue
        for a, b in sentences(p.text):
            text = p.text[a:b]
            if not text.strip() or plain(text, when, amends):
                continue
            if i >= found[0].at and not _ABOVE.search(text) and not any(
                    d > when for d in dates_in(text)) and (
                    ACTIVE.search(text) or not STATEMENT.search(text)):
                clauses = [text[x:y] for x, y in clauses_of(text)]
                if all(r is not None and not r.left_over for r in map(read_clause, clauses)):
                    read.append((i, text, clauses))
                    continue
            strange.append((i, text))
    every = [c for _, text, clauses in read for c in clauses or [text]]
    gone = [c for c in every if (r := read_clause(c)) is not None and r.effect != "amended"]
    for i, text, clauses in read:
        if gone and (not all(known_clause(c) or c in gone for c in clauses) or any(
                conflict(g, c) for c in clauses or [text] for g in gone)):
            strange.append((i, text))
    yield from sorted(strange)


def linked_page(st: Statement) -> int | None:
    """The number of the one RBI page that the statement links."""
    linked = {parts[1] for p, lo, hi in st.said for ln in p.links
              if lo <= ln.start and ln.end <= hi and (parts := page_parts(ln.target))}
    return linked.pop() if len(linked) == 1 else None


def only_page(doc: Doc) -> int | None:
    """The number of the RBI page that ``doc`` amends, if each of its statements links that page and
    nothing from the first statement on names or links other Directions. None in any doubt."""
    found = statements(doc)
    pages: set[int] = set()
    for st in found:
        page = linked_page(st)
        if page is None:
            return None
        pages.add(page)
    if len(pages) != 1:
        return None
    for p in own_words(doc)[found[0].at:]:
        if p is None:
            continue
        rest = p.text
        for ln in p.links:
            parts, title = page_parts(ln.target), direction_title(ln.text)
            if parts is not None and (parts[1] in pages or (title is not None and title[2])):
                rest = rest.replace(ln.text, " ", 1)
            elif parts is not None:
                return None
        title = direction_title(rest)
        if (title is not None and not title[2]) or _numbers(rest):
            return None
    return pages.pop()


def own_words(doc: Doc) -> list[Paragraph | None]:
    """The paragraphs of ``doc``, with None for those that quote new text."""
    return [p if own else None
            for p, own in zip(doc.paragraphs, outside_quotes(doc.paragraphs), strict=True)]


def dates_in(text: str) -> list[date]:
    out = []
    for m in _ANY_DATE.finditer(text):
        try:
            out.append(parse_date(m[0]))
        except ValueError:  # "31st June"
            continue
    return out


def suggestions(doc: Doc, known: Directions) -> list[str]:
    """What the page names with its number and date, or by link and title, outside any amending
    statement. A person may take it up; no edge is made from it."""
    return list(mentioned(doc, known))


def mentioned(doc: Doc, known: Directions) -> dict[str, Paragraph]:
    """``suggestions``, each with the first paragraph that names it."""
    out: dict[str, Paragraph] = {}
    for p in doc.paragraphs:
        if p.kind != "table_row":
            t = _settle(doc, ((p, 0, len(p.text)),), known, None)
            if t.node is not None and t.node != doc.doc_id:
                out.setdefault(t.node, p)
    return out

