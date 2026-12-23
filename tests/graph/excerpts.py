"""The amendments and Directions of tests/fixtures/rbi/amendments.json, as documents."""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

from inforce.graph import BuildResult, build_graph
from inforce.models import Doc, Link, Paragraph
from inforce.store import Snapshot

PATH = Path(__file__).resolve().parents[1] / "fixtures" / "rbi" / "amendments.json"


def _doc(data: dict) -> Doc:
    paras: list[Paragraph] = []
    chapter = section = None
    at = 0
    for row in data["paragraphs"]:
        if len(row) == 2:
            chapter, section = row
            continue
        ordinal, number, kind, text, *links = row
        paras.append(Paragraph(
            f"{data['doc_id']}/{ordinal:04d}", data["doc_id"], ordinal, number, chapter, section,
            kind, text, at, at + len(text), [Link(*ln) for ln in (links[0] if links else ())]))
        at += len(text) + 1
    return Doc.from_dict({k: v for k, v in data.items() if k != "source"}, paras)


@cache
def excerpts() -> dict[str, Doc]:
    docs = [_doc(d) for d in json.loads(PATH.read_text(encoding="utf-8"))]
    return {d.doc_id: d for d in docs}


def built(*ids: int | str, docs: list[Doc] | None = None,
          decided: dict[str, list[str]] | None = None) -> tuple[Snapshot, BuildResult]:
    """The graph of the excerpts of the pages numbered ``ids`` (all of them if none is given),
    and of ``docs``."""
    known = {str(d.rbi_id): d for d in excerpts().values()}
    picked = [known[str(i)] for i in ids] if ids or docs else list(known.values())
    snap = Snapshot(docs=picked + list(docs or []))
    result = build_graph(snap, [], previous=[], decided=decided)
    snap.edges = result.edges
    return snap, result
