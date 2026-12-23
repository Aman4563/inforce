"""Write tests/fixtures/rbi/amendments.json: short excerpts of amendments and of the Directions
they amend, from a snapshot built by ``inforce parse``.

Paragraphs are kept whole or left out, and their text is unchanged. Of an amendment, those that
say what it amends, from when and how are kept, and any that opens or closes quoted new text.
Of a Direction, the title, the numbered paragraphs in question (without what stands under them,
but for paragraph 7 of 12942) and the endnotes that name one of the amendments.

    uv run python scripts/export_amendment_fixture.py
"""

from __future__ import annotations

import dataclasses
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

from credits import credit

from inforce.graph.amend_clauses import context_of, read_clause
from inforce.graph.amendments import (
    IN_THE_FOLLOWING,
    NOTE,
    direction_title,
    list_header,
    statements,
)
from inforce.graph.clauses import sentences
from inforce.models import Doc, Paragraph
from inforce.store import read_snapshot

OUT = ROOT / "tests" / "fixtures" / "rbi" / "amendments.json"
AMENDMENTS = (421, 709, 1173, 8663, 13294, 13379, 13388, 13407, 13424, 13428, 13431, 13435,
              13493, 13494, 13501, 13567, 13575, 13672, 13673)
DIRECTIONS = {
    "rbi:nt:1113": (), "rbi:md:12939": (*map(str, range(150, 158)), "170"),
    "rbi:md:12942": ("5", "6", "7", "26", "27", *map(str, range(89, 102))),
    "rbi:md:12944": ("9",), "rbi:md:12947": ("6",), "rbi:md:12948": ("10", "27", "36"),
    "rbi:md:12954": ("3", "8"),
    "rbi:md:12961": ("3", "4", "6", "32", "33", "40", *map(str, range(45, 57))),
    "rbi:md:12965": ("17", "19"),
}
ITEMS = {"rbi:md:12942": range(46, 59),  # what stands under paragraph 7, with its headings
         "rbi:nt:1113": (6,)}  # the title it gives itself


# paragraphs no test reads, left out so that each excerpt is under half of its page: the powers
# used and the reasons given, and some of the new text (never one of a pair of quotation marks)
LEFT_OUT = {
    "rbi:nt:421": (6, 7, 11), "rbi:nt:13294": (10,), "rbi:nt:13388": (5, 7),
    "rbi:nt:13428": (5, 8, 14), "rbi:nt:13431": (5,), "rbi:nt:13435": (5,),
    "rbi:nt:13494": (4,), "rbi:nt:13501": (5, 12, 13, 24, 33, 46), "rbi:nt:13575": (5,),
    "rbi:nt:13673": (4,),
}


def says_something(doc: Doc, p: Paragraph) -> bool:
    return bool(any(doc.paragraphs[s.at] is p or any(q is p for q, _, _ in s.said)
                    for s in statements(doc))
                or "contained in Notification" in p.text or context_of(p.text)
                or list_header(doc, p) or IN_THE_FOLLOWING.search(p.text)
                or re.search(r"called the|into (?:effect|force)", p.text)
                or direction_title(p.text) or p.text.count('"') % 2
                or any(read_clause(p.text[a:b]) for a, b in sentences(p.text)))


def excerpt(doc: Doc, numbers: tuple[str, ...] | None) -> Doc:
    if numbers is None:
        kept = [p for p in doc.paragraphs if says_something(doc, p)
                and p.ordinal not in LEFT_OUT.get(doc.doc_id, ())]
    else:
        kept = [p for p in doc.paragraphs if p.kind != "table_row" and (
            p.number in numbers or p.ordinal in ITEMS.get(doc.doc_id, ())
            or p.text.startswith(doc.title[:60])
            or (p.ordinal < 6 and "AMENDED" in p.text)
            or (p.number is None and NOTE.match(p.text)
                and any(ln.target == f"rbi:nt:{n}" for ln in p.links for n in AMENDMENTS)))]
    return dataclasses.replace(doc, paragraphs=kept)


def compact(doc: Doc) -> dict:
    """The document with each paragraph as [ordinal, number, kind, text], then its links if it
    has any. ``chapter`` and ``section`` are given where they change (tests/graph/excerpts.py)."""
    rows: list = []
    at: tuple = (None, None)
    for p in doc.paragraphs:
        if (p.chapter, p.section) != at:
            at = (p.chapter, p.section)
            rows.append(list(at))
        row = [p.ordinal, p.number, p.kind, p.text]
        if p.links:
            row.append([[ln.target, ln.text, ln.start, ln.end] for ln in p.links])
        rows.append(row)
    return {**doc.to_dict(paragraphs=False), "source": credit(doc.doc_id), "paragraphs": rows}


def main() -> None:
    docs = {d.doc_id: d for d in read_snapshot("data/snapshot/rbi").docs}
    out = [excerpt(docs[f"rbi:nt:{n}"], None) for n in AMENDMENTS]
    out += [excerpt(docs[i], numbers) for i, numbers in DIRECTIONS.items()]
    lines = ",\n".join(json.dumps(compact(d), ensure_ascii=False, sort_keys=True) for d in out)
    OUT.write_text(f"[\n{lines}\n]\n", encoding="utf-8")
    print(f"{OUT}: {len(out)} documents, {OUT.stat().st_size} bytes")


if __name__ == "__main__":
    main()
