"""What a graph was made from, so that an old one is not taken for the present one.

``inforce graph build`` writes ``graph.json`` beside the graph's files: a hash of everything the
links follow from, and one of the files it wrote. ``problems`` works both out again.
A graph made from other pages, other listings, another checklist or by other code may lack links,
and a link that is not there cannot be checked: a rule that has been replaced would show as in
force without a word.

``pages`` is the parsed pages, ``listings`` what ``corpus.lock`` says of the listing pages,
``decisions`` the checklist of amendments, and ``code`` everything in ``inforce/graph`` and the
modules it reads pages with. A change that would leave the graph as it is, such as one to a comment,
counts too: a build takes a minute.

A graph can be new and its pages old: read by a parser that has changed since. So ``inforce parse``
writes ``parsed.json`` beside the pages, with a hash of the code that read them and one of what it
wrote, and ``problems`` compares both.

``stubs``, ``lists`` and ``edges`` are of the files as written. The owner's edits write
``edges.jsonl`` again (``store.write_edges``), and renew its hash only if it was right before.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from inforce import store

if TYPE_CHECKING:
    from inforce.models import LockEntry
    from inforce.store import Snapshot

ROOT = Path(__file__).resolve().parents[2]
LOCK_PATH = ROOT / "corpus.lock"
DECISIONS_PATH = ROOT / "config" / "amendments.md"
LISTINGS = ("rbi:list:amend", "rbi:list:md", "rbi:list:wd")
CODE = ("graph/*.py", "ingest/rbi_listings.py", "ingest/rbi_pages.py", "ingest/scope.py",
        "models.py", "refs.py", "textnorm.py")
# what the text and the facts of a page follow from; store.py has the loop over the pages
PARSER = ("ingest/fetch.py", "ingest/rbi_listings.py", "ingest/rbi_pages.py", "ingest/scope.py",
          "models.py", "store.py", "textnorm.py")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _code(patterns: Iterable[str]) -> str:
    package = ROOT / "inforce"
    files = sorted(p for pattern in patterns for p in package.glob(pattern))
    return _sha("\n".join(f"{p.relative_to(package).as_posix()} {_sha(p.read_bytes())}"
                          for p in files).encode())


def _pages(snap: Snapshot) -> str:
    return _sha(b"\0".join(store.page_files(snap).values()))


def parsed(snap: Snapshot) -> dict[str, str]:
    """What ``inforce parse`` records of the pages in ``snap``, if it reads them now."""
    return {"code": _code(PARSER), "pages": _pages(snap)}


def stamp(
    snap: Snapshot, entries: Mapping[str, LockEntry] | None = None,
    decisions: str | Path = DECISIONS_PATH,
) -> dict[str, str]:
    """The stamp of the graph in ``snap``, if it is made now. ``entries`` are those of the lock."""
    if entries is None:
        from inforce.ingest.lock import Lock

        entries = Lock.load(LOCK_PATH).entries
    # the graph takes its dates of observation from the day of the fetch too
    held = [(k, (e.raw_sha256, str(e.first_seen), str(e.fetched_on)) if e else None)
            for k in LISTINGS for e in [entries.get(k)]]
    decisions = Path(decisions)
    return {
        "pages": _pages(snap),
        "listings": _sha("\n".join(f"{k} {v}" for k, v in held).encode()),
        "decisions": _sha(decisions.read_bytes() if decisions.exists() else b""),
        "code": _code(CODE),
        **{name.removesuffix(".jsonl"): _sha(data)
           for name, data in store.graph_files(snap).items()},
    }


_MEANS = {
    "pages": "the parsed pages", "listings": "RBI's listing pages in corpus.lock",
    "decisions": "config/amendments.md", "code": "the code that makes the graph",
    "stubs": "stubs.jsonl", "lists": "lists.jsonl", "edges": "edges.jsonl",
}


PARSED = "parsed.json, or the code that reads the pages"


def problems(snap: Snapshot) -> list[str]:
    """What has changed since the graph in ``snap`` was made, or since its pages were read; empty
    if nothing has. ``PARSED`` is mended by reading the pages again, and the rest by a graph
    build."""
    old = [] if snap.parsed == parsed(snap) else [PARSED]
    if snap.stamp is None:
        return [*old, "graph.json, which says what the graph was made from"]
    now = stamp(snap)
    return old + [_MEANS[k] for k in _MEANS if snap.stamp.get(k) != now[k]]
