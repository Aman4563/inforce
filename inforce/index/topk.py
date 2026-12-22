"""The one ranking rule for every index: highest score first, ties to the lower index."""

from __future__ import annotations

import numpy as np


def top_k(scores: np.ndarray, k: int, among: np.ndarray | None = None) -> list[tuple[int, float]]:
    """The best ``k`` of ``scores`` as ``(index, score)``; only the indices ``among``, if given."""
    if k <= 0:
        return []
    ids = np.arange(len(scores)) if among is None else np.asarray(among)
    order = np.lexsort((ids, -scores[ids].astype(np.float64)))[:k]
    return [(int(i), float(scores[i])) for i in ids[order]]
