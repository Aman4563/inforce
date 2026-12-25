"""What two models that only read say about each draft, before the owner sees it.

A reader is given what the owner's screen shows of a draft: the question, the answer, and the
passages it rests on with what stands around them. It is not told who wrote the draft, of which type
it is meant to be, or what the other reader said. A question that the pages should not answer comes
with the passages that our own search finds for it (``search``), as it does for the owner.

Two readers put the drafts in order and find what is wrong with some; they accept nothing. The
owner sees the drafts that both support first, and decides.

A draft keeps what was found in ``provenance.prechecks``: ``code`` ({ok, reasons}), ``found`` (the
passages of the search, for an unanswerable draft), ``model_a`` and ``model_b`` ({model, backend,
date, same_as_generator, item} with {supports, answer_correct, issue}, or with
{answerable_from_these, issue}, or with an ``error``, which counts as a no). ``item`` is the id of
what the reader was given. A verdict with an ``issue`` can have a ``reason`` ({why, by, date}): why
the draft stayed as it is all the same.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from inforce import llm
from inforce.eval import handover
from inforce.eval.candidates import (
    CANDIDATES_PATH,
    LLM_CACHE_DIR,
    Candidate,
    _today,
    code_precheck,
    refuse_hosted,
)
from inforce.eval.files import Record, update
from inforce.eval.gold import _quote_para, question_key
from inforce.eval.passages import paragraph, surroundings, title_of, where

if TYPE_CHECKING:
    from inforce.graph.status import Graph
    from inforce.models import Doc
    from inforce.store import Snapshot

# v2: the passages with what stands around them; v3: with the whole rule, its dates and its status
TASK, VERSION = "gold_precheck", "v3"
PROMPT = Path(__file__).resolve().parents[2] / "prompts" / "gold_precheck.md"
READERS = ("model_a", "model_b")

# The two kinds of draft for a reader, and the words that a verdict on each may use.
_YES_NO = ("yes", "no")
WORDS = {"answered": {"supports": (*_YES_NO, "partial"), "answer_correct": _YES_NO},
         "unanswerable": {"answerable_from_these": _YES_NO}}
SCHEMAS = {kind: {"type": "object", "required": [*words, "issue"],
                  "properties": {**{k: {"type": "string", "enum": list(v)} for k, v in words.items()},
                                 "issue": {"type": "string"}}}
           for kind, words in WORDS.items()}

Checks = dict[str, dict[str, Any]]  # by cand_id, what to add to the ``prechecks`` of that draft
Find = Callable[[Candidate], list[dict[str, Any]]]


def _checks(c: Candidate) -> dict[str, Any]:
    return (c.provenance or {}).get("prechecks") or {}


def has_passages(c: Candidate) -> bool:
    """Whether the search has been run for an unanswerable draft."""
    return bool(_checks(c).get("found"))


# ------------------------------------------------------------------ before anyone reads


def check(cands: list[Candidate], snap: Snapshot, graph: Graph) -> Checks:
    """The check in code of every draft, and whether two of them ask the same."""
    ids = Counter(c.id for c in cands if isinstance(c.id, str))
    asked = Counter(question_key(c.question) for c in cands if isinstance(c.question, str))
    out: Checks = {}
    for c in cands:
        wrong = code_precheck(c, snap, graph)
        if isinstance(c.id, str) and ids[c.id] > 1:
            wrong.append(f"id {c.id} is not unique among the drafts ({ids[c.id]})")
        if isinstance(c.question, str) and (n := asked[question_key(c.question)]) > 1:
            wrong.append(f"the question is not unique among the drafts ({n})")
        out[c.cand_id] = {"code": {"ok": not wrong, "reasons": wrong}}
    return out


def full_search(snap: Snapshot, graph: Graph, cache_dir: str | Path) -> Find:
    """The search at full strength: the ten passages closest to a draft's question, closest first.
    It loads the search models, which takes memory and, with a new index, minutes."""
    from inforce.index.build import build_index
    from inforce.pipeline.retrieve import FULL_CONFIG, Query, retrieve

    idx = build_index(snap, "breadcrumb", late_interaction=True,
                      cache_dir=Path(cache_dir).parent / "index")
    by_id = {c.chunk_id: c for c in idx.chunks}

    def find(c: Candidate) -> list[dict[str, Any]]:
        res = retrieve(Query(c.question, c.as_of or _today(), c.entity),  # type: ignore[arg-type]
                       FULL_CONFIG, idx, graph, {})
        top = [by_id[i] for i in res.ranked[:10] if i in by_id]
        return [{"doc_id": x.doc_id, "para_ids": list(x.para_ids)} for x in top]

    return find


def search(cands: Iterable[Candidate], snap: Snapshot, graph: Graph, find: Find | None = None,
           cache_dir: str | Path = LLM_CACHE_DIR) -> Checks:
    """The passages found for each unanswerable draft that has none yet. ``ValueError`` when one of
    them is not in ``snap``: nobody could be shown it, so the index is of another snapshot."""
    waiting = [c for c in cands if c.type == "unanswerable" and not has_passages(c)]
    if not waiting:
        return {}
    find = find or full_search(snap, graph, cache_dir)
    held = {d.doc_id: {p.para_id for p in d.paragraphs} for d in snap.docs}
    out: Checks = {}
    for c in waiting:
        found = [{"doc_id": f["doc_id"], "para_ids": list(f["para_ids"])} for f in find(c)]
        for f in found:
            for pid in f["para_ids"]:
                if pid not in held.get(f["doc_id"], ()):
                    raise ValueError(f"the search found {pid}, and {pid} is not in this snapshot: "
                                     "its index was built from another one")
        out[c.cand_id] = {"found": found}
    return out


# ------------------------------------------------------------------ what a reader gets


def _day(d: date) -> str:
    return f"{d.day} {d:%B %Y}"


def _passage(pid: str, quote: str | None, c: Candidate, docs: dict[str, Doc],
             graph: Graph) -> dict[str, Any]:
    """The ``quote`` in the paragraph ``pid``, or all of the paragraph, with its rule and dates."""
    doc, p = paragraph(pid, docs)
    out = surroundings(doc, p, p.text if quote is None else quote)
    dates = {"issued": _day(doc.issued)} if doc.issued else {}
    if doc.version_date not in (None, doc.issued):
        dates["updated"] = _day(doc.version_date)
    if isinstance(c.as_of, date):
        held = graph.status_on(p.para_id, c.as_of, c.entity).status == "in_force"
        dates["status"] = f"{'' if held else 'not '}in force on {_day(c.as_of)}"
    return {"document": out.pop("document"), **dates, **out}


def _found(f: dict[str, Any], docs: dict[str, Doc]) -> dict[str, Any]:
    doc, wanted = docs[f["doc_id"]], set(f["para_ids"])
    ps = [p for p in doc.paragraphs if p.para_id in wanted]
    return {"document": title_of(doc), "section": where(ps[0]),
            "passage": "\n".join(p.text for p in ps)}


def item(c: Candidate, snap: Snapshot, graph: Graph) -> dict[str, Any]:
    """What a reader is given of ``c``. Its id is made from all of it, so a verdict on a draft that
    was edited meanwhile belongs to no draft."""
    docs = {d.doc_id: d for d in snap.docs}
    day = c.as_of
    out: dict[str, Any] = {"question": c.question,
                           "date": _day(day) if isinstance(day, date) else None}
    if c.type == "unanswerable":
        out |= {"type": "unanswerable", "passages": [_found(f, docs) for f in _checks(c)["found"]]}
    else:
        cited = [(_quote_para(x.quote, docs[x.doc_id]), x.quote) for x in c.citations or []]
        left_out = [(pid, None) for pid in (c.provenance or {}).get("beside") or []]
        out |= {"type": "answered", "answer": c.answer,
                "passages": [_passage(pid, q, c, docs, graph) for pid, q in [*cited, *left_out]]}
        if c.trap_source is not None:
            out["old_passage"] = c.trap_source.quote
    return {"id": hashlib.sha1(llm.canonical_json([VERSION, out]).encode()).hexdigest()[:8], **out}


def render(items: list[dict[str, Any]]) -> str:
    return handover.render(PROMPT, items)


def task(c: Candidate, reader: str, snap: Snapshot, graph: Graph) -> dict[str, Any]:
    """``item`` for a ``reader`` that is not called from here. Its id is this reader's own, so the
    answers of one cannot be taken for those of the other."""
    out = item(c, snap, graph)
    return {**out, "id": hashlib.sha1(f"{reader}|{out['id']}".encode()).hexdigest()[:8]}


def tasks(cands: Iterable[Candidate], reader: str, snap: Snapshot, graph: Graph,
          files: int | None = None) -> list[str]:
    """The prompts for ``cands``, for a ``reader`` that is not called from here (see ``answered``)."""
    return handover.prompts([task(c, reader, snap, graph) for c in cands], render, files)


# ------------------------------------------------------------------ the verdicts


def unread(cands: Iterable[Candidate], reader: str, snap: Snapshot, graph: Graph) -> list[Candidate]:
    """The drafts with no verdict of ``reader`` on what it would be given now. A verdict on an older
    text of a draft, or one given to an older prompt, does not count."""
    return [c for c in cands
            if (_checks(c).get(reader) or {}).get("item") != item(c, snap, graph)["id"]]


def verdicts(c: Candidate, snap: Snapshot, graph: Graph) -> dict[str, tuple[dict[str, Any], bool]]:
    """What each reader said of ``c``, and whether that was about the draft as it is now."""
    given = {k: v for k in READERS if isinstance(v := _checks(c).get(k), dict)}
    try:
        now = item(c, snap, graph)["id"] if given else None
    except (LookupError, AttributeError):  # it cites what is not held, so nobody can have read it
        now = None
    return {k: (v, now is not None and v.get("item") == now) for k, v in given.items()}


def _verdict(c: Candidate, i: dict[str, Any], backend: str, r: llm.LLMResult) -> dict[str, Any]:
    wrote, kind = (c.provenance or {}).get("generator") or {}, i["type"]
    out = {"model": r.model, "backend": backend, "date": r.date,
           "same_as_generator": wrote.get("model") == r.model, "item": i["id"]}
    if not isinstance(r.output, dict):
        return {**out, "error": r.error or "no answer"}
    said = {k: r.output.get(k) for k in WORDS[kind]}
    if odd := [k for k, words in WORDS[kind].items() if said[k] not in words]:
        out["error"] = f"not in the words asked for: {', '.join(odd)}"
    issue = r.output.get("issue")
    return {**out, **said, "issue": " ".join(issue.split()) if isinstance(issue, str) else ""}


def answered(cands: Iterable[Candidate], answers: Iterable[Any], model: str, reader: str,
             snap: Snapshot, graph: Graph, *, run_date: str | None = None) -> Checks:
    """The verdicts that ``model`` gave on exported ``tasks``, as the draft's ``reader``.
    ``ValueError`` when an answer fits none of this reader's tasks, or when the other reader of one
    of the drafts is the same model: nothing is then taken."""
    given = {task(c, reader, snap, graph)["id"]: (c, item(c, snap, graph)) for c in cands}
    try:
        said = handover.by_task(answers, given.keys())
    except ValueError as exc:
        raise ValueError(f"{exc}: was the draft edited or removed after the export, or are they the "
                         "other reader's answers?") from None
    other, = {*READERS} - {reader}
    before = [_checks(given[id][0]).get(other) or {} for id in said]
    twice = sum(v.get("model") == model and v.get("item") == given[id][1]["id"]
                for id, v in zip(said, before, strict=True))
    if twice:
        raise ValueError(f"{model} read {twice} of these drafts as the other reader: one model is not "
                         "two readers")
    out: Checks = {}
    for id, a in said.items():
        c, i = given[id]
        r = llm.given_answer(id, a, model, run_date)
        out[c.cand_id] = {reader: _verdict(c, i, handover.BACKEND, r)}
    return out


def explained(cands: Iterable[Candidate], reasons: Iterable[Any], model: str, snap: Snapshot,
              graph: Graph, *, run_date: str | None = None) -> Checks:
    """The verdicts that ``reasons`` are about, each with the reason why its draft stays as it is in
    spite of the reader's remark: ``{id: <of the draft>, reader: "a" or "b", why}``. ``model`` gives
    them. ``ValueError``, and nothing is taken, when there is no such remark on a draft as it is now,
    or when the reader does not accept it: that draft is corrected or turned down, not argued about."""
    by_id = {c.id: c for c in cands}
    out: Checks = {}
    for n, r in enumerate(reasons, 1):
        r = r if isinstance(r, dict) else {}
        c, reader, why = by_id.get(str(r.get("id"))), r.get("reader"), r.get("why")
        if c is None:
            raise ValueError(f"reason {n} is for the draft {r.get('id')!r}, which is not there")
        if (key := f"model_{reader}") not in READERS:
            raise ValueError(f"reason {n} is for reader {reader!r}, not a or b")
        if not isinstance(why, str) or not why.strip():
            raise ValueError(f"reason {n} says nothing")
        verdict, current = verdicts(c, snap, graph).get(key, ({}, False))
        if not (current and verdict.get("issue")):
            raise ValueError(f"reason {n}: reader {reader} has no remark on {c.id} as it is now")
        if not supported(verdict):
            raise ValueError(f"reason {n}: reader {reader} does not accept {c.id}: correct the draft "
                             "or turn it down")
        given = {"why": " ".join(why.split()), "by": model, "date": run_date or _today().isoformat()}
        out.setdefault(c.cand_id, {})[key] = {**verdict, "reason": given}
    return out


def read_by(cands: Iterable[Candidate], backend: str, reader: str, snap: Snapshot, graph: Graph, *,
            on_verdict: Callable[[str, dict[str, Any]], None] | None = None,
            allow_hosted: str | None = None, runner: llm.Runner | None = None,
            config: dict | None = None, cache_dir: str | Path = LLM_CACHE_DIR,
            run_date: str | None = None) -> Checks:
    """The verdicts of a model on this machine, asked about one draft at a time. ``on_verdict`` gets
    each draft's id and verdict as soon as it arrives."""
    refuse_hosted([backend], allow_hosted, runner)
    out: Checks = {}
    for c in cands:
        i = item(c, snap, graph)
        r, = llm.run_batch(TASK, VERSION, [i], render, backend,  # type: ignore[arg-type]
                           cache_dir=Path(cache_dir), runner=runner, config=config,
                           run_date=run_date, schema=SCHEMAS[i["type"]])
        out[c.cand_id] = {reader: _verdict(c, i, backend, r)}
        if on_verdict is not None:
            on_verdict(c.cand_id, out[c.cand_id][reader])
    return out


def supported(verdict: Any) -> bool:
    """Whether a reader found nothing wrong: the passages support the answer, which is right, or do
    not answer a question that should have none. An error or no verdict is no support."""
    if not isinstance(verdict, dict) or verdict.get("error"):
        return False
    return verdict.get("answerable_from_these") == "no" or (
        verdict.get("supports") == "yes" and verdict.get("answer_correct") == "yes")


def save(read: Iterable[Candidate], new: Checks, path: str | Path = CANDIDATES_PATH) -> int:
    """Add ``new`` to the drafts in the file as it is now, and say how many got theirs. A draft that
    was edited or removed since it was ``read`` is left as it is: ``new`` is not about its text."""
    seen = {c.cand_id: c.to_dict() for c in read if c.cand_id in new}
    text = ("question", "answer", "type", "as_of", "entity", "citations", "trap_source")
    saved = 0

    def note(held: list[Record]) -> list[Record]:
        nonlocal saved
        for r in held:
            c = seen.get(r.get("cand_id"))
            if c is not None and all(r.get(k) == c[k] for k in text):
                prov = r.get("provenance") or {}
                r["provenance"] = {**prov, "prechecks": {**(prov.get("prechecks") or {}),
                                                         **new[r["cand_id"]]}}
                saved += 1
        return held

    update(path, note)
    return saved
