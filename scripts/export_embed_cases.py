"""Write tests/shared/embed_cases.json: ten texts and their vectors from the active embedder.

The texts are chunks and sentences of the committed golden documents (tests/golden) and
questions about them; no other text is added. Vectors are whole, so that a port can be checked
by cosine. ``norm`` is the vector's length before rounding.

    uv run python scripts/export_embed_cases.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "tests" / "index")]

from credits import credit
from index_fixtures import golden, golden_chunks

from inforce import models_lock
from inforce.index.chunker import embedder_role
from inforce.index.dense import Embedder
from inforce.index.passages import index_text

OUT = ROOT / "tests" / "shared" / "embed_cases.json"
DESCRIPTION = (
    "Texts and their vectors from the pinned embedder. A 'query' gets the role's query_prefix "
    "from models.lock.json before it is embedded; a 'passage' is embedded as it is. Vectors are "
    "the [CLS] output, L2-normalised, one text per call. Compare by cosine: processors differ "
    "in how they run the quantised file. 'source' credits RBI's text."
)

PAGES = ("rbi:md:12938", "rbi:md:12951", "rbi:md:12957", "rbi:nt:13755")


def texts() -> list[tuple[str, str, str]]:
    chunk = {c.chunk_id: c for c in golden_chunks()}

    def para(doc_id: str, start: str) -> str:
        (hit,) = [p.text for p in golden(doc_id).paragraphs if p.text.startswith(start)]
        return hit

    return [
        ("a reference line", "passage", para("rbi:nt:13755", "RBI/2026-27/306")),
        ("a heading", "passage", golden("rbi:md:12957").title),
        ("a short rule", "passage", para("rbi:nt:13755", "3. The Amendment")),
        ("straight quotes", "passage", para("rbi:nt:13755", '"27A. Transactions')),
        ("a whole chunk, with a rupee sign", "passage", chunk["rbi:md:12951#0001"].text),
        ("table rows", "passage", chunk["rbi:md:12938#0002"].text),
        ("a chunk with its breadcrumb", "passage",
         index_text(chunk["rbi:md:12951#0001"], "breadcrumb")),
        ("a question", "query", "What is the minimum ticket size for securitisation notes?"),
        ("a question with a date", "query", "Which digital lending rules applied in June 2025?"),
        ("a reference number as a question", "query", "RBI/2026-27/306"),
    ]


def main() -> None:
    role = embedder_role()
    entry = models_lock.load_lock()[role]
    cases = []
    with tempfile.TemporaryDirectory() as tmp:
        e = Embedder(role, cache_dir=tmp)
        for note, kind, text in texts():
            v = e.embed_query(text) if kind == "query" else e.embed_passages([text])[0]
            cases.append({
                "note": note, "kind": kind, "text": text,
                "norm": round(float(np.linalg.norm(v)), 6),
                "vector": [round(float(x), 6) for x in v],
            })
    model = {"role": role, **{k: entry[k] for k in ("repo", "revision", "onnx")}}
    head = json.dumps({
        "description": DESCRIPTION, "source": credit(*PAGES), "model": model}, ensure_ascii=False, indent=2)
    rows = ",\n    ".join(json.dumps(c, ensure_ascii=False) for c in cases)
    OUT.write_text(f'{head[:-2]},\n  "cases": [\n    {rows}\n  ]\n}}\n', encoding="utf-8")
    print(f"{len(cases)} cases")


if __name__ == "__main__":
    main()
