"""The data files the web app loads: what we worked out about RBI's rules, and no RBI text.

``build_bundle`` writes ``manifest.json`` and the files it lists. Each is named
``<stem>.<first 12 hex of its sha256>.<ext>``, so a changed file has a new name.

| File | What it holds |
|---|---|
| ``chunks.json`` | of each passage: its id, document, and first and last paragraph |
| ``docs.json`` | of each held document: title, references, dates, kinds of firm, address |
| ``stubs.json`` | the same, less the title, of documents we know of and do not hold |
| ``refs.json`` | canonical reference to the ids of documents and stubs |
| ``graph.json`` | paragraph numbers, links between rules, and what amendments change |
| ``quotes.json`` | the few sentences quoted from RBI (inforce.index.bundle_check) |
| ``bm25.bin``, ``bm25-vocab.json`` | keyword counts (inforce.index.bm25) |
| ``dense.bin`` | one vector for each passage (inforce.index.dense) |
| ``eval.json`` | the results of an evaluation, if given |

``web/src/shared/bundle-schema.json`` describes every field. **No passage, breadcrumb, heading or
evidence quote is in any file.** The build stops if one has 8 words in a row from a held page
(``bundle_check.check_words``), or if the quotes break their limits. What can still be learned
from the counts and vectors is set out in docs/decisions/0005-web-files.md.

**Without the text** some things have to be worked out here, because the code that does so reads
the page: ``wording_date``, which paragraphs are rules, what each amendment does to a paragraph,
the warnings for a whole document, which passage states an amendment, and which two ids are one
page. All else (a status on a date, what replaced a rule) the app works out for itself, as
inforce.graph.status does. ``read_bundle`` gives back an index and a graph that ``retrieve`` takes
with ``web_retrieval_config``; the tests hold its results to those of the local index.

**Ids** are canonical: a stub that names a held document is replaced by it. A stub is left out if
the app has no way to reach it: no reference with a year names it, and nothing but a withdrawn list
or notice mentions it. ``counts.stubs_left_out`` says how many.

**Packing.** The ``.bin`` files are gzip, whatever the host does, and the app unpacks them
(``DecompressionStream("gzip")``). The manifest has the size and sha256 of the file as it is served,
and unpacked (``raw_``). ``index_hash`` is made of the unpacked ones: another version of zlib may
pack the same data into other bytes.

There is no clock time and no commit id in any file.
"""

from __future__ import annotations

import gzip
import json
import shutil
import tempfile
from collections.abc import Iterable
from datetime import date
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from inforce import models_lock
from inforce.graph.changes import ParagraphChange, is_rule
from inforce.graph.status import DocumentAmendment, Graph, is_possible, qualifies
from inforce.index.bm25 import postings_bytes, read_bm25, vocab_bytes
from inforce.index.build import IndexBundle
from inforce.index.bundle_check import (
    BundleError,
    Quote,
    check_quotes,
    check_words,
    sha256,
)
from inforce.index.dense import MAX_TOKENS, Embedder, dense_bytes, read_dense
from inforce.index.tokenize import STOPWORDS_PATH
from inforce.ingest.scope import MD_URL, NT_URL
from inforce.models import Chunk, Doc, Edge, Evidence, Paragraph, Stub
from inforce.pipeline.retrieve import web_retrieval_config
from inforce.store import Snapshot

if TYPE_CHECKING:
    from inforce.config import Sources

SCHEMA = 1
CAP_BYTES = 6_000_000  # of all files, as a browser downloads them
MANIFEST = "manifest.json"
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


def _chunk_row(c: Chunk) -> dict[str, Any]:
    first, last = _ordinal(c.para_ids[0]), _ordinal(c.para_ids[-1])
    if [_ordinal(p) for p in c.para_ids] != list(range(first, last + 1)):
        raise BundleError(f"{c.chunk_id}: its paragraphs do not follow each other")
    return {"id": c.chunk_id, "doc": c.doc_id, "first": first, "last": last}


def _doc_row(d: Doc, graph: Graph, links: bool) -> dict[str, Any]:
    url = _URL[d.kind].format(id=d.rbi_id)
    row = {
        "id": d.doc_id, "kind": d.kind, "title": d.title, "refs": list(d.refs),
        "issued": _iso(d.issued), "effective": _iso(d.effective),
        "version_date": _iso(d.version_date), "wording_date": _iso(graph.wording_date(d.doc_id)),
        "entity_types": list(d.entity_types), "listed_status": d.listed_status,
        "address": url.removeprefix("https://"),
    }
    return {**row, "url": url} if links else row


def _stub_row(s: Stub) -> dict[str, Any]:
    return {
        "id": s.doc_id, "source": s.source, "ref": s.ref, "date": _iso(s.date),
        "updated": s.updated, "dates_differ": s.dates_differ, "listed_on": _iso(s.listed_on),
        "page_state": s.page_state,
    }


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
        nodes = graph.docs.keys() | reached
        self.edges = [e for e in edges if graph.doc_of(e.dst) in nodes]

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
        return row | ({"only_adds": self.graph.only_adds(e)} if e.type == "AMENDS" else {})

    def graph_file(self) -> dict[str, Any]:
        g = self.graph
        return {
            "paragraphs": {
                i: {"numbers": [p.number for p in d.paragraphs],
                    "rules": "".join("x" if is_rule(p) else "-" for p in d.paragraphs)}
                for i, d in sorted(g.docs.items())},
            "twins": [list(t) for t in self.twins],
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
        "method": "keyword search and vector search, joined by rank",
        "variant": cfg.variant, "bm25_k": cfg.bm25_k, "dense_k": cfg.dense_k, "rrf_k": cfg.rrf_k,
        "final_k": cfg.final_k, "eval_k": cfg.eval_k, "superseded_k": cfg.superseded_k,
        # each of these has to read the passage, and the app does not have it
        "reranker": cfg.rerank_depth is not None, "late_interaction": cfg.late_interaction,
        "highlight": False, "out_of_scope": False,
    }


def build_bundle(
    snap: Snapshot,
    graph: Graph,
    idx: IndexBundle,
    sources: Sources,
    out: str | Path,
    *,
    quotes: Iterable[Quote] = (),
    eval_json: str | Path | None = None,
) -> dict[str, Any]:
    """Write the files to ``out``, in place of an earlier bundle there, and return the manifest.
    ``graph`` and ``idx`` must be of ``snap``. Raises BundleError, writing nothing, if a file would
    hold RBI's text, a quote breaks a limit, the files are over ``CAP_BYTES``, or ``out`` holds
    something else."""
    if not sources.rbi.redistribute:
        raise BundleError("the rbi source has redistribute: false in config/sources.json")
    if idx.variant != web_retrieval_config().variant:
        raise BundleError(f"the web app searches the breadcrumb index, not {idx.variant}")
    quotes = sorted(quotes, key=lambda q: q.id)
    check_quotes(quotes, graph.docs)
    facts = _Facts(snap, graph, idx)
    graph_file = facts.graph_file()
    raw: dict[str, bytes] = {
        "chunks.json": _json([_chunk_row(c) for c in idx.chunks]),
        "docs.json": _json([_doc_row(d, graph, sources.rbi.deepLinks)
                            for _, d in sorted(graph.docs.items())]),
        "stubs.json": _json([_stub_row(s) for s in facts.stubs]),
        "refs.json": _json(facts.refs),
        "graph.json": _json(graph_file),
        "quotes.json": _json([q.to_dict() for q in quotes]),
        "bm25.bin": postings_bytes(idx.bm25),
        "bm25-vocab.json": vocab_bytes(idx.bm25),
        "dense.bin": dense_bytes(idx.codes, idx.scales),
    }
    if eval_json is not None:
        raw["eval.json"] = _json(json.loads(Path(eval_json).read_text(encoding="utf-8")))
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
        "index_hash": sha256("\n".join(sorted(f["raw_sha256"] for f in files.values())).encode()),
        "snapshot_hash": _snapshot_hash(snap),
        "counts": {
            "documents": len(graph.docs), "chunks": len(idx.chunks), "stubs": len(facts.stubs),
            "stubs_left_out": facts.left_out, "references": len(facts.refs),
            "edges": len(facts.edges), "terms": len(idx.bm25.vocab),
            "postings": len(idx.bm25.doc_ids), "quotes": len(quotes),
        },
        "files": files,
        "models": {"embedder": _embedder(idx.embedder)},
        "tokenizer": {"stopwords_sha256": sha256(STOPWORDS_PATH.read_bytes())},
        "retrieval": _retrieval(),
        "sources": {"rbi": {"deepLinks": sources.rbi.deepLinks, "homeLink": sources.rbi.homeLink,
                            "attribution": sources.rbi.attribution}},
    }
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

    def __init__(self, snap: Snapshot, data: dict[str, Any], wording: dict[str, date]) -> None:
        self._twin_ids = [(md, nt) for md, nt in data["twins"]]
        self._wording = wording
        self.adds = {e["id"]: e.get("only_adds", False) for e in data["edges"]}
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

    def numbered_twice(self) -> list[tuple[str, str]]:
        return self._twin_ids

    def same_page(self, md: str, nt: str) -> bool:
        return True

    def wording_date(self, doc_id: str) -> date:
        return self._wording[doc_id]

    def only_adds(self, e: Edge) -> bool:
        return self.adds[e.edge_id]

    def every_document_amendment(self, doc_id: str) -> list[DocumentAmendment]:
        return self._warnings.get(self._node(doc_id), [])


def _day(s: str | None) -> date | None:
    return date.fromisoformat(s) if s is not None else None


def read_files(folder: str | Path) -> tuple[dict[str, Any], dict[str, bytes]]:
    """The manifest, and each file unpacked, by stem. Raises BundleError unless every file is
    there with the length and hash the manifest gives, both as served and unpacked."""
    folder = Path(folder)
    manifest = json.loads((folder / MANIFEST).read_bytes())
    if manifest.get("schema") != SCHEMA:
        raise BundleError(f"the bundle has schema {manifest.get('schema')}, not {SCHEMA}")
    out = {}
    for stem, f in manifest["files"].items():
        try:
            data = (folder / f["path"]).read_bytes()
            if (len(data), sha256(data)) != (f["bytes"], f["sha256"]):
                raise BundleError(f"{f['path']} is not the file the manifest lists")
            raw = gzip.decompress(data) if f["encoding"] == "gzip" else data
        except (OSError, EOFError) as exc:
            raise BundleError(f"{f['path']} cannot be read: {exc}") from None
        if (len(raw), sha256(raw)) != (f["raw_bytes"], f["raw_sha256"]):
            raise BundleError(f"{f['path']} does not unpack to what the manifest lists")
        out[stem] = raw
    return manifest, out


def read_bundle(
    folder: str | Path, embedder: Embedder | None = None
) -> tuple[IndexBundle, BundleGraph]:
    """The index and graph in ``folder``, for ``retrieve`` with ``web_retrieval_config``. They
    hold no text. An offset is a paragraph's place in its document, which is enough to say which
    passage a paragraph begins in. ``embedder`` reads the questions; by default it is the one the
    manifest names, which must be the active one."""
    manifest, raw = read_files(folder)
    data = {k: json.loads(v) for k, v in raw.items() if k not in ("bm25", "dense")}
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
    graph = BundleGraph(Snapshot(docs=docs, stubs=stubs, edges=edges), g, wording)

    chunks = [Chunk(c["id"], c["doc"], int(c["id"].rsplit("#", 1)[1]),
                    [f"{c['doc']}/{n:04d}" for n in range(c["first"], c["last"] + 1)],
                    "", c["first"], c["last"] + 1, 0, "") for c in data["chunks"]]
    place = {c.chunk_id: i for i, c in enumerate(chunks)}
    bm25 = read_bm25(raw["bm25"], raw["bm25-vocab"])
    codes, scales = read_dense(raw["dense"])
    if not len(chunks) == len(bm25.lengths) == len(codes):
        raise BundleError(f"{len(chunks)} passages, {len(bm25.lengths)} with keyword counts and "
                          f"{len(codes)} with a vector")
    embedder = embedder or _active_embedder()
    if (_embedder(embedder)) != manifest["models"]["embedder"]:
        raise BundleError("the vectors were made with another embedder")
    return IndexBundle(
        variant=manifest["retrieval"]["variant"], chunks=chunks, texts=[], reads=[], bm25=bm25,
        idf={w: float(x) for w, x in zip(bm25.vocab, bm25.idf, strict=True)}, codes=codes,
        scales=scales, embedder=embedder, reranker=None, colbert=None, refs=data["refs"],
        cache_hit=True, stated_at={
            e["id"]: place[e["evidence"]["chunk_id"]] for e in g["edges"]
            if e["evidence"]["chunk_id"] is not None},
    ), graph


@cache
def _active_embedder() -> Embedder:
    from inforce.index.chunker import embedder_role

    return Embedder(embedder_role())
