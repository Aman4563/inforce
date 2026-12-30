"""An answer made of claims, each with a quote that the code has found in the passage it names.

The model is any ``Callable[[str], str]``: it gets a prompt and returns a reply, which must be
the JSON object of ``tests/shared/claims_schema.json``.

**A quote** passes ``verify_quote`` if, with it and the passage both normalised
(inforce.textnorm), it occurs in the passage as one unbroken stretch of at least
``MIN_QUOTE_CHARS`` characters that cuts no piece in two. A piece is a word, with what a hyphen or
an apostrophe joins to it, or a figure with its currency and minus signs, groups of digits, scale
words, unit and percent sign. So "the limit is ₹1" is not found in "the limit is ₹1 lakh crore",
nor "performing assets" in "non-performing assets". No piece runs over a line break, for a passage
has one paragraph to a line: "the Act, 2007" may end before "102. ..." on the next. Nor may a quote
take in a figure that a footnote number is stuck to. ``tests/shared/quote_cases.json`` is the
contract.

Only the quote is checked: a claim's ``text`` is the model's own words.

**In force.** A quote that is found is still dropped unless its document, every paragraph it
touches and the lines that open their list are in force on the date asked about
(inforce.pipeline.in_force); the reason says why not. So a replaced paragraph, one added later, or
a rule not yet effective never comes back as current. Of a sentence that a passage holds twice,
the first that is in force is cited. A kept claim carries ``notes``, what the graph cannot vouch
for, such as that the wording of the date is not held. It names the whole paragraphs around its
quote, from the line that opens their list, which are what to show: a quote alone can leave out a
"not" before it or an "except" after it.

**A reply** that is not that object is one dropped entry, "bad_json", holding the reply itself.
In a reply that is, each claim is kept or dropped on its own.

**answer** shows the model at most ``MAX_CHUNKS`` passages, at most ``UPCOMING_CHUNKS`` of them
upcoming ones, marked "not yet effective"; those are there to be read, not quoted. Each list keeps
retrieval's order, and the upcoming never take the last place from the rules in force. What limits a
passage stands under it, as far as the prompt has room (inforce.pipeline.prompt). A question that
retrieval marked ``out_of_scope`` is refused without asking the model. If no claim survives and the
model did not refuse, it is asked once more, told what failed; that prompt has the same limit, so it
may hold fewer exceptions. With still none, the answer is refused. ``passages`` is always the hits
that were, or would have been, shown, including any with no text.

**What a reader has to see** comes with each claim, made by the code whatever the model says:
``rules`` has, for each quoted paragraph, everything the code finds that limits it on the date, or
may change it, whether the model was given it or not, the ids of the rules that only name its number
or stand under the same heading, which nobody has judged, and where its rule goes on in the source.
The code finds only some of the exceptions, and ``looked_for`` says so under every claim, with the
same words.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any

from inforce import llm as offline_llm
from inforce.pipeline.in_force import NOT_IN_FORCE, Note, quote_in_force
from inforce.pipeline.limits import LOOKED_FOR, Limits, QuotedRule, rules_quoted
from inforce.pipeline.prompt import Reading, compose
from inforce.pipeline.prompt_tokens import tokens_at_most
from inforce.pipeline.retrieve import Hit, Query, Result
from inforce.pipeline.trace import Trace
from inforce.textnorm import find_normalized, normalize, normalize_with_map

if TYPE_CHECKING:
    from inforce.graph.status import Graph
    from inforce.models import Chunk

MIN_QUOTE_CHARS = 12
MAX_CLAIM_QUOTE_CHARS = 400
MAX_TEXT_CHARS = 300
MAX_CLAIMS = 6
MAX_CHUNKS = 6
UPCOMING_CHUNKS = 2
MAX_ECHO_CHARS = 200  # of a failed claim's field, in the retry
ECHO_TOKENS_MAX = 800  # of all the failed claims there; the exceptions need room too
_JOINERS = ".,/\u2044"  # what holds the parts of one figure together: 12.5, 1,000, 1/2
_CURRENCY = r"(?:\u20b9|\$|\u20ac|\u00a3|(?<![^\W\d_])(?:Rs\.?|INR|USD|US ?\$))"
_MINUS = r"(?:\(-\) ?|(?<![\w)\]])-)"
_SCALE = r"thousand|lakhs?|lacs?|crores?|crs?\.?|millions?|mn|billions?|bn|trillions?|hundred"
_UNIT = (r"per ?cent(?:um)?|percentage points?|percent|basis points?|bps|per annum|p\.a\.|days?"
         r"|weeks?|months?|years?|hours?|minutes?|quarters?|times|rupees|paise|grams?|gms?|kgs?"
         r"|kilograms?")
_PIECES = (
    re.compile(r"\w+(?:[-']\w+)*"),  # a word, "10A"
    re.compile(  # a figure and what belongs to it
        rf"(?:{_MINUS})?(?:{_CURRENCY} ?)?(?:{_MINUS})?\d+(?:[.,/\u2044]\d+)*(?: \d{{2,3}}(?!\w))*"
        rf"\w*(?:/-)?(?: ?%| ?(?:{_SCALE}|{_UNIT})(?![^\W\d_]))*", re.IGNORECASE),
)


@dataclass(frozen=True)
class VerifiedClaim:
    """``quote`` is the passage's own characters, ``chunk_text[span[0]:span[1]]``, not the
    model's copy of them. ``chunk_id`` is the passage, or for an exception the id of its first
    paragraph (``Answer.exceptions``). The other offsets are into the document's ``Doc.text``:
    ``doc_span`` is the quote, and ``paragraph_span`` runs from the line that opens its list, if it
    is in one, else from the first paragraph it touches, to the end of the last, which may be beyond
    the passage. ``para_ids`` are those it touches, and ``rules`` has one entry for each of them.
    ``looked_for`` is the same for every claim, so that a quote with nothing under it does not read as
    a rule without an exception."""

    text: str
    chunk_id: str
    quote: str
    span: tuple[int, int]
    doc_id: str
    doc_span: tuple[int, int]
    para_ids: list[str]
    paragraph_span: tuple[int, int]
    notes: list[Note]
    rules: list[QuotedRule] = field(default_factory=list)
    looked_for: str = field(default=LOOKED_FOR, init=False)


@dataclass(frozen=True)
class ClaimsCheck:
    """``dropped`` holds ``{"claim", "reason"}``; the reason is "bad_json", "unknown_chunk",
    "quote_not_found", "too_short", "footnote_in_figure" or one of ``NOT_IN_FORCE``."""

    kept: list[VerifiedClaim]
    dropped: list[dict[str, Any]]
    refuse: bool = False
    need_more: str | None = None


@dataclass(frozen=True)
class Answer:
    """``dropped`` counts the claims that failed the quote check, and ``not_in_force`` those that
    passed it and were not in force, both over both tries. A reply that was not the JSON asked for
    holds no claim to count; ``bad_replies`` counts those. ``need_more`` is the last reply's.
    ``exceptions`` are those the model was given last, by id, and ``left_out`` the ids of those that
    limit its passages and did not fit, or whose words on the date are not held. ``may_change`` and
    ``may_change_left_out`` are the same for what only may change its passages. ``no_room`` are
    the ids of the passages that did not fit: the last ones, if the question or the others are long."""

    claims: list[VerifiedClaim]
    refused: bool
    passages: list[Hit]
    dropped: int
    retries: int
    trace: Trace
    need_more: str | None = None
    not_in_force: int = 0
    bad_replies: int = 0
    exceptions: dict[str, Chunk] = field(default_factory=dict)
    left_out: list[str] = field(default_factory=list)
    may_change: dict[str, Chunk] = field(default_factory=dict)
    may_change_left_out: list[str] = field(default_factory=list)
    no_room: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ the quote check


def _spans(
    quote: str, chunk_text: str, marks: Iterable[tuple[int, int]] = ()
) -> list[tuple[int, int]]:
    """Every place in ``chunk_text`` where ``quote`` occurs whole, in order. A piece may always be
    cut where one of its footnote ``marks`` begins or ends."""
    needle = normalize(quote)
    if len(needle) < MIN_QUOTE_CHARS:
        return []
    hay, index = normalize_with_map(chunk_text)
    edges = {x for mark in marks for x in mark}
    at_mark = {i for i, source in enumerate(index) if source in edges}
    # a vowel sign is part of its word; a line break is no space, so that no piece runs over it
    plain = "".join(
        "a" if unicodedata.category(c).startswith("M")
        else "\n" if c == " " and "\n" in chunk_text[index[i] : index[i + 1]] else c
        for i, c in enumerate(hay))
    pieces = [m.span() for pattern in _PIECES for m in pattern.finditer(plain)]
    out = []
    at = -1
    for start, end in find_normalized(quote, chunk_text):  # in the order they occur in hay
        at = hay.find(needle, at + 1)
        cuts = any(a < i < b for i in (at, at + len(needle))
                   if i not in at_mark for a, b in pieces)
        # a match that begins or ends inside a ligature maps back to more than was quoted
        if not cuts and normalize(chunk_text[start:end]) == needle:
            out.append((start, end))
    return out


def _footnoted(text: str, marks: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    """Where a footnote number is stuck to a figure, so that the two read as one."""
    out = []

    def part(i: int) -> bool:
        return 0 <= i < len(text) and (text[i].isdigit() or text[i] in _JOINERS)

    for a, b in marks:
        if not text[a:b].isdigit():
            continue
        before = part(a - 1) and (text[a - 1].isdigit() or text[max(a - 2, 0) : a - 1].isdigit())
        if before or text[b : b + 1].isdigit():
            while part(a - 1):
                a -= 1
            while part(b):
                b += 1
            out.append((a, b))
    return out


def _clear(span: tuple[int, int], zones: list[tuple[int, int]]) -> bool:
    return not any(span[0] < b and a < span[1] for a, b in zones)


def verify_quote(
    quote: str, chunk_text: str, marks: Iterable[tuple[int, int]] = ()
) -> tuple[int, int] | None:
    """``(start, end)`` in ``chunk_text`` of the first place ``quote`` passes (see the module
    docstring), or None. ``marks`` are the passage's footnote marks (``Chunk.marks``)."""
    marks = list(marks)
    zones = _footnoted(chunk_text, marks)
    return next((s for s in _spans(quote, chunk_text, marks) if _clear(s, zones)), None)


# ------------------------------------------------------------------ the reply


def _reply(raw: str) -> dict[str, Any] | None:
    """The reply's object if it has the schema's shape, claims aside."""
    try:
        data = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        return None
    ok = (
        isinstance(data, dict)
        and set(data) == {"claims", "refuse", "need_more"}
        and isinstance(data["claims"], list)
        and len(data["claims"]) <= MAX_CLAIMS
        and isinstance(data["refuse"], bool)
        and (data["need_more"] is None or isinstance(data["need_more"], str))
    )
    return data if ok else None


def _well_formed(claim: Any) -> bool:
    return (
        isinstance(claim, dict)
        and set(claim) == {"text", "chunk_id", "quote"}
        and all(isinstance(v, str) for v in claim.values())
        and len(claim["text"]) <= MAX_TEXT_CHARS
        and len(claim["quote"]) <= MAX_CLAIM_QUOTE_CHARS
    )


def _claim(
    claim: dict[str, str], chunk: Chunk, spans: list[tuple[int, int]], graph: Graph, as_of: date,
    entity: str | None, pages: dict[str, Limits], given: Mapping[str, set[int]] | None,
) -> VerifiedClaim | str:
    """The claim at the first of ``spans`` that is in force, else why the first of them is not."""
    doc = graph.docs.get(chunk.doc_id)
    if doc is None or doc.text[chunk.start : chunk.end] != chunk.text:
        raise ValueError(f"{chunk.chunk_id}: the chunk and the graph are not of the same snapshot")
    why = None
    for span in spans:
        found = quote_in_force(graph, chunk, span, as_of, entity)
        if found.reason is None:
            first = (found.openers or found.paragraphs)[0]
            page = pages.get(doc.doc_id) or pages.setdefault(doc.doc_id, Limits(doc.paragraphs))
            rules = rules_quoted(
                page, [p.ordinal - 1 for p in found.paragraphs], graph, doc.doc_id, as_of, entity,
                None if given is None else given.get(doc.doc_id, set()))
            return VerifiedClaim(
                claim["text"], chunk.chunk_id, chunk.text[span[0] : span[1]], span, chunk.doc_id,
                (chunk.start + span[0], chunk.start + span[1]),
                [p.para_id for p in found.paragraphs], (first.start, found.paragraphs[-1].end),
                found.notes, rules)
        why = why or found.reason
    return why


def check_claims(
    raw: str, chunks: Mapping[str, Chunk], graph: Graph, as_of: date, entity: str | None,
    pages: dict[str, Limits] | None = None, given: Mapping[str, set[int]] | None = None,
) -> ClaimsCheck:
    """Each claim of the reply ``raw``, kept or dropped. ``chunks`` maps the id of each passage and
    exception the model was shown to its chunk; a claim is looked for in the one it names and nowhere
    else. ``graph`` must be of the snapshot the chunks were cut from. ``given`` are the lines the
    model was shown, by document, and ``pages`` the limits of the documents, if they are at hand."""
    pages = {} if pages is None else pages
    return each_claim(raw, chunks, lambda claim, chunk, spans: _claim(
        claim, chunk, spans, graph, as_of, entity, pages, given))


def each_claim(
    raw: str, chunks: Mapping[str, Chunk],
    judge: Callable[[dict[str, str], Chunk, list[tuple[int, int]]], VerifiedClaim | str],
) -> ClaimsCheck:
    """The reply ``raw`` with each claim whose quote is not in the passage that it names dropped. Of
    the others ``judge`` gets the claim, the passage and every place of the quote there, and returns
    the claim to keep, or why it is dropped."""
    data = _reply(raw)
    if data is None:
        return ClaimsCheck([], [{"claim": raw, "reason": "bad_json"}])
    kept: list[VerifiedClaim] = []
    dropped: list[dict[str, Any]] = []
    for claim in data["claims"]:
        if not _well_formed(claim):
            reason = "bad_json"
        elif claim["chunk_id"] not in chunks:
            reason = "unknown_chunk"
        elif len(normalize(claim["quote"])) < MIN_QUOTE_CHARS:
            reason = "too_short"
        else:
            chunk = chunks[claim["chunk_id"]]
            spans = _spans(claim["quote"], chunk.text, chunk.marks)
            zones = _footnoted(chunk.text, chunk.marks)
            clear = [s for s in spans if _clear(s, zones)]
            if not clear:
                reason = "footnote_in_figure" if spans else "quote_not_found"
            else:
                verified = judge(claim, chunk, clear)
                if isinstance(verified, VerifiedClaim):
                    kept.append(verified)
                    continue
                reason = verified
        dropped.append({"claim": claim, "reason": reason})
    return ClaimsCheck(kept, dropped, data["refuse"], data["need_more"])


# ------------------------------------------------------------------ the answer


def _echo(dropped: dict[str, Any]) -> dict[str, str]:
    """A failed claim to send back: the model's own text, so cut short and kept as data."""
    claim = dropped["claim"]
    fields = claim if isinstance(claim, dict) else {"claim": claim}
    out = {str(k)[:MAX_ECHO_CHARS]: str(v)[:MAX_ECHO_CHARS] for k, v in list(fields.items())[:4]}
    return {**out, "reason": dropped["reason"]}


def _again(check: ClaimsCheck, bad_reply: bool) -> str:
    """What the second prompt ends with: what failed, with as many of the claims as fit."""
    what = "It gave no claim and did not refuse."
    if bad_reply:
        what = "It was not the JSON object asked for (bad_json)."
    elif check.dropped:
        failed = [_echo(d) for d in check.dropped]
        while failed and tokens_at_most(offline_llm.untrusted_block(failed)) > ECHO_TOKENS_MAX:
            failed.pop()
        reasons = ", ".join(dict.fromkeys(d["reason"] for d in check.dropped))
        what = f"Every claim failed the check ({reasons})."
        if failed:
            what += "\n" + offline_llm.untrusted_block(failed)
    return f"\n\nYour last reply could not be used. {what}\nReply again, or refuse."


def answer(
    q: Query, result: Result, llm: Callable[[str], str], chunks: Mapping[str, Chunk],
    graph: Graph, max_chunks: int = MAX_CHUNKS, *,
    sheet: Callable[..., Reading | None] = compose, check: Callable[..., ClaimsCheck] = check_claims,
) -> Answer:
    """See the module docstring. ``chunks`` maps chunk ids to chunks, and must hold every
    passage of ``result`` that is shown; ``graph`` is the one ``result`` was retrieved with.
    ``max_chunks`` can lower ``MAX_CHUNKS``, not raise it. With no passage to show, or none that the
    question leaves room for, the model is not asked. ``sheet`` writes the prompt and ``check`` reads
    the reply: another system is measured in the same way with its own two (inforce.measure.plain)."""
    total = max(0, min(max_chunks, MAX_CHUNKS))
    room = total - 1 if result.in_force else total  # the last place is a rule in force's
    upcoming = result.upcoming[: max(0, min(UPCOMING_CHUNKS, room))]
    hits = [*result.in_force[: total - len(upcoming)], *upcoming]
    trace = Trace(spans=list(result.trace.spans))
    held = [h for h in hits if h.chunk_id is not None]
    if result.out_of_scope or not held:
        return Answer([], True, hits, 0, 0, trace)
    pages: dict[str, Limits] = {}
    dropped = not_in_force = bad_replies = retries = 0
    checked, reading, suffix = ClaimsCheck([], [], True), None, ""
    for attempt in (0, 1):
        found = sheet(q, held, chunks, graph, pages, suffix)
        if found is None:
            break
        reading, retries = found, attempt
        with trace.span("generate") as span:
            span.counts.update(reading.counts)
            raw = llm(reading.prompt)
        with trace.span("verify") as span:
            quotable = {**reading.passages, **reading.exceptions, **reading.may_change}
            checked = check(raw, quotable, graph, q.as_of, q.entity, pages, reading.lines)
            bad_reply = _reply(raw) is None
            stale = sum(d["reason"] in NOT_IN_FORCE for d in checked.dropped)
            failed = 0 if bad_reply else len(checked.dropped) - stale
            span.counts.update(kept=len(checked.kept), dropped=failed, not_in_force=stale,
                               bad_reply=int(bad_reply))
        dropped += failed
        not_in_force += stale
        bad_replies += bad_reply
        if checked.kept or checked.refuse:
            break
        suffix = _again(checked, bad_reply)
    claims = [] if checked.refuse else checked.kept
    given = reading and (reading.exceptions, reading.left_out, reading.may_change,
                         reading.may_change_left_out)
    shown = reading.passages if reading else {}
    no_room = [h.chunk_id for h in held if h.chunk_id not in shown]
    return Answer(
        claims, not claims, [h for h in hits if h.chunk_id is None or h.chunk_id in shown], dropped,
        retries, trace, checked.need_more, not_in_force, bad_replies, *(given or ()), no_room=no_room)
