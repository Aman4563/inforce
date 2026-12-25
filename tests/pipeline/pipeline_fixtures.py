"""Shared inputs for the search tests: the small committed snapshot and its index."""

from __future__ import annotations

import dataclasses
import re
import sys
from datetime import date
from functools import cache
from pathlib import Path

from inforce.graph.status import Graph
from inforce.models import Doc, FootnoteMark, Paragraph
from inforce.store import Snapshot, read_snapshot

ROOT = Path(__file__).resolve().parents[2]
SHARED = ROOT / "tests" / "shared"
SNAPSHOT = ROOT / "tests" / "fixtures" / "snapshot"
sys.path[:0] = [str(ROOT / "tests" / p) for p in ("graph", "index")] + [str(ROOT / "scripts")]

import export_fixture_snapshot  # noqa: F401  (the tests take both from here)
from graph_fixtures import constructed_edge  # noqa: F401


@cache
def snapshot() -> Snapshot:
    return read_snapshot(SNAPSHOT)


@cache
def graph() -> Graph:
    return Graph(snapshot())


@cache
def index():
    """The breadcrumb index of the snapshot, with the real models (kept in data/cache)."""
    from inforce.index.build import build_index

    return build_index(snapshot(), "breadcrumb")


def page(*texts: str) -> list[Paragraph]:
    """The paragraphs of an invented page: "# ..." is a heading, "| ..." a row of a table and "^1 ..." a note at
    the foot of the page."""
    out, at = [], 0
    for n, text in enumerate(texts, 1):
        kind = {"#": "heading", "|": "table_row"}.get(text[0], "text")
        marks = []
        if text[0] == "^":
            text = text[1:]
            marks = [FootnoteMark(text.split()[0], 0, len(text.split()[0]))]
        text = text.lstrip("#| ")
        number = re.match(r"\d+[A-Z]*(?=\.)", text) if kind != "table_row" else None
        out.append(Paragraph(
            para_id=f"rbi:md:1/{n:04d}", doc_id="rbi:md:1", ordinal=n,
            number=number and number[0], chapter=None, section=None, kind=kind, text=text,
            start=at, end=at + len(text), footnotes=marks))
        at += len(text) + 1
    return out


def book_of(*texts: str) -> Doc:
    """An invented Direction in force from 2024, whose page shows the wording of 2026-06-01. A line that begins
    "1[" bears the mark of the note 1 at the foot."""
    lines = [dataclasses.replace(p, footnotes=[FootnoteMark("1", 0, 1)]) if p.text[:2] == "1[" else p
             for p in page(*texts)]
    return Doc(doc_id="rbi:md:1", kind="md", rbi_id=1, refs=[], title="Invented Direction",
               issued=date(2024, 1, 1), effective=date(2024, 1, 1), version_date=date(2026, 6, 1),
               entity_types=["nbfc"], listed_status="current", parent_ids=[], paragraphs=lines)
