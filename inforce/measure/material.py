"""What a measurement runs on: questions, pages, their graph and their index.

``confirmed_material`` is for the real questions. The graph has to be the one that this code makes of
these pages (inforce.index.bundle.check_graph), and the questions have to be confirmed
(inforce.measure.questions). ``invented_material`` is for a rehearsal; its questions pass the same reader.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from inforce.measure import invented
from inforce.measure.questions import check_days, confirmed

if TYPE_CHECKING:
    from inforce.eval.gold import GoldItem
    from inforce.graph.status import Graph
    from inforce.index.build import IndexBundle
    from inforce.store import Snapshot


@dataclass(frozen=True)
class Material:
    """``about`` is "invented" or "rbi". ``items`` are the questions of both parts, by id."""

    about: str
    items: list[GoldItem]
    snap: Snapshot
    graph: Graph
    idx: IndexBundle


def confirmed_material(items: str | Path, accepted: str | Path, rejected: str | Path, snap: Snapshot,
                       graph: Graph) -> Material:
    from inforce.index.build import build_index
    from inforce.index.bundle import check_graph

    asked = confirmed(items, accepted, rejected, snap, graph)
    check_days(asked)
    check_graph(snap)
    return Material("rbi", asked, snap, graph, build_index(snap))


def invented_material(folder: str | Path, each: int | None = None) -> Material:
    """``folder`` gets the files of the questions, of the index and of its vectors. ``each`` is how many
    questions of a type there are at most."""
    from inforce.index.build import build_index

    folder, snap, graph = Path(folder), invented.snapshot(), invented.graph()
    paths = invented.write(folder / "questions", each)
    asked = confirmed(paths["items"], paths["accepted"], paths["rejected"], snap, graph)
    idx = build_index(snap, cache_dir=folder / "index", emb_cache_dir=folder / "emb")
    return Material("invented", asked, snap, graph, idx)


__all__ = ["Material", "confirmed_material", "invented_material"]
