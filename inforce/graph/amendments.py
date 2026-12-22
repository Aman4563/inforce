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
- ``link``: the page the statement links. A link to another amendment is never a sign;
- ``note``: the document's own endnotes say that this amendment changed it ("1 Inserted with
  effect from July 1, 2026, vide ...").

**Rules**, in order: the title (``title``, else ``named``), the number, the link. The first that
names a document makes the edge, and is kept in ``Edge.extractor``. Titles must be equal once
case, spaces and punctuation are gone; words in common are not enough, since "Credit Risk
Management" and "Concentration Risk Management" are two Directions. There is no target, only a
reason, when

- two signs name different documents, or one names several;
- nothing names a document we hold or have on a list of RBI's. A linked page that is not held
  counts if the link's title is the amendment's own;
- only one sign names it. Nothing else would confirm the edge, and the rule that made an edge
  may not vouch for it. The verifier (inforce.graph.verify) asks for a second sign of its own.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

from inforce.graph.amend_clauses import named_parts, read_clause
from inforce.graph.clauses import in_effect, page_parts, sentences
from inforce.ingest.rbi_pages import DATE, parse_date
from inforce.models import Doc, Paragraph, Stub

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
    r"^\s*(?:amendments?\s+to\s+(?:the\s+)?)?(?:master\s+directions?\s*-?\s*)?", re.IGNORECASE)
# an endnote on a past change: "1 Inserted with effect from ..."
NOTE = re.compile(
    r"\d{1,3}\s+(?:Inserted|Substituted|Deleted|Omitted|Added|Amended|Modified|Replaced)\b")
_AMENDING = re.compile(
    r"\(?\b(?:(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+)?amendment\b\)?",
    re.IGNORECASE)
_NUMBER = re.compile(
    r"\bNotification\s*(?:Nos?\b\s*\.?)?\s*(?P<no>D[A-Z]{2,4}\b(?:(?!dated)[^,;]){3,45}?)"
    rf"\s*(?:dated\s+(?:the\s+)?(?P<day>{DATE})?|[,;]|$)", re.IGNORECASE)
_NO = re.compile(r"\bNos?\b\.?|\bNotification\b|[^A-Za-z0-9]", re.IGNORECASE)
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


def outside_quotes(paragraphs: list[Paragraph]) -> list[bool]:
    """For each paragraph, whether it is the page's own words, not new text it quotes."""
    out, quoted = [], False
    for p in paragraphs:
        text = p.text.strip()
        if quoted and restarts(text):
            quoted = False
        out.append(not quoted and not text.startswith('"'))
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
    plain = outside_quotes(paras)
    at = [i for i, p in enumerate(paras)
          if plain[i] and p.kind != "table_row" and STATEMENT.search(p.text)
          and not p.text.lstrip().lower().startswith(("consequent", "the above"))]
    out = []
    for n, i in enumerate(at):
        p = paras[i]
        said = [(p, 0, len(p.text))]
        if direction_title(p.text) is None and not _numbers(p.text):
            said = _defined(paras[: i]) or said
        m = _FROM.search(p.text)
        out.append(Statement(
            i, at[n + 1] if n + 1 < len(at) else len(paras), tuple(said),
            parse_date(m[1]) if m else in_effect(doc), len(at) == 1))
    return out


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
    """What an amendment can name: the held documents, and the rows of RBI's lists."""

    docs: dict[str, Doc]
    stubs: dict[str, Stub] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.by_title: dict[str, list[Doc]] = {}
        self.by_number: dict[str, list[str]] = {}
        for d in sorted(self.docs.values(), key=lambda d: d.doc_id):
            if not AMENDMENT_TITLE.search(d.title) and d.title.lower().startswith(
                    ("reserve bank of india", "master direction")):
                key = own_title(d.title)
                if key:
                    self.by_title.setdefault(key, []).append(d)
            for line in d.refs:
                if line.lower().startswith("notification"):
                    self.by_number.setdefault(number_key(line), []).append(d.doc_id)
        for s in sorted(self.stubs.values(), key=lambda s: s.doc_id):
            if s.ref and s.ref.lower().startswith("notification"):
                self.by_number.setdefault(number_key(s.ref), []).append(s.doc_id)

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
        found = [d for d in self.by_title.get(key or "", ())
                 if year is None or _year(d.title) in (None, year)]
        ids = {d.doc_id for d in found}
        return {i for i in ids if not (i.startswith("rbi:nt:")
                                       and i.replace(":nt:", ":md:") in ids)}

    def numbered(self, number: str) -> set[str]:
        """The held document with that number, else the rows of RBI's lists that have it."""
        ids = {self.held(i) for i in self.by_number.get(number, ())}
        return {i for i in ids if i in self.docs} or ids


def _year(title: str) -> str | None:
    found = direction_title(title)
    return found[1] if found else None


def notes_name(target: Doc, amendment: str) -> bool:
    """True if an endnote of ``target`` says that ``amendment`` changed it."""
    return any(NOTE.match(p.text) and any(ln.target == amendment for ln in p.links)
               for p in target.paragraphs if p.number is None)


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
    if own is not None:
        signs["title"] = known.titled(own)
    days: list[tuple[str, date]] = []
    for p, lo, hi in said:
        text = p.text[lo:hi]
        found = direction_title(text)
        if found is not None and not found[2]:
            signs["named"] = known.titled(found[0], found[1])
        for number, day in _numbers(text):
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
            if node not in known.docs:
                signs.setdefault("title", set()).add(node)
            signs.setdefault("link", set()).add(node)
    signs = {k: v for k, v in signs.items() if v}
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
    if any(len(v) > 1 for v in signs.values()):
        several = next(k for k, v in signs.items() if len(v) > 1)
        return Target(None, None, tuple(signs), f"its {several} fits several documents", unsure)
    if len(unsure) > 1:
        return Target(None, None, tuple(signs), "its signs disagree: " + ", ".join(
            f"{k} {next(iter(v))}" for k, v in signs.items()), unsure)
    node = unsure[0]
    dated = [day for n, day in days if n == node]
    if dated and any(day != known.day(node) for day in dated):
        return Target(None, None, tuple(signs), "the number and its date do not fit", unsure)
    names = list(signs)
    if dated:
        names.append("dated")
    if node in known.docs and notes_name(known.docs[node], doc.doc_id):
        names.append("note")
    rule = next(RULES[k] for k in ("title", "named", "number", "link") if k in signs)
    if not confirming(names, rule):
        return Target(None, None, tuple(names), f"only its {names[0]} names a document", unsure)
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

