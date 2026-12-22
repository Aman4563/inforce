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

    Writes only sources with redistribute: true. Exit 1 if a listing is not held, a page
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
) -> None:
    """Build stubs.jsonl, lists.jsonl and edges.jsonl from the snapshot and the held listing
    pages (no network), and print a JSON report: edges by type and provenance, edges whose
    dst is a ref or link stub, and the DoR rows assigned to notice 13170 against its count.

    Edges that are inferred or reviewed are kept as they are. Exit 1, writing nothing, if
    any explicit or withdrawn edge fails verification, or if the snapshot or a listing page
    is missing.
    """
    import json
    from pathlib import Path

    from inforce.graph import MissingListings, build_graph, load_lists
    from inforce.ingest.lock import Lock
    from inforce.store import read_snapshot, write_graph

    if not (Path(snapshot) / "docs.jsonl").exists():
        typer.echo(f"no snapshot at {snapshot}: run `inforce parse` first", err=True)
        raise typer.Exit(1)
    snap = read_snapshot(snapshot)
    try:
        lists, rows = load_lists(Lock.load(lock_path, raw_dir=raw_dir))
    except MissingListings as exc:
        typer.echo(f"stopped: {exc}", err=True)
        raise typer.Exit(1) from None
    snap.lists = lists
    result = build_graph(snap, rows, previous=snap.edges)
    if not result.failed:
        snap.edges = result.edges
        write_graph(snap, snapshot)
        result.report["written"] = True
    typer.echo(json.dumps(result.report, indent=2, sort_keys=True, ensure_ascii=False))
    if result.failed:
        typer.echo(
            f"stopped: {len(result.failed)} edges failed verification; nothing written",
            err=True,
        )
        raise typer.Exit(1)
