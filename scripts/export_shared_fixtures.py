"""Write the shared in-force and search fixtures in tests/shared: graph_fixture.json,
status_cases.json, pipeline_cases.json and bm25_top10.json.

All are contracts: the Python code and any later port must pass every case. The last two are
made by export_pipeline_fixtures.py from tests/fixtures/snapshot; writing them runs the models,
and checking them does not (it replays the outputs they hold).

For the first two, the
graph is the one ``inforce graph build`` makes from the committed fixture pages and
listings (tests/graph/graph_fixtures.py); nothing is fetched and no date is read from the
clock. Each case's expected result is written out below. The script computes every
case from the JSON graph alone, as a port would, and stops without writing if any result
differs from its expected one.

    uv run python scripts/export_shared_fixtures.py          # write every file
    uv run python scripts/export_shared_fixtures.py --check  # exit 1 if one is stale
"""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13755&Mode=0

from __future__ import annotations

import dataclasses
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ("scripts", "tests", "tests/graph")]

import export_pipeline_fixtures as pipeline
from credits import credit
from graph_fixtures import (
    ALL,
    DL,
    LISTED_ON,
    SBR,
    build,
    carried_forward,
    constructed_edge,
    constructed_list_stub,
    fixture_lists,
    numbered,
    parse,
    rows_of,
)

from inforce.graph.amend_clauses import only_adds
from inforce.graph.changes import edge_effects
from inforce.graph.edges import edge_id
from inforce.graph.endnotes import page_dates
from inforce.graph.later import First
from inforce.graph.repeal_lists import ENDS_PART
from inforce.graph.status import Graph
from inforce.graph.stubs import wd_stub_id
from inforce.models import Doc, Edge, Evidence, Paragraph, Stub
from inforce.store import Snapshot

SHARED = ROOT / "tests" / "shared"
GRAPH_PATH = SHARED / "graph_fixture.json"
CASES_PATH = SHARED / "status_cases.json"

GRAPH_DESCRIPTION = (
    "The graph that 'inforce graph build' makes from the committed RBI fixture pages and "
    "listings (tests/fixtures/rbi), the input of every case in status_cases.json. 'docs' are "
    "the held documents without their text; 'para_ids' lists each document's paragraphs in "
    "order (a paragraph id is '<doc_id>/<ordinal:04d>'). 'stubs' are nodes for documents not "
    "held: withdrawn-list rows, linked pages and refs that resolve to nothing held. 'edges' "
    "are every extracted edge, verified against its evidence; 'src' is the acting or newer "
    "node and 'dst' the affected or older one. 'effects' says, by edge_id, what an AMENDS edge "
    "of a paragraph does to that paragraph and to each one that belongs to it, read from the "
    "texts (inforce/graph/changes.py): 'deleted', 'replaced' or 'amended' (changed in part, or "
    "not clearly said). 'only_adds' lists the AMENDS edges whose clause only adds text or rewords "
    "a heading (inforce/graph/amend_clauses.py), so that every paragraph held still holds. "
    "'added_later' gives, by paragraph, the date from which the page's "
    "endnotes, or a later document that the paragraph names, show its wording, and "
    "'last_endnote', by document, the latest change that its page shows "
    "(inforce/graph/endnotes.py). 'question_from' gives, by document, the day from which it is open "
    "whether it still applied, because only RBI's notice that withdrew thousands at once is known to "
    "have ended it (inforce/graph/late_end.py). 'begins' gives, by document, a first day that its page "
    "alone does not give: 'from' that day, or 'with' an event of which the day is not known, and 'by' "
    "the document that says it, if it is another one (inforce/graph/later.py). Dates are ISO "
    "YYYY-MM-DD. Lists are sorted by id."
)

CASES_DESCRIPTION = (
    "Shared contract for the in-force calculator: inforce/graph/status.py and any later port "
    "must pass every case. Load graph_fixture.json; add the case's 'extra_stubs' to its "
    "stubs, its 'extra_edges' to its edges (an extra edge replaces the edge with its "
    "edge_id) and its 'last_endnote', 'question_from' and 'begins', if it has them, to the graph's; then "
    "status_on(node, on, audience) must equal 'expected' without "
    "'successors' and 'amendments', successors(node, on) must equal 'expected.successors', and "
    "document_amendments(<the node's document>, on) must equal 'expected.amendments'. "
    "NODES: a held document's id names it, and it wins over a stub with the same id; a stub "
    "names a held document that is one of its aliases or carries one of its ref keys, else "
    "itself; an alias that is not also an id names what its stub names; 'rbi:ref:<key>' names a held document "
    "carrying that key. Any other id is an error. REF KEYS: a document's keys are "
    "canonical_ref of every ref that find_refs finds in each line of its 'refs' (both are "
    "specified in refs_cases.json); the first document by doc_id wins a key. A stub's keys "
    "are those of its 'ref' line, then <key> for its own id and each alias of the form "
    "'rbi:ref:<key>' when find_refs finds exactly that key in it. A line in which find_refs "
    "finds no ref (it needs a year, as in 'A.P. (DIR Series) Circular No. 31', a number that "
    "comes back every year) gives no key and joins nothing. "
    "TWO IDS OF ONE PAGE: if 'rbi:md:N' and 'rbi:nt:N' name two nodes and their titles agree, "
    "both ids stay, but every edge into either counts for both (an edge between the two for "
    "neither), and both start at the earliest start of the held ones, else of the stubs. Two "
    "nodes whose titles do not agree are not joined, and each keeps its own status. "
    "Titles agree if, with '(updated as on ...)' removed, lower-cased, and split into runs of "
    "4 or more letters a-z without the words master, direction, directions, reserve, bank and "
    "india, they share at least 60% of the shorter one's distinct words. "
    "QUALIFYING EDGES into a node are verified, not reviewed 'rejected', and, if provenance "
    "is 'inferred', reviewed 'confirmed'. A verified inferred edge reviewed neither "
    "'confirmed' nor 'rejected' goes into 'possible' only and never changes a status. "
    "REPEALS sets 'repealed', WITHDRAWN_BY 'withdrawn', SUPERSEDES and CONSOLIDATES "
    "'superseded', MAY_REPEAL and NEW_EDITION_OF 'unknown', RESCINDS_FOR 'repealed'. An edge with "
    "an audience counts only when the query's audience equals it; with audience null, one dated on or before 'on' adds the "
    "note '<verb> for <audience>' ('rescinded' for RESCINDS_FOR). AMENDS never changes a "
    "document's status. "
    "AN EDGE'S DATE is 'effective', or 'observed' when effective is null; such an edge adds "
    "the note '<kind> date not stated; on RBI's list by <observed>' when it decides or makes "
    "the status unknown (kind: withdrawal, supersession, consolidation, repeal, rescission, "
    "amendment). "
    "START: the day 'from' that 'begins' gives, else a document's effective date, else its issue "
    "date; a stub's date. An event 'with' which it begins changes nothing. If 'begins' gives no day, the start is "
    "unknown for a stub with no date and for one whose 'updated' is true (its date is an "
    "updated version's), unless its other id has a date no later than that. A node whose "
    "start is unknown has a first day shown: the earliest of the dates of its 'updated' "
    "stubs and of its stubs' 'listed_on', if any. "
    "STATUS: (1) 'not_yet_effective' if on is before the start. Else 'unknown' if "
    "'dates_differ' is true for the stub (or for its other id), with the note 'RBI's "
    "documents give this number two dates; it may be two circulars'. (2) Else the "
    "earliest qualifying edge dated on or before 'on' decides; on the same date REPEALS and "
    "RESCINDS_FOR outrank WITHDRAWN_BY, which outranks SUPERSEDES, CONSOLIDATES and AMENDS, "
    "then the lower edge_id wins. (3) Else 'unknown' if a qualifying edge with null "
    "effective has observed after 'on' and 'on' is not before the first July 1 after RBI last had the node in "
    "use: on the day of its issue (the earliest 'issued' of the held document's ids, else the start without "
    "'begins', else the first day shown), or, if that is later, on the day of issue of the last document that amends "
    "it by a qualifying AMENDS edge with no audience, into it or into a paragraph of it, and not from its own other id. An edge whose "
    "'extractor' is 'repeals_part' is no such one: it is a row of a repeal list, which may name what had ended "
    "before. If that July 1 is after the edge's observed, it is the day after the last such amendment, "
    "and any day will do if there is none, as if no day of issue is known. All this holds "
    "unless a qualifying REPEALS or SUPERSEDES edge into the "
    "node, whose evidence's 'matched_by' is 'title', 'notification number' or 'subject', has effective no "
    "later than that observed: RBI itself says when the node ended. Or 'unknown' if a MAY_REPEAL or NEW_EDITION_OF edge is dated on or "
    "before 'on' (they decide nothing in step 2, and add notes in this order: for a MAY_REPEAL "
    "edge 'a repeal is stated in part, with an exception or from a later date; read the passage', or, if its "
    "evidence's 'matched_by' is 'one of several', 'a repeal names a text that several documents "
    "hold, this one among them; it is not known if this one still applies'; for each "
    "NEW_EDITION_OF edge, by edge_id, 'a later edition exists: <source document>; RBI does not say "
    "when this one stopped applying'). (4) Else 'unknown' for a node known only from a citation "
    "(a stub whose source is link, ref or page and whose 'listed_on' is null, and its other "
    "id too if it has one), with the note 'known only from a citation; RBI's page or list "
    "entry for it is not held'. A REFERS_TO edge does not help it, and neither does a later "
    "end: here no status-setting edge in the query's scope has decided, and one dated after "
    "'on' says only when it ended. The one exception is a qualifying edge in scope whose "
    "'deemed_until' (absent when unset) is after 'on': the document that ends the node says "
    "it was in force until then. The node goes on to (5), and an 'in_force' result adds the "
    "note 'the document that ends it says it was in force until <the latest such date>'. "
    "(5) Else 'unknown' if the start is unknown and 'on' is before the first day shown, or "
    "there is none, with the note 'its start is not known' and, if there is one, '; first "
    "shown on <day>'. (6) Else 'in_force'. A paragraph takes its "
    "document's start and edges, plus the edges that target it; an AMENDS edge into it "
    "dated after the document's version_date counts from its date, and one dated on "
    "or before is ignored (the held wording has it). What it does is in 'effects': to each "
    "paragraph listed there, so also to sub-paragraphs it does not name (if the edge is not in "
    "'effects', 'amended' for its dst). 'deleted' and 'replaced' supersede the paragraph. "
    "'amended' supersedes nothing: if the result is 'in_force' and the edge is dated on or "
    "before 'on', it adds the note 'changed in part by <source document> from <date>; the rest "
    "may still hold', before the wording note; if its source ended on or before 'on' and nothing "
    "decided in step 2, the status is 'unknown', as for the next rule. Never call a paragraph "
    "superseded because an AMENDS edge points at it. So is one whose source document ENDED "
    "before the edge's date; a document ends on the 'since' of its status on the last day of "
    "all, if that is repealed, withdrawn or superseded. If in step 2 every edge dated on or "
    "before 'on' is an AMENDS edge whose source ended on or before 'on', the status is "
    "'unknown', 'since' null and 'by' all of them, with the note 'the amendment that ended it "
    "was withdrawn or replaced from <the latest such date>; what applies since is not known'. "
    "ENDNOTES: a paragraph that would be 'in_force' or 'unknown', and to which 'added_later' gives "
    "a date after 'on', is 'not_yet_effective', with 'since' null, 'by' empty and the note 'added "
    "or changed later: by the page's endnotes or a document it names, not in force before "
    "<that date>'. "
    "A LATE END: if the result is 'in_force', 'question_from' gives a day for the node's document, and "
    "'on' is not before it, add the note 'RBI withdrew it only from <the day on which the document "
    "ENDED, as above>, with thousands of others, and says that some of them had become obsolete before; "
    "it may not have applied any more on this date'. The status stays: RBI had not withdrawn it yet. "
    "THE WORDING NOTE: a held document was last updated on its version_date, or on the date that "
    "'last_endnote' gives it, if that is later. If that day is after its issue, 'on' is before it "
    "and the status is not 'not_yet_effective', add the note 'wording as updated on <that day>; "
    "we don't have the text that applied on <on>; it may differ'. Notes keep this order: "
    "audience notes, date notes, the endnote's, that of a late end, those of changes in part, the "
    "wording note. "
    "RESULT: 'since' is the deciding edge's date, the start for 'in_force' (null for a stub "
    "with no date), null for 'not_yet_effective' and 'unknown'. 'by' is the deciding edge, "
    "or for 'unknown' the undated edges after 'on' and the MAY_REPEAL and NEW_EDITION_OF edges, by "
    "edge_id. 'pending' is the qualifying edges that count for the query's audience and have "
    "effective after 'on', by date then edge_id, without the MAY_REPEAL edges of 'one of several' "
    "and the NEW_EDITION_OF edges. 'possible' is sorted by edge_id. Each note appears once. "
    "SUCCESSORS: the document ids (a paragraph src stands for its document), sorted and "
    "unique, of qualifying SUPERSEDES, CONSOLIDATES and REPEALS edges into the node (for a "
    "paragraph also the AMENDS edges that supersede it or change a part of it), with no audience, dated on or "
    "before 'on', whose source document is 'in_force' on 'on'. A node whose 'dates_differ' is "
    "true has none. "
    "AMENDMENTS warn that a document changes in paragraphs we could not identify: its "
    "qualifying AMENDS edges with no audience, dated after its version_date, whose source has "
    "not ended before that date, and whose quote does more than add text or reword a heading "
    "(the graph's 'only_adds' lists those that do no more; an extra edge never does), by date "
    "then edge_id. Of a stub no text is held, so each such edge into it warns, whatever its date, and 'names' is the "
    "paragraph that its quote names, if it does. 'why' is 'paragraphs' "
    "for these. Five more kinds are read from the texts and from RBI's list of amendments, and no "
    "case here has one: 'date' (the page does not plainly say when it takes effect), 'wording' (it "
    "took effect by the version_date, and the endnotes, which name other amendments, do not name "
    "it), 'annex' ('names' an annex that is not held), 'page' (RBI lists the amendment and its "
    "page is not held; 'effective' is the date in the list) and 'target' (this may be the document "
    "it amends, which is for a person to settle). 'edge_id' is null for the last two, and these "
    "come first. 'in_effect' is whether "
    "the date is on or before 'on'; 'ended' is when the source ended, if on or before 'on'. "
    "EXTRAS: an extra edge with extractor 'owner_review' is what an owner's review of a "
    "repeal clause produces, over a real quote and verified: its src is the clause "
    "paragraph and its quote the clause sentence. An edge's evidence may also carry "
    "'anchor', a paragraph the UI may point to (here the chapter the content now sits "
    "under); it is not part of the quote, no rule here reads it, and it is absent when "
    "unset. A case with 'constructed' true "
    "adds made-up stubs or edges (extractor 'constructed', evidence quote not RBI text) or "
    "changes a fixture edge, to test a rule that no fixture page shows; it is never "
    "displayed. Other extras are fixture edges in another review or verification state, or "
    "stubs from a build that did not hold a page."
)


# ------------------------------------------------------------------ the graph


def fixture_snapshot() -> Snapshot:
    snap, edges = build(*ALL)
    snap.edges = edges
    return snap


def begins_json(firsts: dict[str, First]) -> dict[str, dict[str, str]]:
    return {i: {k: v for k, v in (("from", x.day.isoformat() if x.day else None), ("with", x.event),
                                  ("by", x.said_in)) if v} for i, x in sorted(firsts.items())}


def graph_json(snap: Snapshot) -> dict[str, Any]:
    later, changed = page_dates({d.doc_id: d for d in snap.docs})
    docs = []
    for d in sorted(snap.docs, key=lambda d: d.doc_id):
        row = d.to_dict(paragraphs=False)
        row["para_ids"] = [p.para_id for p in d.paragraphs]
        docs.append(row)
    return {
        "description": GRAPH_DESCRIPTION,
        "docs": docs,
        "stubs": [s.to_dict() for s in sorted(snap.stubs, key=lambda s: s.doc_id)],
        "edges": [e.to_dict() for e in sorted(snap.edges, key=lambda e: e.edge_id)],
        "effects": effects_json(snap),
        "only_adds": sorted(e.edge_id for e in snap.edges
                            if e.type == "AMENDS" and only_adds(e.evidence.quote)),
        "added_later": {k: v.isoformat() for k, v in later.items()},
        "last_endnote": {k: v.isoformat() for k, v in changed.items()},
        "question_from": {k: v.isoformat() for k, v in Graph(snap).question_from.items()},
        "begins": begins_json(Graph(snap).firsts),
    }


def effects_json(snap: Snapshot) -> dict[str, dict[str, str]]:
    docs = {d.doc_id: d for d in snap.docs}
    held = {p.para_id for d in snap.docs for p in d.paragraphs}
    return {e.edge_id: edge_effects(docs, e, e.dst)
            for e in sorted(snap.edges, key=lambda e: e.edge_id)
            if e.type == "AMENDS" and e.dst in held}


def _paragraph(para_id: str, doc_id: str) -> Paragraph:
    # The calculator reads only which document a paragraph belongs to.
    ordinal = int(para_id.rsplit("/", 1)[1])
    return Paragraph(para_id=para_id, doc_id=doc_id, ordinal=ordinal, number=None,
                     chapter=None, section=None, kind="text", text="", start=0, end=0)


def graph_from_fixture(graph: dict[str, Any], case: dict[str, Any]) -> Graph:
    """The Graph of a case: graph_fixture.json plus the case's extra stubs, edges and dates."""
    docs = [
        Doc.from_dict({k: v for k, v in row.items() if k != "para_ids"},
                      paragraphs=[_paragraph(p, row["doc_id"]) for p in row["para_ids"]])
        for row in graph["docs"]
    ]
    stubs = [Stub.from_dict(s) for s in graph["stubs"] + case["extra_stubs"]]
    extra = [Edge.from_dict(e) for e in case["extra_edges"]]
    replaced = {e.edge_id for e in extra}
    edges = [Edge.from_dict(e) for e in graph["edges"] if e["edge_id"] not in replaced]
    g = Graph(Snapshot(docs=docs, stubs=stubs, edges=edges + extra), graph["effects"])
    g.added_later = {k: date.fromisoformat(v) for k, v in graph["added_later"].items()}
    last = graph["last_endnote"] | case.get("last_endnote", {})
    g.last_endnote = {k: date.fromisoformat(v) for k, v in last.items()}
    asked = graph["question_from"] | case.get("question_from", {})
    g.question_from = {k: date.fromisoformat(v) for k, v in asked.items()}
    g.firsts = {k: First(date.fromisoformat(v["from"]) if "from" in v else None, v.get("with"), v.get("by"))
                for k, v in (graph["begins"] | case.get("begins", {})).items()}
    return g


# ------------------------------------------------------------------ the cases


def _expected(status: str, since: date | None = None, by=(), pending=(), possible=(),
              notes=(), successors=(), amendments=()) -> dict[str, Any]:
    return {
        "status": status,
        "since": since.isoformat() if since else None,
        "by": list(by),
        "pending": list(pending),
        "possible": list(possible),
        "notes": list(notes),
        "successors": list(successors),
        "amendments": list(amendments),
    }


def _case(name: str, node: str, on: date, expected: dict[str, Any], audience: str | None = None,
          extra_edges=(), extra_stubs=(), constructed: bool = False,
          last_endnote: dict[str, str] | None = None,
          question_from: dict[str, str] | None = None,
          begins: dict[str, dict[str, str]] | None = None) -> dict[str, Any]:
    dates = {"last_endnote": last_endnote, "question_from": question_from, "begins": begins}
    return {k: v for k, v in dates.items() if v} | {
        "name": name,
        "node": node,
        "on": on.isoformat(),
        "audience": audience,
        "constructed": constructed,
        "extra_edges": [e.to_dict() for e in extra_edges],
        "extra_stubs": [s.to_dict() for s in extra_stubs],
        "expected": expected,
    }


def cases(snap: Snapshot) -> list[dict[str, Any]]:
    """Every case, with its expected result written out."""
    eid = edge_id
    para26 = numbered(parse("md12951"), "26").para_id
    notice = "rbi:nt:13170"
    in_part = next(p.para_id for p in parse("md12951").paragraphs if p.number == "1")
    psl = "rbi:ref:FIDD.CO.PLAN.BC.5/04.09.01/2020-21"
    second_amendment = "rbi:ref:FIDD.CO.PSD.BC.NO.08/04.09.001/2026-27"
    rra_row = next(r for r in rows_of(fixture_lists()) if r.source == "wd_rra" and not r.page_id)
    rra = wd_stub_id(rra_row.source, rra_row.date, rra_row.title, rra_row.ref)

    amend26 = eid("AMENDS", "rbi:nt:13755", para26, None)
    wd_dl = eid("WITHDRAWN_BY", notice, DL, None)
    wd_sbr = eid("WITHDRAWN_BY", notice, SBR, None)
    wd_at = eid("WITHDRAWN_BY", notice, "rbi:nt:12407", None)
    wd_rra = eid("WITHDRAWN_BY", "rbi:list:wd_rra", rra, None)
    sup_psl = eid("SUPERSEDES", "rbi:md:12799", psl, None)
    con = eid("CONSOLIDATES", "rbi:md:12799", second_amendment, None)
    rep = eid("REPEALS", "rbi:nt:13778", "rbi:md:12765", None)

    wd_dl_edge = next(e for e in snap.edges if e.edge_id == wd_dl)
    dl = {r: carried_forward(snap, r, "dl") for r in ("proposed", "confirmed", "rejected")}
    sbr = {r: carried_forward(snap, r, "sbr") for r in ("proposed", "confirmed")}
    stale_12951 = Stub(  # as a build that did not hold md12951 made it
        "rbi:md:12951", "link", None, "Reserve Bank of India (Non-Banking Financial Companies - "
        "Securitisation Transactions) Directions, 2025", None, None, 12951)
    under26 = f"{para26[:-4]}{int(para26[-4:]) + 1:04d}"  # a line of paragraph 26, not numbered
    amend26_edge = next(e for e in snap.edges if e.edge_id == amend26)

    # constructed inputs, for rules no fixture page shows
    gone_before = constructed_edge("WITHDRAWN_BY", notice, "rbi:nt:13755", date(2027, 2, 1))
    gone_after = constructed_edge("WITHDRAWN_BY", notice, "rbi:nt:13755", date(2027, 9, 1))
    unread = dataclasses.replace(
        constructed_edge("AMENDS", "rbi:nt:13755", "rbi:md:12938", date(2027, 4, 1)),
        evidence=Evidence("rbi:nt:13755", "constructed: Part D of the Chapter VI shall be deleted."))

    def warned(in_effect: bool, ended: str | None = None) -> dict[str, Any]:
        verb = "amended" if in_effect else "upcoming: to be amended"
        note = f"{verb} by rbi:nt:13755 from 2027-04-01; paragraphs not identified"
        if ended:
            note += (f"; rbi:nt:13755 was withdrawn or replaced from {ended}, and what applies "
                     "since is not known")
        return {"by": "rbi:nt:13755", "effective": "2027-04-01", "in_effect": in_effect,
                "edge_id": unread.edge_id, "ended": ended, "note": note, "why": "paragraphs",
                "names": None}

    part = constructed_edge("AMENDS", "rbi:nt:13755", in_part, date(2027, 4, 1))
    in_held_text = dataclasses.replace(amend26_edge, effective=date(2026, 7, 1))
    row_only = constructed_edge("REFERS_TO", "rbi:nt:13778", "rbi:md:1", None,
                                observed=date(2026, 12, 4))
    psl_gone = constructed_edge("WITHDRAWN_BY", notice, "rbi:md:12799", date(2026, 1, 1))
    may = constructed_edge("MAY_REPEAL", "rbi:nt:13778", "rbi:md:12938", date(2026, 12, 4))
    several = dataclasses.replace(
        constructed_edge("MAY_REPEAL", "rbi:nt:13170", "rbi:md:12938", date(2026, 12, 4)),
        evidence=Evidence(notice, "constructed; not RBI text", matched_by="one of several"))
    editions = [constructed_edge("NEW_EDITION_OF", src, "rbi:md:12938", date(2026, 12, 4))
                for src in ("rbi:md:12951", "rbi:nt:13778")]
    dated_end = dataclasses.replace(
        constructed_edge("SUPERSEDES", "rbi:nt:13778", "rbi:md:12938", date(2026, 12, 4)),
        evidence=Evidence("rbi:nt:13778", "constructed; not RBI text", matched_by="title"))
    by_number = constructed_edge("REPEALS", "rbi:nt:13778", "rbi:md:12938", date(2026, 12, 4))
    by_subject = dataclasses.replace(
        by_number, evidence=Evidence("rbi:nt:13778", "constructed; not RBI text", matched_by="subject"))
    row_after, row_before, row_early = (
        constructed_edge("WITHDRAWN_BY", "rbi:list:wd_dos", "rbi:md:12938", None, observed=seen)
        for seen in (date(2026, 12, 4), date(2026, 12, 3), date(2026, 6, 30)))
    number = Stub(
        doc_id="rbi:ref:DPSS.CO.OSD.NO.1381/06.08.001/2010-11", source="ref",
        ref="DPSS.CO.OSD.NO.1381/06.08.001/2010-11",
        title="DPSS.CO.OSD.NO.1381/06.08.001/2010-11", date=date(2010, 12, 20), department=None,
        page_id=None, dates_differ=True)
    unnumbered = Stub(
        doc_id="rbi:wd:7ee21e24606b", source="wd_rra", ref=None,
        title="Collection of Statistics on pre-paid instruments", date=date(2010, 12, 27),
        department="Department of Payment and Settlement Systems", page_id=None,
        aliases=[number.doc_id])
    cited = Stub(doc_id="rbi:md:1", source="link", ref=None, title="Frauds in NBFCs, 2016",
                 date=date(2016, 9, 29), department=None, page_id=1)
    twin = dataclasses.replace(cited, doc_id="rbi:nt:1", source="wd_dor")
    one_id_cited = constructed_edge("REPEALS", "rbi:nt:13778", cited.doc_id, date(2026, 12, 4))
    one_id = constructed_edge("REPEALS", "rbi:nt:13778", twin.doc_id, date(2026, 12, 4))
    earlier = dataclasses.replace(twin, date=date(2016, 9, 1))
    between = constructed_edge("SUPERSEDES", twin.doc_id, cited.doc_id, date(2018, 5, 2))
    other_page = dataclasses.replace(cited, title="Interest Rate on Deposits, 2016")
    deemed = dataclasses.replace(
        constructed_edge("REPEALS", "rbi:nt:13778", cited.doc_id, date(2026, 12, 4)),
        deemed_until=date(2026, 12, 1))
    undated = dataclasses.replace(cited, date=None, listed_on=LISTED_ON)
    row_cited = constructed_edge("WITHDRAWN_BY", "rbi:list:wd_dos", cited.doc_id, None, observed=LISTED_ON)
    row_twin = constructed_edge("WITHDRAWN_BY", "rbi:list:wd_dos", twin.doc_id, None, observed=LISTED_ON)
    updated = dataclasses.replace(twin, updated=True)
    rescinded = constructed_edge("RESCINDS_FOR", "rbi:nt:13778", "rbi:md:12938",
                                 date(2026, 12, 4), audience="nbfc")
    repealed_same_day = constructed_edge("REPEALS", "rbi:md:12957", DL, date(2025, 11, 28))
    same_number = constructed_list_stub("A.P. (DIR Series) Circular No. 31", date(2019, 8, 1),
                                        "An older circular with the same number")
    same_number_wd = constructed_edge("WITHDRAWN_BY", "rbi:list:wd_rra", same_number.doc_id,
                                      None, observed=LISTED_ON)
    changed = constructed_edge("AMENDS", same_number.doc_id, twin.doc_id, date(2019, 8, 1))
    changed_in_list = dataclasses.replace(changed, extractor=ENDS_PART, evidence=Evidence(
        same_number.doc_id, "constructed: Paragraph 4 of the Directions"))

    def by_number_only(in_effect: bool, names: str | None = None) -> dict[str, Any]:
        """The warning that ``changed`` gives. What it changes is not held."""
        what = f"it names {names}, and that text is not held" if names else "paragraphs not identified"
        return {"by": same_number.doc_id, "effective": "2019-08-01", "in_effect": in_effect, "edge_id": changed.edge_id,
                "ended": None, "why": "paragraphs", "names": names,
                "note": f"{'amended' if in_effect else 'upcoming: to be amended'} by {same_number.doc_id} from 2019-08-01; {what}"}

    changed_for_some = constructed_edge("AMENDS", same_number.doc_id, twin.doc_id, date(2019, 8, 1), audience="nbfc")
    for_some = dataclasses.replace(
        constructed_edge("REPEALS", "rbi:nt:13778", "rbi:md:12938", date(2026, 12, 3), audience="nbfc"),
        evidence=Evidence("rbi:nt:13778", "constructed; not RBI text", matched_by="subject"))
    by_ref = constructed_list_stub("DOR.STR.REC.272/21.04.177/2025-26", date(2025, 12, 1),
                                   "A row naming md12951 by ref", source="wd_dor")
    def wording(updated: str, on: str) -> str:
        return (f"wording as updated on {updated}; we don't have the text that applied on {on}; "
                "it may differ")

    sec_note = wording("2026-07-01", "2026-01-15")
    excepted = "a repeal is stated in part, with an exception or from a later date; read the passage"
    shared_text = ("a repeal names a text that several documents hold, this one among them; it is not "
                   "known if this one still applies")
    def late(day: str) -> str:
        return (f"RBI withdrew it only from {day}, with thousands of others, and says that some of them had "
                "become obsolete before; it may not have applied any more on this date")

    goes_later = constructed_edge("WITHDRAWN_BY", notice, "rbi:md:12951", date(2028, 1, 1))
    may_dl = constructed_edge("MAY_REPEAL", "rbi:nt:13778", DL, date(2025, 8, 1))
    follows = [f"a later edition exists: {e.src}; RBI does not say when this one stopped applying"
               for e in sorted(editions, key=lambda e: e.edge_id)]

    sec_start, dl_start = date(2025, 11, 28), date(2025, 5, 8)
    not_held = "known only from a citation; RBI's page or list entry for it is not held"
    listed = f"withdrawal date not stated; on RBI's list by {LISTED_ON.isoformat()}"
    d = date
    return [
        # amended, not yet effective: md12951 para 26 and amendment notice 13755
        _case("amended: para 26 before the amendment", para26, d(2026, 12, 21),
              _expected("in_force", sec_start, pending=[amend26])),
        _case("amended: para 26 the day before the amendment", para26, d(2027, 3, 31),
              _expected("in_force", sec_start, pending=[amend26])),
        _case("amended: para 26 superseded from the amendment's date", para26, d(2027, 4, 1),
              _expected("superseded", d(2027, 4, 1), by=[amend26],
                        successors=["rbi:nt:13755"])),
        _case("amended: a line under para 26 before the amendment", under26, d(2027, 3, 31),
              _expected("in_force", sec_start, pending=[amend26])),
        _case("amended: a line under para 26 goes with it", under26, d(2027, 4, 1),
              _expected("superseded", d(2027, 4, 1), by=[amend26],
                        successors=["rbi:nt:13755"])),
        _case("amended: the amendment before its effective date", "rbi:nt:13755",
              d(2026, 12, 21), _expected("not_yet_effective")),
        _case("amended: the amendment in force", "rbi:nt:13755", d(2027, 4, 1),
              _expected("in_force", d(2027, 4, 1))),
        _case("amended: the parent Direction keeps its status", "rbi:md:12951", d(2027, 4, 1),
              _expected("in_force", sec_start)),
        # mass withdrawal by notice 13170
        _case("withdrawn: Digital Lending the day before the notice", DL, d(2025, 11, 27),
              _expected("in_force", dl_start, pending=[wd_dl])),
        _case("withdrawn: Digital Lending by the notice", DL, d(2025, 11, 28),
              _expected("withdrawn", d(2025, 11, 28), by=[wd_dl])),
        _case("withdrawn: '@' row the day before its footnote date", "rbi:nt:12407",
              d(2025, 12, 31), _expected("in_force", d(2022, 11, 1), pending=[wd_at],
                                         notes=[late("2026-01-01")])),
        _case("withdrawn: '@' row from its footnote date", "rbi:nt:12407", d(2026, 1, 1),
              _expected("withdrawn", d(2026, 1, 1), by=[wd_at])),
        _case("withdrawn: an unverified edge decides nothing", DL, d(2026, 12, 21),
              _expected("in_force", dl_start),
              extra_edges=[dataclasses.replace(wd_dl_edge, verified=False)]),
        _case("withdrawn: a rejected edge decides nothing", DL, d(2026, 12, 21),
              _expected("in_force", dl_start),
              extra_edges=[dataclasses.replace(wd_dl_edge, review="rejected")]),
        # nothing but that notice ends it: from a day on it is open whether it still applied
        _case("late end: the day before the question opens", "rbi:nt:12407", d(2023, 6, 30),
              _expected("in_force", d(2022, 11, 1), pending=[wd_at])),
        _case("late end: from the day on which the question opens", "rbi:nt:12407", d(2023, 7, 1),
              _expected("in_force", d(2022, 11, 1), pending=[wd_at], notes=[late("2026-01-01")])),
        _case("late end: a paragraph has the note of its document, for a kind of firm too", para26,
              d(2026, 12, 21), _expected("in_force", sec_start, pending=[amend26, goes_later.edge_id],
                                         notes=[late("2028-01-01")]),
              audience="nbfc", extra_edges=[goes_later], constructed=True,
              question_from={"rbi:md:12951": "2026-12-21"}),
        _case("late end: no note once another question is open", DL, d(2025, 8, 1),
              _expected("unknown", by=[may_dl.edge_id], pending=[wd_dl], notes=[excepted]),
              extra_edges=[may_dl], constructed=True, question_from={DL: "2025-07-01"}),
        _case("late end: before the notes on a change in part and on the wording", in_part, d(2027, 4, 1),
              _expected("in_force", sec_start, pending=[goes_later.edge_id], notes=[
                  late("2028-01-01"),
                  "changed in part by rbi:nt:13755 from 2027-04-01; the rest may still hold",
                  wording("2027-06-01", "2027-04-01")], successors=["rbi:nt:13755"]),
              extra_edges=[part, goes_later], constructed=True,
              last_endnote={"rbi:md:12951": "2027-06-01"}, question_from={"rbi:md:12951": "2026-07-01"}),
        _case("late end: no note on the last day of all for a rule without such a day", "rbi:nt:13778",
              d.max, _expected("in_force", d(2026, 12, 4))),
        # withdrawn, content carried forward: inferred edges need confirmation
        _case("carried forward: Digital Lending, proposed, is only possible", DL,
              d(2026, 12, 21),
              _expected("withdrawn", d(2025, 11, 28), by=[wd_dl],
                        possible=[dl["proposed"].edge_id]),
              extra_edges=[dl["proposed"]]),
        _case("carried forward: Digital Lending, confirmed, names its successor", DL,
              d(2026, 12, 21),
              _expected("withdrawn", d(2025, 11, 28), by=[wd_dl],
                        successors=["rbi:md:12957"]),
              extra_edges=[dl["confirmed"]]),
        _case("carried forward: Digital Lending, rejected, is not shown", DL, d(2026, 12, 21),
              _expected("withdrawn", d(2025, 11, 28), by=[wd_dl]),
              extra_edges=[dl["rejected"]]),
        _case("carried forward: Scale Based Regulation, proposed, is only possible", SBR,
              d(2026, 12, 21),
              _expected("withdrawn", d(2025, 11, 28), by=[wd_sbr],
                        possible=[sbr["proposed"].edge_id]),
              extra_edges=[sbr["proposed"]]),
        _case("carried forward: Scale Based Regulation, confirmed, same day: the withdrawal "
              "outranks the supersession", SBR, d(2025, 11, 28),
              _expected("withdrawn", d(2025, 11, 28), by=[wd_sbr],
                        successors=["rbi:md:12965"]),
              extra_edges=[sbr["confirmed"]]),
        # explicit supersession: PSL 2020 by md12799
        _case("psl: the 2020 Directions the day before the 2025 ones", psl, d(2025, 3, 31),
              _expected("unknown", pending=[sup_psl], notes=[not_held])),
        _case("psl: the 2020 Directions superseded", psl, d(2025, 4, 1),
              _expected("superseded", d(2025, 4, 1), by=[sup_psl],
                        successors=["rbi:md:12799"])),
        _case("psl: the 2020 Directions named by their page id", "rbi:md:11959", d(2025, 4, 1),
              _expected("superseded", d(2025, 4, 1), by=[sup_psl],
                        successors=["rbi:md:12799"])),
        _case("psl: a consolidated amendment the day before its date", second_amendment,
              d(2026, 8, 6), _expected("not_yet_effective", pending=[con])),
        _case("psl: a consolidated amendment is superseded from its own date",
              second_amendment, d(2026, 8, 7),
              _expected("superseded", d(2026, 8, 7), by=[con], successors=["rbi:md:12799"])),
        # rule removed: notice 13778 repeals md12765
        _case("repealed: the day before the repeal", "rbi:md:12765", d(2026, 12, 3),
              _expected("unknown", pending=[rep], notes=[not_held])),
        _case("repealed: from the repeal", "rbi:md:12765", d(2026, 12, 4),
              _expected("repealed", d(2026, 12, 4), by=[rep], successors=["rbi:nt:13778"])),
        # dates and notes
        _case("dates: wording held is a later version", "rbi:md:12951", d(2026, 1, 15),
              _expected("in_force", sec_start, notes=[sec_note])),
        _case("endnote: the day before the paragraph's wording came", "rbi:md:12957/0009",
              d(2026, 3, 31), _expected("not_yet_effective", notes=[
                  "added or changed later: by the page's endnotes or a document it names, not in force before 2026-04-01"])),
        _case("endnote: from that day", "rbi:md:12957/0009", d(2026, 4, 1),
              _expected("in_force", sec_start, notes=[wording("2026-07-15", "2026-04-01")])),
        _case("endnote: the wording note runs to the last one", "rbi:md:12951", d(2026, 8, 31),
              _expected("in_force", sec_start, notes=[wording("2026-09-01", "2026-08-31")]),
              constructed=True, last_endnote={"rbi:md:12951": "2026-09-01"}),
        _case("dates: before its issue date", "rbi:md:12957", d(2025, 11, 27),
              _expected("not_yet_effective")),
        # a first day that was read, on its own page or in another document
        _case("first day: the eve of the one that another document gives", "rbi:nt:12407",
              d(2022, 11, 30), _expected("not_yet_effective", pending=[wd_at]), constructed=True,
              begins={"rbi:nt:12407": {"from": "2022-12-01", "by": "rbi:md:12957"}}),
        _case("first day: the one that another document gives", "rbi:nt:12407", d(2022, 12, 1),
              _expected("in_force", d(2022, 12, 1), pending=[wd_at]), constructed=True,
              begins={"rbi:nt:12407": {"from": "2022-12-01", "by": "rbi:md:12957"}}),
        _case("first day: before the issue, and the text is no other for it", "rbi:nt:13778",
              d(2026, 11, 20), _expected("in_force", d(2026, 11, 20)), constructed=True,
              begins={"rbi:nt:13778": {"from": "2026-11-20"}}),
        _case("first day: the eve of one before the issue", "rbi:nt:13778", d(2026, 11, 19),
              _expected("not_yet_effective"), constructed=True,
              begins={"rbi:nt:13778": {"from": "2026-11-20"}}),
        _case("first day: with an event of unknown day, it goes by the issue", "rbi:nt:13778",
              d(2026, 12, 4), _expected("in_force", d(2026, 12, 4)), constructed=True,
              begins={"rbi:nt:13778": {"with": "a notice that is not held"}}),
        # the row is of 24 December 2019
        _case("dates: undated withdrawal, before the first July after the issue", rra, d(2020, 6, 30),
              _expected("in_force", d(2019, 12, 24))),
        _case("dates: undated withdrawal, from the first July after the issue", rra, d(2020, 7, 1),
              _expected("unknown", by=[wd_rra], notes=[listed])),
        _case("dates: undated withdrawal, before the list was seen", rra, d(2026, 12, 21),
              _expected("unknown", by=[wd_rra], notes=[listed])),
        _case("dates: undated withdrawal, once the list was seen", rra, LISTED_ON,
              _expected("withdrawn", LISTED_ON, by=[wd_rra], notes=[listed])),
        # a held document wins over a stub with its id; refs join nodes
        _case("nodes: a held document wins over a stub with its id", "rbi:md:12951",
              d(2025, 11, 27), _expected("not_yet_effective"), extra_stubs=[stale_12951]),
        _case("nodes: a ref id names the held document that carries it",
              "rbi:ref:DOR.RRC.REC.302/33.01.010/2025-26", d(2025, 11, 28),
              _expected("in_force", d(2025, 11, 28))),
        _case("nodes: a list row carrying a held document's ref names that document",
              by_ref.doc_id, d(2026, 1, 15), _expected("in_force", sec_start, notes=[sec_note]),
              extra_stubs=[by_ref], constructed=True),
        _case("nodes: a ref line with no year joins nothing", "rbi:nt:13778", d(2026, 12, 21),
              _expected("in_force", d(2026, 12, 4)),
              extra_stubs=[same_number], extra_edges=[same_number_wd], constructed=True),
        # rules no fixture page shows
        _case("amended: an amendment already in the held wording is ignored", para26,
              d(2026, 12, 21), _expected("in_force", sec_start),
              extra_edges=[in_held_text], constructed=True),
        _case("amended: an amendment withdrawn before its date is ignored", para26, d(2027, 4, 1),
              _expected("in_force", sec_start), extra_edges=[gone_before], constructed=True),
        _case("amended: the day before the amendment is withdrawn", para26, d(2027, 8, 31),
              _expected("superseded", d(2027, 4, 1), by=[amend26],
                        successors=["rbi:nt:13755"]),
              extra_edges=[gone_after], constructed=True),
        _case("amended: an amendment withdrawn after its date leaves it unknown", para26,
              d(2027, 9, 1), _expected("unknown", by=[amend26], notes=[
                  ("the amendment that ended it was withdrawn or replaced from 2027-09-01; what "
                  "applies since is not known")]),
              extra_edges=[gone_after], constructed=True),
        _case("amended: a change in part before its date", in_part, d(2027, 3, 31),
              _expected("in_force", sec_start, pending=[part.edge_id]),
              extra_edges=[part], constructed=True),
        _case("amended: a change in part leaves the paragraph in force", in_part, d(2027, 4, 1),
              _expected("in_force", sec_start, notes=[
                  "changed in part by rbi:nt:13755 from 2027-04-01; the rest may still hold"],
                        successors=["rbi:nt:13755"]),
              extra_edges=[part], constructed=True),
        _case("amended: a change in part whose amendment was withdrawn is unknown", in_part,
              d(2027, 9, 1), _expected("unknown", by=[part.edge_id], notes=[
                  ("the amendment that ended it was withdrawn or replaced from 2027-09-01; what "
                   "applies since is not known")]),
              extra_edges=[part, gone_after], constructed=True),
        _case("amended: paragraphs not identified, upcoming the day before", "rbi:md:12938",
              d(2027, 3, 31), _expected("in_force", sec_start, amendments=[warned(False)]),
              extra_edges=[unread], constructed=True),
        _case("amended: paragraphs not identified, in effect", "rbi:md:12938", d(2027, 4, 1),
              _expected("in_force", sec_start, amendments=[warned(True)]),
              extra_edges=[unread], constructed=True),
        _case("amended: paragraphs not identified, and the amendment withdrawn since",
              "rbi:md:12938", d(2027, 9, 1),
              _expected("in_force", sec_start, amendments=[warned(True, "2027-09-01")]),
              extra_edges=[unread, gone_after], constructed=True),
        _case("psl: md12799 still replaces the 2020 Directions the day before it goes",
              psl, d(2025, 12, 31),
              _expected("superseded", d(2025, 4, 1), by=[sup_psl],
                        successors=["rbi:md:12799"]),
              extra_edges=[psl_gone], constructed=True),
        _case("psl: a successor no longer in force is not named", psl, d(2026, 1, 1),
              _expected("superseded", d(2025, 4, 1), by=[sup_psl]),
              extra_edges=[psl_gone], constructed=True),
        _case("rescinded: for the audience named", "rbi:md:12938", d(2026, 12, 21),
              _expected("repealed", d(2026, 12, 4), by=[rescinded.edge_id]),
              audience="nbfc", extra_edges=[rescinded], constructed=True),
        _case("rescinded: not for another audience", "rbi:md:12938", d(2026, 12, 21),
              _expected("in_force", sec_start), audience="bank",
              extra_edges=[rescinded], constructed=True),
        _case("rescinded: with no audience asked, a note", "rbi:md:12938", d(2026, 12, 21),
              _expected("in_force", sec_start, notes=["rescinded for nbfc"]),
              extra_edges=[rescinded], constructed=True),
        _case("rescinded: before the rescission, no note", "rbi:md:12938", d(2026, 12, 3),
              _expected("in_force", sec_start), extra_edges=[rescinded], constructed=True),
        _case("withdrawn: a same-day repeal outranks the withdrawal", DL, d(2025, 11, 28),
              _expected("repealed", d(2025, 11, 28), by=[repealed_same_day.edge_id],
                        successors=["rbi:md:12957"]),
              extra_edges=[repealed_same_day], constructed=True),
        # a repeal with an exception, a page known only from a citation, two ids of one page
        _case("unknown: a repeal with an exception", "rbi:md:12938", d(2026, 12, 21),
              _expected("unknown", by=[may.edge_id], notes=[
                  "a repeal is stated in part, with an exception or from a later date; read the passage"]),
              extra_edges=[may], constructed=True),
        _case("unknown: the day before a repeal with an exception", "rbi:md:12938",
              d(2026, 12, 3), _expected("in_force", sec_start, pending=[may.edge_id]),
              extra_edges=[may], constructed=True),
        _case("unknown: a repeal names a text that several documents hold", "rbi:md:12938",
              d(2026, 12, 4), _expected("unknown", by=[several.edge_id], notes=[shared_text]),
              extra_edges=[several], constructed=True),
        _case("unknown: such a repeal is not announced as one of this document", "rbi:md:12938",
              d(2026, 12, 3), _expected("in_force", sec_start),
              extra_edges=[several], constructed=True),
        _case("unknown: a repeal with an exception and one of several texts", "rbi:md:12938",
              d(2026, 12, 4), _expected("unknown", by=sorted([may.edge_id, several.edge_id]),
                                        notes=[excepted, shared_text]),
              extra_edges=[may, several], constructed=True),
        _case("unknown: from the day of a later edition", "rbi:md:12938", d(2026, 12, 4),
              _expected("unknown", by=[editions[1].edge_id], notes=[
                  "a later edition exists: rbi:nt:13778; RBI does not say when this one stopped applying"]),
              extra_edges=editions[1:], constructed=True),
        _case("unknown: the eve of a later edition, which is not announced", "rbi:md:12938",
              d(2026, 12, 3), _expected("in_force", sec_start),
              extra_edges=editions[1:], constructed=True),
        _case("unknown: two later editions, by link, after the other questions", "rbi:md:12938",
              d(2026, 12, 21), _expected(
                  "unknown", by=sorted(e.edge_id for e in (may, several, *editions)),
                  notes=[excepted, shared_text, *follows]),
              extra_edges=[*editions, may, several], constructed=True),
        _case("withdrawn: a dated end decides over a later edition", DL, d(2025, 11, 28),
              _expected("withdrawn", d(2025, 11, 28), by=[wd_dl]),
              extra_edges=[constructed_edge("NEW_EDITION_OF", "rbi:nt:13778", DL, d(2025, 11, 1))],
              constructed=True),
        # a row of a list without a day, and an end that RBI dates
        _case("dates: the end that RBI dates answers for a row seen later", "rbi:md:12938",
              d(2026, 12, 3), _expected("in_force", sec_start, pending=[dated_end.edge_id]),
              extra_edges=[dated_end, row_after], constructed=True),
        _case("dates: the end that RBI dates, on its day", "rbi:md:12938", d(2026, 12, 4),
              _expected("withdrawn", d(2026, 12, 4), by=[row_after.edge_id], notes=[
                  "withdrawal date not stated; on RBI's list by 2026-12-04"],
                  successors=["rbi:nt:13778"]),
              extra_edges=[dated_end, row_after], constructed=True),
        _case("dates: a row seen before the end that RBI dates shows an earlier one", "rbi:md:12938",
              d(2026, 12, 2), _expected(
                  "unknown", by=[row_before.edge_id], pending=[dated_end.edge_id],
                  notes=["withdrawal date not stated; on RBI's list by 2026-12-03"]),
              extra_edges=[dated_end, row_before], constructed=True),
        _case("dates: the end that was read from its subject answers for a row too", "rbi:md:12938",
              d(2026, 12, 3), _expected("in_force", sec_start, pending=[by_subject.edge_id]),
              extra_edges=[by_subject, row_after], constructed=True),
        _case("dates: a row seen before the first July after the issue", "rbi:md:12938", d(2026, 6, 29),
              _expected("unknown", by=[row_early.edge_id], notes=[
                  "withdrawal date not stated; on RBI's list by 2026-06-30"]),
              extra_edges=[row_early], constructed=True),
        _case("dates: a row of an update counts from the day of that", updated.doc_id, d(2017, 6, 30),
              _expected("in_force"), extra_stubs=[updated], extra_edges=[row_twin], constructed=True),
        _case("dates: a row of an update, from the first July after it", updated.doc_id, d(2017, 7, 1),
              _expected("unknown", by=[row_twin.edge_id], notes=[listed]),
              extra_stubs=[updated], extra_edges=[row_twin], constructed=True),
        # an amendment shows that RBI had its rule in use
        _case("dates: a row asks only after the last amendment, on the eve of the next July", twin.doc_id,
              d(2020, 6, 30), _expected("in_force", d(2016, 9, 29), amendments=[by_number_only(True)]),
              extra_stubs=[twin, same_number], extra_edges=[row_twin, changed], constructed=True),
        _case("dates: a row asks from the first July after the last amendment", twin.doc_id, d(2020, 7, 1),
              _expected("unknown", by=[row_twin.edge_id], notes=[listed], amendments=[by_number_only(True)]),
              extra_stubs=[twin, same_number], extra_edges=[row_twin, changed], constructed=True),
        _case("dates: a part that a repeal list ends is no such amendment", twin.doc_id, d(2017, 7, 1),
              _expected("unknown", by=[row_twin.edge_id], notes=[listed], amendments=[by_number_only(False, "paragraph 4")]),
              extra_stubs=[twin, same_number], extra_edges=[row_twin, changed_in_list], constructed=True),
        _case("dates: nor is one for some firms", twin.doc_id, d(2017, 7, 1),
              _expected("unknown", by=[row_twin.edge_id], notes=[listed]),
              extra_stubs=[twin, same_number], extra_edges=[row_twin, changed_for_some], constructed=True),
        _case("dates: a row seen before the July after the last amendment, on the day of that one", "rbi:md:12938",
              d(2026, 11, 23), _expected("in_force", sec_start, amendments=[warned(False)]),
              extra_edges=[row_after, unread], constructed=True),
        _case("dates: a row seen before the July after the last amendment, the day after that one", "rbi:md:12938",
              d(2026, 11, 24), _expected("unknown", by=[row_after.edge_id], amendments=[warned(False)], notes=[
                  "withdrawal date not stated; on RBI's list by 2026-12-04"]),
              extra_edges=[row_after, unread], constructed=True),
        # an end for some firms, of a rule on a list without a day
        _case("ended for some: for the others it is not known", "rbi:md:12938", d(2026, 12, 3),
              _expected("unknown", by=[row_after.edge_id], notes=[
                  "repealed for nbfc", "withdrawal date not stated; on RBI's list by 2026-12-04"]),
              extra_edges=[for_some, row_after], constructed=True),
        _case("ended for some: before the day no note says so", "rbi:md:12938", d(2026, 12, 2),
              _expected("unknown", by=[row_after.edge_id], notes=[
                  "withdrawal date not stated; on RBI's list by 2026-12-04"]),
              extra_edges=[for_some, row_after], constructed=True),
        _case("ended for some: for them it answers for the row", "rbi:md:12938", d(2026, 12, 2),
              _expected("in_force", sec_start, pending=[for_some.edge_id]), audience="nbfc",
              extra_edges=[for_some, row_after], constructed=True),
        _case("ended for some: for them from its day", "rbi:md:12938", d(2026, 12, 3),
              _expected("repealed", d(2026, 12, 3), by=[for_some.edge_id]), audience="nbfc",
              extra_edges=[for_some, row_after], constructed=True),
        _case("dates: a row of one with no known issue asks on every day", cited.doc_id, d(2016, 9, 29),
              _expected("unknown", by=[row_cited.edge_id], notes=[listed]),
              extra_stubs=[dataclasses.replace(cited, date=None)], extra_edges=[row_cited], constructed=True),
        _case("dates: an end by a circular's number does not answer for a row", "rbi:md:12938",
              d(2026, 12, 3), _expected(
                  "unknown", by=[row_after.edge_id], pending=[by_number.edge_id],
                  notes=["withdrawal date not stated; on RBI's list by 2026-12-04"]),
              extra_edges=[by_number, row_after], constructed=True),
        _case("unknown: known only from a citation", cited.doc_id, d(2026, 12, 21),
              _expected("unknown", notes=[not_held]),
              extra_stubs=[cited], constructed=True),
        _case("unknown: a citation reached only by a REFERS_TO edge", cited.doc_id,
              d(2026, 12, 21), _expected("unknown", notes=[not_held]),
              extra_stubs=[cited], extra_edges=[row_only], constructed=True),
        _case("unknown: a citation with a later repeal", cited.doc_id, d(2026, 12, 3),
              _expected("unknown", pending=[one_id_cited.edge_id], notes=[not_held]),
              extra_stubs=[cited], extra_edges=[one_id_cited], constructed=True),
        _case("cited, and deemed in force by the document that repeals it", cited.doc_id,
              d(2026, 11, 30),
              _expected("in_force", d(2016, 9, 29), pending=[deemed.edge_id], notes=[
                  "the document that ends it says it was in force until 2026-12-01"]),
              extra_stubs=[cited], extra_edges=[deemed], constructed=True),
        _case("cited, from the day the deeming sentence stops", cited.doc_id, d(2026, 12, 1),
              _expected("unknown", pending=[deemed.edge_id], notes=[not_held]),
              extra_stubs=[cited], extra_edges=[deemed], constructed=True),
        _case("start unknown: listed as current, before the listing was seen", cited.doc_id,
              d(2026, 12, 21), _expected("unknown", notes=[
                  f"its start is not known; first shown on {LISTED_ON.isoformat()}"]),
              extra_stubs=[undated], constructed=True),
        _case("start unknown: listed as current, once the listing was seen", cited.doc_id,
              LISTED_ON, _expected("in_force"), extra_stubs=[undated], constructed=True),
        _case("start unknown: a list row for an updated version, before its date",
              updated.doc_id, d(2016, 9, 28), _expected("unknown", notes=[
                  "its start is not known; first shown on 2016-09-29"]),
              extra_stubs=[updated], constructed=True),
        _case("start unknown: a list row for an updated version, from its date",
              updated.doc_id, d(2016, 9, 29), _expected("in_force"),
              extra_stubs=[updated], constructed=True),
        _case("unknown: one number, two dates", cited.doc_id, d(2026, 12, 4),
              _expected("unknown", notes=[
                  "RBI's documents give this number two dates; it may be two circulars"]),
              extra_stubs=[dataclasses.replace(cited, dates_differ=True)],
              extra_edges=[one_id_cited], constructed=True),
        # 1381 of 2010-11, as built: its number has a stub of its own, and the list row with one
        # of its two dates keeps the number as an alias
        *(_case(f"an id wins over another stub's alias: {node.source}", node.doc_id,
                d(2015, 1, 1), expected, extra_stubs=[number, unnumbered], constructed=True)
          for node, expected in (
              (number, _expected("unknown", notes=[
                  "RBI's documents give this number two dates; it may be two circulars"])),
              (unnumbered, _expected("in_force", d(2010, 12, 27))))),
        _case("two ids of one page: both use the earliest start", cited.doc_id, d(2016, 9, 1),
              _expected("in_force", d(2016, 9, 1)),
              extra_stubs=[cited, earlier], constructed=True),
        _case("two ids of one page: an edge between them does not count", cited.doc_id,
              d(2026, 12, 4), _expected("in_force", d(2016, 9, 29)),
              extra_stubs=[cited, twin], extra_edges=[between], constructed=True),
        _case("two ids of one number: unlike titles are not joined", other_page.doc_id,
              d(2026, 12, 4), _expected("unknown", notes=[not_held]),
              extra_stubs=[other_page, twin], extra_edges=[one_id], constructed=True),
        _case("cited, and listed by RBI as current", cited.doc_id, d(2026, 12, 21),
              _expected("in_force", d(2016, 9, 29)),
              extra_stubs=[dataclasses.replace(cited, listed_on=LISTED_ON)], constructed=True),
        *(_case(f"two ids of one page: {end}", end, d(2026, 12, 4),
                _expected("repealed", d(2026, 12, 4), by=[one_id.edge_id],
                          successors=["rbi:nt:13778"]),
                extra_stubs=[cited, twin], extra_edges=[one_id], constructed=True)
          for end in (cited.doc_id, twin.doc_id)),
    ]


# ------------------------------------------------------------------ output


def _quoted(edges: list[dict[str, Any]]) -> str:
    """The credit for the texts these edges quote, less those of made-up documents."""
    quoted = {e["evidence"]["doc_id"] for e in edges} - {"rbi:nt:1"}
    return credit(*sorted(i for i in quoted if not i.startswith("rbi:wd:")))


def _dump(obj: Any) -> bytes:
    return (json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def render(record: bool = False) -> dict[Path, bytes]:
    """Every file's bytes. Raises AssertionError if a case's result is not its expected one.
    ``record`` runs the search models again, instead of replaying what they gave."""
    snap = fixture_snapshot()
    graph = graph_json(snap)
    all_cases = sorted(cases(snap), key=lambda c: c["name"])
    names = [c["name"] for c in all_cases]
    if len(names) != len(set(names)):
        raise AssertionError("case names must be unique")
    for case in all_cases:
        g = graph_from_fixture(graph, case)
        on = date.fromisoformat(case["on"])
        got = g.status_on(case["node"], on, case["audience"]).to_dict()
        got["successors"] = g.successors(case["node"], on)
        got["amendments"] = [
            a.to_dict() for a in g.document_amendments(g.doc_of(case["node"]), on)]
        if got != case["expected"]:
            raise AssertionError(f"{case['name']}: got {got}, expected {case['expected']}")
    return {
        GRAPH_PATH: _dump({**graph, "source": _quoted(graph["edges"])}),
        CASES_PATH: _dump({
            "description": CASES_DESCRIPTION, "cases": all_cases,
            "source": _quoted([e for c in all_cases for e in c["extra_edges"]])}),
        **pipeline.render(record),
    }


def main(argv: list[str]) -> int:
    check = "--check" in argv
    stale = []
    for path, body in render(record=not check).items():
        if path.exists() and path.read_bytes() == body:
            continue
        stale.append(path.name)
        if not check:
            path.write_bytes(body)
    if stale:
        print(("stale: " if check else "wrote: ") + ", ".join(stale))
    return 1 if check and stale else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
