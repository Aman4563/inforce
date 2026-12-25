"""Which questions are for development and which for the test.

``gold export`` decides it, in code and over all the answers at once, when the owner is done. So
whoever answers does not know where a question will go. Questions that share a rule stay together:
who tunes the tool on one of them has seen what the others ask about. Two questions share a rule if

- both rest on the same numbered rule of a page, by a quote, the old rule of a trap or an exception
  that the question leaves out, or
- quotes of theirs have ``COPIED_WORDS`` words in a row in common, as an older and a newer version
  of a rule often have. This ties a few as well that only share a phrase of the law. That costs
  balance and nothing else; a pair that is missed can end up with one question in each part.

A question without an answer rests on no rule, so it stands by itself.

Three in ten of each type are meant for development. The groups come in an order that follows from
``SEED`` and their IDs alone, and each goes to development if there is room for all of it, otherwise
to the test. A group that finds no room can leave development a few questions short.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

from inforce.eval.gold import GoldItem, _quote_para, word_runs
from inforce.eval.passages import paragraph, rule_start

if TYPE_CHECKING:
    from inforce.models import Doc

SEED = 4563  # the one that ``recheck`` draws its sample with


def _evidence(it: GoldItem, docs: Mapping[str, Doc]) -> set[Any]:
    """What ties ``it`` to other questions: its numbered rules, and the words of its quotes."""
    quotes = [*(it.citations or []), *([it.trap_source] if it.trap_source else [])]
    places = [c.para_id or _quote_para(c.quote, docs[c.doc_id]) for c in quotes]
    out: set[Any] = {run for c in quotes for run in word_runs(c.quote)}
    for pid in filter(None, [*places, *((it.provenance or {}).get("beside") or [])]):
        try:
            out.add(rule_start(*paragraph(pid, docs)).para_id)
        except KeyError:  # an exception whose page is gone still ties those that name it
            out.add(pid)
    return out


def together(items: Iterable[GoldItem], docs: Mapping[str, Doc]) -> list[list[GoldItem]]:
    """``items`` in groups: whoever shares a rule with one of a group belongs to it."""
    groups: list[tuple[set[Any], list[GoldItem]]] = []
    for it in items:
        own = _evidence(it, docs)
        tied = [g for g in groups if g[0] & own]
        groups = [g for g in groups if not g[0] & own]
        groups.append((own.union(*(g[0] for g in tied)), [it, *(x for g in tied for x in g[1])]))
    return [group for _, group in groups]


def parts(items: Iterable[GoldItem], docs: Mapping[str, Doc], *,
          seed: int = SEED) -> dict[str, dict[str, str | None]]:
    """``split`` and ``group`` for each of ``items``, by its ID, whatever their order. The group is
    the first ID of those that stay together, and None for a question that stands by itself."""
    items = list(items)
    room = Counter({t: (3 * n + 5) // 10 for t, n in Counter(it.type for it in items).items()})
    named = {min(it.id for it in group): group for group in together(items, docs)}
    out: dict[str, dict[str, str | None]] = {}
    for name in sorted(named, key=lambda i: hashlib.sha256(f"{seed}:{i}".encode()).hexdigest()):
        need = Counter(it.type for it in named[name])
        fits = all(room[t] >= n for t, n in need.items())
        if fits:
            room.subtract(need)
        for it in named[name]:
            out[it.id] = {"split": "dev" if fits else "test",
                          "group": name if len(named[name]) > 1 else None}
    return out


__all__ = ["SEED", "parts", "together"]
