"""A few invented rules on ferries, by hand, and models that say what a test wants them to.

``OLD`` was replaced by ``MD`` on 1 January 2024. ``AM`` gives rule 5 of ``MD`` other words from 1 June
2025. Rule 1 stands in ``OLD`` and ``MD`` in the same words, rule 3 of ``MD`` has a proviso behind it.
"""

from __future__ import annotations

import json
import re
from datetime import date

from inforce.eval.gold import Citation, GoldItem, make_id
from inforce.graph.edges import make_edge
from inforce.graph.status import Graph, StatusResult
from inforce.models import Chunk, Doc, Evidence, Paragraph
from inforce.pipeline.retrieve import Hit, Result
from inforce.pipeline.trace import Trace
from inforce.store import Snapshot


def doc(doc_id: str, title: str, issued: date, *texts: str) -> Doc:
    paras, at = [], 0
    for n, text in enumerate(texts, 1):
        number = re.match(r"\d+(?=\. )", text)
        paras.append(Paragraph(
            para_id=f"{doc_id}/{n:04d}", doc_id=doc_id, ordinal=n, number=number and number[0],
            chapter=None, section=None, kind="heading" if text[0] == "#" else "text",
            text=text.lstrip("# "), start=at, end=at + len(text.lstrip("# "))))
        at += len(text.lstrip("# ")) + 1
    return Doc(doc_id=doc_id, kind=doc_id.split(":")[1], rbi_id=int(doc_id.rsplit(":", 1)[1]),
               refs=[], title=title, issued=issued, effective=issued, version_date=issued,
               entity_types=[], listed_status="current", parent_ids=[], paragraphs=paras)


LISTS = "A ferry operator shall keep the passenger list of every sailing for at least eighteen months."
FEE = "2. The fee for a mooring permit shall be ₹500 for each boat and each year."
JACKETS = "3. The operator shall have the life jackets of a ferry inspected every six months."
PROVISO = "Provided that a ferry with fewer than twenty seats may have them inspected once a year."
TAXI = "4. A water taxi shall carry one life jacket for each passenger and two for the crew."
ANSWERED = "5. A complaint about a sailing shall be answered within fifteen days of the day it is made."
OLD_FEE = "2. The fee for a mooring permit shall be ₹300 for each boat and each year."
CREW = "3. A ferry with more than twenty passengers shall have a second crew member on every sailing."
CHANGED = "1. Paragraph 5 shall be substituted by the following, namely:"
SOONER = "5. A complaint about a sailing shall be answered within seven days of the day it is made."

MD = doc("rbi:md:10", "Ferry Directions, 2024", date(2024, 1, 1),
         f"1. {LISTS}", FEE, JACKETS, PROVISO, TAXI, ANSWERED)
OLD = doc("rbi:nt:5", "Ferry Circular, 2011", date(2011, 1, 1), f"1. {LISTS}", OLD_FEE, CREW)
AM = doc("rbi:nt:20", "Ferry (Amendment) Directions, 2025", date(2025, 6, 1), CHANGED, SOONER)


def edge(kind: str, src: str, dst: str, day: date, quote: str, audience: str | None = None,
         provenance: str = "explicit"):
    return make_edge(kind, src, dst, effective=day, observed=day, audience=audience, provenance=provenance,
                     evidence=Evidence(src.split("/")[0], quote), extractor="invented", verified=True)


EDGES = [edge("SUPERSEDES", "rbi:md:10", "rbi:nt:5", date(2024, 1, 1), "ferry"),
         edge("AMENDS", "rbi:nt:20/0001", "rbi:md:10/0006", date(2025, 6, 1), CHANGED)]
SNAP = Snapshot(docs=[MD, OLD, AM], edges=EDGES)
# The graph reads what a clause does only in amendments of Directions that it knows, so it is said here.
EFFECTS = {EDGES[1].edge_id: {"rbi:md:10/0006": "replaced"}}
GRAPH = Graph(SNAP, effects=EFFECTS)
NOW, THEN = date(2026, 6, 1), date(2015, 5, 3)


def passage(d: Doc, first: int, last: int | None = None) -> Chunk:
    """The passage with the paragraphs ``first`` to ``last`` of ``d``, counted from 1."""
    lines = d.paragraphs[first - 1 : last or first]
    start, end = lines[0].start, lines[-1].end
    return Chunk(chunk_id=f"{d.doc_id}#{first:04d}", doc_id=d.doc_id, n=first,
                 para_ids=[p.para_id for p in lines], text=d.text[start:end], start=start, end=end,
                 tokens=30, breadcrumb=d.title)


# one passage to a rule, and the proviso in one of its own
CHUNKS = {c.chunk_id: c for d in SNAP.docs for c in (passage(d, n + 1) for n in range(len(d.paragraphs)))}


def hit(chunk_id: str, status: str = "in_force") -> Hit:
    return Hit(chunk_id.split("#")[0], chunk_id, 1.0, StatusResult(status, None, [], [], [], []), None)


def result(*in_force: str, upcoming: tuple[str, ...] = (), out_of_scope: bool = False) -> Result:
    return Result(route="general", out_of_scope=out_of_scope, ref_matches=[], ranked=list(in_force),
                  ranked_upcoming=list(upcoming), in_force=[hit(i) for i in in_force],
                  upcoming=[hit(i, "not_yet_effective") for i in upcoming], superseded=[],
                  trace=Trace())


def claim(chunk_id: str, quote: str, text: str = "So it is.") -> dict:
    return {"text": text, "chunk_id": chunk_id, "quote": quote}


def reply(*claims: dict, refuse: bool = False) -> str:
    return json.dumps({"claims": list(claims), "refuse": refuse, "need_more": None})


REFUSE = reply(refuse=True)


class Model:
    """Gives its replies in turn, and keeps the prompts that it was sent."""

    def __init__(self, *replies: str) -> None:
        self.replies, self.prompts = list(replies), []

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.replies.pop(0)


def cited(para_id: str, quote: str | None = None) -> Citation:
    """The whole paragraph ``para_id``, or ``quote`` from it, as the gold set cites it."""
    text = quote or SNAP.para(para_id).text
    start = SNAP.para(para_id).text.index(text)
    return Citation(para_id.split("/")[0], text, para_id, start, start + len(text))


def question(text: str, kind: str, as_of: date, *needed: str, trap: str | None = None,
             group: str | None = None, split: str = "test") -> GoldItem:
    return GoldItem(id=make_id(text), question=text, type=kind, as_of=as_of, entity=None,
                    answer="Invented.", citations=[cited(p) for p in needed],
                    trap_source=cited(trap) if trap else None, split=split, provenance={},
                    group=group)
