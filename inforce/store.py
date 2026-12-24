"""The verbatim snapshot: what `inforce parse` writes and every later step reads.

``data/snapshot/rbi/`` holds ``docs.jsonl`` (documents without their paragraphs) and
``paragraphs.jsonl``, and ``unread.jsonl`` (pages we hold and could not read, with why),
written by ``inforce parse``, and the graph: ``stubs.jsonl``,
``lists.jsonl`` and ``edges.jsonl``, written by ``inforce graph build`` (``edges.jsonl`` also
by the owner's ``inforce edges`` commands), and ``graph.json``, which says what that graph was made
from. ``parsed.json`` says which code read the pages
(both: inforce.graph.stamp). Every file has sorted keys, rows sorted by id, LF
line ends and UTF-8. ``write_snapshot`` never touches the
graph files, so a re-parse keeps the edges the owner has reviewed.
``to_sqlite`` builds a rebuildable query copy (gitignored).
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from inforce.models import Doc, Edge, ListSnapshot, Paragraph, Stub, UnreadDoc

if TYPE_CHECKING:
    from inforce.config import Sources
    from inforce.ingest.lock import Lock

SNAPSHOT_DIR = Path("data/snapshot/rbi")
SQLITE_PATH = Path("data/inforce.sqlite")


@dataclass
class Snapshot:
    docs: list[Doc] = field(default_factory=list)
    stubs: list[Stub] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    lists: list[ListSnapshot] = field(default_factory=list)
    unread: list[UnreadDoc] = field(default_factory=list)
    stamp: dict[str, str] | None = None  # what the graph was made from (inforce.graph.stamp)
    parsed: dict[str, str] | None = None  # what the pages were read by (the same)

    def doc(self, doc_id: str) -> Doc:
        for d in self.docs:
            if d.doc_id == doc_id:
                return d
        raise KeyError(doc_id)

    def para(self, para_id: str) -> Paragraph:
        doc_id = para_id.rsplit("/", 1)[0]
        for p in self.doc(doc_id).paragraphs:
            if p.para_id == para_id:
                return p
        raise KeyError(para_id)


def _jsonl(rows: Iterable[dict[str, Any]]) -> bytes:
    lines = [json.dumps(r, sort_keys=True, ensure_ascii=False) for r in rows]
    return ("\n".join(lines) + "\n" if lines else "").encode("utf-8")


def _write_files(out: Path, data: dict[str, bytes]) -> None:
    """Write each file to a temporary file in ``out`` first, then rename each over the old
    one. A failure before the renames leaves the old files untouched."""
    out.mkdir(parents=True, exist_ok=True)
    temps: dict[str, str] = {}
    try:
        for name, body in data.items():
            fd, temps[name] = tempfile.mkstemp(dir=out, prefix=f".{name}.", suffix=".tmp")
            with os.fdopen(fd, "wb") as handle:
                handle.write(body)
                handle.flush()
                os.fsync(handle.fileno())
        for name in data:
            os.replace(temps.pop(name), out / name)
    finally:
        for tmp in temps.values():
            Path(tmp).unlink(missing_ok=True)


def page_files(snap: Snapshot) -> dict[str, bytes]:
    """The files of the parsed pages, by name, as ``write_snapshot`` writes them."""
    docs = sorted(snap.docs, key=lambda d: d.doc_id)
    paras = sorted(
        (p for d in docs for p in d.paragraphs), key=lambda p: (p.doc_id, p.ordinal)
    )
    return {
        "docs.jsonl": _jsonl(d.to_dict(paragraphs=False) for d in docs),
        "paragraphs.jsonl": _jsonl(p.to_dict() for p in paras),
        "unread.jsonl": _jsonl(
            u.to_dict() for u in sorted(snap.unread, key=lambda u: u.doc_id)
        ),
    }


def write_snapshot(snap: Snapshot, dir: str | Path = SNAPSHOT_DIR) -> None:
    """Write docs.jsonl, paragraphs.jsonl and unread.jsonl atomically (the graph files are
    left alone), and ``snap.parsed`` as parsed.json; without it, an old one is removed."""
    files = page_files(snap)
    if snap.parsed is not None:
        files[PARSED_FILE] = _stamp_bytes(snap.parsed)
    _write_files(Path(dir), files)
    if snap.parsed is None:
        (Path(dir) / PARSED_FILE).unlink(missing_ok=True)


GRAPH_FILES = ("stubs.jsonl", "lists.jsonl", "edges.jsonl")
STAMP_FILE = "graph.json"
PARSED_FILE = "parsed.json"


def graph_files(snap: Snapshot) -> dict[str, bytes]:
    """The files of the graph, by name, as ``write_graph`` writes them."""
    return {
        "stubs.jsonl": _jsonl(s.to_dict() for s in sorted(snap.stubs, key=lambda s: s.doc_id)),
        "lists.jsonl": _jsonl(x.to_dict() for x in sorted(snap.lists, key=lambda x: x.list_id)),
        "edges.jsonl": _jsonl(e.to_dict() for e in sorted(snap.edges, key=lambda e: e.edge_id)),
    }


def _stamp_bytes(stamp: dict[str, str]) -> bytes:
    return json.dumps(stamp, sort_keys=True, indent=1).encode("utf-8") + b"\n"


def write_graph(snap: Snapshot, dir: str | Path = SNAPSHOT_DIR) -> None:
    """Write stubs.jsonl, lists.jsonl and edges.jsonl atomically, and ``snap.stamp`` as
    graph.json; without a stamp, an old one is removed. Lists must be in their evidence form (no
    parsed ``rows``; see ``ListSnapshot``)."""
    for name, items, key in (
        ("stubs", snap.stubs, "doc_id"),
        ("lists", snap.lists, "list_id"),
        ("edges", snap.edges, "edge_id"),
    ):
        ids = [getattr(x, key) for x in items]
        if len(ids) != len(set(ids)):
            raise ValueError(f"{name}: duplicate {key}")
    files = graph_files(snap)
    if snap.stamp is not None:
        files[STAMP_FILE] = _stamp_bytes(snap.stamp)
    else:
        (Path(dir) / STAMP_FILE).unlink(missing_ok=True)
    _write_files(Path(dir), files)


def write_edges(edges: Iterable[Edge], dir: str | Path = SNAPSHOT_DIR) -> None:
    """Write edges.jsonl atomically: an owner's edit changes no stub or list. The hash of it in
    graph.json is renewed if the file was as that says; if not, the stamp stays wrong."""
    edges = sorted(edges, key=lambda e: e.edge_id)
    ids = [e.edge_id for e in edges]
    if len(ids) != len(set(ids)):
        raise ValueError("edges: duplicate edge_id")
    files = {"edges.jsonl": _jsonl(e.to_dict() for e in edges)}
    old, stamp = Path(dir) / "edges.jsonl", _read_stamp(Path(dir), STAMP_FILE)
    if stamp is not None and old.exists() and stamp.get("edges") == _sha256(old.read_bytes()):
        files[STAMP_FILE] = _stamp_bytes({**stamp, "edges": _sha256(files["edges.jsonl"])})
    _write_files(Path(dir), files)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_stamp(dir: Path, name: str) -> dict[str, str] | None:
    """What graph.json or parsed.json holds, or None if it is missing or cannot be read."""
    try:
        value = json.loads((dir / name).read_bytes())
    except (FileNotFoundError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """The records of a file of JSON lines. A line ends at "\\n" only: ``splitlines`` would also break
    one at U+2028, U+0085 and others, which the text of a page may hold."""
    text = path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.split("\n") if line.strip()]


def read_snapshot(dir: str | Path = SNAPSHOT_DIR) -> Snapshot:
    src = Path(dir)
    by_doc: dict[str, list[Paragraph]] = {}
    for row in read_jsonl(src / "paragraphs.jsonl"):
        p = Paragraph.from_dict(row)
        by_doc.setdefault(p.doc_id, []).append(p)
    docs = []
    for row in read_jsonl(src / "docs.jsonl"):
        paras = sorted(by_doc.pop(row["doc_id"], []), key=lambda p: p.ordinal)
        docs.append(Doc.from_dict(row, paragraphs=paras))
    if by_doc:
        raise ValueError(f"paragraphs without a document: {sorted(by_doc)[:5]}")

    def optional(name: str) -> list[dict[str, Any]]:
        return read_jsonl(src / name) if (src / name).exists() else []

    return Snapshot(
        docs=docs,
        stubs=[Stub.from_dict(r) for r in optional("stubs.jsonl")],
        edges=[Edge.from_dict(r) for r in optional("edges.jsonl")],
        lists=[ListSnapshot.from_dict(r) for r in optional("lists.jsonl")],
        unread=[UnreadDoc.from_dict(r) for r in optional("unread.jsonl")],
        stamp=_read_stamp(src, STAMP_FILE),
        parsed=_read_stamp(src, PARSED_FILE),
    )


_SCHEMA = """
create table docs (
    doc_id text primary key, kind text not null, rbi_id integer not null, refs text not null,
    title text not null, issued text not null, effective text, version_date text not null,
    entity_types text not null, listed_status text not null, parent_ids text not null,
    text text not null
);
create table paragraphs (
    para_id text primary key, doc_id text not null references docs(doc_id),
    ordinal integer not null, number text, chapter text, section text, kind text not null,
    text text not null, start integer not null, "end" integer not null, links text not null,
    cells text not null, images text not null, footnotes text not null
);
create index paragraphs_doc on paragraphs(doc_id, ordinal);
"""


def to_sqlite(snap: Snapshot, path: str | Path = SQLITE_PATH) -> None:
    """Rebuild the SQLite copy from scratch (list fields are stored as JSON text)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    con = sqlite3.connect(path)
    try:
        con.executescript(_SCHEMA)
        for d in sorted(snap.docs, key=lambda d: d.doc_id):
            row = d.to_dict(paragraphs=False)
            for k in ("refs", "entity_types", "parent_ids"):
                row[k] = json.dumps(row[k], ensure_ascii=False)
            row["text"] = d.text
            con.execute(
                "insert into docs values (:doc_id, :kind, :rbi_id, :refs, :title, :issued, "
                ":effective, :version_date, :entity_types, :listed_status, :parent_ids, :text)",
                row,
            )
            for p in d.paragraphs:
                prow = p.to_dict()
                for k in ("links", "cells", "images", "footnotes"):
                    prow[k] = json.dumps(prow[k], ensure_ascii=False, sort_keys=True)
                con.execute(
                    "insert into paragraphs values (:para_id, :doc_id, :ordinal, :number, "
                    ":chapter, :section, :kind, :text, :start, :end, :links, :cells, :images, "
                    ":footnotes)",
                    prow,
                )
        con.commit()
    finally:
        con.close()


# ------------------------------------------------------------------ inforce parse


@dataclass
class ParseReport:
    doc_ids: list[str] = field(default_factory=list)
    dropped: dict[str, dict[str, int]] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)  # lens pages with no held raw file
    errors: dict[str, str] = field(default_factory=dict)
    unread: list[UnreadDoc] = field(default_factory=list)  # held, but no Doc: kept as stubs
    written: bool = False
    # why nothing was written: "errors", "redistribute" (the source is closed) or "no_docs"
    withheld: str | None = None

    def to_dict(self) -> dict[str, Any]:
        totals: dict[str, int] = {}
        for counts in self.dropped.values():
            for k, v in counts.items():
                totals[k] = totals.get(k, 0) + v
        return {
            "docs": len(self.doc_ids),
            "dropped_total": totals,
            "dropped": self.dropped,
            "missing": self.missing,
            "errors": self.errors,
            "empty": {u.doc_id: u.reason for u in self.unread if u.state == "empty"},
            "unparsed": {u.doc_id: u.reason for u in self.unread if u.state == "unparsed"},
            "written": self.written,
            "withheld": self.withheld,
        }


class MissingListings(ValueError):
    def __init__(self, keys: list[str]) -> None:
        super().__init__(f"listings not held in the lock and raw folder: {', '.join(keys)}")
        self.keys = keys


def parse_and_write(
    lock: Lock,
    out_dir: str | Path = SNAPSHOT_DIR,
    sqlite_path: str | Path = SQLITE_PATH,
    sources: Sources | None = None,
) -> ParseReport:
    """Parse every held lens page and write the snapshot and the SQLite copy.

    The lens is recomputed from the held listing pages (all four are required). A page
    with no text, or with no issue date to read, is kept in ``unread`` with the reason. A page
    that fails to parse in any other way is reported and nothing is written; nor is anything written when
    no lens page is held yet. Only sources whose
    ``redistribute`` flag is true are written; RBI is the only source in release 1.
    """
    from inforce.config import load_sources
    from inforce.graph.stamp import parsed
    from inforce.ingest.fetch import HELD, LISTING_PARSERS
    from inforce.ingest.rbi_pages import UnreadPage, parse_page_full
    from inforce.ingest.scope import select_pages

    sources = sources or load_sources()
    rows = []
    missing_lists = []
    for key, parser in LISTING_PARSERS.items():
        doc_key = f"rbi:list:{key}"
        entry = lock.entries.get(doc_key)
        path = lock.raw_path(doc_key)
        if entry is None or entry.status not in HELD or not path.exists():
            missing_lists.append(doc_key)
            continue
        rows.extend(parser(path.read_bytes().decode("utf-8", errors="replace")))
    if missing_lists:
        raise MissingListings(missing_lists)

    report = ParseReport()
    docs: list[Doc] = []
    for target in select_pages(rows):
        entry = lock.entries.get(target.doc_id)
        path = lock.raw_path(target.doc_id)
        if entry is None or entry.status not in HELD or not path.exists():
            report.missing.append(target.doc_id)
            continue
        try:
            result = parse_page_full(path.read_bytes().decode("utf-8"), target)
        except UnreadPage as exc:
            report.unread.append(
                UnreadDoc(target.doc_id, exc.state, exc.title, exc.reason)
            )
            continue
        except (ValueError, UnicodeDecodeError) as exc:
            report.errors[target.doc_id] = str(exc)
            continue
        docs.append(result.doc)
        report.dropped[target.doc_id] = result.dropped
    docs.sort(key=lambda d: d.doc_id)
    report.doc_ids = [d.doc_id for d in docs]
    report.missing.sort()
    # nothing is written after a failure, for a closed source, or with no document page
    # held (an empty snapshot would silently replace a real one)
    if report.errors:
        report.withheld = "errors"
    elif not sources.rbi.redistribute:
        report.withheld = "redistribute"
    elif not docs:
        report.withheld = "no_docs"
    if report.withheld:
        return report
    report.unread.sort(key=lambda u: u.doc_id)
    snap = Snapshot(docs=docs, unread=report.unread)
    snap.parsed = parsed(snap)
    write_snapshot(snap, out_dir)
    to_sqlite(snap, sqlite_path)
    report.written = True
    return report
