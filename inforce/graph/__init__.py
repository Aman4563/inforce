"""Graph v1: canonical refs, explicit and withdrawn edges, stubs, list evidence, verification,
and the in-force calculator (inforce.graph.status).

``inforce graph build`` reads the parsed snapshot and the held listing pages, and writes
``stubs.jsonl``, ``lists.jsonl`` and ``edges.jsonl`` (inforce.store.write_graph). It
regenerates only the edges the extractors own. An edge that is ``inferred`` or carries a
review (``review != "none"``) holds the owner's work, so a rebuild carries it over with its
review and provenance as they were; ``verified`` is recomputed, as for every edge.

What a carried edge derives from its evidence is refreshed (``refresh``): if the extractors
still make the edge (with its id, or of its type between the same nodes), it takes their
id, ends, ``effective``, ``observed``, ``evidence``, ``extractor`` and ``provenance``; an
inferred edge takes its source document's effective date, else its issue date. When an
end, the date or the evidence a review judged has changed, a confirmed edge goes back to
``proposed``, to be reviewed again; a rejected one stays rejected. The build report lists
every refreshed edge.
"""

from __future__ import annotations

import dataclasses
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from inforce.graph.amendments import (
    AMENDMENT_LIST,
    UNSETTLED_LIST,
    looks_like_one,
    not_held,
    notes_name,
)
from inforce.graph.clauses import in_effect
from inforce.graph.extract import extract
from inforce.graph.status import Graph, page_pairs
from inforce.graph.verify import Verifier
from inforce.ingest.rbi_listings import (
    ListingRow,
    md_list_snapshot,
    parse_amendments,
    withdrawn_snapshots,
)
from inforce.models import Edge, ListSnapshot

# Lock keys of the listing pages the graph reads. The lock keeps all three withdrawn lists
# as one page, rbi:list:wd; the graph's list nodes are rbi:list:wd_dor, _wd_rra and _wd_dos.
WITHDRAWN_KEY = "rbi:list:wd"
MD_LIST_KEY = "rbi:list:md"
AMENDMENT_LIST_KEY = "rbi:list:amend"


class MissingListings(ValueError):
    def __init__(self, keys: list[str]) -> None:
        super().__init__(f"listings not held in the lock and raw folder: {', '.join(keys)}")
        self.keys = keys


def load_amendment_list(lock) -> list[ListingRow]:
    """The rows of RBI's list of amendments, from the held raw page."""
    from inforce.ingest.fetch import HELD

    entry, path = lock.entries.get(AMENDMENT_LIST_KEY), lock.raw_path(AMENDMENT_LIST_KEY)
    if entry is None or entry.status not in HELD or not path.exists():
        raise MissingListings([AMENDMENT_LIST_KEY])
    return parse_amendments(path.read_bytes().decode("utf-8", errors="replace"))


def load_lists(lock) -> tuple[list[ListSnapshot], list[ListingRow]]:
    """The withdrawn lists and the Master Directions listing from the held raw pages, with
    ``fetched_on`` and ``first_seen`` from their lock entries, and their rows in order."""
    from inforce.ingest.fetch import HELD

    pages: dict[str, tuple[str, Any]] = {}
    missing = []
    for key in (WITHDRAWN_KEY, MD_LIST_KEY):
        entry = lock.entries.get(key)
        path = lock.raw_path(key)
        if entry is None or entry.status not in HELD or not path.exists():
            missing.append(key)
            continue
        pages[key] = (path.read_bytes().decode("utf-8", errors="replace"), entry)
    if missing:
        raise MissingListings(missing)

    def dated(snap: ListSnapshot, entry: Any) -> ListSnapshot:
        return dataclasses.replace(
            snap,
            fetched_on=date.fromisoformat(entry.fetched_on),
            first_seen=date.fromisoformat(entry.first_seen),
        )

    wd_html, wd_entry = pages[WITHDRAWN_KEY]
    md_html, md_entry = pages[MD_LIST_KEY]
    lists = [dated(s, wd_entry) for s in withdrawn_snapshots(wd_html).values()]
    lists.append(dated(md_list_snapshot(md_html), md_entry))
    return lists, [r for s in lists for r in s.rows]


@dataclass
class BuildResult:
    edges: list[Edge]
    report: dict[str, Any] = field(default_factory=dict)

    @property
    def failed(self) -> list[dict[str, Any]]:
        return self.report["failed"]


def carried_over(edges: list[Edge]) -> list[Edge]:
    """Edges a rebuild must keep as they are: inferred ones and any with a review."""
    return [e for e in edges if e.provenance == "inferred" or e.review != "none"]


_DERIVED = ("effective", "observed", "evidence", "extractor", "provenance", "deemed_until")
_JUDGED = ("src", "dst", "effective", "evidence")  # what a review looked at


def refresh(carried: list[Edge], fresh: list[Edge], snap) -> tuple[list[Edge], list[dict]]:
    """``carried`` with what they derive from their evidence brought up to date (see the
    module docstring), and a record of each edge that changed.

    A carried edge that is not inferred is matched to the fresh edge with its id, else to
    the fresh edge of its type between the same nodes (an end named by an alias, such as a
    page the build now knows by its ref stub, is the same node); it then takes that edge's
    id, ends and derived fields. A record holds the old ``edge_id``, ``replaced_by`` (the
    new id, or None), the changed ``fields``, and the review before and after.
    """
    v = Verifier(snap)

    def ends(e: Edge) -> tuple:
        return (e.type, v.node(e.src) or e.src, v.node(e.dst) or e.dst, e.audience)

    by_id = {e.edge_id: e for e in fresh}
    by_ends: dict[tuple, Edge] = {}
    for e in fresh:
        by_ends.setdefault(ends(e), e)
    taken = {e.edge_id for e in carried}
    out, changed = [], []
    for e in carried:
        new = e
        if e.provenance == "inferred":
            doc = v.docs.get(v.doc_of(e.src))
            if doc is not None and e.effective != (doc.effective or doc.issued):
                new = dataclasses.replace(e, effective=doc.effective or doc.issued)
        else:
            f = by_id.get(e.edge_id) or by_ends.get(ends(e))
            if f is not None and (f.edge_id == e.edge_id or f.edge_id not in taken):
                new = dataclasses.replace(e, edge_id=f.edge_id, src=f.src, dst=f.dst,
                                          **{k: getattr(f, k) for k in _DERIVED})
                taken.add(f.edge_id)
        fields = [k for k in ("src", "dst", *_DERIVED) if getattr(new, k) != getattr(e, k)]
        if fields:
            if e.review == "confirmed" and any(k in _JUDGED for k in fields):
                new = dataclasses.replace(new, review="proposed")
            changed.append({
                "edge_id": e.edge_id,
                "replaced_by": new.edge_id if new.edge_id != e.edge_id else None,
                "fields": fields, "review_before": e.review, "review_after": new.review,
            })
        out.append(new)
    return out, changed


_PAST_CHANGE = re.compile(
    r"\s*\d{1,3}\s*(?=[A-Za-z])(?:Repealed|.*?(?:nsert|ubstitut|elete|mitt|dded|mended|odified"
    r"|eplaced|ntroduced|enumber)).{0,40}?(?:\bvide\b|\bconsequent\b|\beffect\b|w\.e\.f)",
    re.DOTALL)
_ORDINAL = re.compile(r"\b(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|"
                      r"amendments?|updated as on.*)\b", re.IGNORECASE)


def _said_elsewhere(docs, listed: list[ListingRow] | None, known: set[str],
                    pairs: set[tuple[str, str]]) -> tuple[list[str], list[dict[str, str]]]:
    """The amendments that RBI names in two other places and nothing accounts for, and those it
    lists for documents we do not hold.

    The places are the endnotes of held Directions on their past changes, and RBI's own list of
    amendments. Both are read here with other patterns than the extractor's, so a page or a note
    it does not recognise shows."""
    missing = []
    for d in docs:
        for p in d.paragraphs[len(d.paragraphs) // 2 :]:
            if p.number is None and p.kind != "heading" and _PAST_CHANGE.match(p.text):
                missing += [f"{ln.target} (endnote of {d.doc_id})" for ln in p.links
                            if re.fullmatch(r"rbi:(?:nt|md):\d+", ln.target)
                            and (ln.target, d.doc_id) not in pairs]

    def words(title: str) -> str:
        return re.sub(r"[^a-z0-9]", "", _ORDINAL.sub("", title.lower()))

    held = {d.doc_id for d in docs}
    looks = {d.doc_id for d in docs if looks_like_one(d)}  # reported as such by the caller
    titles = {words(d.title) for d in docs if "amendment" not in d.title.lower()}
    others = []
    for r in listed or ():
        node = f"rbi:{r.page_kind}:{r.page_id}"
        same = re.sub(r"20\d\d$", "", words(r.title))  # an amendment has the year it was issued
        if node in known or node in looks:
            continue
        if node in held or any(re.sub(r"20\d\d$", "", t) == same for t in titles):
            missing.append(f"{node} (RBI's list of amendments)")
        else:
            others.append({"doc_id": node, "title": r.title, "date": r.date.isoformat()})
    return sorted(set(missing)), others


def amendment_report(amendments: list[dict], docs, edges: list[Edge],
                     unresolved: list[dict[str, str]], listed: list[ListingRow] | None = None,
                     endnotes: list[dict[str, str | None]] | None = None,
                     absent: list[tuple[str, str, str, date]] | None = None) -> dict[str, Any]:
    """The amendments by how far they are linked, by name, and those nothing accounts for.

    ``unaccounted`` does not go by what the extractor reports. It looks for documents that seem
    to be amendments (``looks_like_one``), and lists each with neither an AMENDS edge nor an
    entry in ``unresolved``: a wording not known yet, which must not go unnoticed. It also lists
    what RBI names elsewhere and we have neither linked nor logged (``_said_elsewhere``), with
    ``listed``, the rows of its list of amendments; ``list_read`` says if there was one."""
    linked = [a for a in amendments if a["targets"] and not a["unresolved"]]
    partly = [a for a in amendments if a["targets"] and a["unresolved"]]
    none = [a for a in amendments if not a["targets"]]
    rules: dict[str, list[str]] = {}
    for a in amendments:
        for t in a["targets"]:
            ids = rules.setdefault(t["rule"], [])
            if a["doc_id"] not in ids:
                ids.append(a["doc_id"])
    known = {e.src for e in edges if e.type == "AMENDS"}
    # an endnote elsewhere that names a page does not say that the page itself was read
    known |= {u["doc_id"] for u in unresolved
              if u["kind"].startswith("amends") and u["kind"] != "amends_note"}
    known |= {a["doc_id"] for a in amendments if a.get("decided") == []}
    pairs = {(e.src, e.dst.split("/")[0]) for e in edges if e.type == "AMENDS"}
    pairs |= {(u["doc_id"], u["para_id"].rsplit("/", 1)[0]) for u in unresolved
              if u["kind"] == "amends_note"}
    known |= {node for node, _, _, _ in absent or ()}
    held = {d.doc_id for d in docs}
    noted = {u["doc_id"] for u in unresolved if u["kind"] == "amends_note"} - held
    elsewhere, others = _said_elsewhere(docs, listed, known | noted, pairs)
    return {
        "found": len(amendments),
        "linked": [a["doc_id"] for a in linked],
        "by_rule": dict(sorted(rules.items())),
        "partly_resolved": [{"doc_id": a["doc_id"], "title": a["title"],
                             "targets": [t["target"] for t in a["targets"]],
                             "unresolved": a["unresolved"]} for a in partly],
        "unresolved": [{"doc_id": a["doc_id"], "title": a["title"],
                        "unresolved": a["unresolved"]} for a in none if a["unresolved"]],
        "paragraphs_not_identified": [
            {"doc_id": a["doc_id"], "target": t["target"], "effective": t["effective"],
             "clauses": t["not_identified"]}
            for a in amendments for t in a["targets"]
            if t["not_identified"] and not t["in_held_wording"]],
        "dates_assumed": [{"doc_id": a["doc_id"], **x}
                          for a in amendments for x in a.get("dates_assumed", ())],
        "named_in_endnotes": endnotes or [],
        "listed_not_held": [{"doc_id": node, "target": target, "title": title,
                             "date": day.isoformat()} for node, target, title, day in absent or ()],
        "listed_for_others": others,
        "list_read": listed is not None,
        "unaccounted": sorted(d.doc_id for d in docs if d.doc_id not in known
                              and looks_like_one(d)) + elsewhere,
        "all": amendments,
    }


def _unsettled(amendments: list[dict], docs) -> list[tuple[str, str, date]]:
    """The held documents that an amendment we could not link may amend, each with the amendment
    and its date. Left out: one that an endnote of the document names, for it is in the wording."""
    out = set()
    for a in amendments:
        for u in a["unresolved"]:
            out |= {(a["doc_id"], x, in_effect(docs[a["doc_id"]])) for x in u["suggested"]
                    if x in docs and not notes_name(docs[x], a["doc_id"])}
    return sorted(out)


def build_graph(snap, rows: list[ListingRow], previous: list[Edge],
                decided: dict[str, list[str]] | None = None,
                listed: list[ListingRow] | None = None) -> BuildResult:
    """Extract and verify the graph of ``snap`` (whose ``lists`` hold the parsed lists),
    carry over ``previous`` reviewed and inferred edges, and report.

    Sets ``snap.stubs`` and ``snap.lists``; the caller writes them with the edges. Every
    edge's ``verified`` is recomputed, after carried edges are refreshed (``refresh``; listed
    in ``refreshed``). An edge fails if it is not inferred, not rejected by a review, and
    does not verify; a failed edge says whether it was carried over. An inferred edge that
    does not verify fails nothing, but it stops counting, so unless it is rejected it is
    listed in ``inferred_unverified`` with its review and the reasons. Carried edges whose
    src or dst no longer resolves are listed in ``carried_unresolved``. ``page_pairs`` lists
    the pages known by an ``rbi:md:`` and an ``rbi:nt:`` id, with any date they differ on.
    ``amendments`` is ``amendment_report``; the caller stops if anything is ``unaccounted``.
    ``decided`` is a person's reading of some amendments (inforce.graph.amendment_list), and
    ``listed`` the rows of RBI's list of amendments, which only that check reads.
    """
    snap.stubs = []
    result = extract(snap, rows, decided)
    absent = not_held({d.doc_id: d for d in snap.docs}, (
        (f"rbi:{r.page_kind}:{r.page_id}", r.title, r.date) for r in listed or ()))
    snap.lists = [x for x in snap.lists if x.list_id not in (AMENDMENT_LIST, UNSETTLED_LIST)]
    unsettled = _unsettled(result.amendments, {d.doc_id: d for d in snap.docs})
    if unsettled:
        snap.lists = sorted([*snap.lists, ListSnapshot(
            UNSETTLED_LIST, None, rows=[], stub_ids=[a for a, _, _ in unsettled],
            row_titles=[t for _, t, _ in unsettled], row_dates=[d for _, _, d in unsettled])],
            key=lambda x: x.list_id)
    if absent:  # the rows that warn (inforce.graph.status); the others name documents not held
        rows_kept = dict.fromkeys((node, title, day) for node, _, title, day in absent)
        snap.lists = sorted([*snap.lists, ListSnapshot(
            AMENDMENT_LIST, None, rows=[], row_titles=[t for _, t, _ in rows_kept],
            stub_ids=[n for n, _, _ in rows_kept], row_dates=[d for _, _, d in rows_kept])],
            key=lambda x: x.list_id)
    carried, refreshed = refresh(carried_over(previous), result.edges, snap)
    keep = {e.edge_id for e in carried}
    verifier = Verifier(snap)
    checks = {}
    edges = []
    for e in sorted([e for e in result.edges if e.edge_id not in keep] + carried,
                    key=lambda e: e.edge_id):
        checks[e.edge_id] = verifier.verify(e)
        edges.append(dataclasses.replace(e, verified=checks[e.edge_id].ok))
    stubs = {s.doc_id: s for s in snap.stubs}
    failed, stub_dst, lost, unbacked = [], [], [], []
    for e in edges:
        if e.edge_id in keep:
            # stubs are rebuilt from scratch, so an end a carried edge named may be gone
            missing = [end for end, node in (("src", e.src), ("dst", e.dst))
                       if verifier.node(node) is None]
            if missing:
                lost.append({"edge_id": e.edge_id, "type": e.type, "src": e.src,
                             "dst": e.dst, "missing": missing})
        if e.provenance != "inferred" and e.review != "rejected" and not e.verified:
            failed.append(
                {"edge_id": e.edge_id, "type": e.type, "src": e.src, "dst": e.dst,
                 "carried": e.edge_id in keep, "reasons": checks[e.edge_id].reasons}
            )
        if e.provenance == "inferred" and e.review != "rejected" and not e.verified:
            unbacked.append(
                {"edge_id": e.edge_id, "src": e.src, "dst": e.dst, "review": e.review,
                 "reasons": checks[e.edge_id].reasons}
            )
        dst = verifier.node(e.dst)
        if dst in stubs and stubs[dst].source in ("link", "ref"):
            stub_dst.append(
                {"edge_id": e.edge_id, "type": e.type, "src": e.src, "dst": dst,
                 "stub_source": stubs[dst].source}
            )
    report = {
        "edges": len(edges),
        "by_type": dict(sorted(Counter(e.type for e in edges).items())),
        "by_provenance": dict(sorted(Counter(e.provenance for e in edges).items())),
        "stub_dst_edges": stub_dst,
        "notice_13170": result.notice,
        "failed": failed,
        "unresolved": result.unresolved,
        "amendments": amendment_report(result.amendments, snap.docs, edges, result.unresolved,
                                       listed, result.endnotes, absent),
        "carried": len(carried),
        "carried_unresolved": lost,
        "inferred_unverified": unbacked,
        "refreshed": refreshed,
        "stubs": {
            "total": len(snap.stubs),
            "by_source": dict(sorted(Counter(s.source for s in snap.stubs).items())),
            "merged_rows": result.merged_rows,
            "page_state": dict(sorted(Counter(s.page_state for s in snap.stubs
                                              if s.page_state).items())),
        },
        "unread": [u.to_dict() for u in snap.unread],
        "page_pairs": page_pairs(Graph(dataclasses.replace(snap, edges=edges))),
        "duplicate_edges": result.duplicate_edges,
        "conflicts": result.conflicts,
        "written": False,
    }
    return BuildResult(edges, report)
