"""Timings and counts of one question's steps."""

from __future__ import annotations

import pytest

from inforce.pipeline.trace import SPAN_NAMES, Trace


def test_spans_are_kept_in_order_with_their_counts():
    trace = Trace()
    with trace.span("route") as s:
        s.counts["refs"] = 1
    with trace.span("retrieve", model="m") as s:
        s.cache_hit = True
    assert [s.name for s in trace.spans] == ["route", "retrieve"]
    assert all(s.ms >= 0 for s in trace.spans)
    assert trace.to_dict(ms=False) == {"spans": [
        {"name": "route", "counts": {"refs": 1}, "cache_hit": False, "model": None},
        {"name": "retrieve", "counts": {}, "cache_hit": True, "model": "m"},
    ]}
    assert "ms" in trace.to_dict()["spans"][0]


def test_a_span_is_kept_when_its_step_fails():
    trace = Trace()
    with pytest.raises(RuntimeError), trace.span("rerank"):
        raise RuntimeError
    assert [s.name for s in trace.spans] == ["rerank"]


def test_unknown_names_are_refused():
    assert SPAN_NAMES == ("route", "retrieve", "fuse", "rerank", "graph", "generate", "verify")
    with pytest.raises(ValueError, match="think"), Trace().span("think"):
        pass


def test_usage_is_left_out_until_it_is_known():
    trace = Trace(tokens_in=10, cost_usd=0.0)
    assert trace.to_dict() == {"spans": [], "tokens_in": 10, "cost_usd": 0.0}
