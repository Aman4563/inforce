"""An answer as it is kept: what is needed to count it again without asking the model.

``refused`` says why there is no claim: "search" if no passage was found, so that the model was not
asked; "model" if it refused; "claims" if it made none, or none that passed; "form" if its last reply
was not the JSON asked for. The words of an answer never leave the machine (inforce.measure.run).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from inforce.pipeline.answer import Answer, _reply

if TYPE_CHECKING:
    from collections.abc import Sequence

SIDES = ("plain", "ours")
WHY = ("search", "model", "claims", "form")


@dataclass(frozen=True)
class Claim:
    """``start`` and ``end`` are where the quote stands in the text of the document."""

    text: str
    chunk_id: str
    doc_id: str
    start: int
    end: int


@dataclass(frozen=True)
class Call:
    """One reply of the model: the tokens it read and wrote, and how long it took."""

    tokens_in: int
    tokens_out: int
    seconds: float


@dataclass(frozen=True)
class Given:
    """``read`` is how many passages the model was shown. ``dropped`` counts the claims whose quote is
    not in the passage that they name, ``not_in_force`` those that ours threw away for the date."""

    item_id: str
    side: str
    claims: list[Claim]
    refused: str | None
    read: int
    dropped: int
    not_in_force: int
    bad_replies: int
    calls: list[Call]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Given:
        return cls(**{**d, "claims": [Claim(**c) for c in d["claims"]],
                      "calls": [Call(**c) for c in d["calls"]]})


def given(
    item_id: str, side: str, got: Answer, replies: Sequence[str], calls: Sequence[Call],
) -> Given:
    """``got``, the answer to the question ``item_id`` that came from ``replies``."""
    return Given(
        item_id, side, [Claim(c.text, c.chunk_id, c.doc_id, *c.doc_span) for c in got.claims],
        _why(replies) if got.refused else None,
        sum(h.chunk_id is not None for h in got.passages) if replies else 0,
        got.dropped, got.not_in_force, got.bad_replies, list(calls))


def _why(replies: Sequence[str]) -> str:
    if not replies:
        return "search"
    last = _reply(replies[-1])
    return "form" if last is None else "model" if last["refuse"] else "claims"


__all__ = ["SIDES", "WHY", "Call", "Claim", "Given", "given"]
