"""Rules that RBI ended in a sentence on their subject alone, and from which day.

Some Directions end "the existing directions ... relating to <subject>" and name none of them
(inforce.graph.clauses.repeal_clauses). Which those are is not for a pattern to say. ``READ`` has a line for
each rule that such a clause was read to mean: the rule, the document that ends it, and the words with which
both name their subject.

**A language model read them, and nobody has confirmed its reading yet.** Anywhere else, what a model
proposes changes no status until a person confirms it (inforce.graph.infer). Here it counts because a
list of RBI's says already that the rule was withdrawn, and gives no day. The reading adds the day. With it
the rule is in force until then. Without it, it would be "unknown" from the first July 1 after RBI last had it
in use. So if a reading is wrong, a rule is called in force that may have ended before. The app says of each
such rule whose reading it is.

A line makes a link only while code finds all of this (``ends``), and the verifier asks for it again:

- a list of RBI's names the rule as withdrawn;
- the document has a repeal clause with the words in its subject. If the clause ends the rules on the "areas
  covered in these Directions", the words stand in the heading of a chapter;
- the title of the rule has the same words.

The link quotes the clause, and its day is that of the document.

**For whom.** A clause may end rules "as applicable to Non-Banking Financial Companies". If the title of the
rule names those and no other firms, it ended for everyone whom it bound. Else the link has the audience
"nbfc": the rule may have bound banks as well, and since when it has ended for them is not known. Such a link
sets no status for everyone (inforce.graph.status).

``inforce graph build`` reports the lines that lack one of these (``lost``).
"""

from __future__ import annotations

import re
from collections.abc import Container, Iterable, Mapping
from dataclasses import dataclass

from inforce.graph.clauses import RepealClause, doc_clauses
from inforce.models import Doc, ListSnapshot, Stub

BY_SUBJECT = "subject"  # Evidence.matched_by: the quote names a subject, and a model read what it means
NBFC = "nbfc"  # Edge.audience

FOR_FIRMS = re.compile(r"\bas\s+applicable\s+to\s+(?P<firms>.+)$", re.IGNORECASE)
ALL_AREAS = re.compile(r"\bareas\s+covered\s+in\s+these\s+directions\b", re.IGNORECASE)
_NBFCS = re.compile(r"\bNBFCs?\b|\bnon-banking\s+financial\b", re.IGNORECASE)
_OTHERS = re.compile(
    r"(?<!\breserve )\bbanks?\b|\b(?:RRB|UCB|SCB|StCB|DCCB|CCB|LAB|SFB|AIFI)s?\b|\bfinancial\s+institutions?\b",
    re.IGNORECASE)


@dataclass(frozen=True)
class End:
    """``said_in`` ends the rules on a subject, and ``rule`` is one of them. ``clue``: the words that name the
    subject in both."""

    rule: str
    said_in: str
    clue: str


@dataclass(frozen=True)
class Ended:
    """A ``line`` that still stands, with its ``clause``: it ends the rule for everyone, or only for the
    ``audience``."""

    line: End
    clause: RepealClause
    audience: str | None


READ = (
    End("rbi:nt:12704", "rbi:md:13590", "Fraud Risk Management"),
    End("rbi:nt:12290", "rbi:md:13593", "Compliance function"),
    # a chapter each, under one clause for all of them
    End("rbi:nt:12208", "rbi:md:13586", "Prompt Corrective Action"),
    End("rbi:nt:12543", "rbi:md:13586", "Prompt Corrective Action"),
    End("rbi:nt:12247", "rbi:md:13586", "Core Financial Services Solution"),
    # their titles name more than NBFCs, or nobody
    End("rbi:nt:12562", "rbi:md:13592", "Information Technology"),
    End("rbi:nt:12079", "rbi:md:13588", "Statutory Auditors"),
    End("rbi:nt:12613", "rbi:md:13587", "Supervisory Returns"),
    End("rbi:nt:12032", "rbi:md:13591", "Digital Payment Security Controls"),
)


def listed_rules(lists: Iterable[ListSnapshot]) -> set[str]:
    """The nodes that a list of withdrawn circulars names."""
    return {i for x in lists if x.list_id.startswith("rbi:list:wd_") for i in x.stub_ids}


def ends(docs: Mapping[str, Doc], stubs: Mapping[str, Stub], listed: Container[str]) -> list[Ended]:
    """Each line that stands. ``listed``: the rules on a list of withdrawn circulars."""
    return [x for line in _known(docs, stubs) if (x := _ended(line, docs, stubs, listed)) is not None]


def lost(docs: Mapping[str, Doc], stubs: Mapping[str, Stub], listed: Container[str]) -> list[End]:
    """Each line of which the rule is known and the document is held, and that does not stand."""
    return [line for line in _known(docs, stubs) if _ended(line, docs, stubs, listed) is None]


def _known(docs: Mapping[str, Doc], stubs: Mapping[str, Stub]) -> list[End]:
    return [x for x in READ if (x.rule in docs or x.rule in stubs) and x.said_in in docs]


def _ended(line: End, docs: Mapping[str, Doc], stubs: Mapping[str, Stub], listed: Container[str]) -> Ended | None:
    title = (docs.get(line.rule) or stubs[line.rule]).title
    if line.rule not in listed or not has_words(title, line.clue):
        return None
    doc = docs[line.said_in]
    chapter = any(p.kind == "heading" and has_words(p.text, line.clue) for p in doc.paragraphs)
    for clause in doc_clauses(doc):
        if has_words(clause.subject, line.clue) or (chapter and ALL_AREAS.search(clause.subject)):
            bound = FOR_FIRMS.search(clause.subject)
            if bound is None:
                return Ended(line, clause, None)
            if _NBFCS.search(bound["firms"]):
                return Ended(line, clause, None if only_nbfcs(title) else NBFC)
    return None


def has_words(text: str, words: str) -> bool:
    return re.search(rf"\b{re.escape(words)}\b", text, re.IGNORECASE) is not None


def only_nbfcs(title: str) -> bool:
    """True if the title of a rule says that it binds NBFCs, and names no other firms."""
    return _NBFCS.search(title) is not None and _OTHERS.search(title) is None
