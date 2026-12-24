"""The gold question set: its schema, its validator, relevance spans and the dev/test split.

A gold item is one question with the owner's answer, the passages that answer it, and, for a
trap, the passage that looks like an answer but no longer applies. Quotes reuse the one shared
normaliser in ``inforce.textnorm`` (``find_normalized``, ``normalize``) — there is no second copy
of it — so a quote must occur exactly once in its document, lie within one paragraph, and be at
most 400 characters once normalised. This is *not* the published-bundle quote check
(``inforce.index.bundle_check._verbatim``), which matches raw text on whole-sentence bounds with
cut marks: the two share only the repository's notion of a quote, not the check.

Each cited quote must be in force on the item's ``as_of`` **for the item's audience** (``entity``)
— the status is taken at the *paragraph* the quote sits in, not merely its document (H9): an
AMENDS edge can supersede one paragraph while the document stays in force, so the paragraph's
status is the precise one to judge, reducing to the document's when nothing amends it (see
``_quote_para`` and docs/decisions). The retrieval pipeline judges in force the same way — its
``paragraph_status`` (``inforce/pipeline/retrieve.py``) takes a paragraph's own status, reducing
to its document's — so the gold validator and the system agree; only the design doc's prose states
a document-level rule, which the code supersedes (H9). A trap's ``trap_source`` must likewise
*not* be in force for that audience, by the same paragraph-level status.
``validate`` never raises: it returns a list of
human-readable errors, empty when the set is clean, so the CLI and CI can report them all at once.
Without a snapshot, which CI does not hold, it still checks what the answer files show by themselves.
The real 100 items are confirmed by the owner in a later task; ``eval/gold/items.jsonl`` ships
empty.
"""

from __future__ import annotations

import hashlib
import math
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from inforce.eval.files import read_records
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
SPLITS = frozenset({"dev", "test"})
SOURCES = frozenset({"rbi_faq", "llm", "owner"})
# The audiences retrieval knows (pipeline.retrieve.Entity). A gold item names one, or an explicit
# null for a question that is not audience-specific.
ENTITIES = frozenset({"nbfc", "payments"})

# Distinguishes a missing key from an explicit null: ``entity: null`` is allowed, a missing
# ``entity`` is an error.
_MISSING = object()
PROVENANCE_KEYS = frozenset({
    "source", "source_ref", "generator", "prechecks", "checker", "checked_on", "minutes", "recheck",
})
# The provenance a candidate carries before the owner checks it: everything but the three fields
# the owner fills in (``checker``, ``checked_on``, ``minutes``). The code pre-check (Task 17) is
# ``validate``'s rules over these keys, so it never fails only because the owner has not acted yet.
CODE_PRECHECK_KEYS = PROVENANCE_KEYS - {"checker", "checked_on", "minutes"}


# ------------------------------------------------------------------ schema


@dataclass(frozen=True)
class Citation:
    """A passage that answers (or, for a trap's ``trap_source``, appears to answer) a question."""

    doc_id: str
    quote: str

    def to_dict(self) -> dict[str, str]:
        return {"doc_id": self.doc_id, "quote": self.quote}

    @classmethod
    def from_dict(cls, data: Any) -> Citation:
        if not isinstance(data, dict):
            return cls(doc_id=None, quote=None)  # type: ignore[arg-type]
        return cls(doc_id=data.get("doc_id"), quote=data.get("quote"))  # type: ignore[arg-type]


@dataclass(frozen=True)
class GoldItem:
    """One gold question and the owner's answer (see the module docstring).

    ``id`` is ``make_id(question)``. ``type`` is one of ``TYPES``. ``provenance`` records how the
    item was produced and checked: ``checker`` is always ``"owner"`` and ``minutes`` is positive.
    A value read from disk may be malformed (``None`` provenance, a missing ``split``); the fields
    hold whatever was there and ``validate`` reports the problem rather than the loader raising.
    """

    id: str
    question: str
    type: str
    as_of: date | None
    entity: str
    answer: str
    citations: list[Citation] | None = field(default_factory=list)
    trap_source: Citation | None = None
    split: str | None = "test"
    provenance: dict[str, Any] | None = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "question": self.question,
            "type": self.type,
            "as_of": self.as_of.isoformat() if isinstance(self.as_of, date) else self.as_of,
            "entity": self.entity,
            "answer": self.answer,
            "citations": [c.to_dict() for c in (self.citations or [])],
            "trap_source": self.trap_source.to_dict() if self.trap_source is not None else None,
            "split": self.split,
            "provenance": self.provenance,
        }

    @classmethod
    def from_dict(cls, data: Any) -> GoldItem:
        if not isinstance(data, dict):  # a JSONL line that is not an object
            data = {}
        trap = data.get("trap_source")
        cites = data.get("citations")
        return cls(
            id=data.get("id"),
            question=data.get("question"),
            type=data.get("type"),
            as_of=_parse_date(data.get("as_of")),
            entity=data.get("entity", _MISSING),  # type: ignore[arg-type]
            answer=data.get("answer"),
            citations=[Citation.from_dict(c) for c in cites] if isinstance(cites, list) else None,
            trap_source=Citation.from_dict(trap) if trap is not None else None,
            split=data.get("split"),
            provenance=data.get("provenance", {}),
        )


def _parse_date(value: Any) -> date | None:
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return value if isinstance(value, date) else None


def make_id(question: str) -> str:
    """``"g-" + sha1(question)[:10]``: an id that follows from the question alone."""
    return "g-" + hashlib.sha1(question.encode("utf-8")).hexdigest()[:10]


def question_key(question: str) -> str:
    """What makes two questions one: the text, whatever its case, spacing or invisible characters."""
    return normalize(question).casefold()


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


def _finite_positive(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0


def _hashable(x: Any) -> bool:
    try:
        hash(x)
    except TypeError:
        return False
    return True


def _check_quote(label: str, quote: Any, doc, errors: list[str]) -> None:
    """Append every problem with ``quote`` against a held document ``doc``: the quote, normalised,
    must occur once, within one paragraph, and be at most ``MAX_QUOTE_CHARS``. With no ``doc``
    only its length is checked."""
    if not isinstance(quote, str):
        errors.append(f"{label}: quote is not text")
        return
    if doc is not None:
        spans = find_normalized(quote, doc.text)
        if not spans:
            errors.append(f"{label}: quote not found in {doc.doc_id}")
        elif len(spans) > 1:
            errors.append(f"{label}: quote occurs {len(spans)} times in {doc.doc_id}, not once")
        else:
            start, end = spans[0]
            if not any(p.start <= start and end <= p.end for p in doc.paragraphs):
                errors.append(f"{label}: quote is not within one paragraph of {doc.doc_id}")
    n = len(normalize(quote))
    if n > MAX_QUOTE_CHARS:
        errors.append(f"{label}: quote is {n} characters, over {MAX_QUOTE_CHARS}")


def quote_ok(quote: Any, doc) -> bool:
    """True iff ``quote`` passes the shared quote check against ``doc``: found exactly once within
    one paragraph and at most ``MAX_QUOTE_CHARS`` normalised. Reuses ``_check_quote`` so candidate
    generation and validation agree on what a usable quote is."""
    scratch: list[str] = []
    _check_quote("q", quote, doc, scratch)
    return not scratch


def _status(graph: Graph, doc_id: str, on: date | None, audience: Any) -> str | None:
    if not isinstance(on, date):
        return None
    aud = audience if isinstance(audience, str) else None
    try:
        return graph.status_on(doc_id, on, aud).status
    except KeyError:
        return None


def _quote_para(quote: Any, doc) -> str | None:
    """The id of the single paragraph that wholly contains ``quote`` (normalised), or None if the
    quote is not found exactly once within one paragraph. The status check follows the paragraph,
    not just the document (an AMENDS edge supersedes a paragraph without changing its document's
    status), reducing to the document's status when nothing amends the paragraph (H9)."""
    if not isinstance(quote, str):
        return None
    spans = find_normalized(quote, doc.text)
    if len(spans) != 1:
        return None
    start, end = spans[0]
    for p in doc.paragraphs:
        if p.start <= start and end <= p.end:
            return p.para_id
    return None


def _check_document(label: str, citation: Citation, docs: dict | None, graph: Graph | None,
                    on: date | None, audience: Any, errors: list[str], *,
                    must_be_in_force: bool) -> None:
    """One citation (or trap_source): the document must be held; its quote is checked; and the
    status on ``on`` for ``audience`` of the paragraph the quote sits in (its document's, when the
    quote cannot be placed) must (or must not) be in force. A not-held document is one error, not
    two. With no ``docs`` there is only the citation itself to check."""
    if not isinstance(citation.doc_id, str):
        errors.append(f"{label}: doc_id is not text")
        return
    if docs is None:
        _check_quote(label, citation.quote, None, errors)
        return
    doc = docs.get(citation.doc_id)
    if doc is None:
        errors.append(f"{label}: {citation.doc_id} is not held")
        return
    _check_quote(label, citation.quote, doc, errors)
    node = _quote_para(citation.quote, doc) or citation.doc_id
    where = node if node != citation.doc_id else citation.doc_id  # the paragraph, when placed (H9)
    status = _status(graph, node, on, audience)
    if status is None:
        return  # as_of is missing/invalid (reported once per item) — no status to judge
    if must_be_in_force and status != "in_force":
        errors.append(f"{label}: {where} is not in force on {on.isoformat()} "
                      f"for {audience!r} ({status})")
    if not must_be_in_force and status == "in_force":
        errors.append(f"{label}: trap_source {where} is still in force on "
                      f"{on.isoformat()} for {audience!r}")


def _check_provenance(item_id: str, prov: Any, errors: list[str], *,
                      required_keys: frozenset = PROVENANCE_KEYS, check_owner: bool = True) -> None:
    """Provenance checks. ``required_keys`` and ``check_owner`` are relaxed for the code
    pre-check, which runs before the owner fills in ``checker``, ``checked_on`` and ``minutes``."""
    if not isinstance(prov, dict):
        errors.append(f"{item_id}: provenance is not an object")
        return
    missing = required_keys - prov.keys()
    if missing:
        errors.append(f"{item_id}: provenance is missing {', '.join(sorted(missing))}")
    source = prov.get("source")
    if not (isinstance(source, str) and source in SOURCES):
        errors.append(f"{item_id}: provenance source is {source!r}, "
                      f"must be one of {', '.join(sorted(SOURCES))}")
    if check_owner:
        if prov.get("checker") != "owner":
            errors.append(f"{item_id}: checker is {prov.get('checker')!r}, must be 'owner'")
        if not _finite_positive(prov.get("minutes")):
            errors.append(f"{item_id}: minutes is {prov.get('minutes')!r}, must be a number above 0")
    recheck = prov.get("recheck")
    if recheck is not None and (
            not isinstance(recheck, dict) or not isinstance(recheck.get("agrees"), bool)):
        errors.append(f"{item_id}: recheck.agrees must be true or false")


def _check_item(it: GoldItem, docs: dict | None, graph: Graph | None, errors: list[str], *,
                code: bool = False) -> None:
    """Append every problem with one item. With ``code=True`` (the Task 17 code pre-check) the
    ``split`` and owner-provenance checks are skipped; everything else is ``validate``'s per-item
    rules, so the two share one implementation."""
    if not isinstance(it.id, str):
        errors.append(f"{it.id!r}: id is not text")
    if not (isinstance(it.question, str) and it.question.strip()):
        errors.append(f"{it.id}: question is missing or not text")
    elif isinstance(it.id, str) and it.id != make_id(it.question):
        errors.append(f"{it.id}: id does not match its question (expected "
                      f"{make_id(it.question)})")
    if not (isinstance(it.answer, str) and it.answer.strip()):
        errors.append(f"{it.id}: answer is missing or not text")
    if it.entity is _MISSING:
        errors.append(f"{it.id}: entity is missing (use null for no audience, or one of "
                      f"{', '.join(sorted(ENTITIES))})")
    elif it.entity is not None and not (isinstance(it.entity, str) and it.entity in ENTITIES):
        errors.append(f"{it.id}: entity {it.entity!r} is not one of "
                      f"{', '.join(sorted(ENTITIES))} or null")
    if not (isinstance(it.type, str) and it.type in TYPES):
        errors.append(f"{it.id}: unknown type {it.type!r}")
    if not code and not (isinstance(it.split, str) and it.split in SPLITS):
        errors.append(f"{it.id}: split is {it.split!r}, must be 'dev' or 'test'")
    if it.as_of is None:
        errors.append(f"{it.id}: as_of is missing or not a date")

    if it.citations is None:
        errors.append(f"{it.id}: citations field is missing")
        cites: list[Citation] = []
    else:
        cites = it.citations
        if it.type == "unanswerable" and cites:
            errors.append(f"{it.id}: unanswerable item has {len(cites)} citations")
        elif it.type != "unanswerable" and not cites:
            errors.append(f"{it.id}: {it.type} item has no citation")
    for c in cites:
        _check_document(f"{it.id} citation {c.doc_id}", c, docs, graph, it.as_of, it.entity,
                        errors, must_be_in_force=True)

    if it.type == "trap":
        if it.trap_source is None:
            errors.append(f"{it.id}: trap item has no trap_source")
        else:
            _check_document(f"{it.id} trap_source", it.trap_source, docs, graph, it.as_of,
                            it.entity, errors, must_be_in_force=False)
    elif it.trap_source is not None:
        errors.append(f"{it.id}: only a trap item may carry a trap_source")

    if code:
        _check_provenance(it.id, it.provenance, errors, required_keys=CODE_PRECHECK_KEYS,
                          check_owner=False)
    else:
        _check_provenance(it.id, it.provenance, errors)


def check_set(items: list[GoldItem], rejected: Iterable[Any] = ()) -> list[str]:
    """The problems of the two answer files taken together: an id used twice, a question answered
    more than once (accepted, rejected or both) and a type over its quota."""
    errors: list[str] = []
    # Count only hashable string ids/questions, so an unhashable (list) value cannot crash the
    # Counter; a non-string id or question is reported per item below.
    ids = Counter(it.id for it in items if isinstance(it.id, str))
    for dup in sorted(i for i, n in ids.items() if n > 1):
        errors.append(f"id {dup} is not unique ({ids[dup]} items)")
    answers: dict[str, list[tuple[str, str]]] = defaultdict(list)
    refused = [r.get("question") for r in rejected if isinstance(r, dict)]
    for how, questions in (("accepted", [it.question for it in items]), ("rejected", refused)):
        for q in questions:
            if isinstance(q, str):
                answers[question_key(q)].append((how, q))
    for given in answers.values():
        if len(given) > 1:
            n = Counter(how for how, _ in given)
            errors.append(f"question is not unique ({n['accepted']} accepted, {n['rejected']} "
                          f"rejected): {given[0][1]!r}")
    for kind, quota in QUOTAS.items():
        n_kind = sum(it.type == kind for it in items)
        if n_kind > quota:
            errors.append(f"{n_kind} {kind} items, over the quota of {quota}")
    return errors


def validate(items: list[GoldItem], snap: Snapshot | None, graph: Graph | None,
             rejected: Iterable[Any] = ()) -> list[str]:
    """Every problem with ``items``, as error strings; an empty list when the set is clean.

    The checks (the brief, plus the fix round): the set as a whole (``check_set``, which also reads
    the ``rejected`` drafts), so ids and questions are each unique; ``id`` equals
    ``make_id(question)``; ``type`` and ``split`` are from their fixed sets; an ``unanswerable``
    item has no citations and every other item has at least one; only a ``trap`` carries a
    ``trap_source``; each quote (citations **and** ``trap_source``), normalised, occurs exactly
    once within one paragraph and is at most 400 characters; the paragraph each quote sits in is in
    force on ``as_of`` for the item's ``entity`` (H9: paragraph-level, reducing to the document when
    nothing amends it); a ``trap``'s ``trap_source`` paragraph is not in force for it;
    provenance is well-formed with ``source`` known, ``checker == "owner"`` and ``minutes`` a
    finite number above 0. With no ``snap`` the checks that need a document are left out: whether
    a quote is on its page, and whether it is in force. ``validate`` never raises: malformed input
    is reported.
    """
    errors = check_set(items, rejected)
    docs = None if snap is None else {d.doc_id: d for d in snap.docs}
    for it in items:
        _check_item(it, docs, graph, errors)

    return errors


# ------------------------------------------------------------------ load and summarise


def read_items(path: str | Path) -> list[GoldItem]:
    """The gold items in a JSONL file (an empty file gives an empty list). Raises
    ``FileNotFoundError`` if the file is missing, so a mistyped path is an error, not silence."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(p)
    return [GoldItem.from_dict(r) for r in read_records(p)]


def stats(items: list[GoldItem]) -> dict[str, Any]:
    """Counts by type, split and source, the owner's total minutes, and recheck agreement."""
    rechecks = [it.provenance.get("recheck") if isinstance(it.provenance, dict) else None
                for it in items]
    done = [r for r in rechecks if isinstance(r, dict)]
    agree = sum(1 for r in done if r.get("agrees") is True)

    def source_of(it: GoldItem) -> str:
        return str(it.provenance.get("source")) if isinstance(it.provenance, dict) else "None"

    def minutes_of(it: GoldItem) -> float:
        m = it.provenance.get("minutes") if isinstance(it.provenance, dict) else 0
        return float(m) if _finite_positive(m) else 0.0

    def grouped(values: Any) -> dict:
        # count by a hashable key (an unhashable value becomes its repr) and sort as text, so a
        # mix of None and strings (e.g. a missing split) does not raise
        counts = Counter(v if _hashable(v) else repr(v) for v in values)
        return dict(sorted(counts.items(), key=lambda kv: str(kv[0])))

    return {
        "total": len(items),
        "by_type": grouped(it.type for it in items),
        "by_split": grouped(it.split for it in items),
        "by_source": grouped(source_of(it) for it in items),
        "owner_minutes": round(sum(minutes_of(it) for it in items), 2),
        "recheck": {
            "checked": len(done),
            "agree": agree,
            "agreement": round(agree / len(done), 4) if done else None,
        },
    }
