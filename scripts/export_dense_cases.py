"""Write tests/shared/dense_cases.json: int8 indexes, query vectors and their exact scores.

The vectors are drawn from a seeded generator or written out here; none comes from a text. The
tests check the scores against tests/node/dense.mjs too.

    uv run python scripts/export_dense_cases.py
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import numpy as np

from inforce.index.dense import dense_bytes, dense_search

OUT = Path(__file__).resolve().parents[1] / "tests" / "shared" / "dense_cases.json"
DESCRIPTION = (
    "Made-up vectors. Read dense_bin_base64 (dense.bin) and query_f32_base64 (little-endian "
    "float32) and search as inforce/index/dense.py documents: the result must equal 'hits', a "
    "list of [row, score], at most k of them. A score is the shortest decimal that reads back as "
    "the same number, and must match exactly."
)


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def case(note: str, q, codes, scales, k: int) -> dict:
    q = np.asarray(q, dtype="<f4")
    codes = np.asarray(codes, dtype=np.int8)
    scales = np.asarray(scales, dtype=np.float32)
    return {
        "note": note, "k": k, "dense_bin_base64": b64(dense_bytes(codes, scales)),
        "query_f32_base64": b64(q.tobytes()), "hits": dense_search(q, codes, scales, k),
    }


def main() -> None:
    rng = np.random.default_rng(4563)
    rows = rng.integers(-127, 128, (12, 384))
    scales = rng.uniform(0.0008, 0.003, 12)
    order = [0, 1, 2, 0, 3, 4, 5, 1, 6, 0, 7, 8, 2, 9, 5, 10, 11, 1, 3, 7, 4]  # twins far apart
    q = rng.normal(size=384)
    cases = [
        case("equal rows tie, and the lower index comes first", q / np.linalg.norm(q),
             rows[order], scales[order], 50),
        case("the order of the sum decides the result", [2.0**60, 1, -(2.0**60), 1],
             [[1, 1, 1, 0], [1, 1, 1, 1]], [1, 1], 5),
        case("a row of zeros scores 0, and k cuts a tie", [0.5, -0.25, 0.125],
             [[0, 0, 0], [127, 0, 0], [127, 0, 0], [127, 0, 0], [0, 127, 0]],
             [0, 1 / 127, 1 / 127, 1 / 127, 1 / 127], 2),
    ]
    body = json.dumps({"description": DESCRIPTION, "cases": cases}, indent=1)
    OUT.write_text(body + "\n", encoding="utf-8")
    print(len(cases), "cases")


if __name__ == "__main__":
    main()
