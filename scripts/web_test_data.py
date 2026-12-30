"""What the web app's tests need from Python: small data files, and what Python says of them.

    uv run python scripts/web_test_data.py                   # "small" and "doubt"
    uv run python scripts/web_test_data.py corpus            # every page held, on this machine
    uv run python scripts/web_test_data.py small --show rbi:md:12951 2027-04-01

"small" is the snapshot in tests/fixtures. "doubt" is excerpts of amendments with links made up for
tests, so that every kind of doubt is in it. Both come from what is committed and need no model: the
vectors in them are random. "corpus" is the local snapshot, whose data files `inforce bundle build`
has written to web/public/bundle.

Each gets a folder in web/.data, which is not committed: ``bundle/`` (but for "corpus"), and
``python.json`` with a hash of all that inforce.graph.status says of some documents on some day.
web/tests/unit/python.test.ts works the same out from the data files and compares.

**What is compared.** Every held page, every other document in the files, and every paragraph that an
amendment changes or that came later than its page, with one of each page that never changed. On
each day on which a link takes effect or was seen, or a held page or paragraph begins, is updated, or
is in question for its late end; the day before and the day after; and ``OTHERS``. A document that is
not held is compared on its own dates too, on the day from which it is taken to have begun, and on that
from which a list without a day leaves its end open. A result is all of it: status, since when, by what,
what is to come, what may be, the notes word for word, what replaced it, and for a document the
amendments that are not placed, and whether it may only begin later.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
from functools import partial
from itertools import batched
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "index"))

from bundle_sources import CORPUS, FIXTURE, SOURCES, Source, plain_index

from inforce.graph.late_end import next_july
from inforce.graph.later import years_after
from inforce.graph.status import Graph
from inforce.index.bundle import read_files
from inforce.index.chunker import embedder_role

OUT = ROOT / "web" / ".data"
APP = ROOT / "web" / "public" / "bundle"
AMENDED = next(s for s in SOURCES if s.name == "amended")
NAMES = {"small": FIXTURE, "doubt": AMENDED, "corpus": Source("corpus", CORPUS)}
# ten days on which nothing changes in the rules held, spread over the years and beyond the last
OTHERS = tuple(date.fromisoformat(d) for d in (
    "1943-02-28", "1956-06-15", "1969-07-19", "1978-02-03", "1988-02-29", "1996-08-14",
    "2004-02-29", "2013-05-05", "2021-09-09", "2035-12-31"))
DAY = timedelta(1)
WORKERS = 2  # processes at a time: the corpus takes minutes with one


def _around(days: set[date]) -> set[date]:
    return {d + n * DAY for d in days for n in (-1, 0, 1)}


def _asked(graph: Graph, doc_id: str) -> set[date]:
    """The days from which a list without a day may leave it open if a document still applied."""
    used, amended = graph.in_use(doc_id), graph.last_amended.get(doc_id)
    return ({next_july(used)} if used else set()) | ({amended + DAY} if amended else set())


def _days(graph: Graph, files: dict[str, Any]) -> set[date]:
    said = {e[k] for e in files["graph"]["edges"] for k in ("effective", "observed", "deemed_until")}
    said |= {d[k] for d in files["docs"] for k in ("issued", "effective", "version_date", "wording_date")}
    said |= {x[k] for x in files["graph"]["document_amendments"] for k in ("effective", "ended")}
    days = {date.fromisoformat(d) for d in said if d is not None}
    days |= {*graph.added_later.values(), *graph.last_endnote.values()}
    days |= {graph.question_from[i] for i in graph.docs if i in graph.question_from}
    days |= {x.day or years_after(graph.issue_day(i), graph.wait.years) for i, x in graph.firsts.items()}
    days |= {day for i in graph.docs for day in _asked(graph, i)}
    return _around(days) | set(OTHERS)


def _groups(graph: Graph, files: dict[str, Any]) -> list[tuple[list[str], list[date]]]:
    """What is compared together, and when."""
    days = _days(graph, files)
    out = []
    for doc_id, doc in sorted(graph.docs.items()):
        ids = [p.para_id for p in doc.paragraphs]
        turned = [i for i in ids if i in graph.paragraph_changes or i in graph.added_later]
        same = next((i for i in ids if i not in set(turned)), None)
        out.append(([doc_id, *turned, *([same] if same else [])], sorted(days)))
    for stubs in batched(sorted(files["stubs"], key=lambda s: s["id"]), 50):
        own = {date.fromisoformat(d) for s in stubs for d in (s["date"], s["listed_on"]) if d}
        own |= {turn for s in stubs if (day := graph.issue_day(s["id"]))
                for turn in (years_after(day, graph.wait.years), next_july(day))}
        own |= {day for s in stubs for day in _asked(graph, s["id"])}
        own |= {graph.question_from[s["id"]] for s in stubs if s["id"] in graph.question_from}
        out.append(([s["id"] for s in stubs], sorted(days | _around(own))))
    return out


def result(graph: Graph, node: str, on: date) -> dict[str, Any]:
    out = {"node": node, **graph.status_on(node, on).to_dict(),
           "successors": graph.successors(node, on)}
    if graph.doc_of(node) == node:
        out["amendments"] = [a.to_dict() for a in graph.document_amendments(node, on)]
        out["may_begin_later"] = graph.may_begin_later(node, on)
    return out


def line(value: dict[str, Any]) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def _hashes(name: str, group: tuple[list[str], list[date]]) -> list[str]:
    """Of each day of a group, the hash of all that is said of its nodes."""
    graph, (nodes, days) = NAMES[name].graph(), group
    return [hashlib.sha256(b"\n".join(line(result(graph, n, on)) for n in nodes)).hexdigest()[:16] for on in days]


def write(name: str) -> dict[str, Any]:
    source, folder = NAMES[name], OUT / name
    folder.mkdir(parents=True, exist_ok=True)
    if source is NAMES["corpus"]:
        bundle = APP
    else:
        bundle = folder / "bundle"
        # only what the files say of the model is read
        model = SimpleNamespace(role=embedder_role(), dim=384)
        source.write(bundle, index=plain_index(source.snap(), model))
    manifest, raw = read_files(bundle)
    files = {k: json.loads(v) for k, v in raw.items() if k in ("docs", "stubs", "graph")}
    graph = source.graph()
    said = {"index_hash": manifest["index_hash"], "results": 0, "groups": []}
    groups = _groups(graph, files)
    # no group needs another, and each process builds the graph once for itself
    with ProcessPoolExecutor(WORKERS) as pool:
        found = list(pool.map(partial(_hashes, name), groups))
    for (nodes, days), hashes in zip(groups, found, strict=True):
        said["groups"].append({"nodes": nodes, "days": [d.isoformat() for d in days],
                               "sha256": hashes})
        said["results"] += len(nodes) * len(days)
    (folder / "python.json").write_text(json.dumps(said), encoding="utf-8")
    return said


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("names", nargs="*", metavar="NAME", help=", ".join(NAMES))
    parser.add_argument("--show", nargs=2, metavar=("ID", "DATE"),
                        help="print what Python says of one document or paragraph on a day")
    args = parser.parse_args(argv)
    if unknown := set(args.names) - set(NAMES):
        parser.error(f"there is no {', '.join(sorted(unknown))}")
    for name in args.names or ("small", "doubt"):
        if args.show:
            node, on = args.show
            print(line(result(NAMES[name].graph(), node, date.fromisoformat(on))).decode())
            continue
        said = write(name)
        print(f"{name}: {len(said['groups'])} groups, {said['results']:,} results, "
              f"bundle {said['index_hash'][:12]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
