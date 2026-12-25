"""What the answering model is given: the question, the passages, and what limits them.

**Under each passage** stands what limits its lines on the date asked about (inforce.pipeline.limits):
``under`` holds the exceptions, each under the id of its first paragraph, with its notes and, as
``opens``, the lines that open the list it stands in. A claim may quote one as it may quote a passage.
``under_maybe`` holds in the same form what only may change the passage. An exception is given once.
Where it stands in another passage, or under one, it is only named, by that id and, as ``begins``, its
first words: a passage can hold both what limits a rule and what only may change it. The id alone
means all that stands there.

**A passage that begins inside a list** lacks the line that opens it. If that line holds a word such
as "not" or "except", it is given as the passage's own ``opens``: without it a ban reads as a
permission.

**The prompt counts at most ``PROMPT_TOKENS_MAX`` tokens**, by a bound that is not below the true
count (inforce.pipeline.prompt_tokens). The passages come first; if they alone are too long, the last
ones are left out. Then the exceptions are added in the order of the passages, and after all of them
those that only may change one, up to ``EXCEPTION_TOKENS_MAX`` tokens of text for each passage.
One that does not fit is left out whole.

**What is left out is said**, with the id of its first paragraph: an exception in ``without``, one
that only may change the passage in ``without_maybe``, and in ``rest`` the paragraph where the rule
goes on in the source behind the passage; ``rest_maybe`` if the page does not tell whether the text
there still belongs to the rule. An exception that is not in force on the date is not given and not
mentioned.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING, Any

from inforce import llm as offline_llm
from inforce.browser_config import PROMPT_TOKENS_MAX
from inforce.models import Chunk
from inforce.pipeline.in_force import lines_in_force, quote_in_force
from inforce.pipeline.limits import Limits, NotHeld, RuleLimit, limits_in_force, limits_not_held
from inforce.pipeline.prompt_tokens import tokens_at_most
from inforce.pipeline.retrieve import Hit, Query

if TYPE_CHECKING:
    from inforce.graph.status import Graph
    from inforce.models import Doc, Paragraph

PROMPT_PATH = Path(__file__).resolve().parents[2] / "prompts" / "answer.md"
EXCEPTION_TOKENS_MAX = 750
FIRST_WORDS_MIN = 40  # characters of the first words by which a part of a passage is named
FRAME_TOKENS = 17  # what the chat puts around the prompt: two messages and an empty thought
# in a line that opens a list: words that turn what its items say
_TURNS = re.compile(r"\b(?:not|no|nor|except|exempt\w*|exclud\w*|prohibit\w*|without|other\s+than)\b",
                    re.IGNORECASE)
_STATUS = {"in_force": "in force", "not_yet_effective": "not yet effective"}


@dataclass(frozen=True)
class Reading:
    """What the model was given. A claim can quote the ``passages``, the ``exceptions`` and what
    ``may_change`` a passage, which are held by their ids. ``left_out`` are the exceptions that did
    not fit, or whose words on the date are not held, by the id of the first paragraph, and
    ``may_change_left_out`` the same of what may change one. ``lines`` are the places of the lines
    given, by document, and ``counts`` are for the trace."""

    prompt: str
    passages: dict[str, Chunk]
    exceptions: dict[str, Chunk]
    may_change: dict[str, Chunk]
    left_out: list[str]
    may_change_left_out: list[str]
    lines: dict[str, set[int]]
    counts: dict[str, int]


def has_room(prompt: str) -> bool:
    """Whether ``prompt``, with what the chat puts around it, is within the limit."""
    return tokens_at_most(prompt) + FRAME_TOKENS <= PROMPT_TOKENS_MAX


def compose(
    q: Query, hits: Sequence[Hit], chunks: Mapping[str, Chunk], graph: Graph,
    pages: dict[str, Limits], suffix: str = "",
) -> Reading | None:
    """The prompt for ``hits``, which all have a passage, with ``suffix`` at its end. None if not
    even the first passage fits. ``pages`` keeps the limits of each document for the next call."""
    for n in range(len(hits), 0, -1):
        sheet = _Sheet(q, hits[:n], chunks, graph, pages, suffix)
        if sheet.fits():
            return sheet.fill()
    return None


@dataclass(frozen=True)
class _Exception:
    """One that the passage ``at`` wants: its lines ``own`` that are in force and not in the
    passage, and ``name``, the id of the first that no passage holds."""

    at: int
    doc: Doc
    limit: RuleLimit
    own: list[int]
    name: str


class _Sheet:
    """A prompt with its passages, to which the exceptions are added one by one. Until one is added,
    it is named as left out, so that the prompt is true at every step."""

    def __init__(self, q: Query, hits: Sequence[Hit], chunks: Mapping[str, Chunk], graph: Graph,
                 pages: dict[str, Limits], suffix: str) -> None:
        self.q, self.graph, self.suffix = q, graph, suffix
        self.passages = {h.chunk_id: chunks[h.chunk_id] for h in hits}
        self.items = [_passage(h, self.passages[h.chunk_id], graph, q) for h in hits]
        # the entries of each passage, each with whether it is a guess
        self.under: list[list[tuple[bool, dict[str, Any] | str]]] = [[] for _ in hits]
        self.exceptions: dict[str, Chunk] = {}
        self.may_change: dict[str, Chunk] = {}
        self.wanted: list[_Exception] = []
        self.missing: set[int] = set()  # the places in ``wanted`` of those not yet added
        # of each passage, the exceptions whose words on the date are not held
        self.not_held: list[list[NotHeld]] = [[] for _ in hits]
        # the id under which each line stands in the prompt
        self.given = {(c.doc_id, i): name for name, c in self.passages.items()
                      for i, p in enumerate(self._lines(c)) if c.start <= p.start and p.end <= c.end}
        for at, c in enumerate(self.passages.values()):
            if (doc := graph.docs.get(c.doc_id)) is not None:
                page = pages.get(doc.doc_id) or pages.setdefault(doc.doc_id, Limits(doc.paragraphs))
                self._read(at, c, doc, page)

    def _lines(self, c: Chunk) -> list[Paragraph]:
        doc = self.graph.docs.get(c.doc_id)
        return doc.paragraphs if doc else []

    def _read(self, at: int, c: Chunk, doc: Doc, page: Limits) -> None:
        """Notes what limits the passage ``c``, and where its last rule goes on."""
        q, lines = self.q, doc.paragraphs
        place = {p.para_id: i for i, p in enumerate(lines)}
        touched = _touched(c, doc)
        shown = {i for d, i in self.given if d == doc.doc_id}
        for x in limits_in_force(page, touched, self.graph, doc.doc_id, q.as_of, q.entity):
            own = [place[p] for p in x.para_ids]
            name = lines[next((i for i in own if i not in shown), own[0])].para_id
            self.missing.add(len(self.wanted))
            self.wanted.append(_Exception(at, doc, x, own, name))
        self.not_held[at] = limits_not_held(page, touched, self.graph, doc.doc_id, q.as_of, q.entity)
        last = next((i for i in reversed(touched) if lines[i].kind != "heading"), None)
        if last is None:
            return

        def why_not(i: int) -> str | None:
            return lines_in_force(self.graph, doc.doc_id, [i], q.as_of, q.entity).reason

        shown |= {i for x in self.wanted if x.at == at for i in x.own}
        shown |= {place[i] for x in self.not_held[at] for i in x.para_ids}
        rest, maybe = page.goes_on(last, shown, why_not)
        if lines[last].end > c.end and why_not(last) is None:  # the passage cuts its last line
            rest = last
        for name, i in (("rest", rest), ("rest_maybe", maybe)):
            if i is not None:
                self.items[at][name] = lines[i].para_id

    def _without(self, at: int, maybe: bool) -> list[str]:
        """The exceptions of the passage ``at`` that the model does not get, by their names. With
        ``maybe`` those that only may change it."""
        return [*(x.name for n, x in enumerate(self.wanted)
                  if x.at == at and x.limit.maybe == maybe and n in self.missing),
                *(x.para_ids[0] for x in self.not_held[at] if x.maybe == maybe)]

    def text(self) -> str:
        items = []
        for at, item in enumerate(self.items):
            more = {}
            for maybe, end in ((False, ""), (True, "_maybe")):
                more[f"under{end}"] = [entry for guess, entry in self.under[at] if guess == maybe]
                more[f"without{end}"] = self._without(at, maybe)
            items.append(item | {name: entries for name, entries in more.items() if entries})
        return write(self.q, items) + self.suffix

    def _elsewhere(self, doc: Doc, places: list[int]) -> Iterator[dict[str, Any] | str]:
        """Names the lines ``places``, which stand in the prompt already: each run of them by the id
        that it stands under and the words that it begins with, or by the id alone if nothing else
        stands there."""
        held = self.passages | self.exceptions | self.may_change
        for name, own in groupby(places, lambda i: self.given[doc.doc_id, i]):
            lines = _touched(held[name], doc)
            for run in _runs([*own]):
                yield name if run == lines else {
                    "id": name, "begins": _first_words(doc, run, lines)}

    def fits(self) -> bool:
        return has_room(self.text())

    def fill(self) -> Reading:
        used = [0] * len(self.items)
        # what is sure comes first, for every passage
        for n, x in sorted(enumerate(self.wanted), key=lambda wanted: wanted[1].limit.maybe):
            doc_id = x.doc.doc_id
            fresh = [i for i in x.own if (doc_id, i) not in self.given]
            runs = _runs(fresh)
            pieces = [_piece(x.doc, run) for run in runs]
            entries = [_entry(p, x.limit, first=p is pieces[0]) for p in pieces]
            size = tokens_at_most("\n".join(e[k] for e in entries for k in ("opens", "text") if k in e))
            if used[x.at] + size > EXCEPTION_TOKENS_MAX:
                continue
            elsewhere = self._elsewhere(x.doc, [i for i in x.own if i not in fresh])
            before = len(self.under[x.at])
            self.under[x.at] += [(x.limit.maybe, entry) for entry in (*entries, *elsewhere)]
            self.missing.discard(n)
            if not self.fits():
                del self.under[x.at][before:]
                self.missing.add(n)
                continue
            used[x.at] += size
            for piece, run in zip(pieces, runs):
                (self.may_change if x.limit.maybe else self.exceptions)[piece.chunk_id] = piece
                self.given.update({(doc_id, i): piece.chunk_id for i in run})
        prompt = self.text()
        lines = {d: {i for e, i in self.given if e == d} for d, _ in self.given}
        left_out, may_change_left_out = (
            [name for at in range(len(self.items)) for name in self._without(at, maybe)]
            for maybe in (False, True))
        given = [x.limit.maybe for n, x in enumerate(self.wanted) if n not in self.missing]
        return Reading(
            prompt, self.passages, self.exceptions, self.may_change, list(dict.fromkeys(left_out)),
            list(dict.fromkeys(may_change_left_out)), lines,
            {"passages": len(self.passages), "exceptions": given.count(False),
             "left_out": len(left_out), "may_change": given.count(True),
             "may_change_left_out": len(may_change_left_out), "tokens_at_most": tokens_at_most(prompt)})


def _touched(c: Chunk, doc: Doc) -> list[int]:
    """The places of the lines that ``c`` holds, whole or in part."""
    return [i for i, p in enumerate(doc.paragraphs) if p.start < c.end and c.start < p.end]


def _runs(places: list[int]) -> list[list[int]]:
    """``places``, cut into lines that follow each other."""
    return [[i for _, i in run] for _, run in groupby(enumerate(places), lambda at: at[1] - at[0])]


def _first_words(doc: Doc, run: list[int], lines: list[int]) -> str:
    """The words that the lines ``run`` begin with, as many as tell them from what begins at another
    of ``lines``, or all of their text."""
    start, end = doc.paragraphs[run[0]].start, doc.paragraphs[run[-1]].end
    others = [doc.paragraphs[i].start for i in lines if i != run[0]]
    for space in re.finditer(r"\s", doc.text[start:end]):
        words = doc.text[start : start + space.start()]
        if len(words) >= FIRST_WORDS_MIN and not any(doc.text.startswith(words, i) for i in others):
            return words
    return doc.text[start:end]


def _piece(doc: Doc, places: list[int]) -> Chunk:
    """Lines of ``doc`` that follow each other, as a passage of their own."""
    lines = [doc.paragraphs[i] for i in places]
    start, end = lines[0].start, lines[-1].end
    return Chunk(
        chunk_id=lines[0].para_id, doc_id=doc.doc_id, n=0, para_ids=[p.para_id for p in lines],
        text=doc.text[start:end], start=start, end=end, tokens=0, breadcrumb="",
        marks=[(p.start + m.start - start, p.start + m.end - start)
               for p in lines for m in p.footnotes])


def _entry(piece: Chunk, x: RuleLimit, first: bool) -> dict[str, Any]:
    out: dict[str, Any] = {"id": piece.chunk_id, "text": piece.text}
    notes = [n.text for n in x.notes if n.node_id in piece.para_ids]
    if notes:
        out["notes"] = notes
    if first and x.openers:
        out["opens"] = "\n".join(text for _, text in x.openers)
    return out


def turning(openers: Sequence[Paragraph]) -> list[Paragraph]:
    """Of the lines that open a list, those whose words turn what its items say."""
    return [p for p in openers if _TURNS.search(p.text)]


def _passage(hit: Hit, chunk: Chunk, graph: Graph, q: Query) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": hit.chunk_id, "status": _STATUS.get(hit.status.status, hit.status.status),
        "text": chunk.text}
    found = quote_in_force(graph, chunk, (0, len(chunk.text)), q.as_of, q.entity)
    rules = [p for p in found.paragraphs if p.kind != "heading"]
    opens = turning(found.openers)
    later = [p for p in (*opens, *rules) if graph.added_after(p.para_id, q.as_of) is not None]
    notes = list(dict.fromkeys(n.text for n in found.notes))
    if rules and all(p in later for p in rules):
        out["status"] = "added or changed later"
    elif later:
        notes += [f"added or changed later, not in force on the date asked: the part beginning "
                  f"{p.text[:60]!r}" for p in later]
    if hit.paragraphs or hit.amendments:
        notes.append("an amendment changes some of this passage or its document")
    if notes:
        out["notes"] = notes
    if opens:
        out["opens"] = "\n".join(p.text for p in opens)
    return out


@cache
def _instructions(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


def write(q: Query, passages: list[dict[str, Any]], instructions: Path = PROMPT_PATH) -> str:
    """The prompt: the instructions, the question with its date and kind of firm, the passages."""
    asked = (
        f"Question: {json.dumps(q.text, ensure_ascii=False)}\n"
        f"Date asked about: {q.as_of.isoformat()}\n"
        f"Kind of firm: {q.entity or 'not stated'}"
    )
    return "\n\n".join((_instructions(instructions), asked, offline_llm.untrusted_block(passages)))
