"""The questions of a measurement: those that the owner has confirmed, and no other.

The public file alone does not show who confirmed a question. So the owner's own answers have to be on
this machine, sealed and unchanged, and each public question has to be one of them as it stands there
(inforce.eval.public). One that fails stops all of them: a set with a gap would be another set.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from inforce.eval import public
from inforce.eval.files import Record, read_records
from inforce.eval.gold import GoldItem, check_set

if TYPE_CHECKING:
    from inforce.graph.status import Graph
    from inforce.store import Snapshot


class Unconfirmed(ValueError):
    """These questions cannot be used; ``args`` holds the reasons."""

    def __str__(self) -> str:
        more = f" (and {len(self.args) - 3} more)" if len(self.args) > 3 else ""
        return "; ".join(map(str, self.args[:3])) + more


def published(items: str | Path, accepted: str | Path) -> list[Record]:
    """The records of the public file ``items``. ``Unconfirmed`` if it has none, or if the owner's file
    ``accepted`` is not there to hold them against. This needs no page."""
    records = read_records(items)
    if not records:
        raise Unconfirmed(f"there is no confirmed question in {items}")
    if not Path(accepted).exists():
        raise Unconfirmed(f"the owner's answers are not here ({accepted}), so nobody can tell whether "
                          "these questions are confirmed")
    return records


def confirmed(items: str | Path, accepted: str | Path, rejected: str | Path, snap: Snapshot,
              graph: Graph) -> list[GoldItem]:
    """The questions of the public file ``items`` with their quotes, by id. ``Unconfirmed`` unless
    the owner's file ``accepted`` has all of them, and no other, as they stand."""
    records = published(items, accepted)
    _stop(public.check_public(records))
    own = [GoldItem.from_dict(r) for r in read_records(accepted)]
    _stop([*check_set(own, read_records(rejected)),
           *(e for errors in public.unsound(own, snap, graph).values() for e in errors)])
    held = {it.id: public.record(it) for it in own}
    asked = {r["id"]: {k: v for k, v in r.items() if k not in public.PARTS} for r in records}
    _stop([f"{i}: not a question that the owner accepted, as it stands in {items}"
           for i, r in asked.items() if held.get(i) != r])
    _stop([f"{i}: accepted, but not in {items}: `inforce gold export` writes it"
           for i in held.keys() - asked.keys()])
    found, left = public.read_public(items, snap)
    _stop(left)
    _stop([*(e for errors in public.problems(found, snap, graph).values() for e in errors),
           *public.misdrawn(found, snap)])
    return sorted(found, key=lambda it: it.id)


def _stop(reasons: list[str]) -> None:
    if reasons:
        raise Unconfirmed(*reasons)


__all__ = ["Unconfirmed", "confirmed", "published"]
