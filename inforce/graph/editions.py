"""The yearly editions of a text, and which of them is the next.

Until 2015 RBI put many of its texts out again each July, as amended until then: "Master Circular -
...", "Notification as amended up to June 30, 2012 - ...". Of none does it say when it stops
applying; most were withdrawn years later, all at once. So from the day on which the next one is
out it is not known if an edition still applies. The next one gets a NEW_EDITION_OF edge to it,
which sets "unknown" (inforce.graph.status). SUPERSEDES would say that RBI replaced it, and RBI
doesn't.

**An edition** is a page or a row of a withdrawn list that says it is a print (inforce.graph.texts).
What first issued the text is none: a print repeats it and does not end it.

**Its day** is that of the page or the row. If a row gives only the day of an update, that is the
first day on which the edition is known to be out. A row such as "Amended upto 01.10.2002 - ..."
that has the number and the day of the notification has no day of its own: it goes before the
first edition that is out after the day in its title, and after none.

**The same text** has the same title and year, or the same words if one of the two gives no year.
A list shows nothing but titles, and two departments may have used one title. So only texts of
which we hold an edition are followed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from inforce.graph.clauses import in_effect, row_date
from inforce.graph.texts import PRINT, Holder, Name, Texts, titles, top, top_headings, words
from inforce.ingest.rbi_pages import parse_date
from inforce.models import Doc
from inforce.textnorm import find_normalized

_UPDATED = re.compile(r"\(\s*updated\s+(?:as\s+on|up\s?to)\b[^)]*\)", re.IGNORECASE)


@dataclass(frozen=True)
class Edition:
    """``dated`` is False for a row without a day of its own; ``day`` is then the one up to which
    it is amended."""

    node: str
    texts: tuple[Name, ...]
    day: date
    dated: bool
    held: bool

    def has(self, text: Name) -> bool:
        return any(same_text(t, text) for t in self.texts)


def same_text(a: Name, b: Name) -> bool:
    return a.title == b.title and (a.year == b.year or None in (a.year, b.year))


def names(title: str) -> tuple[Name, ...]:
    """The texts that the title of a print gives: each "... Directions, 2007", or, if it has none,
    the title itself."""
    own = words(_UPDATED.sub(" ", PRINT.sub(" ", title)))
    return titles(title) or ((Name(None, own),) if own else ())


def _amended_until(title: str) -> date | None:
    m = PRINT.search(title)
    said = m["until"] if m is not None else None
    try:
        return (row_date(said) or parse_date(said.lower())) if said else None
    except ValueError:
        return None


def _edition(h: Holder, known: Texts) -> Edition | None:
    doc, stub = known.docs.get(h.node), known.stubs.get(h.node)
    texts = tuple(dict.fromkeys((*h.titles, *names(h.title))))
    if not h.marked or not texts:
        return None
    if doc is not None:
        return Edition(h.node, texts, in_effect(doc), True, True)
    if stub is None or not stub.source.startswith("wd_"):
        return None  # what a page calls another is no entry of its own
    day = _amended_until(h.title) if h.numbers else h.day
    return Edition(h.node, texts, day, not h.numbers, False) if day is not None else None


def next_editions(known: Texts) -> list[tuple[Edition, Edition]]:
    """``(newer, older)`` for each edition that another follows, and for each text it holds."""
    every = [e for h in known.holders.values() if (e := _edition(h, known)) is not None]
    held = [t for e in every if e.held for t in e.texts]
    every = [e for e in every if any(e.has(t) for t in held)]
    out: dict[tuple[str, str], tuple[Edition, Edition]] = {}
    for old in sorted(every, key=lambda e: (e.day, e.node)):
        for text in old.texts:
            later = [e for e in every if e.dated and e.day > old.day and e.has(text)]
            if later:
                new = min(later, key=lambda e: (e.day, not e.held, e.node))
                out[new.node, old.node] = new, old
    return list(out.values())


def titled_as(doc: Doc, older: Edition) -> str | None:
    """The words at the top of ``doc`` that give it a name which ``older`` has too: its title, or
    else a heading."""
    if any(map(older.has, names(doc.title))) and any(find_normalized(doc.title, p.text) for p in top(doc)):
        return doc.title
    return next((p.text for p in top_headings(doc) if any(map(older.has, titles(p.text)))), None)
