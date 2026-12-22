"""What an amendment does to one paragraph of a document: ``Graph.paragraph_changes``.

An AMENDS edge names a paragraph, and says no more than that. How much of it changes is read
from the edge's evidence, the amendment's own clause:

- ``deleted``: "Paragraph 93 shall be deleted" (or omitted);
- ``replaced``: "Para 26 shall be substituted by the following";
- ``amended``: anything else. The clause may add to the paragraph or change a part of it
  ("Paragraph 10(15A) shall be inserted", "The explanation of paragraph 10(2)(iv) shall be
  deleted"), or be worded in a way not known here. The paragraph may still hold, with a change.

A rule goes on after its numbered paragraph. So a change that takes the whole of it also takes
what follows, such as an Explanation, a sub-paragraph or a table row, up to the next heading,
section or paragraph with a number of its own. Headings, and the notes at the end of a page on
its past changes ("1 Inserted with effect from ..."), are no part of any rule.

Only edges that count are read (inforce.graph.status): verified, and not yet in the held
wording. ``Graph.status_on`` calls a paragraph superseded from the date of any of them, a
change of a part included; a caller that shows text should go by the effect given here.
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
_WHOLE = re.compile(
    r"\s*(?:\(\w{1,5}\)|\w{1,5}[.)])?\s*(?:the\s+)?para(?:graph)?\s+"  # its own number, if any
    rf"(?P<number>{_NUMBER})\s+(?:of\s+the\s+(?:said\s+)?(?:Master\s+)?Directions?,?\s+)?"
    r"shall\s+be\s+(?P<verb>substituted|deleted|omitted)\b(?!.*\b(?:except|only|extent)\b)",
    re.IGNORECASE | re.DOTALL,
)
_OWN_NUMBER = re.compile(_NUMBER)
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


def clause_effect(quote: str, number: str | None) -> Effect:
    """What the clause ``quote`` does to the paragraph numbered ``number``."""
    m = _WHOLE.match(quote)
    if m is None or m["number"].upper() != (number or "").upper():
        return "amended"
    return "replaced" if m["verb"].lower() == "substituted" else "deleted"


def is_rule(p: Paragraph) -> bool:
    """False for a heading, and for a note on a past change of the page."""
    return p.kind != "heading" and not (p.number is None and _NOTE.match(p.text))


def _whole_rule(paragraphs: list[Paragraph], at: int) -> list[Paragraph]:
    """The paragraph at ``at`` and those that belong to it."""
    first = paragraphs[at]
    out = [first]
    for p in paragraphs[at + 1 :]:
        numbered = p.kind != "table_row" and p.number and _OWN_NUMBER.fullmatch(p.number)
        if numbered and not p.number.startswith(f"{first.number}."):
            break
        if not is_rule(p) or (p.chapter, p.section) != (first.chapter, first.section):
            break
        out.append(p)
    return out


def paragraph_changes(graph: Graph) -> dict[str, list[ParagraphChange]]:
    """Every change of a held paragraph, by paragraph id, each list by date, then edge id."""
    out: dict[str, list[ParagraphChange]] = {}
    for named, edge, effective in graph.amendments():
        paragraphs = graph.docs[graph.doc_of(named)].paragraphs
        at = next(i for i, p in enumerate(paragraphs) if p.para_id == named)
        effect = clause_effect(edge.evidence.quote, paragraphs[at].number)
        for p in _whole_rule(paragraphs, at):
            out.setdefault(p.para_id, []).append(ParagraphChange(
                p.para_id, named, effect, graph.doc_of(edge.src), effective, edge.edge_id))
    for changes in out.values():
        changes.sort(key=lambda c: (c.effective, c.edge_id))
    return out
