"""Shared inputs for the search tests: the small committed snapshot and its index."""

from __future__ import annotations

import sys
from functools import cache
from pathlib import Path

from inforce.graph.status import Graph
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
