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
section or paragraph with a number of its own. A heading numbered "(1)" is inside the rule, and
a clause that keeps the notes ("Paragraphs 45 to 49 (except Notes)") stops at them. RBI prints a paragraph or title it inserted as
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
from typing import TYPE_CHECKING

from inforce.graph.amend_clauses import Effect, leading_number, read_clause
from inforce.models import Paragraph

if TYPE_CHECKING:
    from inforce.graph.status import Graph


_NUMBER = r"\d{1,3}[A-Z]?(?:\.\d{1,3}[A-Z]?)*"
# What an inserted paragraph or title begins with, after footnote marks, brackets and quotes.
_ANEW = re.compile(
    r"\d|[A-Z]{1,2}\d*(?:\.\d+)*\s*[.):-](?:\s|$)|[A-Z]{1,2}\.?\d"
    r"|(?:Chapter|(?:Sub-?)?Section|Part|Annex(?:ure)?|Appendix|Schedule)\b|$")
_OPENING = re.compile(r"(?:[\s\[\]\"'\u2018\u2019\u201c\u201d]|\d{1,3}(?=\[))+")
_AMENDING = re.compile(r"\bamendment\b", re.IGNORECASE)
_NOTES = re.compile(r"\s*Notes?\s*:", re.IGNORECASE)
# "9[Mandatory compliance with Prudential Norms 4D. A residuary ...": a title, then its number
_TITLED = re.compile(
    r"[\s\[\]\"'\d]*[A-Z][^.;:]{3,90}?\s\d{1,3}[A-Z]{0,2}\.\s*(?:\(\d+\)\s*)?[A-Z]")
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
    reading = read_clause(quote)
    return (reading and number and reading.effect_on(number)) or "amended"


def is_rule(p: Paragraph) -> bool:
    """False for a heading, and for a note on a past change of the page."""
    return p.kind != "heading" and not (p.number is None and _NOTE.match(p.text))


def _begins_anew(p: Paragraph, first: Paragraph) -> bool:
    """True if ``p`` begins a rule or section of its own, or may do, and is not of ``first``."""
    if p.kind == "table_row":
        return False
    if p.number:
        return (not p.number.startswith(f"{leading_number(first)}.")
                and re.match(r"[\dA-Z]", p.number) is not None)
    if _TITLED.match(p.text):
        return True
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


def _whole_rule(paragraphs: list[Paragraph], at: int, notes_stay: bool = False,
                quoted: bool = False) -> list[Paragraph]:
    """The paragraph at ``at`` and those that belong to it. ``notes_stay``: the clause keeps the
    notes under it. ``quoted``: it is new text in an amendment, which ends where the quote does."""
    first = paragraphs[at]
    out = [first]
    if quoted and first.text.count('"') % 2 and not first.text.startswith('"'):
        return out
    section = first.section
    for p in paragraphs[at + 1 :]:
        if p.chapter != first.chapter or _begins_anew(p, first) or (
                notes_stay and _NOTES.match(p.text)):
            break
        if p.kind == "heading" and _SUB_PARAGRAPH.match(p.text):
            section = p.section  # "(1) Operational Aspects", inside the paragraph
            continue
        if not is_rule(p) or p.section != section:
            break
        out.append(p)
        if quoted and p.text.count('"') % 2:
            break
    return out


def paragraph_changes(graph: Graph) -> dict[str, list[ParagraphChange]]:
    """Every change of a held paragraph, by paragraph id, each list by date, then edge id."""
    out: dict[str, list[ParagraphChange]] = {}
    for named, edge, effective, ended in graph.amendments():
        doc = graph.docs[graph.doc_of(named)]
        paragraphs = doc.paragraphs
        at = next(i for i, p in enumerate(paragraphs) if p.para_id == named)
        quote = edge.evidence.quote
        effect = clause_effect(quote, leading_number(paragraphs[at]))
        reading = read_clause(quote)
        notes_stay = reading is not None and reading.notes_stay
        for p in _whole_rule(paragraphs, at, notes_stay, _AMENDING.search(doc.title) is not None):
            out.setdefault(p.para_id, []).append(ParagraphChange(
                p.para_id, named, effect, graph.doc_of(edge.src), effective, edge.edge_id,
                ended))
    for changes in out.values():
        changes.sort(key=lambda c: (c.effective, c.edge_id))
    return out
