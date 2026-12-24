"""An answer made of claims, each with a quote that the code has found in the passage it names.

The model is any ``Callable[[str], str]``: it gets a prompt and returns a reply, which must be
the JSON object of ``tests/shared/claims_schema.json``.

**A quote** passes ``verify_quote`` if, with it and the passage both normalised
(inforce.textnorm), it occurs in the passage as one unbroken stretch of at least
``MIN_QUOTE_CHARS`` characters that cuts no word or figure in two. So "the limit is ₹1" is not
found in "the limit is ₹10,00,000". ``tests/shared/quote_cases.json`` is the contract.

Only the quote is checked: a claim's ``text`` is the model's own words.

**A reply** that is not that object is one dropped entry, "bad_json", holding the reply itself.
In a reply that is, each claim is kept or dropped on its own.

**answer** shows the model ``result.in_force[:max_chunks]`` and at most ``UPCOMING_CHUNKS``
upcoming passages, marked "not yet effective". If no claim survives and the model did not refuse,
it is asked once more, told what failed. With still none, the answer is refused. ``passages`` is
always the hits the model was shown, plus any among them that have no text.
"""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from inforce import llm as offline_llm
from inforce.pipeline.retrieve import Hit, Query, Result
from inforce.pipeline.trace import Trace
from inforce.textnorm import find_normalized, normalize, normalize_with_map

PROMPT_PATH = Path(__file__).resolve().parents[2] / "prompts" / "answer.md"
MIN_QUOTE_CHARS = 12
MAX_CLAIM_QUOTE_CHARS = 400
MAX_TEXT_CHARS = 300
MAX_CLAIMS = 6
UPCOMING_CHUNKS = 2
_JOINERS = ".,/\u2044"  # what holds the parts of one figure together: 12.5, 1,000, 1/2
_STATUS = {"in_force": "in force", "not_yet_effective": "not yet effective"}


@dataclass(frozen=True)
class VerifiedClaim:
    """``quote`` is the passage's own characters, ``chunk_text[span[0]:span[1]]``, not the
    model's copy of them."""

    text: str
    chunk_id: str
    quote: str
    span: tuple[int, int]


@dataclass(frozen=True)
class ClaimsCheck:
    """``dropped`` holds ``{"claim", "reason"}``; the reason is "bad_json", "unknown_chunk",
    "quote_not_found" or "too_short"."""

    kept: list[VerifiedClaim]
    dropped: list[dict[str, Any]]
    refuse: bool = False
    need_more: str | None = None


@dataclass(frozen=True)
class Answer:
    """``dropped`` counts the claims that failed the check, over both tries. A reply that was not
    the JSON asked for holds no claim to count. ``need_more`` is the last reply's."""

    claims: list[VerifiedClaim]
    refused: bool
    passages: list[Hit]
    dropped: int
    retries: int
    trace: Trace
    need_more: str | None = None


# ------------------------------------------------------------------ the quote check


def _word(c: str) -> bool:
    return c.isalpha() or unicodedata.category(c).startswith("M")


def _cuts(s: str, i: int) -> bool:
    """True if a break at ``s[i]`` falls inside a word or a figure."""
    if not 0 < i < len(s):
        return False
    a, b = s[i - 1], s[i]
    if (_word(a) and _word(b)) or (a.isdigit() and b.isdigit()):
        return True
    if a.isdigit() and b in _JOINERS:
        return s[i + 1 : i + 2].isdigit()
    return b.isdigit() and a in _JOINERS and s[max(i - 2, 0) : i - 1].isdigit()


def verify_quote(quote: str, chunk_text: str) -> tuple[int, int] | None:
    """``(start, end)`` in ``chunk_text`` of the first place ``quote`` passes (see the module
    docstring), or None."""
    needle = normalize(quote)
    if len(needle) < MIN_QUOTE_CHARS:
        return None
    hay, _ = normalize_with_map(chunk_text)
    at = -1
    for start, end in find_normalized(quote, chunk_text):  # in the order they occur in hay
        at = hay.find(needle, at + 1)
        whole = not (_cuts(hay, at) or _cuts(hay, at + len(needle)))
        # a match that begins or ends inside a ligature maps back to more than was quoted
        if whole and normalize(chunk_text[start:end]) == needle:
            return start, end
    return None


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


def check_claims(raw: str, chunks: Mapping[str, str]) -> ClaimsCheck:
    """Each claim of the reply ``raw``, kept or dropped. ``chunks`` maps the id of each passage
    the model was shown to its text; a claim is looked for in the passage it names and nowhere
    else."""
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
            text = chunks[claim["chunk_id"]]
            span = verify_quote(claim["quote"], text)
            if span is not None:
                kept.append(VerifiedClaim(
                    claim["text"], claim["chunk_id"], text[span[0] : span[1]], span))
                continue
            reason = "quote_not_found"
        dropped.append({"claim": claim, "reason": reason})
    return ClaimsCheck(kept, dropped, data["refuse"], data["need_more"])


# ------------------------------------------------------------------ the answer


def _passage(hit: Hit, text: str) -> dict[str, str]:
    out = {"id": hit.chunk_id, "status": _STATUS.get(hit.status.status, hit.status.status),
           "text": text}
    if hit.paragraphs or hit.amendments:
        out["note"] = "an amendment changes some of this passage or its document"
    return out


def _prompt(q: Query, passages: list[dict[str, str]]) -> str:
    asked = (
        f"Question: {json.dumps(q.text, ensure_ascii=False)}\n"
        f"Date asked about: {q.as_of.isoformat()}\n"
        f"Kind of firm: {q.entity or 'not stated'}"
    )
    instructions = PROMPT_PATH.read_text(encoding="utf-8").strip()
    return "\n\n".join((instructions, asked, offline_llm.untrusted_block(passages)))


def _again(prompt: str, check: ClaimsCheck) -> str:
    if not check.dropped:
        what = "It gave no claim and did not refuse."
    elif isinstance(check.dropped[0]["claim"], str) and _reply(check.dropped[0]["claim"]) is None:
        what = "It was not the JSON object asked for (bad_json)."
    else:
        what = "Every claim failed the check:\n" + json.dumps(check.dropped, ensure_ascii=False)
    return f"{prompt}\n\nYour last reply could not be used. {what}\nReply again, or refuse."


def answer(
    q: Query, result: Result, llm: Callable[[str], str], chunks: Mapping[str, str],
    max_chunks: int = 6,
) -> Answer:
    """See the module docstring. ``chunks`` maps chunk ids to their text, and must hold every
    passage of ``result`` that is shown. With no passage to show, the model is not asked."""
    hits = [*result.in_force[:max_chunks], *result.upcoming[:UPCOMING_CHUNKS]]
    shown = {h.chunk_id: chunks[h.chunk_id] for h in hits if h.chunk_id is not None}
    trace = Trace(spans=list(result.trace.spans))
    if not shown:
        return Answer([], True, hits, 0, 0, trace)
    prompt = first = _prompt(
        q, [_passage(h, shown[h.chunk_id]) for h in hits if h.chunk_id is not None])
    dropped = 0
    for retries in (0, 1):
        with trace.span("generate"):
            raw = llm(prompt)
        with trace.span("verify") as span:
            check = check_claims(raw, shown)
            bad_reply = _reply(raw) is None
            failed = 0 if bad_reply else len(check.dropped)
            span.counts.update(kept=len(check.kept), dropped=failed, bad_reply=int(bad_reply))
        dropped += failed
        if check.kept or check.refuse:
            break
        prompt = _again(first, check)
    claims = [] if check.refuse else check.kept
    return Answer(claims, not claims, hits, dropped, retries, trace, check.need_more)
