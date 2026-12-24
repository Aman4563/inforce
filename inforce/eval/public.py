"""The public form of the gold set: where each answer stands, and none of RBI's text.

The owner's answers hold quotes from RBI's pages, so they stay in ``data/gold/``, which git
ignores. ``export`` writes ``eval/gold/items.jsonl`` from them: the question, the answer and, for
each quote, its document and paragraph, where it starts and ends there, and its SHA-256. It also
says which questions are for development and which for the test (``inforce.eval.parts``).

- ``pinned`` gives an item its places and its seal at the moment the owner accepts it. The seal is
  the SHA-256 of all that is on record of the answer, so a later change of any of it shows.
- ``unsound`` says which accepted answers do not count, and why: the file was damaged, a page has
  changed, or the item breaks a rule of the set. One of them stops the whole export. So does a
  question of the export before that changed or is gone, until that is said to be wanted.
- ``check_public`` is what CI can check without the pages: every field, and no field too many.
- ``read_public`` is for the evaluation. It puts the quotes back from the pages and leaves out, by
  name, every item whose page no longer says the same.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import replace
from operator import itemgetter
from pathlib import Path
from typing import TYPE_CHECKING, Any

from inforce.eval.files import Record, read_records, write_records
from inforce.eval.gold import (
    Citation,
    GoldItem,
    _check_item,
    _quote_para,
    check_set,
    places,
    sha256,
    text_at,
)
from inforce.eval.parts import parts
from inforce.eval.passages import paragraph
from inforce.llm import canonical_json

if TYPE_CHECKING:
    from inforce.graph.status import Graph
    from inforce.models import Doc
    from inforce.store import Snapshot

KEYS = ("id", "question", "answer", "type", "as_of", "entity", "citations", "trap_source")
PARTS = ("split", "group")  # given at the export; everything else is as the owner accepted it
SIDES = {"dev": "development", "test": "the test"}
PLACE = ("doc_id", "para_id", "start", "end", "sha256")
BESIDE = "beside"  # the paragraphs an answer may cite too, neither right nor wrong; not every item


DAMAGED = "this is not as the owner accepted it, so the file was damaged or changed by hand"


class Unsound(ValueError):
    """The set cannot be published or used as it is; ``args`` holds every reason."""


class Changed(ValueError):
    """Questions of the export before are not as they were there; ``args`` names each."""


def _docs(snap: Snapshot) -> dict[str, Doc]:
    return {d.doc_id: d for d in snap.docs}


# ------------------------------------------------------------------ from the owner's answer


def _pinned(c: Citation, docs: Mapping[str, Doc]) -> Citation:
    doc = docs[c.doc_id]
    pid = _quote_para(c.quote, doc)
    if pid is None:
        raise ValueError(f"{c.doc_id}: the quote is not found exactly once in one paragraph")
    _, p = paragraph(pid, docs)
    ((start, end),) = places(c.quote, doc)
    text = doc.text[start:end]
    return Citation(c.doc_id, text, pid, start - p.start, end - p.start, sha256(text))


def pinned(it: GoldItem, docs: Mapping[str, Doc]) -> GoldItem:
    """``it`` as it goes into the owner's file: each quote as its page has it, with its place, and
    the seal. Raises when a quote is not on its page."""
    it = replace(it, citations=[_pinned(c, docs) for c in it.citations or []],
                 trap_source=_pinned(it.trap_source, docs) if it.trap_source else None)
    return sealed(it)


def _place(c: Citation) -> Record:
    return {k: getattr(c, k) for k in PLACE}


def record(it: GoldItem) -> Record:
    """What is published of ``it``, but for ``PARTS``."""
    d = it.to_dict()
    beside = (it.provenance or {}).get(BESIDE)
    return {**{k: d[k] for k in KEYS}, "citations": [_place(c) for c in it.citations or []],
            "trap_source": _place(it.trap_source) if it.trap_source else None,
            **({BESIDE: beside} if beside else {})}


def seal(it: GoldItem) -> str:
    """The SHA-256 of an answer with all its provenance, less the seal it has there."""
    prov = {k: v for k, v in (it.provenance or {}).items() if k != "seal"}
    return sha256(canonical_json({**it.to_dict(), "provenance": prov}))


def sealed(it: GoldItem) -> GoldItem:
    return replace(it, provenance={**(it.provenance or {}), "seal": seal(it)})


def intact(it: GoldItem) -> bool:
    """Whether ``it`` is on record as it was last written for the owner."""
    return (it.provenance or {}).get("seal") == seal(it)


def unsound(items: Iterable[GoldItem], snap: Snapshot, graph: Graph) -> dict[str, list[str]]:
    """What is wrong with each accepted answer that does not count, by its id."""
    out: dict[str, list[str]] = {}
    for it in items:
        errors: list[str] = []
        _check_item(it, snap, graph, errors)
        quotes = [*(it.citations or []), *([it.trap_source] if it.trap_source else [])]
        if not errors and any(c.sha256 is None for c in quotes):
            errors.append(f"{it.id}: a quote has no place on record")
        if not errors and not intact(it):
            errors.append(f"{it.id}: {DAMAGED}")
        if errors:
            out.setdefault(str(it.id), []).extend(errors)
    return out


def export(accepted: str | Path, rejected: str | Path, path: str | Path, snap: Snapshot,
           graph: Graph, *, over: bool = False) -> tuple[list[Record], list[str]]:
    """Write the public file ``path`` from the owner's answers, sorted by id, and return what it
    holds and what ``changes`` there are to the file that was there. ``Unsound`` when an answer does
    not count, and without ``over`` also ``Changed`` when there are any: then nothing is written.
    The parts are drawn anew over all answers, so a question can change sides."""
    items = [GoldItem.from_dict(r) for r in read_records(accepted)]
    wrong = check_set(items, read_records(rejected))
    wrong += [e for errors in unsound(items, snap, graph).values() for e in errors]
    given = {} if wrong else parts(items, _docs(snap))
    records = [] if wrong else sorted(({**record(it), **given[it.id]} for it in items),
                                      key=itemgetter("id"))
    if wrong := wrong or check_public(records):
        raise Unsound(*wrong)
    if (new := changes(read_records(path), records)) and not over:
        raise Changed(*new)
    write_records(path, records)
    return records, new


def changes(before: Iterable[Any], after: Iterable[Record]) -> list[str]:
    """What an earlier file held otherwise: a line for each of its questions that changed, or is
    gone. One that is new has none."""
    now, out = {r["id"]: r for r in after}, []
    for n, was in enumerate(before, 1):
        if not isinstance(was, dict):
            out.append(f"line {n}: gone, and it was no question")
        elif (it := now.get(str(was.get("id")))) is None:
            out.append(f"{was.get('id')}: gone ({was.get('question')})")
        else:
            side = [SIDES.get(str(r.get("split")), "neither part") for r in (was, it)]
            other = [k for k in {**it, **was} if k != "split" and was.get(k) != it.get(k)]
            said = [f"from {side[0]} to {side[1]}"] if side[0] != side[1] else []
            said += [f"another {', '.join(other)}"] if other else []
            out += [f"{it['id']}: {', '.join(said)}"] if said else []
    return out


# ------------------------------------------------------------------ the public file by itself


def _keys(label: str, r: Any, keys: Iterable[str], errors: list[str]) -> bool:
    """Whether ``r`` is an object with ``keys`` and no other; what is wrong goes to ``errors``."""
    if not isinstance(r, dict):
        errors.append(f"{label} is not an object")
        return False
    errors += [f"{label}: {k} is missing" for k in keys if k not in r]
    errors += [f"{label}: {k!r} does not belong in the public file" for k in r if k not in keys]
    return True


def _check_groups(cited: list[tuple[GoldItem, set[str]]], errors: list[str]) -> None:
    """What can be told of the groups without the pages: each is named after its first question, is
    in one part, and holds everyone who cites the same paragraph. ``cited`` has those of each item."""
    groups: dict[str, list[GoldItem]] = defaultdict(list)
    first: dict[str, GoldItem] = {}
    for it, paragraphs in cited:
        if isinstance(it.group, str):
            groups[it.group].append(it)
        elif it.group is not None:
            errors.append(f"{it.id}: group is not the ID of a question")
        others = [first.setdefault(p, it) for p in sorted(paragraphs)]
        errors += [f"{it.id}: it cites a paragraph that {x.id} cites too, and is not in one group "
                   "with it" for x in others if x is not it and (
                       it.group is None or it.group != x.group)][:1]
    for name, group in groups.items():
        if len(group) == 1:
            errors.append(f"{group[0].id}: the only one of its group")
        elif name != min(str(it.id) for it in group):
            errors.append(f"{name}: not the first ID of its group")
        if len({str(it.split) for it in group}) > 1:
            errors.append(f"{name}: its group is in both parts")


def check_public(records: Iterable[Any]) -> list[str]:
    """Every problem that the public file shows by itself."""
    errors: list[str] = []
    items, paragraphs = [], []
    for n, r in enumerate(records, 1):
        label = str(r["id"]) if isinstance(r, dict) and "id" in r else f"line {n}"
        beside = [BESIDE] if isinstance(r, dict) and BESIDE in r else []
        if not _keys(label, r, (*KEYS, *PARTS, *beside), errors):
            continue
        it = GoldItem.from_dict(r)
        items.append(it)
        _check_item(it, None, None, errors, public=True)
        cited = r.get("citations") if isinstance(r.get("citations"), list) else []
        for c in [*cited, *([r["trap_source"]] if r.get("trap_source") is not None else [])]:
            _keys(f"{label}: a citation", c, PLACE, errors)
        if beside and not (isinstance(r[BESIDE], list) and r[BESIDE] and all(
                isinstance(x, str) and re.fullmatch(r"\S+/\d+", x) for x in r[BESIDE])):
            errors.append(f"{label}: beside is not a list of paragraphs")
        held = [c.para_id for c in [*(it.citations or []), it.trap_source] if c is not None]
        held += r[BESIDE] if beside and isinstance(r[BESIDE], list) else []
        paragraphs.append({p for p in held if isinstance(p, str)})
    _check_groups(list(zip(items, paragraphs, strict=True)), errors)
    return check_set(items) + errors


# ------------------------------------------------------------------ the public file with the pages


def _quoted(c: Citation, docs: Mapping[str, Doc]) -> Citation:
    if c.doc_id not in docs:
        raise LookupError(f"{c.doc_id} is not held")
    text = text_at(c, docs[c.doc_id])
    if text is None or sha256(text) != c.sha256:
        raise LookupError(f"the page has changed since: {c.para_id} no longer holds the quote")
    return replace(c, quote=text)


def read_public(path: str | Path, snap: Snapshot) -> tuple[list[GoldItem], list[str]]:
    """The items of the public file with their quotes put back from the pages, and one line for each
    that is left out because its page no longer says the same. ``Unsound`` when the file is not a
    public set at all (``check_public``)."""
    records = read_records(path)
    if wrong := check_public(records):
        raise Unsound(*wrong)
    docs, items, left = _docs(snap), [], []
    for r in records:
        it = GoldItem.from_dict(r)
        try:
            items.append(replace(
                it, citations=[_quoted(c, docs) for c in it.citations or []],
                trap_source=_quoted(it.trap_source, docs) if it.trap_source else None,
                provenance={BESIDE: r[BESIDE]} if BESIDE in r else {}))
        except LookupError as exc:
            left.append(f"{it.id}: {exc}")
    return items, left


def problems(items: Iterable[GoldItem], snap: Snapshot, graph: Graph) -> dict[str, list[str]]:
    """What the pages say against items that ``read_public`` returned, by id: a rule not in force on
    the item's date, or an answer in RBI's words."""
    out: dict[str, list[str]] = {}
    for it in items:
        errors: list[str] = []
        _check_item(it, snap, graph, errors, public=True)
        if errors:
            out[it.id] = errors
    return out


def misdrawn(items: Iterable[GoldItem], snap: Snapshot) -> list[str]:
    """Which of ``items`` are not in the part and the group that the draw gives them. They must be
    all of a public file, because the draw is over all of them at once."""
    items = list(items)
    given = parts(items, _docs(snap))
    return [f"{it.id}: its part is not the one that is drawn for it" for it in items
            if {"split": it.split, "group": it.group} != given[it.id]]


__all__ = ["DAMAGED", "SIDES", "Changed", "Unsound", "changes", "check_public", "export", "intact",
           "misdrawn", "pinned", "problems", "read_public", "record", "seal", "sealed", "unsound"]
