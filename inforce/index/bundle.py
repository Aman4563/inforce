"""The data files the web app loads: what we worked out about RBI's rules, and no RBI text.

``build_bundle`` writes ``manifest.json`` and the files it lists. Each is named
``<stem>.<first 12 hex of its sha256>.<ext>``, so a changed file has a new name.

| File | What it holds |
|---|---|
| ``chunks.json`` | of each passage: its id, document, and first and last paragraph |
| ``docs.json`` | of each held document: title, references, dates, kinds of firm, address, search words |
| ``stubs.json`` | the same, less the title, of documents we know of and do not hold |
| ``refs.json`` | canonical reference to the ids of documents and stubs |
| ``graph.json`` | paragraph numbers, links between rules, and what amendments change |
| ``timeline.json`` | how many of all known documents held on each day (inforce.index.timeline) |
| ``quotes.json`` | the few sentences quoted from RBI (inforce.index.bundle_check) |
| ``dense.bin`` | one vector for each passage (inforce.index.dense) |
| ``eval.json`` | the figures of an evaluation, if given: named numbers only |

``web/src/shared/bundle-schema.json`` describes every field. **No passage, breadcrumb, heading or
evidence quote is in any file.** The build stops if one has 8 words in a row from a held page
(``bundle_check.check_words``), or if the quotes break their limits.

**No file may say which words a passage has**, not even as counts: passages have been rebuilt from
the counts of the local keyword index (docs/decisions/0005-web-files.md, which also says what is
known of the vectors). So ``FILES`` is the whole list of what may be written. The search words of a
document are 5 to 15 entries of our own on its subjects, and name no passage (inforce.index.search_words).

**The graph must be that of these pages, this code and these listings.** An old one lacks links,
and shows rules as in force that are not. The build stops unless the stamp of the snapshot fits
(inforce.graph.stamp), every link in it verifies again (inforce.graph.verify), and no link was made
up for a test.

**Without the text** some things have to be worked out here, because the code that does so reads
the page: ``wording_date``, which paragraphs are rules, what each amendment does to a paragraph,
the warnings for a whole document, which passage states an amendment, and which two ids are one
page. So do when a rule begins if its page alone does not say it, whom it binds only later, whether a
firm may choose an earlier day, and how long after its issue a rule may begin whose page is not held
(inforce.graph.later); on which days RBI changed a text without a link that says how
(inforce.graph.updates); from which day it is open whether a document still applied
(inforce.graph.late_end); and where to look for what took the place of a rule (inforce.graph.signpost).
The last two need titles that no file holds. A document has ``begins``, ``later``, ``early``, ``updates``
or ``question_from`` only if there is something to say. All else (a status on a date, what replaced a rule) the app works out for itself,
as inforce.graph.status does.
``read_bundle`` gives back an index and a graph that ``retrieve`` takes with ``web_retrieval_config``;
the tests hold its results to those of the local index.

**Ids** are canonical: a stub that names a held document is replaced by it. A stub is left out if
the app has no way to reach it: no reference with a year names it, and nothing but a withdrawn list
or notice mentions it. ``counts.stubs_left_out`` says how many.

**Packing.** The ``.bin`` files are gzip, whatever the host does, and the app unpacks them
(``DecompressionStream("gzip")``). The manifest has the size and sha256 of the file as it is served,
and unpacked (``raw_``). ``index_hash`` is of all the manifest says but the packing: another version
of zlib may pack the same data into other bytes (``index_hash`` below). A reader that knows which
one it wants, as the app must, can tell a whole bundle from any other. ``read_files`` refuses files
that do not fit their manifest, and a manifest that does not fit its own hash.

There is no clock time and no commit id in any file.
"""

from __future__ import annotations

import gzip
import json
import shutil
import tempfile
import zlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict
from datetime import date
from functools import cache
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from inforce import models_lock
from inforce.graph import stamp
from inforce.graph.amend_clauses import leading_number
from inforce.graph.changes import ParagraphChange, is_rule
from inforce.graph.cover import encloses
from inforce.graph.later import Early, First, Later, Wait
from inforce.graph.signpost import SUPERVISION_LIST, signpost
from inforce.graph.status import DocumentAmendment, Graph, is_possible, qualifies
from inforce.graph.updates import updates
from inforce.graph.verify import Verifier
from inforce.index.build import IndexBundle
from inforce.index.bundle_check import (
    BundleError,
    Quote,
    check_evaluation,
    check_quotes,
    check_words,
    sha256,
)
from inforce.index.dense import MAX_TOKENS, Embedder, dense_bytes, read_dense
from inforce.index.search_words import check_search_words
from inforce.index.timeline import timeline
from inforce.ingest.scope import MD_URL, NT_URL
from inforce.models import Chunk, Doc, Edge, Evidence, Paragraph, Stub
from inforce.pipeline.retrieve import web_retrieval_config
from inforce.store import Snapshot

if TYPE_CHECKING:
    from inforce.config import Sources

# 1 had the keyword counts, 2 no dates from the endnotes, 3 no numbers over the years, 4 did not say
# from when it is open if a rule still applied, 5 not that one known by number may have begun later,
# and 6 neither where to look for what took the place of a rule, nor which subjects a rule has, nor by
# which other number RBI's lists have it, nor that the text a page gives isn't on it, nor that a rule ended
# at most in part, or was taken in only in part
SCHEMA = 7
CAP_BYTES = 6_000_000  # of all files, as a browser downloads them
MANIFEST = "manifest.json"
RAW_DIR = Path("data/raw")  # where the commands look for the raw pages, unless told
# every file there may be, but eval.json: the kind of each by its stem
FILES = {"chunks": "json", "docs": "json", "stubs": "json", "refs": "json", "graph": "json",
         "timeline": "json", "quotes": "json", "dense": "bin"}
MADE_UP = frozenset({"constructed", "owner_review"})  # extractors of links in tests
_URL = {"md": MD_URL, "nt": NT_URL}


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d is not None else None


def _json(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _gzip(data: bytes) -> bytes:
    return gzip.compress(data, 9, mtime=0)


# ------------------------------------------------------------------ writing


def _ordinal(para_id: str) -> int:
    return int(para_id.rsplit("/", 1)[1])


def _number(p: Paragraph) -> str | None:
    """The paragraph's number, also that of new wording which an amendment quotes: '"98. A firm'."""
    return leading_number(p) if p.kind == "text" and p.text.startswith('"') else p.number


def _chunk_row(c: Chunk) -> dict[str, Any]:
    first, last = _ordinal(c.para_ids[0]), _ordinal(c.para_ids[-1])
    if [_ordinal(p) for p in c.para_ids] != list(range(first, last + 1)):
        raise BundleError(f"{c.chunk_id}: its paragraphs do not follow each other")
    return {"id": c.chunk_id, "doc": c.doc_id, "first": first, "last": last}


def _said(**fields: str | None) -> dict[str, str]:
    """The ``fields`` that say something. ``from_`` is ``from``."""
    return {k.rstrip("_"): v for k, v in fields.items() if v is not None}


def _beginning(doc_id: str, graph: Graph) -> dict[str, Any]:
    """What was read of when ``doc_id`` begins, as a whole, and for whom or in what part later, or by
    whose choice earlier."""
    first, later, early = graph.firsts.get(doc_id), graph.later.get(doc_id), graph.early.get(doc_id)
    row: dict[str, Any] = {}
    if first is not None:
        row["begins"] = _said(from_=_iso(first.day), with_=first.event, by=first.said_in)
    if later:
        row["later"] = [_said(group=x.group, part=x.part, from_=_iso(x.day), by=x.said_in) for x in later]
    if early is not None:
        row["early"] = _said(along=early.along)
    return row


def _doc_row(d: Doc, graph: Graph, links: bool, changed: Iterable[date], words: Sequence[str]) -> dict[str, Any]:
    url, gives = _URL[d.kind].format(id=d.rbi_id), encloses(d)
    row = {
        "id": d.doc_id, "kind": d.kind, "title": d.title, "refs": list(d.refs),
        "issued": _iso(d.issued), "effective": _iso(d.effective),
        "version_date": _iso(d.version_date), "wording_date": _iso(graph.wording_date(d.doc_id)),
        "entity_types": list(d.entity_types), "listed_status": d.listed_status,
        "address": url.removeprefix("https://"), **_beginning(d.doc_id, graph),
        "updates": [x.isoformat() for x in changed], "search_words": list(words),
        "cover": gives == "cover", "encloses": gives == "letter",
    }
    row = {k: v for k, v in row.items() if v or k not in ("updates", "search_words", "cover", "encloses")}
    return {**row, **_question(d.doc_id, graph), **({"url": url} if links else {})}


def _stub_row(s: Stub, graph: Graph) -> dict[str, Any]:
    return {
        "id": s.doc_id, "source": s.source, "ref": s.ref, "date": _iso(s.date),
        "updated": s.updated, "dates_differ": s.dates_differ, "listed_on": _iso(s.listed_on),
        "page_state": s.page_state, **_beginning(s.doc_id, graph), **_question(s.doc_id, graph),
    }


def _question(doc_id: str, graph: Graph) -> dict[str, str]:
    day = graph.question_from.get(doc_id)
    return {"question_from": day.isoformat()} if day is not None else {}


def _twins(graph: Graph) -> list[tuple[str, str]]:
    return [(md, nt) for md, nt in graph.numbered_twice() if graph.same_page(md, nt)]


class _Facts:
    """The nodes and edges the app gets, with canonical ids."""

    def __init__(self, snap: Snapshot, graph: Graph, idx: IndexBundle) -> None:
        self.graph, self.idx = graph, idx
        for d in graph.docs.values():
            if [p.ordinal for p in d.paragraphs] != list(range(1, len(d.paragraphs) + 1)):
                raise BundleError(f"{d.doc_id}: its paragraphs are not numbered from 1, in order")
        self.refs = {k: list(dict.fromkeys(graph.doc_of(i) for i in v))
                     for k, v in sorted(idx.refs.items())}
        edges = [e for e in sorted(snap.edges, key=lambda e: e.edge_id)
                 if (qualifies(e) or is_possible(e)) and graph.resolve(e.dst) is not None]
        reached = {i for v in self.refs.values() for i in v}
        for e in edges:
            if graph.resolve(e.src) is not None:
                reached.add(graph.doc_of(e.src))
            if e.type != "WITHDRAWN_BY":
                reached.add(graph.doc_of(e.dst))
        self.twins = [t for t in _twins(graph) if any(i in reached or i in graph.docs for i in t)]
        reached.update(i for t in self.twins for i in t)
        self.warnings = [(i, a) for i in (*sorted(graph.docs), *sorted(graph.stubs))
                         if i in graph.docs or i in reached
                         for a in graph.every_document_amendment(i)]
        self.stubs = [s for i, s in sorted(graph.stubs.items()) if i in reached]
        # one that names another node is not left out: that node stands for it
        self.left_out = sum(graph.resolve(i) == i for i in graph.stubs) - len(self.stubs)
        self.nodes = graph.docs.keys() | reached
        self.edges = [e for e in edges if graph.doc_of(e.dst) in self.nodes]

    def _evidence(self, e: Edge) -> dict[str, Any]:
        ev = e.evidence
        doc = self.graph.docs.get(ev.doc_id)
        at = doc.text.find(ev.quote) if doc is not None else -1
        para = chunk = None
        if at >= 0:
            para = next(p.para_id for p in doc.paragraphs if p.start <= at < max(p.end, p.start + 1))
            chunk = next((c.chunk_id for i in self.idx.doc_chunks.get(doc.doc_id, ())
                          if (c := self.idx.chunks[i]).start <= at < c.end), None)
        return {"doc_id": ev.doc_id, "para_id": para, "chunk_id": chunk, "anchor": ev.anchor,
                "matched_by": ev.matched_by}

    def _edge_row(self, e: Edge) -> dict[str, Any]:
        row = {
            "id": e.edge_id, "type": e.type, "src": self.graph.resolve(e.src) or e.src,
            "dst": self.graph.resolve(e.dst), "effective": _iso(e.effective),
            "observed": _iso(e.observed), "audience": e.audience, "provenance": e.provenance,
            "review": e.review, "deemed_until": _iso(e.deemed_until),
            "evidence": self._evidence(e),
        }
        if e.type != "AMENDS":
            return row | {"in_part": True} if self.graph.maybe_in_part(e) else row
        return row | {"only_adds": self.graph.only_adds(e)} | _said(ends=self.graph.part_ended(e))

    def _signpost(self) -> dict[str, Any] | None:
        sign = signpost(self.graph)
        if sign is None:
            return None
        return {"list": SUPERVISION_LIST, "day": _iso(sign.day),
                "only": {i: _iso(day) for i, day in sorted(sign.only.items()) if i in self.nodes}}

    def _listed_as(self) -> dict[str, dict[str, list[str]]]:
        named: dict[str, dict[str, list[str]]] = {}
        for (source, i), refs in sorted(self.graph.listed_as.items()):
            if i in self.nodes:
                named.setdefault(source, {})[i] = refs
        return named

    def graph_file(self) -> dict[str, Any]:
        g = self.graph
        return {
            "paragraphs": {
                i: {"numbers": [_number(p) for p in d.paragraphs],
                    "rules": "".join("x" if is_rule(p) else "-" for p in d.paragraphs)}
                for i, d in sorted(g.docs.items())},
            "twins": [list(t) for t in self.twins],
            "added_later": {k: v.isoformat() for k, v in sorted(g.added_later.items())},
            "last_endnote": {k: v.isoformat() for k, v in sorted(g.last_endnote.items())},
            "wait": asdict(g.wait),
            "signpost": self._signpost(),
            "listed_as": self._listed_as(),
            "taken_in_part": {i: by for i, by in sorted(g.partly_taken_in.items()) if i in self.nodes},
            "edges": [self._edge_row(e) for e in self.edges],
            "paragraph_changes": [
                {"para_id": c.para_id, "named": c.named, "effect": c.effect, "by": c.by,
                 "effective": _iso(c.effective), "edge_id": c.edge_id, "by_ended": _iso(c.by_ended)}
                for _, changes in sorted(g.paragraph_changes.items()) for c in changes],
            "document_amendments": [
                {"doc_id": i, "by": a.by, "effective": _iso(a.effective), "edge_id": a.edge_id,
                 "ended": _iso(a.ended), "why": a.why, "names": a.names}
                for i, a in self.warnings],
        }


def _snapshot_hash(snap: Snapshot) -> str:
    rows = [x.to_dict() for group, key in (
        (snap.docs, "doc_id"), (snap.stubs, "doc_id"), (snap.edges, "edge_id"),
        (snap.lists, "list_id")) for x in sorted(group, key=lambda x, k=key: getattr(x, k))]
    return sha256(_json(rows))


def _embedder(e: Embedder) -> dict[str, Any]:
    entry = models_lock.load_lock()[e.role]
    return {k: entry[k] for k in ("repo", "revision", "dtype", "onnx", "pooling", "query_prefix",
                                  "files")} | {"dim": e.dim, "max_tokens": MAX_TOKENS}


def _retrieval() -> dict[str, Any]:
    cfg = web_retrieval_config()
    return {
        "method": "vector search",
        "variant": cfg.variant, "dense_k": cfg.dense_k,
        "final_k": cfg.final_k, "eval_k": cfg.eval_k, "superseded_k": cfg.superseded_k,
        # each of these has to read the passage, and the app does not have it
        "keywords": cfg.bm25, "reranker": cfg.rerank_depth is not None, "late_interaction": cfg.late_interaction,
        "highlight": False, "out_of_scope": False,
    }


def check_graph(snap: Snapshot) -> None:
    """Raise BundleError unless the graph in ``snap`` was made from its pages by this code, and
    each of its links still verifies."""
    changed = stamp.problems(snap)
    if changed:
        steps = "`inforce parse`, then " if stamp.PARSED in changed else ""
        where = "" if RAW_DIR.is_dir() else (
            f" (there is no {RAW_DIR} here: give the folder of the raw pages with --raw-dir)")
        raise BundleError("the graph is not that of these pages and this code; not as they were, or "
                          f"missing: {', '.join(changed)}. Run {steps}`inforce graph build`{where}")
    verifier = Verifier(snap)
    bad = []
    for e in snap.edges:
        got = verifier.verify(e)
        if e.extractor in MADE_UP:
            bad.append(f"{e.edge_id} was made up for a test")
        elif got.ok != e.verified:
            bad.append(f"{e.edge_id}: " + (got.reasons[0] if got.reasons else "marked unverified"))
    if bad:
        raise BundleError(f"{len(bad)} links do not verify as marked: {'; '.join(bad[:5])}")


def _check_index(snap: Snapshot, idx: IndexBundle) -> None:
    texts = {d.doc_id: d.text for d in snap.docs}
    for c in idx.chunks:
        if texts.get(c.doc_id, "")[c.start : c.end] != c.text:
            raise BundleError(f"{c.chunk_id} is not a passage of these pages: the index is of others")
    if not len(idx.chunks) == len(idx.codes) == len(idx.scales):
        raise BundleError(f"{len(idx.chunks)} passages and {len(idx.codes)} vectors")


def index_hash(manifest: dict[str, Any]) -> str:
    """The sha256 of the manifest as JSON, with sorted keys and no spaces, in UTF-8, less
    ``index_hash`` itself and each file's ``path``, ``bytes`` and ``sha256``."""
    own = {k: v for k, v in manifest.items() if k != "index_hash"}
    own["files"] = {stem: {k: v for k, v in f.items() if k not in ("path", "bytes", "sha256")}
                    for stem, f in manifest["files"].items()}
    return sha256(json.dumps(own, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":")).encode("utf-8"))


def _counts(files: dict[str, Any]) -> dict[str, int]:
    """How many of each thing the unpacked and parsed ``files`` hold."""
    return {"documents": len(files["docs"]), "chunks": len(files["chunks"]),
            "stubs": len(files["stubs"]), "references": len(files["refs"]),
            "edges": len(files["graph"]["edges"]), "days": len(files["timeline"]["days"]),
            "quotes": len(files["quotes"])}


def build_bundle(
    snap: Snapshot,
    graph: Graph,
    idx: IndexBundle,
    sources: Sources,
    out: str | Path,
    *,
    quotes: Iterable[Quote] = (),
    search_words: Mapping[str, Sequence[str]] = MappingProxyType({}),
    eval_json: str | Path | None = None,
) -> dict[str, Any]:
    """Write the files to ``out``, in place of an earlier bundle there, and return the manifest.
    ``graph`` must be of ``snap``. Raises BundleError, writing nothing, if the graph of ``snap`` is
    not up to date (``check_graph``), ``idx`` is of other pages, a file would hold RBI's text, a
    quote or a search word breaks a limit, ``eval_json`` holds more than the named figures, the files
    are over ``CAP_BYTES``, or ``out`` holds something else."""
    if not sources.rbi.redistribute:
        raise BundleError("the rbi source has redistribute: false in config/sources.json")
    if idx.variant != web_retrieval_config().variant:
        raise BundleError(f"the web app searches the breadcrumb index, not {idx.variant}")
    check_graph(snap)
    _check_index(snap, idx)
    quotes = sorted(quotes, key=lambda q: q.id)
    check_quotes(quotes, graph.docs)
    check_search_words(search_words, graph.docs)
    facts = _Facts(snap, graph, idx)
    changed = updates(snap, graph)
    parts = {
        "chunks": [_chunk_row(c) for c in idx.chunks],
        "docs": [_doc_row(d, graph, sources.rbi.deepLinks, changed.get(i, ()), search_words.get(i, ()))
                 for i, d in sorted(graph.docs.items())],
        "stubs": [_stub_row(s, graph) for s in facts.stubs],
        "refs": facts.refs,
        "graph": facts.graph_file(),
        "timeline": timeline(snap, graph),
        "quotes": [q.to_dict() for q in quotes],
    }
    raw = {f"{stem}.json": _json(value) for stem, value in parts.items()}
    raw["dense.bin"] = dense_bytes(idx.codes, idx.scales)
    if eval_json is not None:
        try:
            figures = json.loads(Path(eval_json).read_bytes())
        except (OSError, ValueError) as exc:
            raise BundleError(f"the evaluation file cannot be read: {type(exc).__name__}") from None
        check_evaluation(figures)
        raw["eval.json"] = _json(figures)
    files: dict[str, Any] = {}
    served: dict[str, bytes] = {}
    download = 0
    for name, data in raw.items():
        stem, ext = name.rsplit(".", 1)
        packed = _gzip(data)
        body = packed if ext == "bin" else data
        path = f"{stem}.{sha256(body)[:12]}.{ext}"
        served[path] = body
        download += len(packed)
        files[stem] = {
            "path": path, "encoding": "gzip" if ext == "bin" else None,
            "bytes": len(body), "sha256": sha256(body),
            "raw_bytes": len(data), "raw_sha256": sha256(data),
        }
    if download > CAP_BYTES:
        raise BundleError(f"the files are {download} bytes with gzip, over {CAP_BYTES}")
    manifest = {
        "schema": SCHEMA,
        "index_hash": "",
        "snapshot_hash": _snapshot_hash(snap),
        "counts": {**_counts(parts), "stubs_left_out": facts.left_out},
        "files": files,
        "models": {"embedder": _embedder(idx.embedder)},
        "retrieval": _retrieval(),
        "sources": {"rbi": {"deepLinks": sources.rbi.deepLinks, "homeLink": sources.rbi.homeLink,
                            "attribution": sources.rbi.attribution,
                            "quote_attribution": sources.rbi.quote_attribution}},
    }
    manifest["index_hash"] = index_hash(manifest)
    listed = json.dumps(manifest, ensure_ascii=False, indent=1).encode("utf-8") + b"\n"
    check_words({**raw, MANIFEST: listed}, snap)
    _replace(Path(out), {**served, MANIFEST: listed})
    return manifest


def _replace(folder: Path, files: dict[str, bytes]) -> None:
    """Put a folder with ``files`` in the place of ``folder``, if that is a bundle or empty."""
    if folder.exists() and any(folder.iterdir()) and not (folder / MANIFEST).is_file():
        raise BundleError(f"{folder} holds something other than a bundle; nothing written")
    folder.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=folder.parent, prefix=f".{folder.name}."))
    try:
        for name, data in files.items():
            (tmp / name).write_bytes(data)
        tmp.chmod(0o755)
        shutil.rmtree(folder, ignore_errors=True)
        tmp.replace(folder)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ reading


class BundleGraph(Graph):
    """A graph from the files, with what the pages' text settles taken from them."""

    def __init__(self, snap: Snapshot, data: dict[str, Any], wording: dict[str, date],
                 rows: Sequence[dict[str, Any]]) -> None:
        self._twin_ids = [(md, nt) for md, nt in data["twins"]]
        self._wording = wording
        self.adds = {e["id"]: e.get("only_adds", False) for e in data["edges"]}
        self.ends = {e["id"]: e["ends"] for e in data["edges"] if "ends" in e}
        self.in_part = {e["id"] for e in data["edges"] if e.get("in_part")}
        self._warnings: dict[str, list[DocumentAmendment]] = {}
        for x in data["document_amendments"]:
            self._warnings.setdefault(x["doc_id"], []).append(DocumentAmendment(
                x["by"], date.fromisoformat(x["effective"]), True, x["edge_id"],
                _day(x["ended"]), x["why"], x["names"]))
        super().__init__(snap)
        changes: dict[str, list[ParagraphChange]] = {}
        for x in data["paragraph_changes"]:
            changes.setdefault(x["para_id"], []).append(ParagraphChange(
                x["para_id"], x["named"], x["effect"], x["by"], date.fromisoformat(x["effective"]),
                x["edge_id"], _day(x["by_ended"])))
        self.paragraph_changes = changes
        self.added_later = {k: date.fromisoformat(v) for k, v in data["added_later"].items()}
        self.last_endnote = {k: date.fromisoformat(v) for k, v in data["last_endnote"].items()}
        self.wait = Wait(**data["wait"])
        self.listed_as = {(source, i): refs for source, x in data["listed_as"].items() for i, refs in x.items()}
        self.partly_taken_in = data["taken_in_part"]
        self.covers = {x["id"]: kind for x in rows for field, kind in (("cover", "cover"), ("encloses", "letter")) if x.get(field)}
        self.question_from, self.firsts, self.later, self.early = {}, {}, {}, {}
        for x in rows:
            if "question_from" in x:
                self.question_from[x["id"]] = date.fromisoformat(x["question_from"])
            if (b := x.get("begins")) is not None:
                self.firsts[x["id"]] = First(_day(b.get("from")), b.get("with"), b.get("by"))
            if "later" in x:
                self.later[x["id"]] = [Later(date.fromisoformat(y["from"]), y.get("group"), y.get("part"),
                                             y.get("by")) for y in x["later"]]
            if "early" in x:
                self.early[x["id"]] = Early(x["early"].get("along"))

    def numbered_twice(self) -> list[tuple[str, str]]:
        return self._twin_ids

    def same_page(self, md: str, nt: str) -> bool:
        return True

    def wording_date(self, doc_id: str) -> date:
        return self._wording[doc_id]

    def only_adds(self, e: Edge) -> bool:
        return self.adds[e.edge_id]

    def part_ended(self, e: Edge) -> str | None:
        return self.ends.get(e.edge_id)

    def every_document_amendment(self, doc_id: str) -> list[DocumentAmendment]:
        return self._warnings.get(self._node(doc_id), [])


def _day(s: str | None) -> date | None:
    return date.fromisoformat(s) if s is not None else None


def _manifest(data: bytes) -> dict[str, Any]:
    """The manifest in ``data``, with every part that the reader uses."""
    try:
        manifest = json.loads(data)
        schema = manifest["schema"]
    except (ValueError, KeyError, TypeError) as exc:
        raise BundleError(f"{MANIFEST} is damaged: {exc!r}") from None
    if schema != SCHEMA:
        raise BundleError(f"the bundle has schema {schema}, not {SCHEMA}")
    try:
        files = manifest["files"]
        lacking = [stem for stem in FILES if stem not in files]
        extra = [stem for stem in files if stem not in FILES and stem != "eval"]
        if lacking or extra:
            raise BundleError(f"{MANIFEST} does not list {lacking}, or lists {extra}")
        for stem, f in files.items():
            ext = FILES.get(stem, "json")
            if f["path"] != f"{stem}.{f['sha256'][:12]}.{ext}" or (
                    f["encoding"] != ("gzip" if ext == "bin" else None)):
                raise BundleError(f"{MANIFEST}: the entry of {stem} is not one this code writes")
            if not all(k in f for k in ("bytes", "raw_bytes", "raw_sha256")):
                raise BundleError(f"{MANIFEST}: the entry of {stem} is incomplete")
        lacking = [k for k in ("counts", "models", "retrieval", "sources")
                   if not isinstance(manifest.get(k), dict)]
        if lacking:
            raise BundleError(f"{MANIFEST} has no {', '.join(lacking)}")
        right = manifest["index_hash"] == index_hash(manifest)
    except (KeyError, TypeError, AttributeError) as exc:
        raise BundleError(f"{MANIFEST} is damaged: {exc!r}") from None
    if not right:
        raise BundleError(f"{MANIFEST} does not fit its index_hash")
    return manifest


def _evaluation(data: bytes) -> None:
    """Refuse an evaluation file that is not written as the build writes one: of two fields with
    one name, a parser gives the last only."""
    try:
        figures = json.loads(data)
    except ValueError:
        raise BundleError("the evaluation file is damaged") from None
    check_evaluation(figures)
    if data != _json(figures):
        raise BundleError("the evaluation file is not as the build writes it")


def read_files(
    folder: str | Path, expected: str | None = None
) -> tuple[dict[str, Any], dict[str, bytes]]:
    """The manifest, and each file unpacked, by stem. Raises BundleError unless the manifest is
    whole and fits its ``index_hash``, that is ``expected`` if given, every file is there with the
    length and hash the manifest gives, both as served and unpacked, and holds as many of each
    thing as it counts."""
    folder = Path(folder)
    try:
        manifest = _manifest((folder / MANIFEST).read_bytes())
    except OSError as exc:
        raise BundleError(f"{MANIFEST} cannot be read: {exc}") from None
    if expected is not None and manifest["index_hash"] != expected:
        raise BundleError(f"this is bundle {manifest['index_hash']}, not {expected}")
    out = {}
    for stem, f in manifest["files"].items():
        try:
            data = (folder / f["path"]).read_bytes()
            if (len(data), sha256(data)) != (f["bytes"], f["sha256"]):
                raise BundleError(f"{f['path']} is not the file the manifest lists")
            raw = gzip.decompress(data) if f["encoding"] == "gzip" else data
        except (OSError, EOFError, zlib.error) as exc:
            raise BundleError(f"{f['path']} cannot be read: {exc}") from None
        if (len(raw), sha256(raw)) != (f["raw_bytes"], f["raw_sha256"]):
            raise BundleError(f"{f['path']} does not unpack to what the manifest lists")
        out[stem] = raw
    if "eval" in out:
        _evaluation(out["eval"])
    held = _counts({k: json.loads(v) for k, v in out.items() if k != "dense"})
    wrong = [k for k, n in held.items() if manifest["counts"].get(k) != n]
    if wrong:
        raise BundleError(f"the files do not hold as many {', '.join(wrong)} as the manifest says")
    return manifest, out


def read_bundle(
    folder: str | Path, embedder: Embedder | None = None, expected: str | None = None
) -> tuple[IndexBundle, BundleGraph]:
    """The index and graph in ``folder``, for ``retrieve`` with ``web_retrieval_config``. They
    hold no text. An offset is a paragraph's place in its document, which is enough to say which
    passage a paragraph begins in. ``embedder`` reads the questions; by default it is the one the
    manifest names, which must be the active one. ``expected``: see ``read_files``."""
    manifest, raw = read_files(folder, expected)
    if manifest["retrieval"] != _retrieval():
        raise BundleError("the bundle is for another search than web_retrieval_config")
    data = {k: json.loads(v) for k, v in raw.items() if k != "dense"}
    g = data["graph"]

    docs, wording = [], {}
    for d in data["docs"]:
        paras = g["paragraphs"][d["id"]]
        docs.append(Doc(
            doc_id=d["id"], kind=d["kind"], rbi_id=int(d["id"].rsplit(":", 1)[1]),
            refs=d["refs"], title=d["title"], issued=date.fromisoformat(d["issued"]),
            effective=_day(d["effective"]), version_date=date.fromisoformat(d["version_date"]),
            entity_types=d["entity_types"], listed_status=d["listed_status"], parent_ids=[],
            paragraphs=[
                Paragraph(f"{d['id']}/{n:04d}", d["id"], n, number, None, None,
                          "text" if rule == "x" else "heading", "", n, n + 1)
                for n, (number, rule) in enumerate(
                    zip(paras["numbers"], paras["rules"], strict=True), 1)],
        ))
        wording[d["id"]] = date.fromisoformat(d["wording_date"])
    stubs = [Stub(s["id"], s["source"], s["ref"], "", _day(s["date"]), None, None,
                  listed_on=_day(s["listed_on"]), page_state=s["page_state"],
                  updated=s["updated"], dates_differ=s["dates_differ"]) for s in data["stubs"]]
    edges = [
        Edge(e["id"], e["type"], e["src"], e["dst"], _day(e["effective"]),
             date.fromisoformat(e["observed"]), e["audience"], e["provenance"],
             Evidence(e["evidence"]["doc_id"], "", e["evidence"]["anchor"],
                      e["evidence"]["matched_by"]),
             "", True, e["review"], _day(e["deemed_until"]))
        for e in g["edges"]]
    graph = BundleGraph(Snapshot(docs=docs, stubs=stubs, edges=edges), g, wording,
                        [*data["docs"], *data["stubs"]])

    chunks = [Chunk(c["id"], c["doc"], int(c["id"].rsplit("#", 1)[1]),
                    [f"{c['doc']}/{n:04d}" for n in range(c["first"], c["last"] + 1)],
                    "", c["first"], c["last"] + 1, 0, "") for c in data["chunks"]]
    place = {c.chunk_id: i for i, c in enumerate(chunks)}
    codes, scales = read_dense(raw["dense"])
    if len(chunks) != len(codes):
        raise BundleError(f"{len(chunks)} passages and {len(codes)} vectors")
    embedder = embedder or _active_embedder()
    if (_embedder(embedder)) != manifest["models"]["embedder"]:
        raise BundleError("the vectors were made with another embedder")
    return IndexBundle(
        variant=manifest["retrieval"]["variant"], chunks=chunks, texts=[], reads=[], bm25=None,
        idf={}, codes=codes,
        scales=scales, embedder=embedder, reranker=None, colbert=None, refs=data["refs"],
        cache_hit=True, stated_at={
            e["id"]: place[e["evidence"]["chunk_id"]] for e in g["edges"]
            if e["evidence"]["chunk_id"] is not None},
    ), graph


@cache
def _active_embedder() -> Embedder:
    from inforce.index.chunker import embedder_role

    return Embedder(embedder_role())
