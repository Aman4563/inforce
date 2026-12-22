"""What an amendment does to one paragraph of a document: ``Graph.paragraph_changes``.

An AMENDS edge names a paragraph, and says no more than that. How much of it changes is read
from the edge's evidence, the amendment's own clause:

- ``deleted``: "Paragraph 93 shall be deleted." (or omitted; or "shall stand");
- ``replaced``: "Para 26 shall be substituted by the following, namely:" (or replaced; or "For
  paragraph 26, the following shall be substituted");
- ``amended``: anything else. The clause may add to the paragraph or change a part of it
  ("Paragraph 10(15A) shall be inserted", "The explanation of paragraph 10(2)(iv) shall be
  deleted"), hold words that may limit it, or be worded in a way not known here. So may a later
  line of the amendment ("The above shall not apply to ..."), which is read on its page. The
  paragraph may still hold, with a change.

A rule goes on after its numbered paragraph. So a change that takes the whole of it also takes
what follows, such as an Explanation, a sub-paragraph or a table row, up to the next heading,
section or paragraph with a number of its own. A heading numbered "(1)" is inside the rule, and
a clause that keeps the notes ("Paragraphs 45 to 49 (except Notes)") stops at them. RBI prints a paragraph or title it inserted as
"7[16A. ...", which has no number in the parsed page, so text that begins like one ends the rule
too, even if that is not certain.

A plain heading may stand between a paragraph and items of its own ("A.1 Policies", then "(1)" to
"(8)" of paragraph 7). Nothing says whether they go with it. So a paragraph that is deleted or
replaced leaves them, up to the next numbered paragraph, marked ``amended``; one that is
``amended`` marks all of that text. A clause that takes a sub-paragraph as a whole ("7(7) shall
be deleted") ends that item, if there is only one of its number, and marks the rest. Headings, and the notes at the end of a page on its past
changes ("1 Inserted with effect from ..."), are no part of any rule.

Only edges that count are read (inforce.graph.status): verified, and not yet in the held
wording. An amendment that was itself withdrawn or replaced before its date changes nothing. If
that happened later (``by_ended``), nothing says whether the paragraph came back, so its status
is not known from then on.

``Graph.status_on`` goes by the effects given here, for sub-paragraphs too: text that is deleted
or replaced is superseded from the date, and text that is ``amended`` keeps the status of its
document, with a note.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from inforce.graph.amend_clauses import Effect, leading_number, read_clause
from inforce.graph.amendments import NOTE, limited
from inforce.models import Doc, Edge, Paragraph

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


_PRINTED = re.compile(
    r"(?:[\s\[\]\"'\d]*\[)?(?:[A-Z][^.;:]{3,90}?\s)?(\d{1,3}[A-Z]{0,2})\.(?!\d)")


def printed_number(p: Paragraph) -> str | None:
    """The number of a paragraph RBI inserted, printed "9[64A. ..." or "9[<title> 64A. ..."."""
    m = _PRINTED.match(p.text) if "[" in p.text else None
    return m[1] if m else None


def is_rule(p: Paragraph) -> bool:
    """False for a heading, and for a note on a past change of the page."""
    return p.kind != "heading" and not (p.number is None and NOTE.match(p.text))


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


_ELSEWHERE = re.compile(r"\s*(?:Chapter|Annex|Appendix|Schedule)", re.IGNORECASE)


def _reach(paragraphs: list[Paragraph], at: int) -> list[Paragraph]:
    """All that may belong to the paragraph at ``at``: what follows it up to the next numbered
    paragraph, past headings without a number of that kind."""
    first, out = paragraphs[at], [paragraphs[at]]
    for p in paragraphs[at + 1 :]:
        if p.chapter != first.chapter:
            break
        if p.kind == "heading" and not _SUB_PARAGRAPH.match(p.text):
            if _ELSEWHERE.match(p.text) or (p.number and p.number[0].isdigit()):
                break  # "41. Setting up insurance Joint Ventures": the next paragraph
            continue
        if _begins_anew(p, first) or not (is_rule(p) or p.kind == "heading"):
            break
        if is_rule(p):
            out.append(p)
    return out


def holds_annex(doc: Doc, name: str) -> bool:
    """True if the page has the annex ``name`` ("Annex I") under a line of its own."""
    begins = re.compile(rf"\s*{re.escape(name)}(?![\w-])", re.IGNORECASE)
    return any(begins.match(p.text) for p in doc.paragraphs)


def _style(token: str) -> str:
    if token.isdigit():
        return "1"
    return "a" if token.islower() else "A" if token.isupper() else "?"


def _item(rule: list[Paragraph], path: tuple[str, ...]) -> list[Paragraph]:
    """The sub-paragraph ``path`` of ``rule`` with the items under it, or none if its number is
    not there once and only once. An unnumbered line after it may be of the whole paragraph, so
    it is left out, and so is an item that could be the next one."""
    found = rule[1:]
    for n, token in enumerate(path):
        at = [i for i, p in enumerate(found) if p.number == f"({token})"]
        if len(at) != 1:
            return []
        above = {_style(t) for t in path[: n + 1]}
        end = at[0] + 1
        while end < len(found) and (m := re.fullmatch(r"\((\w+)\)", found[end].number or "")) and (
                _style(m[1]) not in above):
            end += 1
        found = found[at[0] : end]
        if n + 1 < len(path):
            found = found[1:]
    return found


def _limited(source: Doc | None, quote: str) -> bool:
    if source is None:
        return False
    at = next((i for i, p in enumerate(source.paragraphs) if quote in p.text), None)
    return at is not None and limited(source, at)


def effects(paragraphs: list[Paragraph], at: int, quote: str, limit: bool = False,
            quoted: bool = False) -> dict[str, Effect]:
    """What the clause ``quote``, which names the paragraph at ``at``, does to it and to each
    paragraph that belongs to it, by paragraph id. ``limit``: a later line limits the clause.
    ``quoted``: see ``_whole_rule``."""
    number = leading_number(paragraphs[at])
    reading = read_clause(quote)
    effect: Effect = "amended" if limit else clause_effect(quote, number)
    notes_stay = reading is not None and reading.notes_stay
    if quoted:
        return {p.para_id: effect for p in _whole_rule(paragraphs, at, notes_stay, True)}
    rule = _reach(paragraphs, at)
    out: dict[str, Effect] = {} if notes_stay else {p.para_id: "amended" for p in rule}
    if effect != "amended" or notes_stay:
        out |= {p.para_id: effect for p in _whole_rule(paragraphs, at, notes_stay)}
    elif reading is not None and number and not limit:
        for path in reading.items_of(number):
            out |= {p.para_id: reading.effect for p in _item(rule, path)}
    return out


def edge_effects(docs: dict[str, Doc], edge: Edge, named: str) -> dict[str, Effect]:
    """``effects`` of the AMENDS edge ``edge`` on the held paragraph ``named``, whatever its date."""
    doc = docs[named.rsplit("/", 1)[0]]
    at = next(i for i, p in enumerate(doc.paragraphs) if p.para_id == named)
    quote = edge.evidence.quote
    return effects(doc.paragraphs, at, quote, _limited(docs.get(edge.evidence.doc_id), quote),
                   _AMENDING.search(doc.title) is not None)


def paragraph_changes(graph: Graph) -> dict[str, list[ParagraphChange]]:
    """Every change of a held paragraph, by paragraph id, each list by date, then edge id."""
    out: dict[str, list[ParagraphChange]] = {}
    for named, edge, effective, ended in graph.amendments():
        given = graph.effects
        found = edge_effects(graph.docs, edge, named) if given is None else given.get(
            edge.edge_id, {named: "amended"})
        for para_id, effect in found.items():
            out.setdefault(para_id, []).append(ParagraphChange(
                para_id, named, effect, graph.doc_of(edge.src), effective, edge.edge_id, ended))
    for changes in out.values():
        changes.sort(key=lambda c: (c.effective, c.edge_id))
    return out
