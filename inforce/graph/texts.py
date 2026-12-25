"""Which known documents hold a text that RBI names by its title or by a notification's number.

RBI's older Directions were issued as notifications with numbers of their own, such as
"DNBS.193/DG(VL)-2007". Later Directions end them by that number, or by title. Neither is the
number of a circular, which is all that inforce.refs reads.

**Who holds a text.** The page or list entry that issued it, and prints of it: until 2015 RBI put
most of these notifications out again each July, as amended until then. A print says so in its
title or in a heading at its top, or is dated more than a month after its notification. Which
print comes after which is for inforce.graph.editions.

**What a repeal then ends** (``Texts.find``). The one document that issued the text, or the only
one known to hold it. RBI does not name the prints. Nor can we choose between two that may both
have issued it, or end a page that holds several notifications because one of them is repealed.
Each of these gets an open question: from that day on it is not known if it still applies.

**When.** A print repeats the clauses of its notification word for word. So a clause in it speaks
from the day of the notification, not of the print (``Texts.said_on``).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date

from inforce.graph.clauses import in_effect, is_date, row_date
from inforce.graph.endnotes import change_notes
from inforce.ingest.rbi_pages import DATE, parse_date
from inforce.models import Doc, Paragraph, Stub

# Evidence.matched_by: how a repeal names the document, and that it does not name this very one
BY_TITLE = "title"
BY_NUMBER = "notification number"
ONE_OF_SEVERAL = "one of several"
METHODS = (BY_TITLE, BY_NUMBER, ONE_OF_SEVERAL)

# "DNBS.193/DG(VL)-2007", "DNBS (PD)201/DG(VL)/2008", "DNBS(PD)MGC No.4 /...": the letters of the
# department, a number, and who signed. A circular has a file code after its number.
_NUMBER = re.compile(
    r"\b(?P<dept>[A-Z]{3,5})(?P<more>(?:[\s.]|\([A-Z-]{2,7}\)|(?i:No)\b|(?<![A-Z])[A-Z]{2,3}\b)*)-?\s*"
    r"0*(?P<serial>\d{1,3})\s*[/.\s]\s*(?:P?CGM|GM|DG|ED)\b[.\s]*(?:\([A-Z. ]{1,6}\))?"
    r"[\s/-]*(?P<year>\d{4}|\d{2})(?:-\d{2})?(?!\d)"
    rf"(?:[\s,]*(?:(?i:dated|of)\s+)?(?:(?i:the)\s+)?(?P<day>(?i:{DATE})))?")
_NOT_A_SERIES = re.compile(r"PD|COC|\b(?i:No)\b|[^A-Z]")
_TITLE = re.compile(rf"\bdirections?,?\s+(?P<year>(?:19|20)\d\d)\b(?:,?\s+dated\s+(?P<day>{DATE}))?",
                    re.IGNORECASE)
_BEFORE = re.compile(  # what a sentence says before it names a text
    r".*\b(?:in\s+supersession\s+of|supersedes?|repeals?\s+(?:of\s+)?|known\s+as|called|cited\s+as)\b",
    re.IGNORECASE | re.DOTALL)
_ITS_NUMBER = re.compile(  # "... Directions, 1998 contained in Notification No. ..."
    r"\s*,?\s*(?:(?:contained\s+in|issued\s+vide|vide)\s+)(?:the\s+)?(?:notification\s*)?(?:no\.?\s*)?",
    re.IGNORECASE)
_HEADING = re.compile(r"\W*(?:notification\b[\s.]*(?:no\b[\s.]*)?)?", re.IGNORECASE)
_CALLED = re.compile(r"\b(?:shall|may)\s+be\s+(?:known|called|cited)\b(?:\s+as)?", re.IGNORECASE)
_AT_THE_TOP = 40  # paragraphs in which a page gives itself a title
# what makes a title one of a print: "Master Circular - ...", "Notification as amended up to June
# 30, 2012 - ...", "Amended upto 03.08.2004 - ..."
PRINT = re.compile(
    rf"\bmaster\s+circulars?\b"
    rf"|\b(?:notification\s+)?(?:as\s+)?amended\s+up\s?to\s+(?P<until>{DATE}|[\d./-]+)?", re.IGNORECASE)
_LETTER_DAYS = 31  # a circular that encloses a notification is out within a month of it

_SHORT = {"nbfc": ("non", "banking", "financial", "company"),
          "rnbc": ("residuary", "non", "banking", "company")}
_LITTLE = frozenset(
    ["the", "of", "and", "or", "in", "for", "to", "by", "on", "with", "as", "from", "said", "earlier", "viz", "namely", "contained", "reserve", "bank", "india", "master", "direction", "circular", "notification", "schedule", "repeal", "saving", "stand", "shall", "dated", "no", "ii", "iii"])


@dataclass(frozen=True)
class Name:
    """A text by the number of its notification, by its title, or by both. ``year`` is the one
    in the number or the title; ``title`` its words, in the order of the alphabet."""

    number: str | None = None
    title: tuple[str, ...] = ()
    year: int | None = None
    day: date | None = None

    def same_number(self, other: Name) -> bool:
        if self.number is None or self.number != other.number:
            return False
        return self.day == other.day if self.day and other.day else self.year == other.year

    @property
    def key(self) -> tuple[str | None, date | int | None]:
        return self.number, self.day or self.year

    def same_title(self, other: Name) -> bool:
        return bool(self.title) and (self.title, self.year) == (other.title, other.year)

    def __str__(self) -> str:
        return f"notification {self.number} of {self.day or self.year}" if self.number else "this title"


def words(text: str) -> tuple[str, ...]:
    """The words of a title that tell it from others, sorted: no plural, no little words, and
    "NBFC" written out."""
    out: list[str] = []
    for w in re.findall(r"[a-z]{2,}", re.sub(r"['\u2019]s\b", "", text.lower())):
        one = re.sub(r"ie$", "y", w[:-1]) if w.endswith("s") and not w.endswith("ss") else w
        out += _SHORT.get(one, () if w in _LITTLE or one in _LITTLE else (one,))
    return tuple(sorted(out))


def _day(text: str | None) -> date | None:
    try:
        return parse_date(text.lower()) if text else None
    except ValueError:
        return None


def _numbered(m: re.Match[str]) -> Name:
    day, year = _day(m["day"]), int(m["year"])
    if year < 100:
        year += 1900 if year > 50 else 2000
    series = _NOT_A_SERIES.sub("", m["more"])
    return Name(f"{m['dept']}{series}.{int(m['serial'])}", (), day.year if day else year, day)


def named_texts(text: str) -> list[Name]:
    """The texts that ``text`` names, in order. A title with its number beside it is one name."""
    text = text.replace("\u00ad", "")  # soft hyphens
    numbers = {m.start(): m for m in _NUMBER.finditer(text)}
    out: list[Name] = []
    at = 0
    for m in sorted([*numbers.values(), *_TITLE.finditer(text)], key=lambda m: m.start()):
        if m.start() < at:
            continue  # the number of the title before it
        if m.re is _NUMBER:
            out.append(_numbered(m))
        else:
            title = _BEFORE.sub("", text[at:m.start()])
            name = Name(None, words(title), int(m["year"]), _day(m["day"]))
            link = _ITS_NUMBER.match(text, m.end())
            its = numbers.get(link.end()) if link else None
            if its is not None:
                own = _numbered(its)
                name, m = replace(name, number=own.number, day=own.day), its
            if name.title or name.number:
                out.append(name)
        at = m.end()
    return out


def row_texts(row: Paragraph) -> list[Name]:
    """The notifications that a table row names by their numbers, with the day in its own cell."""
    day = next((d for d in map(row_date, row.cells) if d is not None), None)
    return [replace(n, title=(), day=n.day or day) for n in named_texts(row.text) if n.number]


def with_numbers(doc: Doc, names: Iterable[Name]) -> list[Name]:
    """``names`` as ``doc`` means them: where it gives a title its number in one place, the title
    is the same text in all others."""
    names = list(names)
    if all(n.number for n in names):
        return names
    given = [n for p in doc.paragraphs for n in named_texts(p.text) if n.number and n.title]
    return [n if n.number else next((g for g in given if g.same_title(n)), n) for n in names]


# ---- what a page says of itself


def headings(doc: Doc) -> list[tuple[int, Name]]:
    """``(ordinal, name)`` of each line that opens a notification printed on the page."""
    out = []
    for i, p in enumerate(doc.paragraphs):
        start = _HEADING.match(p.text)
        m = _NUMBER.match(p.text, start.end()) if start and p.kind != "table_row" else None
        if m is not None:
            name = _numbered(m)
            below = doc.paragraphs[i + 1].text if i + 1 < len(doc.paragraphs) else ""
            if name.day is None and is_date(below):
                name = replace(name, day=_day(below))
            out.append((p.ordinal, name))
    return out


def heading_over(doc: Doc, p: Paragraph) -> Name | None:
    """The notification that ``p`` stands in, if the page prints one above it."""
    return next((name for at, name in reversed(headings(doc)) if at <= p.ordinal), None)


def top(doc: Doc) -> list[Paragraph]:
    """The part of a page in which it gives itself a title."""
    return doc.paragraphs[:_AT_THE_TOP]


def top_headings(doc: Doc) -> list[Paragraph]:
    return [p for p in top(doc) if p.kind == "heading"]


def is_print(doc: Doc) -> bool:
    """True if the page's title says so, or a heading at its top opens with it."""
    return PRINT.search(doc.title) is not None or any(PRINT.match(p.text) for p in top_headings(doc))


@dataclass(frozen=True)
class Holder:
    """What one known document holds: the texts, by number and by title, the day it is dated, its
    own title, and if that says that it is a print (``is_print``)."""

    node: str
    numbers: tuple[Name, ...]
    titles: tuple[Name, ...]
    day: date | None
    title: str
    marked: bool

    @property
    def several(self) -> bool:
        """True if it holds more than one notification, so that the end of one leaves others."""
        return len({n.number for n in self.numbers}) > 1

    def holds(self, name: Name) -> bool:
        if name.number is not None and any(name.same_number(n) for n in self.numbers):
            return True
        by_title = any(name.same_title(t) for t in self.titles)
        # with a number only a print that shows none, for others may have had the same title
        return by_title and (name.number is None or (self.marked and not self.numbers))

    def issued(self, name: Name) -> bool:
        """True if it is the document that first gave the text, by its title and its date."""
        if self.marked or self.day is None:
            return False
        if name.number is None:
            return self.day == name.day if name.day else self.day.year == name.year
        days = [n.day for n in self.numbers if name.same_number(n)]
        return any(d is None or 0 <= (self.day - d).days <= _LETTER_DAYS for d in days)


def titles(text: str) -> tuple[Name, ...]:
    """The "... Directions, 2007" that a title or a heading gives."""
    return tuple(replace(n, number=None) for n in named_texts(PRINT.sub(" ", text)) if n.title)


def _holder(node: str, doc: Doc | None, stub: Stub | None) -> Holder:
    listed: list[Name] = []
    if stub is not None:  # a link's text can be the number
        listed = [replace(n, title=(), day=n.day or stub.date)
                  for n in named_texts(stub.ref or stub.title) if n.number]
    if doc is None:
        assert stub is not None
        return Holder(node, tuple(listed), titles(stub.title), stub.date, stub.title,
                      PRINT.search(stub.title) is not None)
    marked = is_print(doc)
    # not the title in RBI's list: it gives some amendments the title of what they amend
    own = [doc.title, *(p.text[m.end():] for p in top(doc) if (m := _CALLED.search(p.text))),
           *(p.text for p in top_headings(doc) if marked)]
    return Holder(node, tuple(dict.fromkeys([n for _, n in headings(doc)] or listed)),
                  tuple(dict.fromkeys(t for x in own for t in titles(x))), doc.issued, doc.title, marked)


def _page(node: str) -> str:
    """One key for the two ids that a page can have."""
    return re.sub(r"^rbi:(?:md|nt):", "", node)


class Texts:
    """The known documents, by the texts that they hold."""

    def __init__(self, docs: Mapping[str, Doc], stubs: Iterable[Stub]) -> None:
        self.docs = docs
        self.stubs = listed = {s.doc_id: s for s in stubs}
        self.holders: dict[str, Holder] = {}  # by page
        for node in [*sorted(docs), *sorted(listed.keys() - docs.keys())]:  # a held page goes first
            if _page(node) not in self.holders:
                self.holders[_page(node)] = _holder(node, docs.get(node), listed.get(node))
        self.prints = [h for h in self.holders.values() if h.marked and h.node in docs
                       and len(h.numbers) == len(h.titles) == 1]

    def complete(self, name: Name) -> Name:
        """``name`` with the title or the number that it leaves out, if RBI's own prints of the
        text show both and agree."""
        if name.number is None:
            said = {(h.numbers[0].number, h.numbers[0].year): h.numbers[0]
                    for h in self.prints if name.same_title(h.titles[0])}
            if len(said) == 1:
                (its,) = said.values()
                return replace(name, number=its.number, day=its.day or name.day)
        elif not name.title:
            titles = {h.titles[0].title for h in self.prints if name.same_number(h.numbers[0])}
            if len(titles) == 1:
                return replace(name, title=titles.pop())
        return name

    def holder(self, node: str) -> Holder | None:
        """What ``node``, or the other id of its page, holds."""
        return self.holders.get(_page(node))

    def page(self, node: str) -> str | None:
        """``node``, or the other id of its page if only that one is known."""
        h = self.holder(node)
        return h.node if h is not None else None

    def own(self, name: Name, speaker: str) -> bool:
        """True if ``speaker`` itself holds the text."""
        h = self.holder(speaker)
        return h is not None and h.holds(name)

    def printed(self, doc: Doc, p: Paragraph) -> Name | None:
        """The notification that ``p`` stands in, if the page prints one: that of the heading above
        it, or, of a print without its number, the one that other prints of its title show."""
        over, h = heading_over(doc, p), self.holder(doc.doc_id)
        if over is None and h is not None and h.marked and not h.numbers and len(h.titles) == 1:
            over = self.complete(h.titles[0])
        return over if over is not None and over.number else None

    def said_on(self, doc: Doc, p: Paragraph) -> date:
        """The day from which ``p`` speaks: that of the notification it is printed in, else the
        day from which the page applies."""
        over = self.printed(doc, p)
        return over.day if over is not None and over.day is not None else in_effect(doc)

    def noted(self) -> dict[str, set[str]]:
        """By document that issued a notification, the held prints that name this one in a note on a
        change. The note must give the number, and its day or its year."""
        issuers: dict[str, list[Holder]] = {}
        for h in self.holders.values():
            for number in {n.number for n in h.numbers if n.number}:
                issuers.setdefault(number, []).append(h)
        out: dict[str, set[str]] = {}
        for h in self.holders.values():
            for note in change_notes(self.docs[h.node]) if h.marked and h.node in self.docs else ():
                for name in named_texts(note):
                    for of in issuers.get(name.number or "", ()):
                        if of.holds(name) and of.issued(name):
                            out.setdefault(of.node, set()).add(h.node)
        return out

    def find(self, name: Name, on: date, speaker: str) -> tuple[str | None, list[str]]:
        """The document that a repeal of ``name`` in ``speaker``, made on ``on``, ends, or None,
        and the others that hold the text."""
        name = self.complete(name)
        fits = [h for h in self.holders.values()
                if h.holds(name) and (h.day is None or h.day <= on) and _page(h.node) != _page(speaker)]
        if name.number is not None and not any(name.same_number(n) for h in fits for n in h.numbers):
            return None, []  # nothing known has the number
        first = [h for h in fits if h.issued(name)]
        one = first[0] if len(first) == 1 else fits[0] if len(fits) == 1 else None
        if one is not None and one.several:
            one = None
        return one.node if one else None, sorted(h.node for h in fits if h is not one)

    def same_entries(self, one: str | None, others: Iterable[str]) -> list[str]:
        """Those of ``others`` that RBI's lists enter under the number and the very day of the
        notification in ``one``: the same text again, such as "Amended upto ...", so it ends with it.
        A yearly print has a day of its own, and RBI does not say what the end means for that."""
        ended = self.holder(one) if one is not None else None
        rows = [(n, h) for n in others if n not in self.docs and (h := self.holder(n)) is not None]
        return [n for n, h in rows if ended is not None and not h.several and any(
            a.number == b.number and a.day == b.day == h.day for a in h.numbers for b in ended.numbers)]
