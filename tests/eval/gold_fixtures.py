"""A small set of invented harbour rules, and a sound draft on each, for the tests of the gold set."""

from __future__ import annotations

import re
from datetime import date

from inforce.graph.edges import edge_id
from inforce.graph.status import Graph
from inforce.models import Doc, Edge, Evidence, Paragraph
from inforce.store import Snapshot

TODAY = date(2026, 6, 1)
CONFIG = {"claude": {"model": "sonnet", "cli_version": "1"},
          "ollama": {"model": "one:3b", "digest": "d1", "batch_size": 1},
          "ollama_b": {"model": "two:4b", "digest": "d2", "batch_size": 1}}


def doc(doc_id: str, blocks: list, issued: date, title: str, updated: date | None = None) -> Doc:
    """A document; a block is its text, or a list of cells for a row of a table."""
    paras, at = [], 0
    for n, block in enumerate(blocks, 1):
        cells = block if isinstance(block, list) else []
        text = " | ".join(cells) if cells else block
        number = re.match(r"\(?(\d{1,3}|[a-z])\)?[.)] ", text)
        paras.append(Paragraph(
            para_id=f"{doc_id}/{n:04d}", doc_id=doc_id, ordinal=n,
            number=(number[0].strip(" .") if number and not cells else None), chapter="Chapter I",
            section=None, kind="table_row" if cells else "text", text=text, start=at,
            end=at + len(text), cells=cells))
        at += len(text) + 1
    return Doc(doc_id=doc_id, kind=doc_id.split(":")[1], rbi_id=int(doc_id.rsplit(":", 1)[1]),
               refs=[], title=title, issued=issued, effective=issued,
               version_date=updated or issued,
               entity_types=["nbfc"], listed_status="current", parent_ids=[], paragraphs=paras)


HARBOUR = doc("rbi:md:200", [
    "1. A ferry operator shall keep the passenger list of a sailing for at least eighteen months.",
    "2. The deposit for a mooring shall be as follows:",
    ["Length of the boat", "Deposit (₹)", "Notice (days)"],
    ["Up to 10 m", "2,000", "15"],
    ["Above 10 m and up to 15 m", "4,000", "30"],
    "3. A ferry shall have its life jackets inspected every six months.",
    "4. A water taxi shall have its life jackets inspected every three months.",
    "5. The fee for the renewal of a mooring permit shall be ₹500.",
    "6. Every ferry shall be insured as the Inland Vessels Insurance Act, 2003 requires.",
    "7. This sentence stands in two places.",
    "This sentence stands in two places.",
    "8. A boat owner shall keep the mooring tidy.",
], date(2024, 1, 1), "Harbour Directions, 2024 (Updated as on May 1, 2026)", date(2026, 5, 1))
OLD = doc("rbi:nt:100", [
    "7. The fee for the renewal of a mooring permit shall be Rs. 300.",
    "8. A ferry with more than twenty passengers shall have a second crew member.",
], date(2011, 1, 1), "Harbour Circular, 2011")
REPLACED = Edge(edge_id=edge_id("SUPERSEDES", "rbi:md:200", "rbi:nt:100", None), type="SUPERSEDES",
                src="rbi:md:200", dst="rbi:nt:100", effective=date(2024, 1, 1),
                observed=date(2024, 1, 1), audience=None, provenance="explicit",
                evidence=Evidence("rbi:md:200", "ferry"), extractor="test", verified=True,
                review="none")
SNAP = Snapshot(docs=[HARBOUR, OLD], edges=[REPLACED])
GRAPH = Graph(SNAP)

LIST = {
    "as_of": "2026-06-01",
    "single_fact": [{"rule": ["md:200/0001"], "who": "ferry operator / ferry company",
                     "about": "how long the passenger list of a sailing is kept"}],
    "table_lookup": [{"rule": ["md:200/0005"], "column": 1, "who": "boat",
                      "about": "the deposit for mooring a boat of this length"}],
    "multi_hop": [{"rule": ["md:200/0006", "md:200/0007"], "who": "ferry",
                   "about": "how often life jackets are inspected on a ferry and on a water taxi"}],
    "in_force_temporal": [{"rule": ["nt:100/0002"], "on": "2015-05-03", "who": "ferry",
                           "about": "above how many passengers a ferry needed a second crew member"}],
    "trap": [{"old": "nt:100/0001", "rule": ["md:200/0008"], "who": "mooring permit",
              "about": "the fee for renewing a mooring permit"}],
    "unanswerable": [{"near": "md:200/0009", "law": "Inland Vessels Insurance Act, 2003",
                      "about": "the highest fine for running a ferry without insurance"}],
}
# A sound draft for each: the question and the answer.
GOOD = {
    "single_fact": ("For how long must a ferry operator keep the passenger list of a sailing?",
                    "At least 18 months."),
    "table_lookup": ("What deposit is due for mooring a boat of over 10 m but at most 15 m?",
                     "₹4,000."),
    "multi_hop": ("How often are life jackets inspected on a ferry, and how often on a water taxi?",
                  "A ferry every six months, a water taxi every three months."),
    "in_force_temporal": ("Above how many passengers did a ferry need more crew on 3 May 2015?",
                          "More than 20 passengers."),
    "trap": ("What fee has to be paid to renew a mooring permit?", "₹500."),
    "unanswerable": ("What is the highest fine for running a ferry without insurance?", None),
}
