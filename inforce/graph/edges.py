"""Edge ids and construction. The Edge record itself is in inforce.models."""

from __future__ import annotations

import hashlib
from datetime import date
from typing import get_args

from inforce.models import Edge, EdgeType, Evidence, Provenance, Review

EDGE_TYPES: tuple[str, ...] = get_args(EdgeType)


def edge_id(type: str, src: str, dst: str, audience: str | None) -> str:
    """``sha1(type|src|dst|audience)[:16]``; an absent audience is the empty string."""
    key = "|".join((type, src, dst, audience or ""))
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def make_edge(
    type: EdgeType,
    src: str,
    dst: str,
    *,
    effective: date | None,
    observed: date,
    provenance: Provenance,
    evidence: Evidence,
    extractor: str,
    audience: str | None = None,
    verified: bool = False,
    review: Review = "none",
    deemed_until: date | None = None,
) -> Edge:
    if type not in EDGE_TYPES:
        raise ValueError(f"unknown edge type {type!r}")
    return Edge(
        edge_id=edge_id(type, src, dst, audience),
        type=type,
        src=src,
        dst=dst,
        effective=effective,
        observed=observed,
        audience=audience,
        provenance=provenance,
        evidence=evidence,
        extractor=extractor,
        verified=verified,
        review=review,
        deemed_until=deemed_until,
    )
