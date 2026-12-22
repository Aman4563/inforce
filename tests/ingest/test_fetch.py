"""Fetch orchestrator and CLI, against a fake RBI that serves the trimmed fixtures."""

from __future__ import annotations

import dataclasses
import json
import re
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from inforce.ingest import fetch
from inforce.ingest.fetch import (
    G2_DOCS,
    RBI_LISTINGS,
    FetchReport,
    TooMany,
    g2_outcome,
    import_page,
    run_fetch,
)
from inforce.ingest.http import Blocked, PoliteClient, content_sha256
from inforce.ingest.lock import Lock
from inforce.ingest.scope import PageTarget
from inforce.models import LockEntry

FIX = Path(__file__).parent.parent / "fixtures" / "rbi"
DAY1, DAY2 = "2026-12-22", "2026-12-23"
LISTING_FIXTURES = {
    "md": ("md_list.html", "text/html; charset=utf-8"),
    "amend": ("amend.html", "text/html; charset=utf-8"),
    "rss": ("notif_rss.xml", "text/xml"),
    "wd": ("withdrawn.html", "text/html; charset=utf-8"),
}
# Fixture selection (md_list, amend, notif_rss, withdrawn): 56 MDs + 1 amendment
# + 4 repealed Directions + the pinned notice.
FIXTURE_SELECTED = {"md_current": 56, "amendment": 1, "repealed_direction": 4, "pinned": 1}
N_DOCS = sum(FIXTURE_SELECTED.values())
N_LISTINGS = len(RBI_LISTINGS)


def fixture(name: str) -> bytes:
    return (FIX / name).read_bytes()


class FakeTime:
    def __init__(self) -> None:
        self.now = 1000.0

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class FakeRBI:
    """Serves listing fixtures by URL and one page body for every document URL."""

    def __init__(self, doc_body: bytes | None = None, listing_variant: bool = False) -> None:
        self.doc_body = doc_body if doc_body is not None else fixture("md12943_a.html")
        self.listing_variant = listing_variant  # rotate f5_p in the listings (chrome only)
        self.overrides: dict[str, object] = {}  # url -> bytes or callable(request)
        self.etag_for: dict[str, str] = {}  # url -> etag to serve, and to honour with 304
        self.seen: list[httpx.Request] = []
        self.on_request = None  # optional hook(n, request) called before answering

    @property
    def doc_requests(self) -> list[httpx.Request]:
        listing_urls = set(RBI_LISTINGS.values())
        return [r for r in self.seen if str(r.url) not in listing_urls]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if self.on_request:
            self.on_request(len(self.seen), request)
        url = str(request.url)
        etag = self.etag_for.get(url)
        headers = {"etag": etag} if etag else {}
        if etag and request.headers.get("if-none-match") == etag:
            return httpx.Response(304, headers=headers)
        override = self.overrides.get(url)
        if callable(override):
            return override(request)
        for key, (name, ctype) in LISTING_FIXTURES.items():
            if url == RBI_LISTINGS[key]:
                body = fixture(name)
                if self.listing_variant and key != "rss":
                    body = re.sub(rb"f5_p:'[A-Z]+'", b"f5_p:'ZZZZ'", body)
                return httpx.Response(200, content=body, headers={"content-type": ctype, **headers})
        body = override if isinstance(override, bytes) else self.doc_body
        return httpx.Response(
            200, content=body, headers={"content-type": "text/html; charset=utf-8", **headers}
        )


def client_for(fake: FakeRBI) -> PoliteClient:
    ft = FakeTime()
    return PoliteClient(transport=httpx.MockTransport(fake), clock=ft.clock, sleep=ft.sleep)


def lock_at(tmp_path: Path) -> Lock:
    return Lock.load(tmp_path / "corpus.lock", raw_dir=tmp_path / "raw")


def run(tmp_path: Path, fake: FakeRBI, today: str = DAY1, **kw) -> FetchReport:
    lock = lock_at(tmp_path)
    return run_fetch(client_for(fake), lock, tmp_path / "raw", today=today, **kw)


def saved_lock(tmp_path: Path) -> Lock:
    return lock_at(tmp_path)  # re-read from disk


# ---- selection, caps, validators and resume ------------------------------------------------


def test_second_run_zero_changed(tmp_path):
    first = run(tmp_path, FakeRBI(fixture("md12943_a.html")))
    assert first.new == N_LISTINGS + N_DOCS
    assert first.requested == N_LISTINGS + N_DOCS
    assert first.selected == FIXTURE_SELECTED
    # second fetch: the pages differ only in the rotating f5_cspm script
    second = run(tmp_path, FakeRBI(fixture("md12943_b.html"), listing_variant=True), today=DAY2)
    assert second.new == 0
    assert second.changed == 0
    assert second.unchanged == N_LISTINGS + N_DOCS
    assert second.blocked == 0 and second.errors == []


def test_blocked_stops_run(tmp_path):
    fake = FakeRBI()
    doc_urls: list[str] = []

    def challenge_third_doc(n, request):
        url = str(request.url)
        if url not in RBI_LISTINGS.values():
            doc_urls.append(url)
            if len(doc_urls) == 3:
                fake.overrides[url] = fixture("challenge.html")

    fake.on_request = challenge_third_doc
    with pytest.raises(Blocked) as err:
        run(tmp_path, fake)
    assert err.value.url == doc_urls[2]
    assert len(doc_urls) == 3  # nothing was requested after the challenge
    lock = saved_lock(tmp_path)
    held = {e.url for e in lock.entries.values()}
    assert set(doc_urls[:2]) <= held
    assert doc_urls[2] not in held
    assert len(lock.entries) == N_LISTINGS + 2
    assert all(e.status == "ok" for e in lock.entries.values())
    # the challenge body was never written to data/raw
    raws = list((tmp_path / "raw").iterdir())
    assert len(raws) == N_LISTINGS + 2
    assert not any(b"bobcmn" in p.read_bytes() for p in raws)


def test_blocked_cli_exits_3(tmp_path, monkeypatch):
    fake = FakeRBI()
    fake.overrides[RBI_LISTINGS["amend"]] = lambda r: httpx.Response(429)
    monkeypatch.setattr(fetch, "make_client", lambda: client_for(fake))
    result = cli(tmp_path, "rbi")
    assert result.exit_code == 3, result.output
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["blocked"] == 1
    assert report["blocked_url"] == RBI_LISTINGS["amend"]
    assert set(saved_lock(tmp_path).entries) == {"rbi:list:md"}


def test_changed_page_detected(tmp_path):
    a = fixture("md12943_a.html")
    run(tmp_path, FakeRBI(a))
    edited = a.replace(b"Chapter II", b"Chapter 2")
    assert edited != a
    fake = FakeRBI(fixture("md12943_b.html"), listing_variant=True)
    target = "https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12943"
    fake.overrides[target] = edited
    second = run(tmp_path, fake, today=DAY2)
    assert second.changed == 1
    assert second.new == 0
    assert second.unchanged == N_LISTINGS + N_DOCS - 1
    assert (tmp_path / "raw" / "rbi_md_12943.html").read_bytes() == edited


def test_too_many_pages_stops_before_fetching(tmp_path):
    fake = FakeRBI()
    with pytest.raises(TooMany) as err:
        run(tmp_path, fake, max_pages=2)
    assert err.value.n == N_DOCS
    assert err.value.report.selected == FIXTURE_SELECTED
    assert fake.doc_requests == []
    assert len(fake.seen) == N_LISTINGS
    # the listing pages that were fetched are kept
    assert set(saved_lock(tmp_path).entries) == {f"rbi:list:{k}" for k in RBI_LISTINGS}


def test_import_rejects_challenge(tmp_path):
    page = tmp_path / "saved.html"
    page.write_bytes(fixture("challenge.html"))
    lock = lock_at(tmp_path)
    url = "https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12848&Mode=0"
    with pytest.raises(Blocked):
        import_page(lock, page, doc_id="rbi:nt:12848", url=url, today=DAY1)
    assert lock.entries == {}
    assert not (tmp_path / "corpus.lock").exists()
    result = cli(tmp_path, "import", str(page), "--doc-id", "rbi:nt:12848", "--url", url)
    assert result.exit_code == 3, result.output
    assert saved_lock(tmp_path).entries == {}


# ---- more behaviour a real run depends on ---------------------------------------------------


def test_import_accepts_saved_page(tmp_path):
    page = tmp_path / "saved.html"
    page.write_bytes(fixture("md12943_a.html"))
    url = "https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12943"
    result = cli(tmp_path, "import", str(page), "--doc-id", "rbi:md:12943", "--url", url)
    assert result.exit_code == 0, result.output
    entry = saved_lock(tmp_path).entries["rbi:md:12943"]
    assert entry.status == "ok"
    assert entry.url == url
    assert entry.content_sha256 and entry.raw_sha256
    assert (tmp_path / "raw" / "rbi_md_12943.html").read_bytes() == fixture("md12943_a.html")


@pytest.mark.parametrize(
    "doc_id,url",
    [
        ("rbi:xx:1", "https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=1"),
        ("rbi:md:1", "https://rbidocs.rbi.org.in/rdocs/x.PDF"),
        ("rbi:md:1", "https://example.org/x"),
    ],
)
def test_import_rejects_bad_ids_and_hosts(tmp_path, doc_id, url):
    page = tmp_path / "saved.html"
    page.write_bytes(fixture("md12943_a.html"))
    with pytest.raises(ValueError):
        import_page(lock_at(tmp_path), page, doc_id=doc_id, url=url, today=DAY1)


def test_dry_run_fetches_listings_only(tmp_path):
    fake = FakeRBI()
    report = run(tmp_path, fake, dry_run=True)
    assert report.dry_run is True
    assert report.requested == N_LISTINGS
    assert fake.doc_requests == []
    assert report.selected == FIXTURE_SELECTED
    assert report.repealed_html == [] and report.repealed_stub_only == []
    assert report.g2 is None
    # the listing pages it fetched are recorded (lock and raw), and nothing else
    assert set(saved_lock(tmp_path).entries) == {f"rbi:list:{k}" for k in RBI_LISTINGS}


def test_first_seen_never_moves(tmp_path):
    """first_seen is set when a doc_key first appears and never changes, so it can date
    undated listing evidence: a re-fetch does not move it."""
    fake = FakeRBI()
    md_list = RBI_LISTINGS["md"]
    fake.etag_for[md_list] = '"list-v1"'
    run(tmp_path, fake, today=DAY1)
    first = saved_lock(tmp_path).entries
    assert all(e.first_seen == DAY1 for e in first.values())

    # day 2: the md listing answers 304, one document changed, the rest are unchanged
    fake2 = FakeRBI(fixture("md12943_b.html"), listing_variant=True)
    fake2.etag_for[md_list] = '"list-v1"'
    target = "https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12943"
    fake2.overrides[target] = fixture("md12943_a.html").replace(b"Chapter II", b"Chapter 2")
    report = run(tmp_path, fake2, today=DAY2)
    assert report.not_modified == 1 and report.changed == 1
    second = saved_lock(tmp_path).entries
    assert set(second) == set(first)
    assert all(e.first_seen == DAY1 for e in second.values())
    assert all(e.fetched_on == DAY2 for e in second.values())
    assert second["rbi:list:md"].status == "not_modified"


def test_not_modified_listing_is_reparsed_from_raw(tmp_path):
    fake = FakeRBI()
    for url in RBI_LISTINGS.values():
        fake.etag_for[url] = '"v1"'
    run(tmp_path, fake)
    report = run(tmp_path, fake, today=DAY2)
    assert report.not_modified == N_LISTINGS
    assert report.selected == FIXTURE_SELECTED
    assert len(fake.doc_requests) == 2 * N_DOCS


def test_validators_sent_only_when_raw_is_held(tmp_path):
    fake = FakeRBI()
    for url in RBI_LISTINGS.values():
        fake.etag_for[url] = '"v1"'
    run(tmp_path, fake)
    (tmp_path / "raw" / "rbi_list_amend.html").unlink()  # e.g. a fresh clone of corpus.lock
    fake.seen.clear()
    report = run(tmp_path, fake, today=DAY2)
    sent = {str(r.url): r.headers.get("if-none-match") for r in fake.seen}
    assert sent[RBI_LISTINGS["amend"]] is None
    assert sent[RBI_LISTINGS["md"]] == '"v1"'
    assert report.not_modified == N_LISTINGS - 1
    assert (tmp_path / "raw" / "rbi_list_amend.html").exists()


def test_5xx_is_a_per_document_failure(tmp_path):
    fake = FakeRBI()
    bad = "https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12550&Mode=0"
    fake.overrides[bad] = lambda r: httpx.Response(503)
    report = run(tmp_path, fake)
    assert report.blocked == 0
    assert report.errors == [{"doc_key": "rbi:nt:12550", "url": bad, "error": "HTTP 503"}]
    assert report.new == N_LISTINGS + N_DOCS - 1
    assert len(fake.doc_requests) == N_DOCS  # the run went on past the failure
    assert "rbi:nt:12550" not in saved_lock(tmp_path).entries
    assert "rbi:nt:12550" in report.repealed_stub_only
    # G2 is the gate on whether RBI still serves repealed Directions' text (see the gate's
    # tests below); a failed fetch of a G2 page is no evidence either way
    assert report.g2 is None


def test_redirect_to_rbidocs_is_a_per_document_failure(tmp_path):
    fake = FakeRBI()
    bad = "https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12030&Mode=0"
    fake.overrides[bad] = lambda r: httpx.Response(
        302, headers={"location": "https://rbidocs.rbi.org.in/rdocs/x.PDF"}
    )
    report = run(tmp_path, fake)
    assert [e["doc_key"] for e in report.errors] == ["rbi:nt:12030"]
    assert "rbidocs" in report.errors[0]["error"]
    assert not any(r.url.host == "rbidocs.rbi.org.in" for r in fake.seen)
    assert "rbi:nt:12030" in report.repealed_stub_only


def test_not_html_and_gone_become_stubs(tmp_path):
    fake = FakeRBI()
    pdf = "https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12848&Mode=0"
    gone = "https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12550&Mode=0"
    fake.overrides[pdf] = lambda r: httpx.Response(
        200, content=b"%PDF-1.4", headers={"content-type": "application/pdf"}
    )
    fake.overrides[gone] = lambda r: httpx.Response(404)
    report = run(tmp_path, fake)
    assert report.not_html == 1 and report.gone == 1
    assert {"rbi:nt:12848", "rbi:nt:12550"} <= set(report.repealed_stub_only)
    assert not set(G2_DOCS) & set(report.repealed_html)
    entries = saved_lock(tmp_path).entries
    assert entries["rbi:nt:12848"].status == "not_html"
    assert entries["rbi:nt:12550"].status == "gone"
    assert report.g2 == "H0"  # H0: neither repealed Direction is served as text


def test_page_gone_after_a_good_fetch_is_a_stub(tmp_path):
    """A gone entry keeps its last good hashes and raw file; its status decides."""
    run(tmp_path, FakeRBI())
    fake = FakeRBI()
    gone = "https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12848&Mode=0"
    fake.overrides[gone] = lambda r: httpx.Response(410)
    report = run(tmp_path, fake, today=DAY2)
    entry = saved_lock(tmp_path).entries["rbi:nt:12848"]
    assert entry.status == "gone" and entry.content_sha256  # last good hashes kept
    assert (tmp_path / "raw" / "rbi_nt_12848.html").exists()
    assert "rbi:nt:12848" in report.repealed_stub_only
    assert "rbi:nt:12848" not in report.repealed_html


def test_repealed_lists_come_from_lock_state(tmp_path):
    fake = FakeRBI()
    first = run(tmp_path, fake)
    assert sorted(first.repealed_html) == sorted(
        ["rbi:nt:12848", "rbi:nt:12550", "rbi:nt:12030", "rbi:md:10564"]
    )
    assert first.repealed_stub_only == []
    # the trimmed fixture page has a short main region: served as HTML, but under 500 words
    assert all(n < 500 for n in first.repealed_words.values())
    assert first.g2 == "H0"
    # second run: every document answers 304, so no body arrives, yet the lists are the same
    fake2 = FakeRBI()
    for doc in fake.doc_requests:
        fake2.etag_for[str(doc.url)] = '"d"'
    for url in RBI_LISTINGS.values():
        fake2.etag_for[url] = '"d"'
    run(tmp_path, fake2, today=DAY2)  # serves etags
    third = run(tmp_path, fake2, today=DAY2)
    assert third.not_modified == N_LISTINGS + N_DOCS
    assert sorted(third.repealed_html) == sorted(first.repealed_html)
    assert third.repealed_words == first.repealed_words


def test_lock_saved_every_10_pages(tmp_path):
    fake = FakeRBI()
    on_disk: dict[int, int] = {}

    def peek(n, request):
        path = tmp_path / "corpus.lock"
        on_disk[n] = len(path.read_text().splitlines()) if path.exists() else 0

    fake.on_request = peek
    run(tmp_path, fake)
    # before request 25 (4 listings + 20 documents done) at least 20 entries are on disk
    assert on_disk[25] >= 20
    assert all(on_disk[n] >= n - 1 - 10 for n in on_disk)


def test_lock_saved_on_any_exception(tmp_path):
    fake = FakeRBI()

    def stop(n, request):
        if n == 8:
            raise KeyboardInterrupt

    fake.on_request = stop
    with pytest.raises(KeyboardInterrupt):
        run(tmp_path, fake)
    assert len(saved_lock(tmp_path).entries) == 7


@pytest.mark.parametrize(
    "response",
    [lambda r: httpx.Response(503), lambda r: httpx.Response(404)],
    ids=["5xx", "gone"],
)
def test_listing_failure_stops_before_documents(tmp_path, response):
    fake = FakeRBI()
    fake.overrides[RBI_LISTINGS["wd"]] = response
    with pytest.raises(fetch.ListingUnavailable) as err:
        run(tmp_path, fake)
    assert fake.doc_requests == []
    assert len(fake.seen) == N_LISTINGS  # every listing was tried
    report = err.value.report
    assert [e["doc_key"] for e in report.errors] == ["rbi:list:wd"]
    assert report.selected == {} and report.g2 is None
    assert {"rbi:list:md", "rbi:list:amend", "rbi:list:rss"} <= set(saved_lock(tmp_path).entries)


def test_listing_failure_cli_writes_report(tmp_path, monkeypatch):
    fake = FakeRBI()
    fake.overrides[RBI_LISTINGS["amend"]] = lambda r: httpx.Response(502)
    monkeypatch.setattr(fetch, "make_client", lambda: client_for(fake))
    result = cli(tmp_path, "rbi", "--dry-run")
    assert result.exit_code == 1, result.output
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["errors"][0]["error"] == "HTTP 502"


def test_network_failure_still_writes_report(tmp_path, monkeypatch):
    fake = FakeRBI()
    target = "https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12943"

    def down(request):
        raise httpx.ConnectError("down")

    fake.overrides[target] = down
    monkeypatch.setattr(fetch, "make_client", lambda: client_for(fake))
    (tmp_path / "report.json").write_text('{"stale": true}')
    result = cli(tmp_path, "rbi")
    assert result.exit_code == 1
    assert isinstance(result.exception, httpx.ConnectError)
    report = json.loads((tmp_path / "report.json").read_text())
    assert "stale" not in report
    assert report["requested"] > N_LISTINGS
    assert len(saved_lock(tmp_path).entries) == report["new"]


def test_g2_undecided_without_evidence():
    assert g2_outcome(report_with({"rbi:nt:12848": 4000})) is None  # 12550 never selected
    errored = report_with({"rbi:nt:12848": 4000}, ["rbi:nt:12550"])
    errored.errors.append({"doc_key": "rbi:nt:12550", "url": "u", "error": "HTTP 503"})
    assert g2_outcome(errored) is None


def test_lock_and_raw_dir_must_agree(tmp_path):
    lock = lock_at(tmp_path)
    with pytest.raises(ValueError):
        run_fetch(client_for(FakeRBI()), lock, tmp_path / "other", today=DAY1)


def test_cli_writes_report(tmp_path, monkeypatch):
    fake = FakeRBI()
    monkeypatch.setattr(fetch, "make_client", lambda: client_for(fake))
    monkeypatch.setattr(fetch, "today_ist", lambda: DAY1)
    result = cli(tmp_path, "rbi", "--dry-run")
    assert result.exit_code == 0, result.output
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["selected"] == FIXTURE_SELECTED
    assert report["fetched_on"] == DAY1
    assert json.loads(result.output) == report


def test_cli_too_many_exits_4(tmp_path, monkeypatch):
    fake = FakeRBI()
    monkeypatch.setattr(fetch, "make_client", lambda: client_for(fake))
    result = cli(tmp_path, "rbi", "--dry-run", "--max-pages", "2")
    assert result.exit_code == 4, result.output
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["selected"] == FIXTURE_SELECTED
    assert report["too_many"] == {"n": N_DOCS, "max_pages": 2}


def test_listing_urls():
    assert RBI_LISTINGS == {
        "md": "https://www.rbi.org.in/Scripts/BS_ViewMasterDirections.aspx",
        "amend": "https://www.rbi.org.in/Scripts/Fs_AmendmentDirections.aspx",
        "rss": "https://rbi.org.in/notifications_rss.xml",
        "wd": "https://www.rbi.org.in/Scripts/NotificationUserWithdrawnCircular.aspx",
    }


# ---- gate G2: is repealed text served? (H1 both pages, H1-partial one, H0 neither) ---------


def report_with(html: dict[str, int], stubs: list[str] = ()) -> FetchReport:
    return FetchReport(
        fetched_on=DAY1,
        repealed_html=list(html),
        repealed_words=dict(html),
        repealed_stub_only=list(stubs),
    )


def test_g2_outcomes():
    assert G2_DOCS == ("rbi:nt:12848", "rbi:nt:12550")
    assert g2_outcome(report_with({"rbi:nt:12848": 4000, "rbi:nt:12550": 9000})) == "H1"
    assert g2_outcome(report_with({"rbi:nt:12848": 4000}, ["rbi:nt:12550"])) == "H1-partial"
    assert g2_outcome(report_with({"rbi:nt:12550": 500}, ["rbi:nt:12848"])) == "H1-partial"
    assert g2_outcome(report_with({}, list(G2_DOCS))) == "H0"
    # served as HTML but with a parsed body under 500 words does not count as served
    assert g2_outcome(report_with({"rbi:nt:12848": 499, "rbi:nt:12550": 9000})) == "H1-partial"


def test_short_g2_page_is_not_served_because_of_its_archive_menu(tmp_path):
    # The fixture's own text is under 500 words. Its menu is repeated to the length of a real
    # one, which alone is over 500 words.
    page = fixture("nt12848.html")
    start = page.index(b'<h2 class="accordionButton year"')
    year = page[start : page.index(b"</div></span>", start)]
    page = page[:start] + year * 40 + page[start:]
    lock = lock_at(tmp_path)
    targets = []
    for doc in G2_DOCS:
        url = f"https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id={doc.split(':')[2]}&Mode=0"
        lock.upsert(
            LockEntry(doc, url, DAY1, DAY1, "r", "c", None, None, "ok"), body=page
        )
        targets.append(PageTarget(doc, url, "repealed_direction", []))
    report = FetchReport(fetched_on=DAY1)
    fetch._classify_repealed(fetch._Run(None, lock, report, DAY1), targets)
    assert all(0 < n < 500 for n in report.repealed_words.values())
    assert report.repealed_html == list(G2_DOCS)
    assert g2_outcome(report) == "H0"


def test_cli_default_cap_is_266(tmp_path, monkeypatch):
    seen = {}

    def fake_run(client, lock, raw_dir, **kwargs):
        seen.update(kwargs)
        return FetchReport(fetched_on=DAY1)

    monkeypatch.setattr(fetch, "run_fetch", fake_run)
    result = cli(tmp_path, "rbi")
    assert result.exit_code == 0, result.output
    assert seen["max_pages"] == 266


# ---- helpers ---------------------------------------------------------------------------------


def cli(tmp_path: Path, *args: str):
    from inforce.cli import app

    common = ["--lock", str(tmp_path / "corpus.lock"), "--raw-dir", str(tmp_path / "raw")]
    if args[0] == "rbi":
        common += ["--report", str(tmp_path / "report.json")]
    return CliRunner().invoke(app, ["fetch", *args, *common])


# ---- rehash, import keeps validators, import robustness ------------------------------------

MD_URL_12943 = "https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12943"
NT_URL_12848 = "https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12848&Mode=0"


def lock_with_etag(tmp_path: Path) -> Lock:
    """One fetched page with validators, recorded on DAY1 under an older hash."""
    fake = FakeRBI()
    fake.etag_for[MD_URL_12943] = '"e1"'
    lock = lock_at(tmp_path)
    run_fetch(client_for(fake), lock, tmp_path / "raw", listings={"md": RBI_LISTINGS["md"]},
              today=DAY1)
    entry = lock.entries["rbi:md:12943"]
    assert entry.etag == '"e1"'
    lock.entries["rbi:md:12943"] = dataclasses.replace(entry, content_sha256="0" * 64)
    lock.save()
    return lock_at(tmp_path)


def test_rehash_recomputes_content_hash_only(tmp_path):
    before = lock_with_etag(tmp_path).entries["rbi:md:12943"]
    raw = tmp_path / "raw" / "rbi_md_12943.html"
    stat = raw.stat()
    assert fetch.rehash(lock_at(tmp_path), "rbi:md:12943") is True
    after = saved_lock(tmp_path).entries["rbi:md:12943"]
    assert after.content_sha256 == content_sha256(raw.read_bytes())
    assert after == dataclasses.replace(before, content_sha256=after.content_sha256)
    assert after.etag == '"e1"'  # validators, dates and raw hash untouched
    assert raw.stat().st_mtime_ns == stat.st_mtime_ns  # the raw file is not rewritten
    assert fetch.rehash(lock_at(tmp_path), "rbi:md:12943") is False  # already current


def test_rehash_cli(tmp_path):
    lock_with_etag(tmp_path)
    result = cli(tmp_path, "rehash", "rbi:md:12943")
    assert result.exit_code == 0, result.output
    assert "rbi:md:12943: content_sha256 updated" in result.output
    assert saved_lock(tmp_path).entries["rbi:md:12943"].etag == '"e1"'


def test_rehash_refuses_missing_or_mismatched_raw(tmp_path):
    lock_with_etag(tmp_path)
    with pytest.raises(ValueError, match="no lock entry"):
        fetch.rehash(lock_at(tmp_path), "rbi:md:1")
    raw = tmp_path / "raw" / "rbi_md_12943.html"
    raw.write_bytes(raw.read_bytes() + b" ")
    with pytest.raises(ValueError, match="raw file does not match"):
        fetch.rehash(lock_at(tmp_path), "rbi:md:12943")
    raw.unlink()
    with pytest.raises(ValueError, match="no raw file"):
        fetch.rehash(lock_at(tmp_path), "rbi:md:12943")
    result = cli(tmp_path, "rehash", "rbi:md:12943")
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)  # a clean refusal, no traceback
    assert "refused: " in result.output


def test_import_keeps_validators_unless_given(tmp_path):
    lock_with_etag(tmp_path)
    page = tmp_path / "saved.html"
    page.write_bytes(fixture("md12943_b.html"))
    import_page(lock_at(tmp_path), page, doc_id="rbi:md:12943", url=MD_URL_12943, today=DAY2)
    kept = saved_lock(tmp_path).entries["rbi:md:12943"]
    assert kept.etag == '"e1"' and kept.fetched_on == DAY2 and kept.first_seen == DAY1
    result = cli(tmp_path, "import", str(page), "--doc-id", "rbi:md:12943", "--url",
                 MD_URL_12943, "--etag", '"e2"', "--last-modified", "Tue, 22 Dec 2026 00:00:00 GMT")
    assert result.exit_code == 0, result.output
    given = saved_lock(tmp_path).entries["rbi:md:12943"]
    assert given.etag == '"e2"'
    assert given.last_modified == "Tue, 22 Dec 2026 00:00:00 GMT"


@pytest.mark.parametrize(
    "doc_id,url",
    [
        ("rbi:nt:12550", NT_URL_12848),  # wrong id
        ("rbi:md:12848", NT_URL_12848),  # wrong kind: a notification URL for an MD id
        ("rbi:nt:12943", MD_URL_12943),  # wrong kind the other way
        ("rbi:nt:12848", "https://www.rbi.org.in/Scripts/NotificationUser.aspx"),  # no id
        ("rbi:list:md", RBI_LISTINGS["amend"]),  # another listing's URL
    ],
)
def test_import_refuses_id_url_mismatch(tmp_path, doc_id, url):
    page = tmp_path / "saved.html"
    page.write_bytes(fixture("md12943_a.html"))
    with pytest.raises(ValueError, match="does not match"):
        import_page(lock_at(tmp_path), page, doc_id=doc_id, url=url, today=DAY1)
    assert not (tmp_path / "corpus.lock").exists()


def test_import_accepts_matching_ids(tmp_path):
    page = tmp_path / "saved.html"
    page.write_bytes(fixture("md12943_a.html"))
    lock = lock_at(tmp_path)
    url = "https://www.rbi.org.in/scripts/notificationuser.aspx?id=12848&Mode=0"  # any case
    assert import_page(lock, page, doc_id="rbi:nt:12848", url=url, today=DAY1) == "new"
    assert import_page(lock, page, doc_id="rbi:list:md", url=RBI_LISTINGS["md"],
                       today=DAY1) == "new"


@pytest.mark.parametrize(
    "body,doc_id,url,message",
    [
        # passes the challenge test (it has a page_title) but has no text to hash
        (b'<html><head><meta class="page_title"></head></html>', "rbi:nt:12848",
         NT_URL_12848, "no content"),
        (None, "rbi:xx:1", NT_URL_12848, "not a document id"),
        (None, "rbi:nt:12550", NT_URL_12848, "does not match"),
    ],
    ids=["content-error", "bad-id", "id-mismatch"],
)
def test_import_cli_refuses_cleanly(tmp_path, body, doc_id, url, message):
    page = tmp_path / "saved.html"
    page.write_bytes(body if body is not None else fixture("md12943_a.html"))
    result = cli(tmp_path, "import", str(page), "--doc-id", doc_id, "--url", url)
    assert result.exit_code == 1, result.output
    assert isinstance(result.exception, SystemExit)  # no traceback
    assert "refused: " in result.output and message in result.output
    assert "Traceback" not in result.output


def test_default_max_pages_is_266():
    import inspect

    assert inspect.signature(run_fetch).parameters["max_pages"].default == 266
