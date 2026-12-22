"""What each step of one question did, and how long it took."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

SPAN_NAMES = ("route", "retrieve", "fuse", "rerank", "graph", "generate", "verify")


@dataclass
class Span:
    name: str
    ms: float = 0.0
    counts: dict[str, int] = field(default_factory=dict)
    cache_hit: bool = False
    model: str | None = None


@dataclass
class Trace:
    """``tokens_in``, ``tokens_out`` and ``cost_usd`` are for a step that writes an answer, and
    are left out while they are not known."""

    spans: list[Span] = field(default_factory=list)
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float | None = None

    @contextmanager
    def span(self, name: str, model: str | None = None) -> Iterator[Span]:
        """Time the body as a new span, which it may fill in. The span is kept if it fails."""
        if name not in SPAN_NAMES:
            raise ValueError(f"unknown span {name!r}")
        s = Span(name, model=model)
        self.spans.append(s)
        start = time.perf_counter()
        try:
            yield s
        finally:
            s.ms = (time.perf_counter() - start) * 1000

    def to_dict(self, ms: bool = True) -> dict[str, Any]:
        """As JSON. ``ms=False`` leaves the timings out, for comparing two runs."""
        spans = []
        for s in self.spans:
            row: dict[str, Any] = {"name": s.name, "counts": dict(s.counts),
                                   "cache_hit": s.cache_hit, "model": s.model}
            if ms:
                row["ms"] = s.ms
            spans.append(row)
        used = {k: getattr(self, k) for k in ("tokens_in", "tokens_out", "cost_usd")}
        return {"spans": spans, **{k: v for k, v in used.items() if v is not None}}
