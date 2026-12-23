"""The gold question set: its schema, its validator, relevance spans and the dev/test split.

A gold item is one question with the owner's answer, the passages that answer it, and, for a
trap, the passage that looks like an answer but no longer applies. Quotes are checked the same
way the web app's published quotes are, through the one normaliser in ``inforce.textnorm``
(``find_normalized``, ``normalize``): a quote must occur exactly once in its document, lie
within one paragraph, and be at most 400 characters once normalised. The documents a gold item
cites must be in force on its ``as_of`` date; a trap's ``trap_source`` must not be.

``validate`` never raises: it returns a list of human-readable errors, empty when the set is
clean, so the CLI and CI can report them all at once. The real 100 items are confirmed by the
owner in a later task; ``eval/gold/items.jsonl`` ships empty.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from inforce.textnorm import find_normalized, normalize

if TYPE_CHECKING:
    from inforce.graph.status import Graph
    from inforce.models import Chunk
    from inforce.store import Snapshot

# How many gold items of each type the full set holds (R1). The split formula below turns these
# into 33 dev / 67 test.
QUOTAS: dict[str, int] = {
    "single_fact": 25,
    "table_lookup": 15,
    "multi_hop": 15,
    "in_force_temporal": 15,
    "trap": 15,
    "unanswerable": 15,
}
TYPES = frozenset(QUOTAS)
MAX_QUOTE_CHARS = 400


# ------------------------------------------------------------------ schema


@dataclass(frozen=True)
class Citation:
    """A passage that answers (or, for a trap's ``trap_source``, appears to answer) a question."""

    doc_id: str
    quote: str

    def to_dict(self) -> dict[str, str]:
        return {"doc_id": self.doc_id, "quote": self.quote}

    @classmethod
    def from_dict(cls, data: dict[str, str]) -> Citation:
        return cls(doc_id=data["doc_id"], quote=data["quote"])


@dataclass(frozen=True)
class GoldItem:
    """One gold question and the owner's answer (see the module docstring).

    ``id`` is ``make_id(question)``. ``type`` is one of ``TYPES``. ``provenance`` records how the
    item was produced and checked: ``checker`` is always ``"owner"`` and ``minutes`` is the time
    the owner spent, which must be positive.
    """

    id: str
    question: str
    type: str
    as_of: date
    entity: str
    answer: str
    citations: list[Citation] = field(default_factory=list)
    trap_source: Citation | None = None
    split: str = "test"
    provenance: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "question": self.question,
            "type": self.type,
            "as_of": self.as_of.isoformat(),
            "entity": self.entity,
            "answer": self.answer,
            "citations": [c.to_dict() for c in self.citations],
            "trap_source": self.trap_source.to_dict() if self.trap_source is not None else None,
            "split": self.split,
            "provenance": self.provenance,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GoldItem:
        trap = data.get("trap_source")
        return cls(
            id=data["id"],
            question=data["question"],
            type=data["type"],
            as_of=date.fromisoformat(data["as_of"]),
            entity=data["entity"],
            answer=data["answer"],
            citations=[Citation.from_dict(c) for c in data.get("citations", [])],
            trap_source=Citation.from_dict(trap) if trap is not None else None,
            split=data.get("split", "test"),
            provenance=data.get("provenance", {}),
        )


def make_id(question: str) -> str:
    """``"g-" + sha1(question)[:10]``: an id that follows from the question alone."""
    return "g-" + hashlib.sha1(question.encode("utf-8")).hexdigest()[:10]


# ------------------------------------------------------------------ the dev/test split


def assign_split(type: str, items: list[GoldItem]) -> str:
    """``"dev"`` or ``"test"`` for a new item of ``type``, given the items already assigned.

    ``"dev"`` iff the type's dev count so far is below ``floor(0.3 × (n_type + 1) + 0.5)``,
    computed as ``(3 × (n_type + 1) + 5) // 10`` so the .5 boundary is exact. It depends only on
    the items already present, so an earlier item's split never changes when later ones are added.
    """
    same = [it for it in items if it.type == type]
    n_type = len(same)
    dev = sum(1 for it in same if it.split == "dev")
    target = (3 * (n_type + 1) + 5) // 10
    return "dev" if dev < target else "test"


# ------------------------------------------------------------------ relevance spans


def quote_span(citation: Citation, snap: Snapshot) -> tuple[str, int, int]:
    """Where ``citation``'s quote lies in its document: ``(doc_id, start, end)`` as offsets into
    ``Doc.text`` (so they line up with ``Chunk`` and ``Paragraph`` offsets). Raises ``KeyError``
    if the document is not held and ``ValueError`` if the quote is not in it exactly once."""
    docs = {d.doc_id: d for d in snap.docs}
    doc = docs[citation.doc_id]
    spans = find_normalized(citation.quote, doc.text)
    if len(spans) != 1:
        raise ValueError(f"{citation.doc_id}: quote occurs {len(spans)} times, not once")
    start, end = spans[0]
    return citation.doc_id, start, end


def relevant(chunk: Chunk, spans: list[tuple[str, int, int]]) -> bool:
    """True when ``chunk`` is in the same document as one of ``spans`` and covers it: either the
    span lies wholly inside the chunk, or the normalised text the two share is at least
    ``min(40, quote length)`` characters (R2). Both are measured on the normalised text."""
    for doc_id, start, end in spans:
        if doc_id != chunk.doc_id:
            continue
        a, b = max(start, chunk.start), min(end, chunk.end)
        if b <= a:
            continue
        if chunk.start <= start and end <= chunk.end:
            return True  # the whole quote is here, so the overlap is the whole quote
        if len(normalize(chunk.text[a - chunk.start : b - chunk.start])) >= 40:
            return True
    return False


# ------------------------------------------------------------------ validate


def _check_quote(label: str, citation: Citation, docs: dict, errors: list[str]) -> None:
    """Append every problem with ``citation``'s quote: the document must be held, and the quote,
    normalised, must occur once, within one paragraph, and be at most ``MAX_QUOTE_CHARS``."""
    doc = docs.get(citation.doc_id)
    if doc is None:
        errors.append(f"{label}: {citation.doc_id} is not held, so its quote cannot be checked")
        return
    spans = find_normalized(citation.quote, doc.text)
    if not spans:
        errors.append(f"{label}: quote not found in {citation.doc_id}")
    elif len(spans) > 1:
        errors.append(f"{label}: quote occurs {len(spans)} times in {citation.doc_id}, not once")
    else:
        start, end = spans[0]
        if not any(p.start <= start and end <= p.end for p in doc.paragraphs):
            errors.append(f"{label}: quote is not within one paragraph of {citation.doc_id}")
    n = len(normalize(citation.quote))
    if n > MAX_QUOTE_CHARS:
        errors.append(f"{label}: quote is {n} characters, over {MAX_QUOTE_CHARS}")


def _in_force(graph: Graph, doc_id: str, on: date, errors: list[str], label: str) -> str | None:
    try:
        return graph.status_on(doc_id, on).status
    except KeyError:
        errors.append(f"{label}: {doc_id} names no held document, paragraph or stub")
        return None


def validate(items: list[GoldItem], snap: Snapshot, graph: Graph) -> list[str]:
    """Every problem with ``items``, as error strings; an empty list when the set is clean.

    The checks (the brief): ids and questions are unique; an ``unanswerable`` item has no
    citations and every other item has at least one; each quote, normalised, occurs exactly once
    in its document, within one paragraph, and is at most 400 characters; every cited document is
    in force on the item's ``as_of``; a ``trap`` has a ``trap_source`` whose status on ``as_of``
    is not in force; ``checker`` is ``"owner"`` and ``minutes`` is positive. The ``trap_source``
    quote is checked the same way a citation's is.
    """
    errors: list[str] = []
    docs = {d.doc_id: d for d in snap.docs}

    ids = Counter(it.id for it in items)
    for dup in sorted(i for i, n in ids.items() if n > 1):
        errors.append(f"id {dup} is not unique ({ids[dup]} items)")
    questions = Counter(it.question for it in items)
    for dup in sorted(q for q, n in questions.items() if n > 1):
        errors.append(f"question is not unique ({questions[dup]} items): {dup!r}")

    for it in items:
        if it.type not in TYPES:
            errors.append(f"{it.id}: unknown type {it.type!r}")
        if it.type == "unanswerable":
            if it.citations:
                errors.append(f"{it.id}: unanswerable item has {len(it.citations)} citations")
        elif not it.citations:
            errors.append(f"{it.id}: {it.type} item has no citation")

        for c in it.citations:
            _check_quote(f"{it.id} citation {c.doc_id}", c, docs, errors)
            status = _in_force(graph, c.doc_id, it.as_of, errors, f"{it.id} citation")
            if status is not None and status != "in_force":
                errors.append(
                    f"{it.id}: cited {c.doc_id} is not in force on {it.as_of.isoformat()} "
                    f"({status})")

        if it.type == "trap":
            if it.trap_source is None:
                errors.append(f"{it.id}: trap item has no trap_source")
            else:
                _check_quote(f"{it.id} trap_source {it.trap_source.doc_id}",
                             it.trap_source, docs, errors)
                status = _in_force(graph, it.trap_source.doc_id, it.as_of, errors,
                                   f"{it.id} trap_source")
                if status == "in_force":
                    errors.append(
                        f"{it.id}: trap_source {it.trap_source.doc_id} is still in force on "
                        f"{it.as_of.isoformat()}")

        checker = it.provenance.get("checker")
        if checker != "owner":
            errors.append(f"{it.id}: checker is {checker!r}, must be 'owner'")
        minutes = it.provenance.get("minutes")
        if not isinstance(minutes, (int, float)) or isinstance(minutes, bool) or minutes <= 0:
            errors.append(f"{it.id}: minutes is {minutes!r}, must be greater than 0")

    return errors


# ------------------------------------------------------------------ load and summarise


def read_items(path: str | Path) -> list[GoldItem]:
    """The gold items in a JSONL file; an empty or missing file gives an empty list."""
    p = Path(path)
    if not p.exists():
        return []
    return [GoldItem.from_dict(json.loads(line))
            for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def stats(items: list[GoldItem]) -> dict[str, Any]:
    """Counts by type, split and source, the owner's total minutes, and recheck agreement."""
    rechecks = [it.provenance.get("recheck") for it in items]
    done = [r for r in rechecks if r is not None]
    agree = sum(1 for r in done if r.get("agrees"))
    return {
        "total": len(items),
        "by_type": dict(sorted(Counter(it.type for it in items).items())),
        "by_split": dict(sorted(Counter(it.split for it in items).items())),
        "by_source": dict(sorted(Counter(
            str(it.provenance.get("source")) for it in items).items())),
        "owner_minutes": round(sum(
            float(it.provenance.get("minutes", 0) or 0) for it in items), 2),
        "recheck": {
            "checked": len(done),
            "agree": agree,
            "agreement": round(agree / len(done), 4) if done else None,
        },
    }
