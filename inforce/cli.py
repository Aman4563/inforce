from contextlib import contextmanager

import typer

app = typer.Typer(
    help="inforce: which RBI rules are in force on a given date.", no_args_is_help=True
)
models_app = typer.Typer(help="Pinned retrieval models (models.lock.json).", no_args_is_help=True)
app.add_typer(models_app, name="models")


@app.command()
def version() -> None:
    """Print the version."""
    from inforce import __version__

    typer.echo(__version__)


@models_app.command("fetch")
def models_fetch(
    dest: str = typer.Option(".models", help="Destination folder."),
    variants: bool = typer.Option(False, help="Also fetch the spike's other ONNX dtypes."),
) -> None:
    """Download the pinned model files and check their sha256."""
    from inforce import models_lock

    paths = models_lock.fetch(dest=dest, variants=variants)
    typer.echo(f"{len(paths)} files ok")


fetch_app = typer.Typer(help="Fetch RBI pages politely (corpus.lock).", no_args_is_help=True)
app.add_typer(fetch_app, name="fetch")

EXIT_BLOCKED = 3
EXIT_TOO_MANY = 4


@fetch_app.command("rbi")
def fetch_rbi(
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Fetch the listing pages only and report the selection. The listing pages are "
        "still recorded in the lock and in data/raw/.",
    ),
    lock_path: str = typer.Option("corpus.lock", "--lock", help="corpus.lock path."),
    raw_dir: str = typer.Option("data/raw", "--raw-dir", help="Raw page folder (gitignored)."),
    report_path: str = typer.Option(
        "data/cache/fetch-report.json", "--report", help="Where to write the fetch report."
    ),
    max_pages: int = typer.Option(266, "--max-pages", help="Stop (exit 4) above this many."),
) -> None:
    """Fetch the listings and the lens pages.

    Exit 3 if RBI blocks, 4 if too many pages, 1 if a listing is unavailable or the run fails.
    """
    import json
    from pathlib import Path

    from inforce.ingest import fetch
    from inforce.ingest.http import Blocked
    from inforce.ingest.lock import Lock

    def write(report: fetch.FetchReport) -> str:
        text = json.dumps(report.to_dict(), indent=2, sort_keys=True, ensure_ascii=False)
        out = Path(report_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
        return text

    lock = Lock.load(lock_path, raw_dir=raw_dir)
    client = fetch.make_client()
    code = 0
    try:
        report = fetch.run_fetch(
            client, lock, Path(raw_dir), dry_run=dry_run, max_pages=max_pages,
            today=fetch.today_ist(),
        )
    except Blocked as exc:
        report, code = exc.report, EXIT_BLOCKED
        typer.echo(f"stopped: blocked by RBI at {exc.url}", err=True)
    except fetch.TooMany as exc:
        report, code = exc.report, EXIT_TOO_MANY
        typer.echo(f"stopped: {exc}; nothing beyond the listings was fetched", err=True)
    except fetch.ListingUnavailable as exc:
        report, code = exc.report, 1
        typer.echo(f"stopped: {exc}; no document was fetched", err=True)
    except Exception as exc:
        # any other stop (e.g. the network is down after retries): never leave a stale report
        if getattr(exc, "report", None) is not None:
            write(exc.report)
        raise
    finally:
        client.close()
    typer.echo(write(report))
    if code:
        raise typer.Exit(code)


@fetch_app.command("faq")
def fetch_faq_cmd(
    url: str = typer.Option(None, "--url", help="FAQ page URL; default the NBFC FAQ constant."),
    raw_dir: str = typer.Option("data/raw", "--raw-dir", help="Raw page folder (gitignored)."),
    lock_path: str = typer.Option("corpus.lock", "--lock", help="corpus.lock path."),
) -> None:
    """Fetch the "All you wanted to know about NBFCs" FAQ page once and save it to data/raw/.

    One polite GET with the challenge check, recorded in corpus.lock like every other RBI page. If the lock already holds the FAQ and its save is present, nothing is fetched. This
    spends the capped, owner-approved download budget: run it only with the owner's go-ahead. Exit
    3 if RBI blocks, 1 otherwise.
    """
    from inforce.eval.candidates import FAQ_URL, fetch_faq
    from inforce.ingest import fetch
    from inforce.ingest.http import Blocked
    from inforce.ingest.lock import Lock

    lock = Lock.load(lock_path, raw_dir=raw_dir)
    client = fetch.make_client()
    try:
        path = fetch_faq(client, lock, url=url or FAQ_URL, today=fetch.today_ist())
    except Blocked as exc:
        typer.echo(f"stopped: blocked by RBI at {exc.url}", err=True)
        raise typer.Exit(EXIT_BLOCKED) from None
    except (ValueError, OSError) as exc:
        typer.echo(f"refused: {exc}", err=True)
        raise typer.Exit(1) from None
    finally:
        client.close()
    typer.echo(f"saved {path}")


@fetch_app.command("import")
def fetch_import(
    file: str = typer.Argument(..., help="A page saved from a browser."),
    doc_id: str = typer.Option(..., "--doc-id", help="e.g. rbi:nt:12848"),
    url: str = typer.Option(..., "--url", help="The page's www.rbi.org.in URL."),
    etag: str = typer.Option(None, "--etag", help="ETag to record; default: keep the old one."),
    last_modified: str = typer.Option(
        None, "--last-modified", help="Last-Modified to record; default: keep the old one."
    ),
    lock_path: str = typer.Option("corpus.lock", "--lock", help="corpus.lock path."),
    raw_dir: str = typer.Option("data/raw", "--raw-dir", help="Raw page folder (gitignored)."),
) -> None:
    """Add a page the owner saved by hand. Challenge pages are refused (exit 3)."""
    from inforce.ingest import fetch
    from inforce.ingest.http import Blocked
    from inforce.ingest.lock import Lock

    lock = Lock.load(lock_path, raw_dir=raw_dir)
    try:
        state = fetch.import_page(
            lock, file, doc_id=doc_id, url=url, today=fetch.today_ist(),
            etag=etag, last_modified=last_modified,
        )
    except Blocked:
        typer.echo(f"refused: {file} is an RBI challenge page, not the document", err=True)
        raise typer.Exit(EXIT_BLOCKED) from None
    except (ValueError, OSError) as exc:  # ContentError is a ValueError
        typer.echo(f"refused: {exc}", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"{doc_id}: {state}")


@fetch_app.command("rehash")
def fetch_rehash(
    doc_key: str = typer.Argument(..., help="e.g. rbi:list:md"),
    lock_path: str = typer.Option("corpus.lock", "--lock", help="corpus.lock path."),
    raw_dir: str = typer.Option("data/raw", "--raw-dir", help="Raw page folder (gitignored)."),
) -> None:
    """Recompute a page's content_sha256 from its raw file (offline; nothing else changes)."""
    from inforce.ingest import fetch
    from inforce.ingest.lock import Lock

    lock = Lock.load(lock_path, raw_dir=raw_dir)
    try:
        changed = fetch.rehash(lock, doc_key)
    except (ValueError, OSError) as exc:
        typer.echo(f"refused: {exc}", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"{doc_key}: content_sha256 {'updated' if changed else 'unchanged'}")


@app.command("parse")
def parse(
    lock_path: str = typer.Option("corpus.lock", "--lock", help="corpus.lock path."),
    raw_dir: str = typer.Option("data/raw", "--raw-dir", help="Raw page folder (gitignored)."),
    out: str = typer.Option("data/snapshot/rbi", "--out", help="Snapshot folder to write."),
    sqlite: str = typer.Option("data/inforce.sqlite", "--sqlite", help="SQLite copy to rebuild."),
) -> None:
    """Parse the held lens pages into the verbatim snapshot (no network).

    parsed.json, written beside the pages, says which code read them.
    Writes only sources with redistribute: true. A page with a title and no text ("empty")
    or with no issue date to read ("unparsed") is listed with the reason and kept as a graph
    node, not a document. Exit 1 if a listing is not held, a page
    fails to parse or no lens page is held; exit 2 if the source is not redistributable.
    Nothing is written then.
    """
    import json

    from inforce.ingest.lock import Lock
    from inforce.store import MissingListings, parse_and_write

    lock = Lock.load(lock_path, raw_dir=raw_dir)
    try:
        report = parse_and_write(lock, out, sqlite)
    except MissingListings as exc:
        typer.echo(f"stopped: {exc}", err=True)
        raise typer.Exit(1) from None
    typer.echo(json.dumps(report.to_dict(), indent=2, sort_keys=True, ensure_ascii=False))
    if report.withheld == "errors":
        typer.echo(f"stopped: {len(report.errors)} pages failed to parse", err=True)
        raise typer.Exit(1)
    if report.withheld == "redistribute":
        typer.echo(
            "stopped: the rbi source has redistribute: false in config/sources.json; "
            "nothing written",
            err=True,
        )
        raise typer.Exit(2)
    if report.withheld == "no_docs":
        typer.echo("stopped: no lens page is held in the raw folder; nothing written", err=True)
        raise typer.Exit(1)


@app.command("stats")
def stats(
    snapshot: str = typer.Option(
        "data/snapshot/rbi", "--snapshot", help="Snapshot folder to measure."
    ),
    max_tokens: int = typer.Option(350, "--max-tokens", help="Chunk limit in embedder tokens."),
) -> None:
    """Print corpus sizes as JSON: documents, words, tokens, chunks and index size estimates.

    Reads the snapshot and the pinned tokenizer only (no network). Exit 1 if there is no
    snapshot, or if the tokenizer is not fetched or does not match its pin.
    """
    import json
    from pathlib import Path

    from inforce.models_lock import ModelHashError
    from inforce.stats import corpus_stats

    if not (Path(snapshot) / "docs.jsonl").exists():
        typer.echo(f"no snapshot at {snapshot}: run `inforce parse` first", err=True)
        raise typer.Exit(1)
    try:
        out = corpus_stats(snapshot, max_tokens=max_tokens)
    except (FileNotFoundError, ModelHashError) as exc:
        typer.echo(f"stopped: {exc}", err=True)
        raise typer.Exit(1) from None
    typer.echo(json.dumps(out, indent=2, sort_keys=True, ensure_ascii=False))


graph_app = typer.Typer(
    help="The supersession graph: stubs, lists and edges.", no_args_is_help=True
)
app.add_typer(graph_app, name="graph")


@graph_app.command("build")
def graph_build(
    snapshot: str = typer.Option("data/snapshot/rbi", "--snapshot", help="Snapshot folder."),
    lock_path: str = typer.Option("corpus.lock", "--lock", help="corpus.lock path."),
    raw_dir: str = typer.Option("data/raw", "--raw-dir", help="Raw page folder (gitignored)."),
    decisions: str = typer.Option(
        "config/amendments.md", "--amendments",
        help="A person's checklist of what an amendment amends; only ticked lines count."),
) -> None:
    """Build stubs.jsonl, lists.jsonl and edges.jsonl from the snapshot and the held listing
    pages (no network), with graph.json, which says what they were made from, and print a JSON
    report: edges by type and provenance, edges whose dst is a ref or link stub, and the DoR rows
    assigned to notice 13170 against its count.

    Edges that are inferred or reviewed are kept as they are. Exit 1, writing nothing, if
    any explicit or withdrawn edge fails verification, if the two ids of one RBI page
    (rbi:md:N and rbi:nt:N) have unlike statuses on some date, if a document that looks like
    an amendment, or one that RBI's list of amendments or an endnote of a held Direction names,
    has neither an edge nor an entry in the report's log, if a ticked line of the
    checklist cannot be read, or if the snapshot or a listing page is missing.
    """
    import json
    from pathlib import Path

    from inforce.graph import MissingListings, build_graph, load_amendment_list, load_lists
    from inforce.graph.amendment_list import read_decisions
    from inforce.graph.stamp import stamp
    from inforce.ingest.lock import Lock
    from inforce.store import read_snapshot, write_graph

    if not (Path(snapshot) / "docs.jsonl").exists():
        typer.echo(f"no snapshot at {snapshot}: run `inforce parse` first", err=True)
        raise typer.Exit(1)
    snap = read_snapshot(snapshot)
    try:
        lock = Lock.load(lock_path, raw_dir=raw_dir)
        lists, rows = load_lists(lock)
        listed = load_amendment_list(lock)
    except MissingListings as exc:
        typer.echo(f"stopped: {exc}", err=True)
        raise typer.Exit(1) from None
    snap.lists = lists
    try:
        decided = read_decisions(decisions, {d.doc_id for d in snap.docs})
    except ValueError as exc:
        typer.echo(f"stopped: {exc}", err=True)
        raise typer.Exit(1) from None
    result = build_graph(snap, rows, previous=snap.edges, decided=decided, listed=listed)
    unaccounted = result.report["amendments"]["unaccounted"]
    unlike = [x for x in result.report["page_pairs"] if x["disagree_on"]]
    if not result.failed and not unlike and not unaccounted:
        snap.edges = result.edges
        snap.stamp = stamp(snap, lock.entries, decisions)
        write_graph(snap, snapshot)
        result.report["written"] = True
    typer.echo(json.dumps(result.report, indent=2, sort_keys=True, ensure_ascii=False))
    if result.failed:
        typer.echo(
            f"stopped: {len(result.failed)} edges failed verification; nothing written",
            err=True,
        )
    for x in unlike:
        typer.echo(f"stopped: {x['md']} and {x['nt']} have one page number and their statuses "
                   f"differ on {x['disagree_on']}; nothing written", err=True)
    for doc_id in unaccounted:
        typer.echo(f"stopped: {doc_id} is an amendment, or looks like one, and has neither an "
                   "edge nor an entry in the log; nothing written", err=True)
    if result.failed or unlike or unaccounted:
        raise typer.Exit(1)
    for e in result.report["inferred_unverified"]:
        if e["review"] == "confirmed":
            typer.echo(f"confirmed edge {e['edge_id']} no longer verifies and does not count: "
                       f"{e['reasons'][0]}", err=True)


edges_app = typer.Typer(
    help="Owner work on the graph: inferred proposals, review, precision, hand edits.",
    no_args_is_help=True,
)
app.add_typer(edges_app, name="edges")

SNAPSHOT_OPT = typer.Option("data/snapshot/rbi", "--snapshot", help="Snapshot folder.")
DATE_OPT = typer.Option(
    None, "--date", help="The day of the edit (YYYY-MM-DD); default today in Asia/Kolkata."
)


def _snapshot_or_exit(snapshot: str):
    from pathlib import Path

    from inforce.store import read_snapshot

    if not (Path(snapshot) / "docs.jsonl").exists():
        typer.echo(f"no snapshot at {snapshot}: run `inforce parse` first", err=True)
        raise typer.Exit(1)
    if not (Path(snapshot) / "edges.jsonl").exists():
        typer.echo(f"no edges at {snapshot}: run `inforce graph build` first", err=True)
        raise typer.Exit(1)
    return read_snapshot(snapshot)


def _day(value: str | None):
    from datetime import date

    from inforce.ingest.fetch import today_ist

    if value is None:
        return date.fromisoformat(today_ist())
    try:
        return date.fromisoformat(value)
    except ValueError:
        typer.echo(f"--date {value!r} is not YYYY-MM-DD", err=True)
        raise typer.Exit(1) from None


def _refused(exc) -> None:
    typer.echo("refused, nothing written:", err=True)
    for reason in exc.reasons:
        typer.echo(f"  - {reason}", err=True)
    raise typer.Exit(1)


def _write_edit(snapshot: str, edges, record) -> None:
    import json

    from inforce.graph.owner import append_log
    from inforce.store import write_edges

    write_edges(edges, snapshot)
    append_log(snapshot, record)
    typer.echo(json.dumps(record, sort_keys=True, ensure_ascii=False))


@edges_app.command("add")
def edges_add(
    type: str = typer.Option(..., "--type", help="Edge type, such as SUPERSEDES."),
    src: str = typer.Option(..., "--src", help="The acting node: a paragraph id for a clause."),
    dst: str = typer.Option(..., "--dst", help="The affected node."),
    quote: str = typer.Option(..., "--quote", help="Verbatim text from src's document."),
    anchor: str = typer.Option(
        None, "--anchor", help="A paragraph of src's document to point at, such as a chapter "
        "heading. Not part of the quote."
    ),
    provenance: str = typer.Option(
        "inferred", "--provenance", help="inferred (a link you draw) or explicit (the text "
        "states it)."
    ),
    effective: str = typer.Option(
        None, "--effective", help="YYYY-MM-DD; default src's document's effective date, else "
        "its issue date."
    ),
    snapshot: str = SNAPSHOT_OPT,
    on: str = DATE_OPT,
) -> None:
    """Write a hand-made edge, confirmed. It is verified first: exit 1, writing nothing, if
    it does not verify or names a ref stub."""
    from datetime import date

    from inforce.graph.owner import EdgeRefused, add, owner_edge

    if provenance not in ("inferred", "explicit"):
        typer.echo("--provenance must be inferred or explicit", err=True)
        raise typer.Exit(1)
    snap = _snapshot_or_exit(snapshot)
    day = _day(on)
    try:
        eff = date.fromisoformat(effective) if effective else None
    except ValueError:
        typer.echo(f"--effective {effective!r} is not YYYY-MM-DD", err=True)
        raise typer.Exit(1) from None
    try:
        edge = owner_edge(snap, type=type, src=src, dst=dst, quote=quote, on=day,
                          provenance=provenance, effective=eff, anchor=anchor)
        edges, record = add(snap, edge, day)
    except EdgeRefused as exc:
        _refused(exc)
    except ValueError as exc:  # an unknown edge type
        typer.echo(f"refused, nothing written: {exc}", err=True)
        raise typer.Exit(1) from None
    _write_edit(snapshot, edges, record)


@edges_app.command("drop")
def edges_drop(
    edge_id: str = typer.Argument(..., help="The edge to reject."),
    snapshot: str = SNAPSHOT_OPT,
    on: str = DATE_OPT,
) -> None:
    """Reject an edge: it stays in edges.jsonl as rejected, so no rebuild or proposal brings
    it back, and it never changes a status. Exit 1 if there is no such edge."""
    from inforce.graph.owner import EdgeRefused, drop

    snap = _snapshot_or_exit(snapshot)
    try:
        edges, record = drop(snap, edge_id, _day(on))
    except EdgeRefused as exc:
        _refused(exc)
    _write_edit(snapshot, edges, record)


@edges_app.command("repoint")
def edges_repoint(
    edge_id: str = typer.Argument(..., help="The edge to move."),
    dst: str = typer.Option(..., "--dst", help="The node it should point at."),
    snapshot: str = SNAPSHOT_OPT,
    on: str = DATE_OPT,
) -> None:
    """Point an edge at another dst: the old edge is rejected and a confirmed copy to the
    new dst is written. The copy is verified first: exit 1, writing nothing, if it fails."""
    from inforce.graph.owner import EdgeRefused, repoint

    snap = _snapshot_or_exit(snapshot)
    try:
        edges, record = repoint(snap, edge_id, dst, _day(on))
    except EdgeRefused as exc:
        _refused(exc)
    _write_edit(snapshot, edges, record)


@edges_app.command("restore")
def edges_restore(
    edge_id: str = typer.Argument(..., help="The rejected edge to take back."),
    snapshot: str = SNAPSHOT_OPT,
    on: str = DATE_OPT,
) -> None:
    """Take back a rejection: the edge is confirmed and counts again. It is verified first:
    exit 1, writing nothing, if it does not verify or was not rejected."""
    from inforce.graph.owner import EdgeRefused, restore

    snap = _snapshot_or_exit(snapshot)
    try:
        edges, record = restore(snap, edge_id, _day(on))
    except EdgeRefused as exc:
        _refused(exc)
    _write_edit(snapshot, edges, record)


@edges_app.command("propose")
def edges_propose(
    backend: str = typer.Option(..., "--backend", help="claude or ollama."),
    snapshot: str = SNAPSHOT_OPT,
    cache_dir: str = typer.Option("data/cache/llm", "--cache-dir", help="LLM answer cache."),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Count the candidates and stop: no model call, no write."
    ),
    on: str = DATE_OPT,
) -> None:
    """Ask the model which withdrawn instruction each unnamed repeal clause carried
    forward. Verified answers are written as proposed inferred SUPERSEDES edges, which show
    as "possible" until reviewed; every answer goes to proposals.jsonl, and the pairs the
    rule leaves out go to not_asked.jsonl with the reason."""
    import json
    from pathlib import Path

    from inforce.graph.infer import (
        merge_edges,
        not_asked_counts,
        pairings,
        propose,
        write_not_asked,
        write_proposals,
    )
    from inforce.graph.status import Graph
    from inforce.llm import LLMConfigError
    from inforce.store import write_edges

    if backend not in ("claude", "ollama"):
        typer.echo("--backend must be claude or ollama", err=True)
        raise typer.Exit(1)
    snap = _snapshot_or_exit(snapshot)
    day = _day(on)
    cands, skipped = pairings(snap, Graph(snap))
    if dry_run:
        from inforce.llm import BATCH_SIZE

        typer.echo(json.dumps({
            "candidates": len(cands),
            "clauses": len({c.clause_para for c in cands}),
            "old_nodes": len({c.old for c in cands}),
            "batches": -(-len(cands) // BATCH_SIZE),
            "not_asked": not_asked_counts(skipped),
        }, sort_keys=True))
        return
    try:
        res = propose(cands, backend, snap=snap, cache_dir=Path(cache_dir),  # type: ignore[arg-type]
                      run_date=day.isoformat())
    except LLMConfigError as exc:
        typer.echo(f"{exc}; nothing written", err=True)
        raise typer.Exit(1) from None
    for rec in res.records:
        if rec["status"] == "refused":
            typer.echo(f"refused {rec['new']} -> {rec['old']}: {rec['reasons'][0]}", err=True)
    edges, merged = merge_edges(snap.edges, res.edges)
    write_edges(edges, snapshot)
    write_proposals(snapshot, res.records)
    write_not_asked(snapshot, skipped)
    typer.echo(json.dumps({**res.counts, **merged}, sort_keys=True))


@edges_app.command("not-asked")
def edges_not_asked(snapshot: str = SNAPSHOT_OPT) -> None:
    """List what `propose` does not ask about, one JSON line per old document: the clauses it
    was not paired with, by reason. No model call, no write. A document listed here is
    withdrawn; whether a Direction carried it forward is simply not known."""
    import json

    from inforce.graph.infer import not_asked_counts, pairings
    from inforce.graph.status import Graph

    snap = _snapshot_or_exit(snapshot)
    _, skipped = pairings(snap, Graph(snap))
    for n in skipped:
        typer.echo(json.dumps(n.to_dict(), sort_keys=True, ensure_ascii=False))
    typer.echo(json.dumps(not_asked_counts(skipped), sort_keys=True), err=True)


@edges_app.command("review")
def edges_review(
    sample_explicit: int = typer.Option(
        0, "--sample-explicit", help="Then check this many asserted edges, drawn at random."
    ),
    seed: int = typer.Option(4563, "--seed", help="Seed for the sample."),
    snapshot: str = SNAPSHOT_OPT,
    on: str = DATE_OPT,
) -> None:
    """Confirm (y), reject (n) or skip (s) each proposed edge, and each rejected one whose
    evidence has changed since; q quits. Every edge is verified before it is shown and again
    before a y is written, and every decision is saved at once."""
    import json
    from dataclasses import asdict

    from inforce.graph.review import review_session

    _snapshot_or_exit(snapshot)
    stats = review_session(snapshot, on=_day(on), sample_explicit=sample_explicit, seed=seed)
    typer.echo(json.dumps(asdict(stats), sort_keys=True))


@edges_app.command("report")
def edges_report(snapshot: str = SNAPSHOT_OPT) -> None:
    """Precision of the model's proposals as reviewed, and of the asserted-edge sample."""
    import json

    from inforce.graph.infer import read_proposals
    from inforce.graph.review import precision_report, read_sample

    snap = _snapshot_or_exit(snapshot)
    report = precision_report(snap.edges, read_proposals(snapshot), read_sample(snapshot))
    typer.echo(json.dumps(report, indent=2, sort_keys=True))


index_app = typer.Typer(help="The search index and what goes into it.", no_args_is_help=True)
app.add_typer(index_app, name="index")


def _docs_or_exit(snapshot: str):
    from pathlib import Path

    from inforce.store import read_snapshot

    if not (Path(snapshot) / "docs.jsonl").exists():
        typer.echo(f"no snapshot at {snapshot}: run `inforce parse` first", err=True)
        raise typer.Exit(1)
    return read_snapshot(snapshot)


@index_app.command("build")
def index_build(
    variant: str = typer.Option(
        "breadcrumb", "--variant", help="text, breadcrumb, breadcrumb_llm or all."
    ),
    snapshot: str = SNAPSHOT_OPT,
    cache_dir: str = typer.Option("data/cache/index", "--cache-dir", help="Index folder."),
) -> None:
    """Build the search index and print one JSON line per variant. A finished index is kept and
    read again until the snapshot or the code changes. The first build embeds every chunk
    (minutes). Exit 1 if a variant cannot be built; with `all`, the others still are."""
    import json

    from inforce.index.build import MissingContext, build_index
    from inforce.index.passages import VARIANTS, UnreviewedPage

    if variant not in (*VARIANTS, "all"):
        typer.echo(f"--variant must be {', '.join(VARIANTS)} or all", err=True)
        raise typer.Exit(1)
    snap = _docs_or_exit(snapshot)
    failed = False
    for v in VARIANTS if variant == "all" else (variant,):
        try:
            idx = build_index(snap, v, snapshot_dir=snapshot, cache_dir=cache_dir)
        except (MissingContext, UnreviewedPage) as exc:
            typer.echo(f"{v} not built: {exc}", err=True)
            failed = True
            continue
        typer.echo(json.dumps({
            "variant": v, "chunks": len(idx.chunks), "documents": len(idx.doc_chunks),
            "terms": len(idx.bm25.vocab), "references": len(idx.refs), "cached": idx.cache_hit,
        }))
    if failed:
        raise typer.Exit(1)


@index_app.command("llm-context")
def index_llm_context(
    backend: str = typer.Option(..., "--backend", help="claude or ollama."),
    snapshot: str = SNAPSHOT_OPT,
    cache_dir: str = typer.Option("data/cache/llm", "--cache-dir", help="LLM answer cache."),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Count the calls and stop: no model call, no write."
    ),
) -> None:
    """Have a model write one or two sentences of search context per chunk, into
    llm_context.jsonl in the snapshot folder. For an offline comparison only: never shown and
    never in the web app's bundle. Exit 1 if any chunk is left without one; a rerun asks only
    for what the cache does not hold."""
    import json

    from inforce.index import llm_context
    from inforce.index.chunker import load_tokenizer
    from inforce.llm import LLMConfigError

    if backend not in ("claude", "ollama"):
        typer.echo("--backend must be claude or ollama", err=True)
        raise typer.Exit(1)
    snap = _docs_or_exit(snapshot)
    tok = load_tokenizer()
    if dry_run:
        typer.echo(json.dumps(llm_context.plan(snap, tok), sort_keys=True))
        return
    try:
        res = llm_context.generate(snap, backend, tok=tok, out_dir=snapshot,  # type: ignore[arg-type]
                                   cache_dir=cache_dir)
    except LLMConfigError as exc:
        typer.echo(f"{exc}; nothing written", err=True)
        raise typer.Exit(1) from None
    typer.echo(json.dumps(res.counts, sort_keys=True))
    for chunk_id, why in res.failed.items():
        typer.echo(f"no context for {chunk_id}: {why}", err=True)
    if res.failed:
        raise typer.Exit(1)


@index_app.command("sizes")
def index_sizes_cmd(
    snapshot: str = SNAPSHOT_OPT,
    cache_dir: str = typer.Option("data/cache/emb", "--cache-dir", help="Passage vector cache."),
) -> None:
    """Build each index variant and print its file sizes, raw and gzip, against the download
    caps, as JSON. Embeds every chunk the first time (minutes); vectors are cached. Exit 1 if
    there is no snapshot."""
    import json

    from inforce.index.sizes import index_sizes

    _docs_or_exit(snapshot)
    typer.echo(json.dumps(index_sizes(snapshot, cache_dir=cache_dir), indent=2))


bundle_app = typer.Typer(help="The data files the web app loads.", no_args_is_help=True)
app.add_typer(bundle_app, name="bundle")


@bundle_app.command("build")
def bundle_build(
    snapshot: str = SNAPSHOT_OPT,
    out: str = typer.Option("web/public/bundle", "--out", help="Folder to write (gitignored)."),
    quotes: str = typer.Option(
        "config/quotes.json", "--quotes", help="The sentences of RBI's that may be quoted."),
    search_words: str = typer.Option(
        "config/search_words.json", "--search-words", help="Our words on the subjects of the rules."),
    evaluation: str | None = typer.Option(
        None, "--eval", help="Figures of an evaluation to include (JSON; named numbers only)."),
    cache_dir: str = typer.Option("data/cache/index", "--cache-dir", help="Index folder."),
) -> None:
    """Write the web app's data files and print their sizes as JSON, and which rules in force or
    issued since 2025 have no search words. The files hold dates, statuses, references, links between
    rules, search words of ours and vectors, and no RBI text but the quotes. Exit 1, writing nothing, if
    the graph is not of these pages and this code, if a link does not verify, if a file would hold 8
    words in a row from a held page, if a quote breaks a limit, if a search word is not in the rule, if
    the evaluation file holds more than the named figures, if the files are too large, or if the folder
    holds something else."""
    import json
    from datetime import date

    from inforce.config import load_sources
    from inforce.graph.status import Graph
    from inforce.index.build import build_index
    from inforce.index.bundle import build_bundle, check_graph
    from inforce.index.bundle_check import BundleError, read_quotes
    from inforce.index.passages import UnreviewedPage
    from inforce.index.search_words import read_search_words, wanted

    snap = _snapshot_or_exit(snapshot)
    try:
        chosen, words = read_quotes(quotes), read_search_words(search_words)
        check_graph(snap)  # takes seconds, and an index can take minutes
        idx = build_index(snap, "breadcrumb", snapshot_dir=snapshot, cache_dir=cache_dir)
        graph = Graph(snap)
        manifest = build_bundle(
            snap, graph, idx, load_sources(), out, quotes=chosen, search_words=words, eval_json=evaluation)
    except (BundleError, UnreviewedPage) as exc:
        typer.echo(f"stopped: {exc}", err=True)
        raise typer.Exit(1) from None
    read_on = min((x.fetched_on for x in snap.lists if x.fetched_on), default=date.max)
    typer.echo(json.dumps({
        "out": out, "index_hash": manifest["index_hash"], "counts": manifest["counts"],
        "search_words": {"rules": len(words), "entries": sum(map(len, words.values())),
                         "rules_without": [i for i in wanted(graph, read_on) if i not in words]},
        "files": {k: {"path": f["path"], "bytes": f["bytes"], "raw_bytes": f["raw_bytes"]}
                  for k, f in manifest["files"].items()},
    }, indent=2))


gold_app = typer.Typer(help="The gold question set: drafting, the owner's review and its checks.",
                       no_args_is_help=True)
app.add_typer(gold_app, name="gold")

# The owner's folder holds RBI's text, so git ignores it. The public file is made from it.
GOLD_ITEMS_OPT = typer.Option("eval/gold/items.jsonl", "--items", help="The public question set.")
ACCEPTED_OPT = typer.Option("data/gold/accepted.jsonl", "--accepted",
                            help="The answers the owner accepted (gitignored).")
REJECTED_OPT = typer.Option("data/gold/rejected.jsonl", "--rejected", help="The drafts the owner "
                            "rejected, with the reason (gitignored).")
COPY_OPT = typer.Option("~/inforce-answers", "--copy-to", metavar="FOLDER", help="Where the folder of "
                        "the accepted answers is copied when the session ends, each time to a new "
                        "folder in this one.")


@contextmanager
def _gold_session():
    """Say in one line why a command on the gold set cannot start or go on, and stop there."""
    from inforce.eval.files import BadFile, Busy
    from inforce.eval.review import NoAnswer, NoTerminal

    try:
        yield
    except (BadFile, Busy, NoAnswer, NoTerminal, OSError) as exc:
        typer.echo(f"stopped: {exc}", err=True)
        raise typer.Exit(1) from None


@gold_app.command("validate")
def gold_validate(
    items_path: str = GOLD_ITEMS_OPT,
    accepted_path: str = ACCEPTED_OPT,
    rejected_path: str = REJECTED_OPT,
    snapshot: str = typer.Option("data/snapshot/rbi", "--snapshot", help="Snapshot folder."),
    files_only: bool = typer.Option(
        False, "--files-only", help="Check the public file by itself, on a machine that holds no "
        "pages."),
) -> None:
    """Check the question set. The public file: its form, no question twice, no type over its quota.
    With the pages at hand also that every quote still stands where the file says, was in force on
    its date and is in no question or answer. And where the owner's answers are: that they are
    undamaged, and that what is public is what the owner accepted. Exit 1 on any error."""
    from pathlib import Path

    from inforce.eval import public
    from inforce.eval.files import read_records
    from inforce.eval.gold import GoldItem, check_set

    with _gold_session():
        if not Path(items_path).exists():
            typer.echo(f"stopped: no gold items file at {items_path}", err=True)
            raise typer.Exit(1)
        own = not files_only and any(Path(p).exists() for p in (accepted_path, rejected_path))
        records = read_records(items_path)
        accepted = [GoldItem.from_dict(r) for r in read_records(accepted_path)] if own else []
        errors = public.check_public(records)
        if own:
            errors += check_set(accepted, read_records(rejected_path))
    said = [f"{len(records)} questions in {items_path}"]
    if (records or accepted) and not files_only:
        snap, graph = _snap_and_graph(snapshot)
        if not errors:
            items, left = public.read_public(items_path, snap)
            errors += left
            errors += [e for es in public.problems(items, snap, graph).values() for e in es]
            errors += [] if left else public.misdrawn(items, snap)
        lost = public.unsound(accepted, snap, graph)
        errors += [e for es in lost.values() for e in es]
        if own:
            sound = {it.id: it for it in accepted if it.id not in lost}
            published = {r.get("id"): r for r in records if isinstance(r, dict)}
            errors += [f"{i}: not an answer the owner accepted, as it stands in {items_path}"
                       for i, r in published.items() if i not in lost
                       and (i not in sound or public.record(sound[i]) != {
                           k: v for k, v in r.items() if k not in public.PARTS})]
            said.append(f"{len(accepted)} accepted, {len(sound)} of them count")
            if waiting := sound.keys() - published.keys():
                said.append(f"{len(waiting)} are not in the public file: `inforce gold export` writes "
                            "them")
        else:
            said.append("not compared with the owner's answers, which are not here")
    elif records:
        said.append("the pages were not read")
    for e in errors:
        typer.echo(e, err=True)
    typer.echo("; ".join(said) + f"; {len(errors)} errors")
    if errors:
        raise typer.Exit(1)


@gold_app.command("export")
def gold_export(
    items_path: str = GOLD_ITEMS_OPT,
    accepted_path: str = ACCEPTED_OPT,
    rejected_path: str = REJECTED_OPT,
    snapshot: str = typer.Option("data/snapshot/rbi", "--snapshot", help="Snapshot folder."),
    done: bool = typer.Option(False, "--done", help="These are all the answers there will be, although "
                              "the set has places left."),
    replace: bool = typer.Option(False, "--replace", help="Write the file although questions of the "
                                 "last export changed or are gone."),
) -> None:
    """Write the public question set from the answers the owner accepted: each question and answer,
    and for each quote its place on the page and its SHA-256, never the text. All of them or none:
    when one does not count, it is named and nothing is written. Nor is anything when a question of
    the last export changed, went to the other part or is gone, until --replace says that this is
    wanted. Which questions are for development is drawn here, over all of them at once, so it waits
    for a full set or for --done."""
    from collections import Counter

    from inforce.eval.files import read_records, session
    from inforce.eval.gold import QUOTAS
    from inforce.eval.public import SIDES, Changed, Unsound, export

    goal = sum(QUOTAS.values())
    with _gold_session(), session(accepted_path, "gold export"):
        accepted = len(read_records(accepted_path))
        if not accepted:
            typer.echo(f"stopped: there is no accepted question at {accepted_path}", err=True)
            raise typer.Exit(1)
        if accepted < goal and not done:
            typer.echo(f"stopped: {accepted} of {goal} questions are accepted, and which of them are "
                       "for development is drawn over all of them at once. If no more will come, "
                       "add --done", err=True)
            raise typer.Exit(1)
        try:
            records, changed = export(accepted_path, rejected_path, items_path,
                                      *_snap_and_graph(snapshot), over=replace)
        except (Unsound, Changed) as exc:
            for e in exc.args:
                typer.echo(e, err=True)
            n = len(exc.args)
            typer.echo(f"stopped: {n} errors, so nothing was written" if isinstance(exc, Unsound) else
                       f"stopped: {n} question{'s' * (n > 1)} of the last export changed or "
                       f"{'are' if n > 1 else 'is'} gone, so nothing was written. If that is wanted, "
                       "add --replace", err=True)
            raise typer.Exit(1) from None
    n = Counter(r["split"] for r in records)
    typer.echo(f"{len(records)} of {goal} questions written to {items_path}: "
               + " and ".join(f"{n[k]} for {side}" for k, side in SIDES.items()))
    by_type = Counter((r["type"], r["split"]) for r in records)
    for kind in QUOTAS:
        typer.echo(f"  {kind}: " + " and ".join(str(by_type[kind, k]) for k in SIDES))
    if groups := Counter(r["group"] for r in records if r["group"]):
        typer.echo(f"{groups.total()} share a rule with another and stay with it: {len(groups)} "
                   f"group{'s' * (len(groups) > 1)}, the largest of {max(groups.values())}")
    if changed:
        typer.echo(f"{len(changed)} of the last export changed or are gone:")
        for line in changed:
            typer.echo(line)


@gold_app.command("stats")
def gold_stats(accepted_path: str = ACCEPTED_OPT) -> None:
    """Print how many answers the owner accepted by type and source, the minutes they took and how
    often a recheck agreed, as JSON."""
    import json

    from inforce.eval.gold import read_items, stats

    try:
        items = read_items(accepted_path)
    except FileNotFoundError:
        typer.echo(f"stopped: no accepted answers at {accepted_path}", err=True)
        raise typer.Exit(1) from None
    typer.echo(json.dumps(stats(items), indent=2, sort_keys=True))


CAND_OPT = typer.Option("data/gold/candidates.jsonl", "--candidates", help="The drafts (gitignored).")


def _edges_or_exit(snapshot: str) -> None:
    from pathlib import Path

    src = Path(snapshot)
    if not (src / "docs.jsonl").exists() or not (src / "edges.jsonl").exists():
        typer.echo(f"stopped: no snapshot with edges at {snapshot}; run `inforce parse` and "
                   "`inforce graph build` first", err=True)
        raise typer.Exit(1)


def _snap_and_graph(snapshot: str):
    from inforce.graph.status import Graph
    from inforce.store import read_snapshot

    _edges_or_exit(snapshot)
    snap = read_snapshot(snapshot)
    return snap, Graph(snap)


@gold_app.command("add")
def gold_add(
    candidates_path: str = CAND_OPT,
    accepted_path: str = ACCEPTED_OPT,
    snapshot: str = typer.Option("data/snapshot/rbi", "--snapshot", help="Snapshot folder, for "
                                 "the code pre-check (skipped when absent)."),
) -> None:
    """Add one of the owner's own questions as a candidate, by interactive prompt. The question is
    the owner's; the answer, citation and date are entered by hand. No model call. The type must be
    a known gold type, and the new candidate is run through the code pre-check (against ``snapshot``
    when it is present) so any schema or in-force problem is shown before it is reviewed. Not while
    a review, recheck or reopen is open: they share one session lock."""
    from inforce.eval.files import session

    with _gold_session(), session(accepted_path, "gold add"):
        _add_by_hand(candidates_path, snapshot)


def _add_by_hand(candidates_path: str, snapshot: str) -> None:
    from datetime import date as _date
    from pathlib import Path

    from inforce.eval.candidates import (
        Candidate,
        add_candidates,
        cand_id,
        code_precheck,
        read_candidates,
    )
    from inforce.eval.gold import TYPES, Citation, make_id

    q = typer.prompt("Question").strip()
    typ = typer.prompt("Type", default="single_fact").strip()
    if typ not in TYPES:
        typer.echo(f"unknown type {typ!r}; must be one of {', '.join(sorted(TYPES))}", err=True)
        raise typer.Exit(1)
    entity = typer.prompt("Entity (nbfc, payments or blank)", default="").strip() or None
    answer = typer.prompt("Answer").strip()
    try:
        as_of = _date.fromisoformat(typer.prompt("As of (YYYY-MM-DD)").strip())
    except ValueError:
        typer.echo("not a date", err=True)
        raise typer.Exit(1) from None
    cites: list[Citation] = []
    if typ != "unanswerable":
        doc_id = typer.prompt("Citation doc_id").strip()
        quote = typer.prompt("Citation quote").strip()
        cites = [Citation(doc_id, quote)]
    trap = None
    if typ == "trap":
        trap = Citation(typer.prompt("trap_source doc_id").strip(),
                        typer.prompt("trap_source quote").strip())
    prov = {"source": "owner", "source_ref": "owner notes", "generator": None,
            "prechecks": {}, "recheck": None}
    cand = Candidate(cand_id=cand_id("owner", q, as_of), id=make_id(q), question=q, type=typ,
                     as_of=as_of, entity=entity, answer=answer, citations=cites, trap_source=trap,
                     provenance=prov)
    src = Path(snapshot)
    if (src / "docs.jsonl").exists() and (src / "edges.jsonl").exists():
        snap, graph = _snap_and_graph(snapshot)
        reasons = code_precheck(cand, snap, graph)
        for r in reasons:
            typer.echo(f"  code pre-check: {r}")  # advisory: the candidate is still written
    else:
        typer.echo(f"  code pre-check skipped: no snapshot at {snapshot}", err=True)
    added = add_candidates([cand], candidates_path)
    typer.echo(f"{'added' if added else 'already there:'} {cand.cand_id}; "
               f"{len(read_candidates(candidates_path))} candidates")


@gold_app.command("review")
def gold_review(
    show_failed: bool = typer.Option(
        False, "--show-failed", help="Also show drafts that fail the code check, last."),
    candidates_path: str = CAND_OPT,
    accepted_path: str = ACCEPTED_OPT,
    rejected_path: str = REJECTED_OPT,
    snapshot: str = typer.Option("data/snapshot/rbi", "--snapshot", help="Snapshot folder."),
    copy_to: str = COPY_OPT,
) -> None:
    """Show the drafted questions one at a time for the owner's decision, one key each: y accept,
    n reject, e edit, s skip, u undo, q quit. Space and b turn the pages of a long one. Every answer
    is saved at once, and the next session goes on where this one stopped. Each session ends with a
    second copy of the answers in another place. Runs only in a terminal. Calls no model."""
    from inforce.eval.candidates import read_candidates
    from inforce.eval.review import review

    with _gold_session():
        if not read_candidates(candidates_path):
            typer.echo(f"stopped: no drafted questions at {candidates_path}", err=True)
            raise typer.Exit(1)
        _edges_or_exit(snapshot)
        review(candidates_path, accepted_path, rejected_path, snapshot=snapshot,
               show_failed=show_failed, copy_to=copy_to)


@gold_app.command("reopen")
def gold_reopen(
    ref: str = typer.Argument(..., metavar="ID", help="The question's ID, such as g-1a2b3c4d5e: "
                              "it is shown when an answer is saved."),
    candidates_path: str = CAND_OPT,
    accepted_path: str = ACCEPTED_OPT,
    rejected_path: str = REJECTED_OPT,
    copy_to: str = COPY_OPT,
) -> None:
    """Take back the answer to one question, given in this session or any earlier one, after
    showing it and asking. Its draft is the first of the next review; a recheck is asked again.
    Runs only in a terminal."""
    from inforce.eval.review import reopen

    with _gold_session():
        reopen(ref, candidates_path, accepted_path, rejected_path, copy_to=copy_to)


@gold_app.command("answers")
def gold_answers(accepted_path: str = ACCEPTED_OPT, rejected_path: str = REJECTED_OPT) -> None:
    """List every question that the owner has accepted or turned down, with the ID that `gold
    reopen` takes."""
    from rich.console import Console

    from inforce.eval.review import answers

    with _gold_session():
        for part in answers(accepted_path, rejected_path) or ["no question has an answer yet"]:
            Console(highlight=False).print(part)


@gold_app.command("recheck")
def gold_recheck(
    accepted_path: str = ACCEPTED_OPT,
    snapshot: str = typer.Option("data/snapshot/rbi", "--snapshot", help="Snapshot folder."),
    copy_to: str = COPY_OPT,
) -> None:
    """Show a fifth of the items checked at least 7 days ago again, without the earlier check, and
    record whether the owner still agrees. Runs only in a terminal. Calls no model."""
    from inforce.eval.review import recheck

    with _gold_session():
        _edges_or_exit(snapshot)
        recheck(accepted_path, snapshot=snapshot, copy_to=copy_to)


HOSTED_OPT = typer.Option(None, "--allow-hosted", help="Name of a hosted backend this run may use. "
                          "It needs a paid plan, so none is used unless it is named.")


@gold_app.command("draft")
def gold_draft(
    export_tasks: str | None = typer.Option(None, "--export-tasks", metavar="FILE", help="Write the "
                                            "chosen passages with the prompt, exactly what a model "
                                            "would get, for a model that is not run from here."),
    answers: str | None = typer.Option(None, "--answers", metavar="FILE", help="Take the answers to "
                                       "exported tasks: a JSON array of objects with id, question "
                                       "and answer, or skip. One with instead_of (the ID of a "
                                       "draft) and why corrects that draft."),
    model: str | None = typer.Option(None, "--model", metavar="ID", help="Which model gave the "
                                     "--answers; it is recorded in every draft."),
    note: str | None = typer.Option(None, "--note", help="Anything else to record of how the "
                                    "--answers were made."),
    backend: str | None = typer.Option(None, "--backend", help="Ask a model from here instead: "
                                       "ollama or ollama_b, on this machine."),
    type: str = typer.Option("all", "--type", help="One type only."),
    n: int | None = typer.Option(None, "--n", help="How many of each type, in the order of the "
                                 "list. A third more than the set holds, if not given."),
    files: int | None = typer.Option(None, "--files", min=1, help="Share the exported tasks out over "
                                     "this many files, for as many models side by side."),
    snapshot: str = typer.Option("data/snapshot/rbi", "--snapshot", help="Snapshot folder."),
    cache_dir: str = typer.Option("data/cache/llm", "--cache-dir", help="LLM answer cache."),
    candidates_path: str = CAND_OPT,
    log_path: str = typer.Option("data/gold/drafts.jsonl", "--log", help="Every draft, with what is "
                                 "wrong with it (gitignored)."),
    accepted_path: str = ACCEPTED_OPT,
    rejected_path: str = REJECTED_OPT,
    allow_hosted: str | None = HOSTED_OPT,
) -> None:
    """Draft gold questions from the passages in config/gold_sources.json, one way of three: export
    the tasks for a model run elsewhere, take its answers, or ask a model on this machine. Every
    draft goes through the same check in code, and the ones that pass wait for the owner. Passages
    that have a sound draft are not exported again. One whose rule is not certain on the day asked
    about is refused and named. Exit 1 when the list does not fit the snapshot, the answers do not
    fit the tasks, or one is to change what the owner has answered or edited. --answers stops with an
    error while a review is open."""
    from inforce.eval import handover
    from inforce.eval.candidates import refuse_hosted
    from inforce.eval.drafting import (
        TYPES,
        Draft,
        answered,
        draft,
        earlier,
        first,
        keep,
        load,
        settled,
        taken,
        tasks,
    )
    from inforce.eval.files import BadFile, Busy, read_records, session
    from inforce.llm import HOSTED, LOCAL, LLMConfigError

    def stop(why: object) -> typer.Exit:
        typer.echo(f"stopped: {why}; nothing written", err=True)
        return typer.Exit(1)

    if sum(x is not None for x in (export_tasks, answers, backend)) != 1:
        raise stop("give one of --export-tasks, --answers or --backend")
    if answers is not None and not model:
        raise stop("say with --model which model gave the answers")
    if backend is not None and backend not in (*LOCAL, *HOSTED):
        raise stop(f"--backend must be one of {', '.join((*LOCAL, *sorted(HOSTED)))}")
    if type not in (*TYPES, "all"):
        raise stop(f"--type must be one of {', '.join(TYPES)}")

    def saved(d: Draft) -> None:
        keep(d, candidates_path, log_path)
        typer.echo(f"{'ok ' if not d.problems else 'no '} {d.source.ref}"
                   + (f", in place of {d.changes[-1]['was']['cand_id']}" if d.changes else "")
                   + "".join(f"\n      {p}" for p in d.problems))

    try:
        given = handover.read(answers) if answers is not None else []
        refuse_hosted([backend] if backend else [], allow_hosted)
        snap, graph = _snap_and_graph(snapshot)
        listed = load(snap, graph, on_refused=lambda why: typer.echo(f"refused: {why}", err=True))
        picked = [s for s in first(listed, n) if type in (s.type, "all")]
        if export_tasks is not None:
            left = settled(log_path) & {s.ref for s in picked}
            picked = [s for s in picked if s.ref not in left]
            if not picked:
                typer.echo(f"all {len(left)} passages are drafted or skipped: nothing to export")
                return
            written = handover.write(tasks(picked, files), export_tasks)
            typer.echo(f"{len(picked)} passage{'s' * (len(picked) != 1)} in "
                       f"{', '.join(map(str, written))}"
                       + (f"; {len(left)} are drafted or skipped already" if left else ""))
            return
        if answers is not None:
            with session(accepted_path, "gold draft"):
                if wrong := taken(listed, given, *map(read_records, (
                        candidates_path, accepted_path, rejected_path))):
                    raise ValueError("; ".join(wrong))
                done = answered(listed, given, model or "", snap, graph, on_draft=saved, note=note,
                                earlier={**earlier(log_path), **earlier(candidates_path)})
        else:
            done = draft(picked, backend or "", snap, graph, on_draft=saved, cache_dir=cache_dir,
                         allow_hosted=allow_hosted)
    except (ValueError, LLMConfigError, BadFile, Busy) as exc:
        raise stop(exc) from None
    typer.echo(f"{sum(not d.problems for d in done)} of {len(done)} drafts passed the check in code; "
               f"they are in {candidates_path}, and all of them in {log_path}")


@gold_app.command("unsure")
def gold_unsure(
    candidates_path: str = CAND_OPT,
    snapshot: str = typer.Option("data/snapshot/rbi", "--snapshot", help="Snapshot folder."),
) -> None:
    """Name the drafts that rest on a rule which has an open question on the day they ask about, or of
    which it is not known if it applied. Prints their IDs and nothing else of them, and changes
    nothing. Exit 1 if there is one, or no draft at all."""
    from inforce.eval.candidates import read_candidates
    from inforce.eval.certain import unsure

    with _gold_session():
        cands = read_candidates(candidates_path)
        if not cands:
            typer.echo(f"no drafts in {candidates_path}: nothing to check", err=True)
            raise typer.Exit(1)
        named = unsure(cands, *_snap_and_graph(snapshot))
    for id in named:
        typer.echo(id)
    if named:
        raise typer.Exit(1)
    typer.echo(f"none of the {len(cands)} drafts", err=True)


@gold_app.command("propose")
def gold_propose(
    type: str = typer.Option("single_fact", "--type", help="single_fact, table_lookup, multi_hop, "
                             "trap, in_force_temporal or unanswerable."),
    n: int = typer.Option(5, "--n", help="How many candidates to draft (paragraphs source)."),
    backend: str = typer.Option("ollama", "--backend", help="ollama, ollama_b or claude."),
    source: str = typer.Option("paragraphs", "--source", help="faq or paragraphs."),
    snapshot: str = typer.Option("data/snapshot/rbi", "--snapshot", help="Snapshot folder."),
    raw_dir: str = typer.Option("data/raw", "--raw-dir", help="Raw page folder (for the FAQ)."),
    cache_dir: str = typer.Option("data/cache/llm", "--cache-dir", help="LLM answer cache."),
    candidates_path: str = CAND_OPT,
    allow_hosted: str | None = HOSTED_OPT,
) -> None:
    """Draft candidates from paragraphs drawn at random, or from the FAQ page, and append them to
    the candidate file. `inforce gold draft` works from passages chosen by reading instead. Exit 1 if
    the backend is not configured, the snapshot is missing, or the FAQ page has not been fetched."""
    from pathlib import Path

    from inforce.eval.candidates import (
        FAQ_RAW_NAME,
        add_candidates,
        from_faq,
        from_paragraphs,
        read_candidates,
        refuse_hosted,
    )
    from inforce.index.chunker import load_tokenizer
    from inforce.index.passages import index_chunks
    from inforce.llm import HOSTED, LOCAL, LLMConfigError

    if backend not in (*LOCAL, *HOSTED):
        typer.echo(f"--backend must be one of {', '.join((*LOCAL, *sorted(HOSTED)))}", err=True)
        raise typer.Exit(1)
    if source not in ("faq", "paragraphs"):
        typer.echo("--source must be faq or paragraphs", err=True)
        raise typer.Exit(1)
    try:
        refuse_hosted([backend], allow_hosted)
        snap, graph = _snap_and_graph(snapshot)
        if source == "faq":
            faq = Path(raw_dir) / FAQ_RAW_NAME
            if not faq.exists():
                typer.echo(f"stopped: no FAQ page at {faq}; run `inforce fetch faq` first", err=True)
                raise typer.Exit(1)
            new = from_faq(faq.read_text(encoding="utf-8"), snap, backend,  # type: ignore[arg-type]
                           graph=graph, cache_dir=cache_dir, allow_hosted=allow_hosted)
        else:
            chunks = index_chunks(snap, load_tokenizer())
            new = from_paragraphs(chunks, type, n, backend, snap=snap, graph=graph,  # type: ignore[arg-type]
                                  cache_dir=cache_dir, allow_hosted=allow_hosted)
    except LLMConfigError as exc:
        typer.echo(f"{exc}; nothing written", err=True)
        raise typer.Exit(1) from None
    except ValueError as exc:
        typer.echo(f"refused: {exc}", err=True)
        raise typer.Exit(1) from None
    added = add_candidates(new, candidates_path)
    typer.echo(f"drafted {len(new)} candidates ({added} new); "
               f"{len(read_candidates(candidates_path))} in {candidates_path}")


@gold_app.command("precheck")
def gold_precheck_cmd(
    export_tasks: str | None = typer.Option(None, "--export-tasks", metavar="FILE", help="Write the "
                                            "drafts that a reader has still to read, with the "
                                            "prompt, for models that are not run from here: one "
                                            "file for each reader, FILE with -a and with -b."),
    answers: str | None = typer.Option(None, "--answers", metavar="FILE", help="Take one reader's "
                                       "answers to exported tasks: a JSON array."),
    model: str | None = typer.Option(None, "--model", metavar="ID", help="Which model gave the "
                                     "--answers; it is recorded with every verdict."),
    reader: str | None = typer.Option(None, "--reader", metavar="a|b", help="Which of the two "
                                      "readers gave the --answers."),
    reasons: str | None = typer.Option(None, "--reasons", metavar="FILE", help="Take the reasons why "
                                       "drafts stay as they are in spite of a remark of a reader "
                                       "that accepts them: a JSON array of objects with id (of the "
                                       "draft), reader (a or b) and why. The owner sees each below "
                                       "the remark. --model says who gives them."),
    files: int | None = typer.Option(None, "--files", min=1, help="Share the exported tasks out over "
                                     "this many files."),
    no_search: bool = typer.Option(False, "--no-search", help="Leave out the unanswerable drafts "
                                   "that our own search has not been run for yet: it loads the "
                                   "search models."),
    backend_a: str = typer.Option("ollama", "--backend-a", help="The first reader on this machine."),
    backend_b: str = typer.Option("ollama_b", "--backend-b", help="The second one."),
    snapshot: str = typer.Option("data/snapshot/rbi", "--snapshot", help="Snapshot folder."),
    cache_dir: str = typer.Option("data/cache/llm", "--cache-dir", help="LLM answer cache."),
    candidates_path: str = CAND_OPT,
    allow_hosted: str | None = HOSTED_OPT,
) -> None:
    """Check every draft by code, find the passages closest to each question that should have no
    answer, and have two models read the drafts: export the tasks for models run elsewhere, take the
    answers of one, or, with neither, ask two models on this machine. Each verdict goes into the
    draft and orders the owner's review; none accepts anything. A remark on a draft that stays as it
    is can get its reason with --reasons. Exit 1 when the answers or reasons do not fit the drafts, a
    model is not configured or the snapshot is missing."""
    from pathlib import Path

    from inforce.eval import handover, readers
    from inforce.eval.candidates import read_candidates, refuse_hosted
    from inforce.eval.files import BadFile
    from inforce.llm import LLMConfigError

    def stop(why: object) -> typer.Exit:
        typer.echo(f"stopped: {why}", err=True)
        return typer.Exit(1)

    def drafts(n: int) -> str:
        return f"{n} draft{'s' * (n != 1)}"

    if sum(x is not None for x in (export_tasks, answers, reasons)) > 1:
        raise stop("give one of --export-tasks, --answers and --reasons, or none of them")
    if answers is not None and not model:
        raise stop("say with --model which model gave the answers")
    if reasons is not None and not model:
        raise stop("say with --model who gives the reasons")
    if answers is not None and reader not in ("a", "b"):
        raise stop("say with --reader whether these are the answers of reader a or b")
    try:
        given = answers if answers is not None else reasons
        said = handover.read(given) if given is not None else []
        if given is None and export_tasks is None:
            refuse_hosted((backend_a, backend_b), allow_hosted)
        cands = read_candidates(candidates_path)
        if not cands:
            typer.echo(f"no drafts in {candidates_path}: nothing to read")
            return
        snap, graph = _snap_and_graph(snapshot)
        checked = readers.check(cands, snap, graph)
        readers.save(cands, checked, candidates_path)
        if given is None and not no_search:
            readers.save(cands, readers.search(cands, snap, graph, cache_dir=cache_dir),
                         candidates_path)
        cands = read_candidates(candidates_path)
        sound = [c for c in cands if checked.get(c.cand_id, {}).get("code", {}).get("ok")]
        ready = [c for c in sound if c.type != "unanswerable" or readers.has_passages(c)]

        notes = [f"{drafts(n)} fail{'s' * (n == 1)} the check in code" for n in [len(cands) - len(sound)]
                 if n] + [f"{n} wait{'s' * (n == 1)} for the search" for n in [len(sound) - len(ready)] if n]
        if reasons is not None:
            new = readers.explained(cands, said, model or "", snap, graph)
            readers.save(cands, new, candidates_path)
            n = sum(map(len, new.values()))
            typer.echo(f"{n} reason{'s' * (n != 1)} of {model} kept beside a reader's remark")
        elif answers is not None:
            key = f"model_{reader}"
            new = readers.answered(ready, said, model or "", key, snap, graph)
            readers.save(cands, new, candidates_path)
            good = sum(readers.supported(v[key]) for v in new.values())
            typer.echo(f"{model} supports {good} of {drafts(len(new))}")
            ready = [c for c in ready if c.cand_id not in new]
            if n := len(readers.unread(ready, key, snap, graph)):
                notes.append(f"{drafts(n)} ha{'s' if n == 1 else 've'} no verdict from this reader yet")
        elif export_tasks is not None:
            to = Path(export_tasks)
            left = {k: readers.unread(ready, k, snap, graph) for k in readers.READERS}
            for key, waiting in left.items():
                if waiting:
                    who = key[-1]
                    written = handover.write(readers.tasks(waiting, key, snap, graph, files),
                                             to.with_stem(f"{to.stem}-{who}"))
                    typer.echo(f"{drafts(len(waiting))} for reader {who} in "
                               f"{', '.join(map(str, written))}")
            if not any(left.values()):
                typer.echo("both readers have read every draft: nothing to export")
        else:
            for key, backend in zip(readers.READERS, (backend_a, backend_b), strict=True):
                todo = readers.unread(ready, key, snap, graph)

                def arrived(cid: str, v: dict, key: str = key, todo: list = todo) -> None:
                    readers.save(todo, {cid: {key: v}}, candidates_path)

                new = readers.read_by(todo, backend, key, snap, graph, on_verdict=arrived,
                                      allow_hosted=allow_hosted, cache_dir=cache_dir)
                good = sum(readers.supported(v[key]) for v in new.values())
                typer.echo(f"{backend} supports {good} of {drafts(len(new))}")
    except (ValueError, LLMConfigError, BadFile) as exc:
        raise stop(exc) from None
    for n in notes:
        typer.echo(n)


measure_app = typer.Typer(help="Measure the search and the answers, by the rule in docs/evaluation.md.",
                          no_args_is_help=True)
app.add_typer(measure_app, name="measure")


@contextmanager
def _measuring():
    """Say in one line why a measurement cannot start or go on, and stop there."""
    from inforce.eval.files import BadFile, Busy
    from inforce.index.bundle import BundleError
    from inforce.llm import LLMConfigError
    from inforce.measure.model import Stopped
    from inforce.measure.questions import Unconfirmed
    from inforce.measure.run import OtherState

    try:
        yield
    except (BadFile, BundleError, Busy, LLMConfigError, OSError, OtherState, Stopped, Unconfirmed) as exc:
        typer.echo(f"stopped: {exc}", err=True)
        raise typer.Exit(1) from None


@measure_app.command("run")
def measure_run(
    part: str = typer.Option("dev", "--part", help="Which questions: dev, those for development, or "
                             "test. Test questions are for the end, when nothing is changed any more."),
    invented: bool = typer.Option(False, "--invented", help="Rehearse on invented pages and questions."),
    minutes: float | None = typer.Option(None, "--minutes", help="Do not begin a question that would end "
                                         "later than this. The same command goes on from there."),
    config: str | None = typer.Option(None, "--config", help="The file that names the model that answers, "
                                      "in place of config/measure.json."),
    items_path: str = GOLD_ITEMS_OPT,
    accepted_path: str = ACCEPTED_OPT,
    rejected_path: str = REJECTED_OPT,
    snapshot: str = typer.Option("data/snapshot/rbi", "--snapshot", help="Snapshot folder."),
) -> None:
    """Let the plain system and ours answer the confirmed questions with one small model on this machine,
    and write the figures to eval/out. The answers in words stay in data/cache/measure. A run that was
    stopped goes on where it was. Exit 1 if it cannot start or go on."""
    import json
    from pathlib import Path

    from inforce.measure import material, model, questions, run

    if part not in ("dev", "test"):
        typer.echo("--part must be dev or test", err=True)
        raise typer.Exit(1)
    with _measuring():
        settings = model.load(config or model.CONFIG_PATH)  # a hosted model ends here, before all else
        run.commit()  # and changes that are not committed here, before the pages, which take a while
        if invented:
            m = material.invented_material(Path(run.KEPT_DIR) / "invented-set")
        else:
            questions.published(items_path, accepted_path)
            snap, graph = _snap_and_graph(snapshot)
            m = material.confirmed_material(items_path, accepted_path, rejected_path, snap, graph)
        asked = model.LocalModel(settings, json.loads(model.REPLY_PATH.read_text(encoding="utf-8")))
        try:
            run.run(m, asked, part, minutes=minutes, say=typer.echo)
        finally:
            asked.unload()


@measure_app.command("report")
def measure_report(
    result: str = typer.Argument(..., help="A result file of `inforce measure run`."),
) -> None:
    """Print a result as Markdown: the main comparison in the words laid down for it, the tables, and what
    the result was made from."""
    from inforce.measure.report import read, render

    try:
        got = read(result)
    except (OSError, ValueError) as exc:
        typer.echo(f"stopped: {exc}", err=True)
        raise typer.Exit(1) from None
    typer.echo(render(got), nl=False)
