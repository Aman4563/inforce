"""Write tests/shared/bm25_cases.json: small indexes, queries and their exact float32 scores.

The texts are made up, to reach the cases that go wrong; none is RBI text. The tests check the
scores against bm25s and against tests/node/bm25.mjs, so they do not rest on this script alone.

    uv run python scripts/export_bm25_cases.py
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

from inforce.index.bm25 import bm25_search, build_bm25, postings_bytes, vocab_bytes
from inforce.index.tokenize import query_terms

OUT = Path(__file__).resolve().parents[1] / "tests" / "shared" / "bm25_cases.json"
DESCRIPTION = (
    "Made-up texts, their two index files, and searches. Read bm25_bin_base64 (bm25.bin) and "
    "bm25_vocab (the text of bm25-vocab.json) as inforce/index/bm25.py documents, and search for "
    "each query's 'terms': the result must equal 'hits', a list of [text index, score], at most k "
    "of them. A score is the shortest decimal that reads back as the same number, and must match "
    "exactly. 'terms' is query_terms('query')."
)
SMALL = [
    "loan loan value directions",
    "deposit rate directions",
    "loan value directions",
    "loan value directions",
    "of the directions",
    "loan value directions",
    "RBI/2026-27/306 directions ticket size size size",
]
WORDS = ["loan", "value", "deposit", "rate", "ticket", "size", "notes", "bank", "card", "limit"]
# every text holds a different mix, so sums of many terms round differently in another order
MIXED = [
    " ".join(w for j, w in enumerate(WORDS) for _ in range((i * (j + 3) + j) % 5))
    for i in range(1, 24)
]
QUERIES = {
    "small": (SMALL, [
        ("the same term once", "loan", 10),
        ("a repeated query term counts once", "loan Loan LOAN", 10),
        ("an unknown term changes nothing", "loan zebra", 10),
        ("only unknown terms: nothing is found", "zebra crossing", 10),
        ("only stopwords: nothing is found", "of the", 10),
        ("equal scores: the lower index first, and the cut falls inside the tie", "value", 2),
        ("a term in every text still scores", "directions", 10),
        ("two terms, k of 3", "loan directions", 3),
        ("numbers from a reference", "RBI/2026-27/306", 10),
        ("a term three times in one text", "size", 10),
    ]),
    "mixed": (MIXED, [
        ("the order of the sum shows in the last bit", " ".join(WORDS), 50),
        ("three terms", "ticket size limit", 10),
        ("one term, every match", "card", 50),
    ]),
}


def main() -> None:
    indexes = []
    for note, (texts, queries) in QUERIES.items():
        idx = build_bm25(texts)
        rows = []
        for q_note, query, k in queries:
            terms = query_terms(query)
            rows.append({"note": q_note, "query": query, "terms": terms, "k": k,
                         "hits": bm25_search(idx, terms, k)})
        indexes.append({
            "note": note, "texts": texts,
            "bm25_bin_base64": base64.b64encode(postings_bytes(idx)).decode("ascii"),
            "bm25_vocab": vocab_bytes(idx).decode("utf-8"), "queries": rows,
        })
    body = json.dumps({"description": DESCRIPTION, "indexes": indexes}, indent=1)
    OUT.write_text(body + "\n", encoding="utf-8")
    print(sum(len(i["queries"]) for i in indexes), "cases")


if __name__ == "__main__":
    main()
