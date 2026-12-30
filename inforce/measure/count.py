"""What one answer counts for: docs/evaluation.md, "Of the answers".

``count`` gives a row of small numbers for one question and one side. A figure that does not concern
the question is None: a trap where none was set, a needed paragraph where the pages hold no answer.
Nothing here asks a model. The status of what a claim quotes is asked of the graph again and not read
off the answer, in the same way for both sides.

A rule that says nearly the same is looked for in every sentence of every page. ``Counter`` keeps them by
what has to be equal in both (``inforce.measure.words``), so that none that fits is missed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from functools import cached_property
from typing import TYPE_CHECKING, Any

from inforce.eval.certain import Doubts
from inforce.eval.gold import places
from inforce.graph.outline import _MARKER, _NUMBER, _bare
from inforce.graph.status import _WORDING_NOTE
from inforce.measure.words import Said, is_amount, near, said, says_so
from inforce.pipeline.answer import _clear, _footnoted, _spans
from inforce.pipeline.in_force import NOT_IN_FORCE, lines_in_force
from inforce.pipeline.limits import _SENTENCE, Limits, limits_in_force
from inforce.store import Snapshot
from inforce.textnorm import normalize

if TYPE_CHECKING:
    from inforce.eval.gold import GoldItem
    from inforce.graph.status import Graph
    from inforce.measure.given import Claim, Given
    from inforce.models import Chunk, Doc
    from inforce.pipeline.in_force import QuoteStatus

DID_NOT_APPLY = NOT_IN_FORCE - {"status_unknown"}
SENTENCE_MIN = 40  # characters of a sentence that is looked for elsewhere
_LATER_WORDING = _WORDING_NOTE.split("{}")[0]  # how the graph's note on it begins

_LIMITING = re.compile(
    r"\b(?:except\w*|unless|provided\s+(?:that|the|it|they)|other\s+than|exclud\w+|exempt\w*"
    r"|subject\s+to|only\s+(?:if|when|where|for|to)|not\s+(?:be\s+)?appl(?:y|ied|icable))\b",
    re.IGNORECASE)


class _Page:
    """What a document's lines need to be judged, worked out once."""

    def __init__(self, doc: Doc) -> None:
        self.doc, self.limits = doc, Limits(doc.paragraphs)

    def lines(self, start: int, end: int) -> list[int]:
        return [i for i, p in enumerate(self.doc.paragraphs) if p.start < end and start < p.end]

    def sentences(self, i: int) -> list[tuple[int, int]]:
        """Where the sentences of line ``i`` stand in the document, each without the number of its rule."""
        p = self.doc.paragraphs[i]
        text = _bare(p)
        if p.kind == "heading":
            return [(p.start, p.end)]
        breaks = [m.span() for m in _SENTENCE.finditer(text)]
        begins, ends = [0, *(b for _, b in breaks)], [*(a for a, _ in breaks), len(text)]
        out = [(_words_at(text, a), b) for a, b in zip(begins, ends, strict=True)]
        return [(p.start + a, p.start + b) for a, b in out if a < b]

    def bare(self, start: int, end: int) -> str:
        """The text from ``start`` to ``end``, of one line, without its footnote marks."""
        [i] = self.lines(start, end)
        p = self.doc.paragraphs[i]
        return _bare(p)[start - p.start : end - p.start]


def _words_at(text: str, at: int) -> int:
    """Where the words of a rule begin that stands at ``at``, behind its numbers: "3. (1) The ...", but
    not behind an amount."""
    at += len(text[at:]) - len(text[at:].lstrip(" |[\"'\u201c\u2018"))
    if (m := _NUMBER.match(text, at)) and not is_amount(text, m.end()):
        at = m.end()
    while m := _MARKER.match(text, at):
        at = m.end()
    return at + len(text[at:]) - len(text[at:].lstrip())


class Counter:
    """Counts answers against one graph. ``chunks`` maps the id of every passage to it."""

    def __init__(self, graph: Graph, chunks: Mapping[str, Chunk]) -> None:
        self.graph, self.chunks = graph, chunks
        self._pages: dict[str, _Page] = {}

    def page(self, doc_id: str) -> _Page:
        if doc_id not in self._pages:
            self._pages[doc_id] = _Page(self.graph.docs[doc_id])
        return self._pages[doc_id]

    def status(self, item: GoldItem, doc_id: str, start: int, end: int) -> QuoteStatus:
        lines = self.page(doc_id).lines(start, end)
        return lines_in_force(self.graph, doc_id, lines, item.as_of, item.entity)

    def reason(self, item: GoldItem, doc_id: str, start: int, end: int) -> str | None:
        """Why the text from ``start`` to ``end`` did not apply, None if it did. Each of its lines is judged by
        itself, and one that did not apply decides over one whose status is not known, whichever stands first."""
        page = self.page(doc_id)
        lines = [page.doc.paragraphs[i] for i in page.lines(start, end)]
        each = [self.status(item, doc_id, p.start, p.end).reason for p in lines]
        return next((r for r in each if r in DID_NOT_APPLY), next(filter(None, each), None))

    def spots(self, c: Claim) -> list[tuple[int, int]]:
        """Where the passage of ``c`` has its quote, the place that was found for it first."""
        spots = [(c.start, c.end)]
        if (chunk := self.chunks.get(c.chunk_id)) is not None:  # not a piece shown as an exception
            quote = self.graph.docs[c.doc_id].text[c.start : c.end]
            zones = _footnoted(chunk.text, chunk.marks)
            spots += [(chunk.start + a, chunk.start + b)
                      for a, b in _spans(quote, chunk.text, chunk.marks) if _clear((a, b), zones)]
        return spots

    def source(self, item: GoldItem, c: Claim) -> str:
        """"applied", "unknown" or "did_not_apply": of the places where the passage has the quote, the
        one that applied counts."""
        return _judged(self.reason(item, c.doc_id, *spot) for spot in self.spots(c))

    @cached_property
    def _doubts(self) -> Doubts:
        """What is open about each rule, as the page and the test questions see it."""
        return Doubts(Snapshot(docs=list(self.graph.docs.values()), edges=list(self.graph._by_id.values())),
                      self.graph)

    def rests_on(self, item: GoldItem, c: Claim) -> tuple[bool, bool]:
        """Of a claim whose rule applied: whether something about that rule is open on the date, and
        whether only a later wording of it is held. A line that opens the list belongs to it."""
        held = [x for spot in self.spots(c) if (x := self.status(item, c.doc_id, *spot)).reason is None]
        return (all(any(self._doubts.about(p.para_id, item.as_of, item.entity) for p in (*x.openers, *x.paragraphs))
                    for x in held),
                all(any(n.text.startswith(_LATER_WORDING) for n in x.notes) for x in held))

    def sentence(self, c: Claim) -> str:
        """The whole sentences that the quote is from, in one piece, without the number of the rule."""
        page = self.page(c.doc_id)
        spans = [s for i in page.lines(c.start, c.end) for s in page.sentences(i)]
        touched = [s for s in spans if s[0] < c.end and c.start < s[1]] or spans[:1]
        return page.doc.text[touched[0][0] : touched[-1][1]] if touched else ""

    def elsewhere(self, item: GoldItem, sentence: str) -> str | None:
        """How the rule fares that has the same sentence word for word: "applied" if one did on the date,
        "unknown" if the graph does not know of any more than that, None if there is no such rule."""
        if len(normalize(sentence)) < SENTENCE_MIN:
            return None
        return _best(self.reason(item, d.doc_id, *spot) for d in self.graph.docs.values()
                     if _concerns(d, item) for spot in places(sentence, d))

    @cached_property
    def _sentences(self) -> dict[tuple[Any, ...], list[tuple[Said, str, int, int]]]:
        """Every sentence of every rule, by what has to be equal in one that says nearly the same."""
        out: dict[tuple[Any, ...], list[tuple[Said, str, int, int]]] = {}
        for doc_id, doc in self.graph.docs.items():
            page = self.page(doc_id)
            for i, p in enumerate(doc.paragraphs):
                for start, end in page.sentences(i) if p.kind != "heading" else ():
                    says = said(_bare(p)[start - p.start : end - p.start])
                    out.setdefault(says.alike, []).append((says, doc_id, start, end))
        return out

    def nearly(self, item: GoldItem, doc_id: str, start: int, end: int, marked: bool = False) -> str | None:
        """The same for the rules with a sentence that is nearly the one from ``start`` to ``end``. For one that
        is ``marked`` as the trap it has to have the same words in the same order."""
        page = self.page(doc_id)
        if len(normalize(page.doc.text[start:end])) < SENTENCE_MIN:
            return None
        says = said(page.bare(start, end))
        return _best(self.reason(item, other, a, b) for x, other, a, b in self._sentences.get(says.alike, ())
                     if _concerns(self.graph.docs[other], item)
                     and (x.words == says.words if marked else near(says, x)))

    def says_the_same(self, item: GoldItem, c: Claim) -> tuple[str | None, str | None]:
        """How the rules fare that say the same as the sentences which ``c`` quotes and which did not
        apply: first if they have to say it word for word, then if nearly is enough. For the paragraph
        marked as the trap only the same words in the same order are."""
        trap = item.trap_source.para_id if item.trap_source else None
        whole = self.elsewhere(item, self.sentence(c))
        if whole == "applied":
            return whole, whole
        page = self.page(c.doc_id)
        word, nearly = [], []
        for i in page.lines(c.start, c.end):
            p = page.doc.paragraphs[i]
            why = self.reason(item, c.doc_id, p.start, p.end)
            if p.kind == "heading" or why is None:
                continue
            itself = "unknown" if why == "status_unknown" else None  # then no more than its status is missing
            for a, b in page.sentences(i):
                if a < c.end and c.start < b:
                    word.append(_better(self.elsewhere(item, page.doc.text[a:b]), itself))
                    nearly.append(_better(word[-1], self.nearly(item, c.doc_id, a, b, marked=p.para_id == trap)))
        return _better(whole, _worst(word)), _better(whole, _worst(nearly))


def _judged(reasons: Iterable[str | None]) -> str:
    """Of several places: "applied" if one did, else "unknown" if that is so of one."""
    unknown = False
    for reason in reasons:
        if reason is None:
            return "applied"
        unknown = unknown or reason == "status_unknown"
    return "unknown" if unknown else "did_not_apply"


def _best(reasons: Iterable[str | None]) -> str | None:
    """The same, with None if none applied."""
    got = _judged(reasons)
    return None if got == "did_not_apply" else got


def _better(a: str | None, b: str | None) -> str | None:
    return next((x for x in ("applied", "unknown") if x in (a, b)), None)


def _worst(found: Sequence[str | None]) -> str | None:
    """Of the sentences of a quote, each of which needs a rule that says it."""
    return None if not found or None in found else "unknown" if "unknown" in found else "applied"


def _concerns(doc: Doc, item: GoldItem) -> bool:
    return item.entity is None or not doc.entity_types or item.entity in doc.entity_types


def count(item: GoldItem, got: Given, graph: Graph | None, chunks: Mapping[str, Chunk],
          counter: Counter | None = None) -> dict[str, Any]:
    """The row of ``got``, one side's answer to ``item``. ``counter`` keeps what is worked out of the
    pages for the next answer."""
    by = counter or Counter(graph, chunks)
    quoted = [{by.graph.docs[c.doc_id].paragraphs[i].para_id for i in by.page(c.doc_id).lines(c.start, c.end)}
              for c in got.claims]
    told = [says_so(c.text, item.as_of) for c in got.claims]
    source = [by.source(item, c) for c in got.claims]
    gone = [s == "did_not_apply" for s in source]
    same = [by.says_the_same(item, c) if g else (None, None) for c, g in zip(got.claims, gone, strict=True)]
    # of each claim that quotes such a rule, which no rule says that applied: whether it says so
    stated = [so for g, (_, nearly), so in zip(gone, same, told, strict=True) if g and nearly is None]
    old = [g and not so for g, so in zip(gone, told, strict=True)]
    # those that would be wrong if a rule had to say the same word for word
    strict = [nearly for o, (word, nearly) in zip(old, same, strict=True) if o and word is None]
    # those that are wrong because they quote the paragraph marked as the trap, and would be let off elsewhere
    unmarked = replace(item, trap_source=None)
    marked = [c for c, o, (_, nearly) in zip(got.claims, old, same, strict=True)
              if item.trap_source and o and nearly is None and by.says_the_same(unmarked, c)[1] is not None]
    rests = [by.rests_on(item, c) for c, s in zip(got.claims, source, strict=True) if s == "applied"]
    known, left = _exceptions(item, got.claims, quoted, source, by)
    needed = {c.para_id for c in item.citations or []}
    every = set().union(*quoted)
    trap = item.trap_source.para_id if item.trap_source else None
    return {
        "claims": len(got.claims), "dropped": got.dropped, "not_in_force": got.not_in_force,
        "bad_replies": got.bad_replies, "read": got.read, "refused": got.refused,
        "did_not_apply": int(not all(stated)), "word_for_word": int(bool(strict)),
        "nearly": sum(nearly is not None for nearly in strict), "nearly_trap": len(marked),
        "old_told": int(any(stated)),
        "quotes_old": int(any(old)),
        "unknown": int("unknown" in source or any(nearly == "unknown" for _, nearly in same)),
        "open_question": sum(is_open for is_open, _ in rests), "later_wording": sum(later for _, later in rests),
        "trap": None if trap is None else int(any(
            trap in q and not so for q, so in zip(quoted, told, strict=True))),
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
