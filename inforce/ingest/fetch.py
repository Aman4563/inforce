"""Fetch orchestrator: listing pages, the lens selection, then the selected pages.

Every request goes through PoliteClient (honest user agent, >= 3 s per host, conditional
GETs, never rbidocs). A challenge or a 403/418/429 stops the run with Blocked; a 5xx, a
refused redirect or a page with no content is a per-document failure recorded in the fetch report.
The lock is saved every SAVE_EVERY pages and on any exception, so a stop loses nothing.
"""

from __future__ import annotations

import dataclasses
import hashlib
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

from inforce.ingest.http import (
    Blocked,
    ContentError,
    Expect,
    FetchResult,
    PoliteClient,
    RefusedHost,
    content_sha256,
    is_challenge,
    main_text,
)
from inforce.ingest.lock import Lock, UpsertState
from inforce.ingest.rbi_listings import (
    ListingRow,
    page_ref,
    parse_amendments,
    parse_md_listing,
    parse_rss,
    parse_withdrawn,
)
from inforce.ingest.scope import PageTarget, select_pages
from inforce.models import LockEntry

_SCRIPTS = "https://www.rbi.org.in/Scripts/"
RBI_LISTINGS: dict[str, str] = {
    "md": _SCRIPTS + "BS_ViewMasterDirections.aspx",
    "amend": _SCRIPTS + "Fs_AmendmentDirections.aspx",
    # the notifications feed as linked from rss.aspx (it is on the bare host)
    "rss": "https://rbi.org.in/notifications_rss.xml",
    # all three withdrawn lists are on this one page
    "wd": _SCRIPTS + "NotificationUserWithdrawnCircular.aspx",
}
LISTING_PARSERS: dict[str, Callable[[str], list[ListingRow]]] = {
    "md": parse_md_listing,
    "amend": parse_amendments,
    "rss": parse_rss,
    "wd": parse_withdrawn,
}
# Gate G2 asks whether RBI still serves the text of repealed Directions (see g2_outcome);
# these are the two repealed Directions it checks: Digital Lending 2025, SBR 2023.
G2_DOCS = ("rbi:nt:12848", "rbi:nt:12550")
G2_MIN_WORDS = 500
SAVE_EVERY = 10
HELD = ("ok", "not_modified")  # statuses under which the raw file is the current page


@dataclass
class FetchReport:
    requested: int = 0
    new: int = 0
    changed: int = 0
    unchanged: int = 0
    not_modified: int = 0
    blocked: int = 0
    gone: int = 0
    selected: dict[str, int] = field(default_factory=dict)
    repealed_html: list[str] = field(default_factory=list)
    repealed_stub_only: list[str] = field(default_factory=list)
    # counts beyond the selection summary above
    not_html: int = 0
    repealed_words: dict[str, int] = field(default_factory=dict)  # main-region words, HTML only
    errors: list[dict[str, str]] = field(default_factory=list)  # per-document failures
    blocked_url: str | None = None
    too_many: dict[str, int] | None = None
    g2: str | None = None
    fetched_on: str = ""
    dry_run: bool = False

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


class TooMany(Exception):
    """The lens selected more pages than max_pages; nothing beyond the listings was fetched."""

    def __init__(self, n: int, max_pages: int, report: FetchReport) -> None:
        super().__init__(f"{n} pages selected, more than max_pages={max_pages}")
        self.n = n
        self.max_pages = max_pages
        self.report = report


class ListingUnavailable(Exception):
    """A listing page could not be fetched or held, so the selection would be partial.

    The run stops before any document: a partial selection would give wrong counts and could
    leave out the two repealed Directions that gate G2 checks (``G2_DOCS``).
    """

    def __init__(self, doc_keys: list[str], report: FetchReport) -> None:
        super().__init__(f"listing unavailable: {', '.join(doc_keys)}")
        self.doc_keys = doc_keys
        self.report = report


def make_client() -> PoliteClient:
    return PoliteClient()


def today_ist() -> str:
    return datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()


def _expect(doc_key: str) -> Expect:
    return "rss" if doc_key == "rbi:list:rss" else "html"


class _Run:
    def __init__(self, client: PoliteClient, lock: Lock, report: FetchReport, today: str) -> None:
        self.client = client
        self.lock = lock
        self.report = report
        self.today = today
        self._unsaved = 0

    def fetch(self, doc_key: str, url: str) -> FetchResult | None:
        """Fetch one page and record it. Returns None on a per-document failure."""
        lock, report = self.lock, self.report
        old = lock.entries.get(doc_key)
        # Validators only when the raw file is on disk: corpus.lock is committed but data/raw
        # is not, so a fresh clone must not get a 304 with nothing to fall back on.
        held = old is not None and lock.raw_path(doc_key).exists()
        report.requested += 1
        try:
            result = self.client.get(
                url,
                etag=old.etag if held else None,
                last_modified=old.last_modified if held else None,
                expect=_expect(doc_key),
            )
        except httpx.HTTPStatusError as exc:
            return self.fail(doc_key, url, f"HTTP {exc.response.status_code}")
        except RefusedHost as exc:
            return self.fail(doc_key, url, f"refused redirect: {exc}")

        if result.status == "blocked":
            report.blocked += 1
            report.blocked_url = url
            if old is not None:  # keeps the last good copy; only status and date change
                lock.upsert(self._entry(doc_key, url, result))
            raise Blocked(url)
        if result.status == "ok":
            try:
                csha = content_sha256(result.body)
            except ContentError as exc:
                return self.fail(doc_key, url, f"no content: {exc}")
            entry = dataclasses.replace(
                self._entry(doc_key, url, result),
                raw_sha256=hashlib.sha256(result.body).hexdigest(),
                content_sha256=csha,
            )
            state: UpsertState = lock.upsert(entry, body=result.body)
            setattr(report, state, getattr(report, state) + 1)
        else:  # not_modified, gone, not_html
            lock.upsert(self._entry(doc_key, url, result))
            setattr(report, result.status, getattr(report, result.status) + 1)
        self._checkpoint()
        return result

    def _entry(self, doc_key: str, url: str, result: FetchResult) -> LockEntry:
        return LockEntry(
            doc_key=doc_key,
            url=url,
            fetched_on=self.today,
            first_seen=self.today,  # upsert keeps the first value for a known doc_key
            raw_sha256=None,
            content_sha256=None,
            etag=result.etag,
            last_modified=result.last_modified,
            status=result.status,
        )

    def fail(self, doc_key: str, url: str, error: str) -> None:
        self.report.errors.append({"doc_key": doc_key, "url": url, "error": error})

    def _checkpoint(self) -> None:
        self._unsaved += 1
        if self._unsaved >= SAVE_EVERY:
            self.lock.save()
            self._unsaved = 0

    def held_body(self, doc_key: str) -> bytes | None:
        entry = self.lock.entries.get(doc_key)
        path = self.lock.raw_path(doc_key)
        if entry is None or entry.status not in HELD or not path.exists():
            return None
        return path.read_bytes()


def run_fetch(
    client: PoliteClient,
    lock: Lock,
    raw_dir: Path,
    *,
    listings: dict[str, str] = RBI_LISTINGS,
    dry_run: bool = False,
    max_pages: int = 266,
    today: str | None = None,
) -> FetchReport:
    """Fetch the listings, select the lens pages and (unless dry_run) fetch them.

    Listing pages are kept in the lock as ``rbi:list:<key>``, in a dry run too. ``today`` is
    the fetch date (ISO, Asia/Kolkata); the CLI passes it, and it defaults to today in IST.
    """
    if Path(raw_dir) != lock.raw_dir:
        raise ValueError(f"raw_dir {raw_dir} differs from the lock's raw_dir {lock.raw_dir}")
    unknown = set(listings) - set(LISTING_PARSERS)
    if unknown:
        raise ValueError(f"no parser for listings {sorted(unknown)}")
    report = FetchReport(fetched_on=today or today_ist(), dry_run=dry_run)
    run = _Run(client, lock, report, report.fetched_on)
    try:
        rows: list[ListingRow] = []
        missing: list[str] = []
        for key, url in listings.items():
            doc_key = f"rbi:list:{key}"
            # A listing failure (a 5xx included) stops the run below, on purpose, unlike a
            # per-document 5xx: without every listing the selection would be partial.
            if run.fetch(doc_key, url) is None:  # failure already recorded
                missing.append(doc_key)
                continue
            body = run.held_body(doc_key)
            if body is None:  # gone or not_html
                run.fail(doc_key, url, f"listing unavailable ({lock.entries[doc_key].status})")
                missing.append(doc_key)
                continue
            rows.extend(LISTING_PARSERS[key](body.decode("utf-8", errors="replace")))
        lock.save()
        if missing:
            raise ListingUnavailable(missing, report)

        targets = select_pages(rows)
        report.selected = dict(Counter(t.reason for t in targets))
        if len(targets) > max_pages:
            report.too_many = {"n": len(targets), "max_pages": max_pages}
            raise TooMany(len(targets), max_pages, report)
        if dry_run:
            return report

        for target in targets:
            run.fetch(target.doc_id, target.url)
        _classify_repealed(run, targets)
        report.g2 = g2_outcome(report)
        return report
    except Exception as exc:
        # Blocked, TooMany, ListingUnavailable or a network failure: the caller still gets
        # what was done so far.
        if not hasattr(exc, "report"):
            exc.report = report  # type: ignore[attr-defined]
        raise
    finally:
        lock.save()


def _classify_repealed(run: _Run, targets: list[PageTarget]) -> None:
    """Repealed Directions held as HTML vs stubs, read from lock and raw state (not from this
    run's bodies), so a run of 304s gives the same lists as the run that fetched the pages."""
    report = run.report
    for target in targets:
        if target.reason != "repealed_direction":
            continue
        body = run.held_body(target.doc_id)
        if body is None:
            report.repealed_stub_only.append(target.doc_id)
            continue
        report.repealed_html.append(target.doc_id)
        report.repealed_words[target.doc_id] = len(main_text(body).split())


def g2_outcome(report: FetchReport) -> str | None:
    """Gate G2, whether RBI still serves the text of repealed Directions: H1 if both G2 pages
    (two repealed Directions) are held as HTML with at least 500 words of their own text (main
    region without the archive menu), H1-partial if exactly one is, H0 if neither. 500 words
    tells a served Direction from a stub page.

    None (undecided) if a G2 page was not selected or its fetch failed (5xx, refused redirect,
    no content): a failed request is no evidence about whether the page is served.
    """
    classified = set(report.repealed_html) | set(report.repealed_stub_only)
    failed = {e["doc_key"] for e in report.errors}
    if any(doc not in classified or doc in failed for doc in G2_DOCS):
        return None
    served = [
        doc
        for doc in G2_DOCS
        if doc in report.repealed_html and report.repealed_words.get(doc, 0) >= G2_MIN_WORDS
    ]
    return {2: "H1", 1: "H1-partial", 0: "H0"}[len(served)]


# ---- import of a page the owner saved from a browser ------------------------------------------

_DOC_ID = re.compile(r"rbi:(md|nt):\d+|rbi:list:(" + "|".join(LISTING_PARSERS) + ")")
_IMPORT_HOSTS = frozenset({"www.rbi.org.in", "rbi.org.in"})


def _check_id_matches_url(doc_id: str, url: str) -> None:
    _, kind, ident = doc_id.split(":")
    if kind == "list":
        if url != RBI_LISTINGS[ident]:
            raise ValueError(f"{doc_id} does not match {url!r}: expected {RBI_LISTINGS[ident]!r}")
        return
    if page_ref(url) != (kind, int(ident)):
        raise ValueError(f"{doc_id} does not match the page kind and id in {url!r}")


def import_page(
    lock: Lock,
    path: Path,
    *,
    doc_id: str,
    url: str,
    today: str,
    etag: str | None = None,
    last_modified: str | None = None,
) -> UpsertState:
    """Add a page saved by hand.

    Refuses challenge pages (Blocked), non-RBI URLs, and a doc_id whose kind and id differ
    from the URL's (ValueError). An existing entry keeps its validators unless new ones are
    given; first_seen is kept as always.
    """
    if not _DOC_ID.fullmatch(doc_id):
        raise ValueError(f"not a document id: {doc_id!r}")
    host = (urlsplit(url).hostname or "").lower()
    if host not in _IMPORT_HOSTS:
        raise ValueError(f"not a www.rbi.org.in URL: {url!r}")
    _check_id_matches_url(doc_id, url)
    body = Path(path).read_bytes()
    if is_challenge(body, _expect(doc_id)):
        raise Blocked(url)
    old = lock.entries.get(doc_id)
    entry = LockEntry(
        doc_key=doc_id,
        url=url,
        fetched_on=today,
        first_seen=today,
        raw_sha256=hashlib.sha256(body).hexdigest(),
        content_sha256=content_sha256(body),
        etag=etag if etag is not None else (old.etag if old else None),
        last_modified=(
            last_modified if last_modified is not None else (old.last_modified if old else None)
        ),
        status="ok",
    )
    state = lock.upsert(entry, body=body)
    lock.save()
    return state


def rehash(lock: Lock, doc_key: str) -> bool:
    """Recompute content_sha256 from the raw file already held. No network.

    Everything else (validators, fetched_on, first_seen, status, raw_sha256) is kept, and the
    raw file is only read. Refused if there is no entry, no raw file, or the raw file is not
    the one the entry records. Returns True if the hash changed.
    """
    entry = lock.entries.get(doc_key)
    if entry is None:
        raise ValueError(f"no lock entry for {doc_key}")
    path = lock.raw_path(doc_key)
    if not path.exists():
        raise ValueError(f"no raw file for {doc_key} at {path}")
    body = path.read_bytes()
    if hashlib.sha256(body).hexdigest() != entry.raw_sha256:
        raise ValueError(f"raw file does not match the lock's raw_sha256 for {doc_key}")
    new = content_sha256(body)
    if new == entry.content_sha256:
        return False
    lock.entries[doc_key] = dataclasses.replace(entry, content_sha256=new)
    lock.save()
    return True
