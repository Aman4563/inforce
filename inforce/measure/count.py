"""What one answer counts for: docs/evaluation.md, "Of the answers".

``count`` gives a row of small numbers for one question and one side. A figure that does not concern
the question is None: a trap where none was set, a needed paragraph where the pages hold no answer.
Nothing here asks a model. The status of what a claim quotes is asked of the graph again and not read
off the answer, in the same way for both sides.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date
from typing import TYPE_CHECKING, Any

from inforce.eval.gold import places
from inforce.pipeline.answer import _clear, _footnoted, _spans
from inforce.pipeline.in_force import NOT_IN_FORCE, lines_in_force
from inforce.pipeline.limits import _SENTENCE, Limits, limits_in_force
from inforce.pipeline.router import _DATE, extract_date
from inforce.textnorm import normalize

if TYPE_CHECKING:
    from inforce.eval.gold import GoldItem
    from inforce.graph.status import Graph
    from inforce.measure.given import Claim, Given
    from inforce.models import Chunk, Doc

DID_NOT_APPLY = NOT_IN_FORCE - {"status_unknown"}
SENTENCE_MIN = 40  # characters of a sentence that is looked for elsewhere

_RULE = (r"(?:rules?|circulars?|(?:master\s+)?directions?|regulations?|instructions?|guidelines?"
         r"|provisions?|paragraphs?|versions?|requirements?|norms?|limits?|orders?|notifications?)")
_SAYS_SO = re.compile(
    r"\b(?:no\s+longer"
    r"|not\s+(?:yet\s+)?(?:in\s+(?:force|effect)|effective|applicable)"
    r"|(?:did|does|do)\s+not\s+(?:yet\s+)?apply"
    r"|repealed|superseded|expired|lapsed|ceased"
    r"|(?:is|are|was|were|been)\s+(?:\w+\s+)?(?:withdrawn|replaced|deleted)"
    r"|previously|formerly|used\s+to"
    rf"|(?:earlier|previous|former|old)\s+{_RULE}"
    r"|(?:will|shall)\s+(?:come\s+into\s+(?:force|effect)|take\s+effect))\b", re.IGNORECASE)
_END = re.compile(r"\b(?:until|till|up\s+to|before)\s+(?=\S)", re.IGNORECASE)
_YEAR = re.compile(r"(?<![\d,.])(?:19|20)\d\d(?![\d,.]*\d)")
_LIMITING = re.compile(
    r"\b(?:except\w*|unless|provided\s+(?:that|the|it|they)|other\s+than|exclud\w+|exempt\w*"
    r"|subject\s+to|only\s+(?:if|when|where|for|to)|not\s+(?:be\s+)?appl(?:y|ied|icable))\b",
    re.IGNORECASE)
_MARKER = re.compile(r"[\W_]*(?:\(\w{1,4}\)|\w{1,3}[.)])\s+")  # "(b) ", "7. " before a sentence


def says_so(text: str, as_of: date) -> bool:
    """Whether a claim's own words say that the rule did not apply on ``as_of``, by the list of
    docs/evaluation.md. It can be wrong both ways."""
    if _SAYS_SO.search(text) or any(int(y) > as_of.year for y in _YEAR.findall(text)):
        return True
    named = [d for m in _DATE.finditer(normalize(text)) if (d := extract_date(m[0]))]
    ends = [d for m in _END.finditer(text) if (d := _date_at(text[m.end() :]))]
    return any(d > as_of for d in named) or any(d <= as_of for d in ends)


def _date_at(text: str) -> date | None:
    """The date that ``text`` begins with, or None."""
    m = _DATE.match(normalize(text))
    return extract_date(m[0]) if m else None


class _Page:
    """What a document's lines need to be judged, worked out once."""

    def __init__(self, doc: Doc) -> None:
        self.doc, self.limits = doc, Limits(doc.paragraphs)

    def lines(self, start: int, end: int) -> list[int]:
        return [i for i, p in enumerate(self.doc.paragraphs) if p.start < end and start < p.end]


class Counter:
    """Counts answers against one graph. ``chunks`` maps the id of every passage to it."""

    def __init__(self, graph: Graph, chunks: Mapping[str, Chunk]) -> None:
        self.graph, self.chunks = graph, chunks
        self._pages: dict[str, _Page] = {}

    def page(self, doc_id: str) -> _Page:
        if doc_id not in self._pages:
            self._pages[doc_id] = _Page(self.graph.docs[doc_id])
        return self._pages[doc_id]

    def reason(self, item: GoldItem, doc_id: str, start: int, end: int) -> str | None:
        """Why the text from ``start`` to ``end`` did not apply, None if it did."""
        lines = self.page(doc_id).lines(start, end)
        return lines_in_force(self.graph, doc_id, lines, item.as_of, item.entity).reason

    def source(self, item: GoldItem, c: Claim) -> str:
        """"applied", "unknown" or "did_not_apply": of the places where the passage has the quote, the
        one that applied counts."""
        spots = [(c.start, c.end)]
        if (chunk := self.chunks.get(c.chunk_id)) is not None:  # not a piece shown as an exception
            quote = self.graph.docs[c.doc_id].text[c.start : c.end]
            zones = _footnoted(chunk.text, chunk.marks)
            spots += [(chunk.start + a, chunk.start + b)
                      for a, b in _spans(quote, chunk.text, chunk.marks) if _clear((a, b), zones)]
        return _judged(self.reason(item, c.doc_id, *spot) for spot in spots)

    def sentence(self, c: Claim) -> str:
        """The whole sentences that the quote is from, without the number of the rule."""
        doc = self.graph.docs[c.doc_id]
        lines = [doc.paragraphs[i] for i in self.page(c.doc_id).lines(c.start, c.end)]
        first, last = lines[0], lines[-1]
        begins = [first.start, *(first.start + m.end() for m in _SENTENCE.finditer(first.text))]
        ends = [last.end, *(last.start + m.start() for m in _SENTENCE.finditer(last.text))]
        start = max(x for x in begins if x <= c.start)
        text = doc.text[start : min(x for x in ends if x >= c.end)]
        return text[m.end() :] if (m := _MARKER.match(text)) else text

    def elsewhere(self, item: GoldItem, sentence: str) -> str | None:
        """How the rule fares that has the same sentence and applied on the date: "applied", "unknown"
        if the graph does not know of any more than that, None if there is no such rule."""
        if len(normalize(sentence)) < SENTENCE_MIN:
            return None
        found = [self.reason(item, d.doc_id, *spot) for d in self.graph.docs.values()
                 if item.entity is None or not d.entity_types or item.entity in d.entity_types
                 for spot in places(sentence, d)]
        got = _judged(found) if found else None
        return None if got == "did_not_apply" else got


def _judged(reasons: Any) -> str:
    """Of several places: "applied" if one did, else "unknown" if that is so of one."""
    found = set(reasons)
    if None in found:
        return "applied"
    return "unknown" if "status_unknown" in found else "did_not_apply"


def count(item: GoldItem, got: Given, graph: Graph | None, chunks: Mapping[str, Chunk],
          counter: Counter | None = None) -> dict[str, Any]:
    """The row of ``got``, one side's answer to ``item``. ``counter`` keeps what is worked out of the
    pages for the next answer."""
    by = counter or Counter(graph, chunks)
    quoted = [{by.graph.docs[c.doc_id].paragraphs[i].para_id for i in by.page(c.doc_id).lines(c.start, c.end)}
              for c in got.claims]
    said = [says_so(c.text, item.as_of) for c in got.claims]
    source = [by.source(item, c) for c in got.claims]
    gone = [s == "did_not_apply" for s in source]
    words = [by.elsewhere(item, by.sentence(c)) if g else None
             for c, g in zip(got.claims, gone, strict=True)]
    # of each claim that quotes such a rule, whose words no rule had that applied: whether it says so
    stated = [told for g, w, told in zip(gone, words, said, strict=True) if g and w is None]
    old = [g and not told for g, told in zip(gone, said, strict=True)]
    known, left = _exceptions(item, got.claims, quoted, source, by)
    needed = {c.para_id for c in item.citations or []}
    every = set().union(*quoted)
    trap = item.trap_source.para_id if item.trap_source else None
    return {
        "claims": len(got.claims), "dropped": got.dropped, "not_in_force": got.not_in_force,
        "bad_replies": got.bad_replies, "read": got.read, "refused": got.refused,
        "did_not_apply": int(not all(stated)), "old_told": int(any(stated)), "quotes_old": int(any(old)),
        "unknown": int("unknown" in source or any(o and w == "unknown"
                                                  for o, w in zip(old, words, strict=True))),
        "trap": None if trap is None else int(any(
            trap in q and not told for q, told in zip(quoted, said, strict=True))),
        "cites": int(bool(needed & every)) if needed else None,
        "cites_all": int(needed <= every) if needed else None,
        "exceptions": known, "left_out": left, "leaves_out": int(left > 0),
    }


def _exceptions(item: GoldItem, claims: Sequence[Claim], quoted: Sequence[set[str]],
                source: Sequence[str], by: Counter) -> tuple[int, int]:
    """How many exceptions the code is sure of to the rules quoted that applied, and how many of them
    no claim mentions."""
    every = set().union(*quoted)
    known: dict[tuple[str, ...], bool] = {}  # each with whether it is mentioned
    for c, state in zip(claims, source, strict=True):
        if state != "applied":
            continue
        page = by.page(c.doc_id)
        for x in limits_in_force(page.limits, page.lines(c.start, c.end), by.graph, c.doc_id,
                                 item.as_of, item.entity):
            if not x.maybe:
                told = bool(every & set(x.para_ids)) or bool(_LIMITING.search(c.text))
                known[tuple(x.para_ids)] = known.get(tuple(x.para_ids), False) or told
    return len(known), sum(not told for told in known.values())


__all__ = ["DID_NOT_APPLY", "SENTENCE_MIN", "Counter", "count", "says_so"]
