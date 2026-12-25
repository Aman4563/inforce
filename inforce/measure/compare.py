"""Shares and differences with their intervals, and the one main comparison of docs/evaluation.md.

A value is one question's: 0, 1 or a number between them, and None where the figure does not concern
the question. A share is the mean of the values.

``groups`` names for each question the group that it belongs to: questions that share a rule stand or fall
together, so a draw takes a group with all its questions or none of them (``group_of``). The 95% interval
comes from such draws, with as many groups in each as there are (inforce.eval.metrics). Where all values are
the same every draw is the same too and the interval would have no width. There ``exact`` is True and the
interval is what is still possible: if as few as ``b`` of all groups had another value, ``n`` groups alike
would be seen with a chance of 2.5%, where ``(1 - b) ** n = 0.025``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Hashable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from inforce.eval.metrics import ratio_ci

if TYPE_CHECKING:
    from inforce.eval.gold import GoldItem

P_BELOW = 0.05
SIDES = ("plain", "ours")
# what stands beside the main figure: how much of it hangs on a rule of the count, or on an open question
BESIDE = ("word_for_word", "nearly", "nearly_trap", "old_told", "open_question", "later_wording")
Value = float | int | None


def decides(it: GoldItem) -> bool:
    """Whether the main comparison is about ``it``: the pages hold its answer."""
    return it.type != "unanswerable"


def group_of(it: GoldItem) -> str:
    """The questions that share a rule with ``it``, by the name that ``inforce.eval.parts`` gave them. A
    question that shares none is a group by itself."""
    return it.group or it.id


def _interval(values: Sequence[Value], groups: Sequence[Hashable], low: float) -> dict[str, Any]:
    """``low`` is the least that a value can be; the most is 1. Questions without a value are left out
    before the draw."""
    held = [(v, g) for v, g in zip(values, groups, strict=True) if v is not None]
    if not held:
        return {"value": None, "n": 0, "lo": None, "hi": None, "exact": False}
    sums: Counter[Hashable] = Counter()
    sizes = Counter(g for _, g in held)
    for v, g in held:
        sums[g] += v
    first, n = float(held[0][0]), len(held)
    if any(v != first for v, _ in held):
        got = ratio_ci([(sums[g], sizes[g]) for g in sizes])
        return {"value": got["value"], "n": n, "lo": got["lo"], "hi": got["hi"], "exact": False}
    b = 1 - 0.025 ** (1 / len(sizes))
    return {"value": first, "n": n, "lo": first - (first - low) * b, "hi": first + (1 - first) * b,
            "exact": True}


def share(values: Sequence[Value], groups: Sequence[Hashable]) -> dict[str, Any]:
    """``{value, n, lo, hi, exact}`` over the ``n`` questions that have a value."""
    return _interval(values, groups, 0.0)


def difference(a: Sequence[Value], b: Sequence[Value], groups: Sequence[Hashable]) -> dict[str, Any]:
    """The same for ``a`` less ``b``: ``a[i]`` and ``b[i]`` are two systems' values for one question, and
    stay together in a draw. A question that has no value in one of them is left out."""
    return _interval([None if x is None or y is None else x - y for x, y in zip(a, b, strict=True)],
                     groups, -1.0)


def exact_test(diffs: Sequence[int], groups: Sequence[Hashable]) -> float:
    """The two-sided p of an exact paired test. If the two systems were alike, each group's difference
    could as well have the other sign. p is the share of all ways to set the signs that give a sum at
    least as far from 0. Questions of one group keep one sign, because they share a rule."""
    sums: Counter[Hashable] = Counter()
    for d, g in zip(diffs, groups, strict=True):
        sums[g] += d
    left = [x for x in sums.values() if x]
    ways = Counter({0: 1})  # in how many ways the signs so far give each sum
    for x in left:
        more: Counter[int] = Counter()
        for total, n in ways.items():
            more[total + x] += n
            more[total - x] += n
        ways = more
    return sum(n for total, n in ways.items() if abs(total) >= abs(sum(left))) / 2 ** len(left)


def least_to_show(groups: int) -> int | None:
    """In how many of ``groups`` groups of questions one system has to go wrong for a difference to be
    shown if the other never does. None if there are too few for any. How many questions a group has does
    not matter: if all differences go one way, neither p nor whether the interval ends above 0 hangs on it."""
    for k in range(1, groups + 1):
        diffs = [1] * k + [0] * (groups - k)
        if _verdict(difference(diffs, [0] * groups, range(groups)), exact_test(diffs, range(groups))) != "not_shown":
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
    """Plain less ours: states a rule that did not apply, over the questions of ``items`` that have an
    answer. ``rows`` has the counts of each side by question. ``plain`` and ``ours`` are on how many
    questions each did so, ``answered`` and ``cited`` on how many it answered and cited a needed paragraph.
    A side that answered fewer than half of them is in ``too_few_answers``, and then nothing is claimed.
    ``alone`` says on how many only this side did so, and how many of those the other side answered.
    ``beside`` adds up ``BESIDE``."""
    chosen = [it for it in items if decides(it)]
    if not chosen:
        return {"n": 0, "verdict": "no_questions"}
    groups = [group_of(it) for it in chosen]

    def of(name: str) -> dict[str, list[Any]]:
        return {side: [rows[side][it.id][name] for it in chosen] for side in SIDES}

    def both(values: Mapping[str, list[Value]]) -> dict[str, Any]:
        return {**{side: share(values[side], groups) for side in SIDES},
                "difference": difference(values["plain"], values["ours"], groups)}

    wrong, cites = of("did_not_apply"), of("cites")
    refused = {side: [int(bool(r)) for r in got] for side, got in of("refused").items()}

    def alone(side: str, other: str) -> dict[str, int]:
        silent = [r for one, two, r in zip(wrong[side], wrong[other], refused[other], strict=True) if one and not two]
        return {"n": len(silent), "answered": len(silent) - sum(silent)}

    answered = {side: len(chosen) - sum(refused[side]) for side in SIDES}
    few = [side for side in SIDES if 2 * answered[side] < len(chosen)]
    diff = difference(wrong["plain"], wrong["ours"], groups)
    p = exact_test([a - b for a, b in zip(wrong["plain"], wrong["ours"], strict=True)], groups)
    return {
        "n": len(chosen), "groups": len(set(groups)), "types": dict(Counter(it.type for it in chosen)),
        **{side: sum(wrong[side]) for side in SIDES}, "difference": diff, "p": p,
        "least_to_show": least_to_show(len(set(groups))),
        "answered": answered, "cited": {side: sum(map(bool, cites[side])) for side in SIDES},
        "alone": {"plain": alone("plain", "ours"), "ours": alone("ours", "plain")},
        "too_few_answers": few, "verdict": "too_few_answers" if few else _verdict(diff, p),
        "beside": {side: {k: sum(rows[side][it.id][k] for it in chosen) for k in BESIDE} for side in SIDES},
        "cites": both(cites), "refused_wrongly": both(refused),
    }


__all__ = ["BESIDE", "P_BELOW", "SIDES", "decides", "difference", "exact_test", "group_of", "least_to_show",
           "main_comparison", "share"]
