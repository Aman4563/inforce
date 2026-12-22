"""What an amendment does to one paragraph of a document: ``Graph.paragraph_changes``.

An AMENDS edge names a paragraph, and says no more than that. How much of it changes is read
from the edge's evidence, the amendment's own clause:

- ``deleted``: "Paragraph 93 shall be deleted." (or omitted; or "shall stand");
- ``replaced``: "Para 26 shall be substituted by the following, namely:" (or replaced; or "For
  paragraph 26, the following shall be substituted");
- ``amended``: anything else, any other words after the verb included, since they may limit it. The clause may add to the paragraph or change a part of it
  ("Paragraph 10(15A) shall be inserted", "The explanation of paragraph 10(2)(iv) shall be
  deleted"), or be worded in a way not known here. The paragraph may still hold, with a change.

A rule goes on after its numbered paragraph. So a change that takes the whole of it also takes
what follows, such as an Explanation, a sub-paragraph or a table row, up to the next heading,
section or paragraph with a number of its own. RBI prints a paragraph or title it inserted as
"7[16A. ...", which has no number in the parsed page, so text that begins like one ends the rule
too, even if that is not certain. Headings, and the notes at the end of a page on its past
changes ("1 Inserted with effect from ..."), are no part of any rule.

Only edges that count are read (inforce.graph.status): verified, and not yet in the held
wording. An amendment that was itself withdrawn or replaced before its date changes nothing. If
that happened later (``by_ended``), nothing says whether the paragraph came back, so its status
is not known from then on.

``Graph.status_on`` is coarser: it calls a paragraph superseded from the date of any amendment
of it, a change of a part included, and whatever became of the amendment later. A caller that
shows text should go by the effect and dates given here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Literal

from inforce.models import Paragraph

if TYPE_CHECKING:
    from inforce.graph.status import Graph

Effect = Literal["replaced", "deleted", "amended"]

_NUMBER = r"\d{1,3}[A-Z]?(?:\.\d{1,3}[A-Z]?)*"
# The clause's own number, if any, then the paragraph, then only an ending known to set no limit.
_CLAUSE = r"\s*(?:\(\w{1,5}\)|\w{1,5}[.)])?\s*"
_NAMED = (rf"para(?:graph)?\s+(?P<number>{_NUMBER})"
          r"(?:\s+of\s+the\s+(?:said\s+)?(?:Master\s+)?Directions?)?")
_END = r"(?:\s*,?\s*namely)?[\s,.:;-]*"
_DELETED = re.compile(
    rf"{_CLAUSE}(?:the\s+)?{_NAMED},?\s+shall\s+(?:be|stand)\s+(?:deleted|omitted)\s*[.;]\s*",
    re.IGNORECASE)
_REPLACED = re.compile(
    rf"{_CLAUSE}(?:(?:the\s+)?{_NAMED},?\s+shall\s+be\s+(?:substituted|replaced)\s+"
    rf"(?:by\s+the\s+following|as\s+under|as\s+below){_END}"
    rf"|for\s+{_NAMED.replace('number', 'for_number')},?\s+"
    rf"the\s+following\s+shall\s+be\s+substituted{_END})",
    re.IGNORECASE)
# What an inserted paragraph or title begins with, after footnote marks, brackets and quotes.
_ANEW = re.compile(
    r"\d|[A-Z]{1,2}\d*(?:\.\d+)*\s*[.):-](?:\s|$)|[A-Z]{1,2}\.?\d"
    r"|(?:Chapter|(?:Sub-?)?Section|Part|Annex(?:ure)?|Appendix|Schedule)\b|$")
_OPENING = re.compile(r"(?:[\s\[\]\"'\u2018\u2019\u201c\u201d]|\d{1,3}(?=\[))+")
_SUB_PARAGRAPH = re.compile(r"\(\w{1,5}\)")
_NOTE = re.compile(
    r"\d{1,3}\s+(?:Inserted|Substituted|Deleted|Omitted|Added|Amended|Modified|Replaced)\b")


@dataclass(frozen=True)
class ParagraphChange:
    """``named`` is the paragraph the amendment names: this one, or the one it belongs to."""

    para_id: str
    named: str
    effect: Effect
    by: str  # the amending document
    effective: date
    edge_id: str
    by_ended: date | None = None  # when the amendment itself was withdrawn or replaced


def clause_effect(quote: str, number: str | None) -> Effect:
    """What the clause ``quote`` does to the paragraph numbered ``number``."""
    effects: tuple[tuple[re.Pattern[str], Effect], ...] = (
        (_DELETED, "deleted"), (_REPLACED, "replaced"))
    for pattern, effect in effects:
        m = pattern.fullmatch(quote)
        if m and (number or "").upper() in {n.upper() for n in m.groupdict().values() if n}:
            return effect
    return "amended"


def is_rule(p: Paragraph) -> bool:
    """False for a heading, and for a note on a past change of the page."""
    return p.kind != "heading" and not (p.number is None and _NOTE.match(p.text))


def _begins_anew(p: Paragraph, first: Paragraph) -> bool:
    """True if ``p`` begins a rule or section of its own, or may do, and is not of ``first``."""
    if p.kind == "table_row":
        return False
    if p.number:
        return not p.number.startswith(f"{first.number}.") and re.match(r"[\dA-Z]", p.number) is not None
    marks = {m.start: m.end for m in p.footnotes}
    at = 0
    while True:  # marks and brackets come in either order
        m = _OPENING.match(p.text, at)
        after = marks.get(at) or (m.end() if m else at)
        if after == at:
            break
        at = after
    if _SUB_PARAGRAPH.match(p.text, at):
        return False
    return _ANEW.match(p.text[at:].lstrip("(")) is not None


def _whole_rule(paragraphs: list[Paragraph], at: int) -> list[Paragraph]:
    """The paragraph at ``at`` and those that belong to it."""
    first = paragraphs[at]
    out = [first]
    for p in paragraphs[at + 1 :]:
        if _begins_anew(p, first) or not is_rule(p) or (p.chapter, p.section) != (first.chapter, first.section):
            break
        out.append(p)
    return out


def paragraph_changes(graph: Graph) -> dict[str, list[ParagraphChange]]:
    """Every change of a held paragraph, by paragraph id, each list by date, then edge id."""
    out: dict[str, list[ParagraphChange]] = {}
    for named, edge, effective, ended in graph.amendments():
        paragraphs = graph.docs[graph.doc_of(named)].paragraphs
        at = next(i for i, p in enumerate(paragraphs) if p.para_id == named)
        effect = clause_effect(edge.evidence.quote, paragraphs[at].number)
        for p in _whole_rule(paragraphs, at):
            out.setdefault(p.para_id, []).append(ParagraphChange(
                p.para_id, named, effect, graph.doc_of(edge.src), effective, edge.edge_id,
                ended))
    for changes in out.values():
        changes.sort(key=lambda c: (c.effective, c.edge_id))
    return out
