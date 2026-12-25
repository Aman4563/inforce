"""Shares and differences with their intervals, and the one main comparison of docs/evaluation.md.

A value is one question's: 0, 1 or a number between them, and None where the figure does not concern
the question. A share is the mean of the values. Its 95% interval comes from draws of the questions
(inforce.eval.metrics). Where all values are the same every draw is the same too and the interval would
have no width. There ``exact`` is True and the interval is what is still possible: if as few as ``b`` of
all questions had another value, ``n`` alike would be seen with a chance of 2.5%, where
``(1 - b) ** n = 0.025``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Hashable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

import numpy as np

from inforce.eval.metrics import bootstrap_ci

if TYPE_CHECKING:
    from inforce.eval.gold import GoldItem

MAIN_TYPES = ("in_force_temporal", "trap")
P_BELOW = 0.05
GROUPS_MOST = 20  # more than the set has questions on past dates and traps: 2 ** 20 ways are counted
Value = float | int | None


def _interval(values: Sequence[float], low: float) -> dict[str, Any]:
    """``low`` is the least that a value can be; the most is 1."""
    n = len(values)
    if not n:
        return {"value": None, "n": 0, "lo": None, "hi": None, "exact": False}
    first = float(values[0])
    if any(v != first for v in values):
        got = bootstrap_ci(np.asarray(values, dtype=float))
        return {"value": got["mean"], "n": n, "lo": got["lo"], "hi": got["hi"], "exact": False}
    b = 1 - 0.025 ** (1 / n)
    return {"value": first, "n": n, "lo": first - (first - low) * b, "hi": first + (1 - first) * b,
            "exact": True}


def share(values: Sequence[Value]) -> dict[str, Any]:
    """``{value, n, lo, hi, exact}`` over the questions that have a value."""
    return _interval([v for v in values if v is not None], 0.0)


def difference(a: Sequence[Value], b: Sequence[Value]) -> dict[str, Any]:
    """The same for ``a`` less ``b``: ``a[i]`` and ``b[i]`` are two systems' values for one question, and
    stay together in a draw. A question that has no value in one of them is left out."""
    pairs = zip(a, b, strict=True)
    return _interval([x - y for x, y in pairs if x is not None and y is not None], -1.0)


def exact_test(diffs: Sequence[float], groups: Sequence[Hashable]) -> float:
    """The two-sided p of an exact paired test. If the two systems were alike, each group's difference
    could as well have the other sign. p is the share of all ways to set the signs that give a sum at
    least as far from 0. Questions of one group keep one sign, because they share a rule."""
    sums: dict[Hashable, float] = defaultdict(float)
    for d, g in zip(diffs, groups, strict=True):
        sums[g] += d
    left = [x for x in sums.values() if x]
    if len(left) > GROUPS_MOST:
        raise ValueError(f"{len(left)} groups differ, and at most {GROUPS_MOST} can be counted out")
    ways = np.zeros(1)
    for x in left:
        ways = np.concatenate([ways + x, ways - x])
    return float(np.mean(np.abs(ways) >= abs(sum(left)) - 1e-9))


def least_to_show(n: int) -> int | None:
    """On how many of ``n`` questions, each with a rule of its own, one system has to go wrong for a
    difference to be shown if the other never does. None if ``n`` is too small for any."""
    for k in range(1, n + 1):
        diffs = [1] * k + [0] * (n - k)
        if _verdict(difference(diffs, [0] * n), exact_test(diffs, range(n))) == "plain_worse":
            return k
    return None


def _verdict(diff: Mapping[str, Any], p: float) -> str:
    if p < P_BELOW and diff["lo"] > 0:
        return "plain_worse"
    if p < P_BELOW and diff["hi"] < 0:
        return "ours_worse"
    return "not_shown"


def main_comparison(items: Sequence[GoldItem],
                    rows: Mapping[str, Mapping[str, Mapping[str, Any]]]) -> dict[str, Any]:
    """Plain less ours: states a rule that did not apply, over the questions of ``items`` on past dates
    and the traps. ``rows`` has the counts of each side by question. ``plain`` and ``ours`` are on how
    many questions each did so. A side is said to have refused everything by all of ``items``."""
    chosen = [it for it in items if it.type in MAIN_TYPES]
    if not chosen:
        return {"n": 0, "verdict": "no_questions"}

    def of(side: str, name: str) -> list[Value]:
        return [rows[side][it.id][name] for it in chosen]

    def both(make: Any) -> dict[str, Any]:
        plain, ours = make("plain"), make("ours")
        return {"plain": share(plain), "ours": share(ours), "difference": difference(plain, ours)}

    plain, ours = of("plain", "did_not_apply"), of("ours", "did_not_apply")
    diffs = [a - b for a, b in zip(plain, ours, strict=True)]
    groups = [it.group or it.id for it in chosen]
    diff, p = difference(plain, ours), exact_test(diffs, groups)
    silent = [side for side in ("plain", "ours")
              if all(rows[side][it.id]["refused"] for it in items if it.type != "unanswerable")]
    return {
        "n": len(chosen), "groups": len(set(groups)), "plain": sum(plain), "ours": sum(ours),
        "difference": diff, "p": p, "least_to_show": least_to_show(len(chosen)),
        "refused_everything": silent,
        "verdict": "refused_everything" if silent else _verdict(diff, p),
        "cites": both(lambda side: of(side, "cites")),
        "refused_wrongly": both(lambda side: [int(bool(r)) for r in of(side, "refused")]),
    }


__all__ = ["MAIN_TYPES", "P_BELOW", "difference", "exact_test", "least_to_show", "main_comparison",
           "share"]
