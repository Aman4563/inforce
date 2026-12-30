"""Where to look for what took the place of a rule, if nothing says it.

RBI issued new Directions for NBFCs on two days. Those of its Department of Regulation came with the notice of
November 28, 2025 that withdrew thousands of circulars (inforce.graph.withdrawal), and those of its Department
of Supervision on July 31, 2026. For a rule that the notice ended the app names the first of the two.

A rule may also stand on the list of what the Department of Supervision withdrew, which gives no day. Its
subject may then be in the Directions of either day, and the app names both. It names one alone only if
RBI's own text shows to which the rule belongs (``Signpost.only``):

- the title of the rule has the subject on which one of the later Directions ends the earlier rules. Their
  clause names it ("... relating to <subject> ... stand repealed"), or, if it means all areas that they
  cover, the headings of their chapters do. A title on a certificate is left out: "certificate from
  statutory auditors" is about what they certify;
- the rule changed other rules that are linked, and the notice ended every one of those.

If both are so, or neither, it stays with the two days. So does a page of which the notice withdrew a part, by
the number of a notification printed there: each of the two departments then had something on it. Code decides all of this, from the words and the links.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING

from inforce.graph.clauses import doc_clauses
from inforce.graph.subjects import ALL_AREAS, FOR_FIRMS, has_words
from inforce.graph.withdrawal import SUPERVISION_LIST, WITHDRAWAL_DATE, WITHDRAWAL_NOTICE
from inforce.models import Doc

if TYPE_CHECKING:
    from inforce.graph.status import Graph

_NUMBER = re.compile(r"^RBI/DoS/", re.IGNORECASE)  # RBI's own number names the department
_CHAPTER = re.compile(r"^Chapter\s+[IVXLC]+\s+[-–—]\s+(?P<name>.+)$", re.IGNORECASE)
_DASH = re.compile(r"\s+[-–—]\s+")
_CERTIFICATE = re.compile(r"\bcertificates?\b", re.IGNORECASE)


@dataclass(frozen=True)
class Signpost:
    """``day``: that of the new Directions of the Department of Supervision. ``only``: by rule on its list
    of which no other end is known, the one day whose Directions have its subject, if RBI's text shows it."""

    day: date
    only: dict[str, date] = field(default_factory=dict)


def _supervision(graph: Graph) -> list[Doc]:
    """The Directions held that the department issued on the day on which it issued the most."""
    own = [d for d in graph.docs.values() if d.kind == "md" and any(_NUMBER.match(r) for r in d.refs)]
    days = Counter(d.issued for d in own)
    day = max(days, key=lambda x: (days[x], x), default=None)
    return [d for d in own if d.issued == day]


def subjects_of(doc: Doc) -> list[tuple[str, ...]]:
    """The subjects on which ``doc`` ends the earlier rules. A title with all words of one names it."""
    out: list[tuple[str, ...]] = []
    for clause in doc_clauses(doc):
        if ALL_AREAS.search(clause.subject):
            chapters = [m["name"] for p in doc.paragraphs if p.kind == "heading" and (m := _CHAPTER.match(p.text))]
            out += [tuple(_DASH.split(name)) for name in chapters[1:-1]]  # less the first and the last, on the text itself
            continue
        for part in re.split(r"\s+and\s+", FOR_FIRMS.sub("", clause.subject).strip()):
            short = re.sub(r"\s+function$", "", part, flags=re.IGNORECASE)
            out.append((short if len(short.split()) > 1 else part,))
    return out


def signpost(graph: Graph) -> Signpost | None:
    """See above. None if no two such Directions are held."""
    new = _supervision(graph)
    if len(new) < 2:
        return None
    subjects, amended = [s for d in new for s in subjects_of(d)], graph.amended_documents()
    only: dict[str, date] = {}
    for node in sorted({*graph.docs, *graph.stubs}):
        if graph.resolve(node) != node:
            continue
        ends = graph.known_ends(node)
        if not ends or any(e.src != SUPERVISION_LIST for e in ends) or node in graph.withdrawn_part:
            continue
        title = graph.title(node)
        named = not _CERTIFICATE.search(title) and any(all(has_words(title, w) for w in words) for words in subjects)
        changed = [any(e.src == WITHDRAWAL_NOTICE for e in graph.known_ends(x)) for x in amended.get(node, ())]
        if named != (bool(changed) and all(changed)):
            only[node] = new[0].issued if named else WITHDRAWAL_DATE
    return Signpost(new[0].issued, only)
