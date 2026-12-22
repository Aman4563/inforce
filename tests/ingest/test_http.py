import hashlib
import itertools
import re
from pathlib import Path

import httpx
import pytest

from inforce.ingest.http import (
    USER_AGENT,
    Blocked,
    ContentError,
    PoliteClient,
    content_sha256,
    is_challenge,
    main_text,
)

FIX = Path(__file__).parent.parent / "fixtures" / "rbi"
URL = "https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12943"


def fixture(name: str) -> bytes:
    return (FIX / name).read_bytes()


class FakeTime:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def make_client(handler, ft: FakeTime | None = None, **kw) -> PoliteClient:
    ft = ft or FakeTime()
    return PoliteClient(
        transport=httpx.MockTransport(handler), clock=ft.clock, sleep=ft.sleep, **kw
    )


def ok_page(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200, content=fixture("md12943_a.html"), headers={"content-type": "text/html"}
    )


def test_user_agent_is_honest():
    seen = []

    def handler(request):
        seen.append(request.headers["user-agent"])
        return ok_page(request)

    result = make_client(handler).get(URL)
    assert result.status == "ok"
    assert seen == [USER_AGENT]
    assert USER_AGENT == "inforce-research/0.1 (non-commercial research project)"
    assert "Mozilla" not in seen[0]


def test_min_interval():
    ft = FakeTime()
    client = make_client(ok_page, ft)
    for _ in range(3):
        client.get(URL)
    assert sum(ft.slept) >= 6.0


def test_conditional_get():
    seen = {}

    def handler(request):
        seen.update(request.headers)
        return httpx.Response(304)

    result = make_client(handler).get(URL, etag='"abc"', last_modified="Mon, 01 Jan 2026 00:00:00 GMT")
    assert seen["if-none-match"] == '"abc"'
    assert seen["if-modified-since"] == "Mon, 01 Jan 2026 00:00:00 GMT"
    assert result.status == "not_modified"
    assert result.body is None
    assert result.http_status == 304


def test_ok_returns_body_and_validators():
    def handler(request):
        return httpx.Response(
            200,
            content=fixture("md12943_a.html"),
            headers={"content-type": "text/html; charset=utf-8", "etag": '"e1"',
                     "last-modified": "Tue, 02 Jan 2026 00:00:00 GMT"},
        )

    result = make_client(handler).get(URL)
    assert result.status == "ok"
    assert result.body == fixture("md12943_a.html")
    assert result.etag == '"e1"'
    assert result.last_modified == "Tue, 02 Jan 2026 00:00:00 GMT"
    assert result.url == URL


def test_challenge_is_blocked():
    def handler(request):
        return httpx.Response(200, content=fixture("challenge.html"),
                              headers={"content-type": "text/html"})

    result = make_client(handler).get(URL)
    assert result.status == "blocked"
    assert result.body is None


@pytest.mark.parametrize("code", [403, 418, 429])
def test_blocking_codes(code):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(code, content=b"nope")

    ft = FakeTime()
    result = make_client(handler, ft).get(URL)
    assert result.status == "blocked"
    assert result.http_status == code
    assert result.body is None
    assert len(calls) == 1  # a blocked result never retries
    assert ft.slept == []


def test_gone_and_not_html():
    def gone(request):
        return httpx.Response(404)

    assert make_client(gone).get(URL).status == "gone"

    def pdf(request):
        return httpx.Response(200, content=b"%PDF-1.4", headers={"content-type": "application/pdf"})

    result = make_client(pdf).get(URL)
    assert result.status == "not_html"
    assert result.body is None


def test_html_without_page_title_is_blocked():
    def handler(request):
        return httpx.Response(200, content=b"<html><body>hello</body></html>",
                              headers={"content-type": "text/html"})

    assert make_client(handler).get(URL).status == "blocked"


def test_network_errors_retry_twice_then_raise():
    calls = []

    def handler(request):
        calls.append(1)
        raise httpx.ConnectError("down")

    ft = FakeTime()
    client = make_client(handler, ft)
    with pytest.raises(httpx.TransportError):
        client.get(URL)
    assert len(calls) == 3
    assert [s for s in ft.slept if s >= 30] == [30, 120]


def test_network_error_then_success():
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow")
        return ok_page(request)

    assert make_client(handler).get(URL).status == "ok"
    assert len(calls) == 2


def test_rbidocs_refused():
    def handler(request):
        raise AssertionError("must not reach the transport")

    client = make_client(handler)
    with pytest.raises(ValueError, match="rbidocs PDFs are never fetched"):
        client.get("https://rbidocs.rbi.org.in/rdocs/notification/PDFs/x.PDF")


def test_rbidocs_redirect_refused():
    def handler(request):
        if request.url.host == "rbidocs.rbi.org.in":
            raise AssertionError("must not reach rbidocs")
        return httpx.Response(302, headers={"location": "https://rbidocs.rbi.org.in/x.PDF"})

    with pytest.raises(ValueError, match="rbidocs PDFs are never fetched"):
        make_client(handler).get(URL)


def test_rss_expect():
    rss = b"<?xml version='1.0'?><rss><channel><item><title>T</title></item></channel></rss>"

    def handler(request):
        return httpx.Response(200, content=rss, headers={"content-type": "application/rss+xml"})

    assert make_client(handler).get("https://www.rbi.org.in/notifications_rss.xml",
                                    expect="rss").status == "ok"


def test_is_challenge():
    assert is_challenge(b'x /TSPD/ y', "rss")
    assert is_challenge(b'window["bobcmn"]', "html")
    assert is_challenge(b"<html></html>", "html")
    assert not is_challenge(b"<html></html>", "rss")
    assert not is_challenge(fixture("md12943_a.html"), "html")
    assert is_challenge(fixture("challenge.html"), "html")


def test_chrome_change_is_unchanged():
    a, b = fixture("md12943_a.html"), fixture("md12943_b.html")
    import hashlib

    assert hashlib.sha256(a).hexdigest() != hashlib.sha256(b).hexdigest()
    assert content_sha256(a) == content_sha256(b)


def test_content_change_is_detected():
    a = fixture("md12943_a.html")
    changed = a.replace(b"Chapter II", b"Chapter 2")
    assert changed != a
    assert content_sha256(changed) != content_sha256(a)


def test_listing_chrome_change_is_unchanged():
    a = fixture("md_list.html")
    assert b'role="main"' not in a  # the listing has no main region: the body fallback applies
    b = re.sub(rb"f5_p:'[A-Z]+'", b"f5_p:'ZZZZ'", a)
    assert a != b
    assert content_sha256(a) == content_sha256(b)
    # the hash is not a constant: a new row changes it
    c = a.replace(b"Relief/Savings Bonds", b"Relief/Savings Bonds 2")
    assert c != a
    assert content_sha256(c) != content_sha256(a)
    from hashlib import sha256

    assert content_sha256(a) != sha256(b"").hexdigest()


def test_script_and_style_in_body_are_ignored():
    page = b"<html><body><style>a{}</style><script>var x=1</script><p>Hello   world</p></body></html>"
    other = b"<html><body><style>b{}</style><script>var y=2</script><p>Hello world</p></body></html>"
    assert content_sha256(page) == content_sha256(other)


def test_nested_main_region_only():
    page = (b'<html><body><p>chrome 1</p><div role="main"><div><p>text</p></div></div>'
            b"<p>chrome 2</p></body></html>")
    other = (b'<html><body><p>different</p><div role="main"><div><p>text</p></div></div>'
             b"<p>other</p></body></html>")
    assert content_sha256(page) == content_sha256(other)


@pytest.mark.parametrize(
    "page",
    [b"", b"<html><head><title>x</title></head></html>", b"<html><body> \n <script>x</script></body></html>",
     b'<html><body><div role="main">  </div></body></html>'],
)
def test_empty_content_raises(page):
    with pytest.raises(ContentError, match="no content"):
        content_sha256(page)


def test_rss_hash_uses_items_only():
    def feed(build_date: str, title: str) -> bytes:
        return (
            f"<?xml version='1.0'?><rss><channel><lastBuildDate>{build_date}</lastBuildDate>"
            f"<item><title>{title}</title><link>https://x/1</link><pubDate>d1</pubDate>"
            f"<description>ignored</description></item></channel></rss>"
        ).encode()

    assert content_sha256(feed("a", "T")) == content_sha256(feed("b", "T"))
    assert content_sha256(feed("a", "T")) != content_sha256(feed("a", "U"))


def test_blocked_is_an_exception_with_url():
    err = Blocked(URL)
    assert err.url == URL
    assert isinstance(err, Exception)


# ---- pacing across hosts and redirect hops, RSS guard, _is_rss --------------------------

RSS_URL = "https://rbi.org.in/notifications_rss.xml"
RSS_BODY = b"<?xml version='1.0'?><rss><channel><item><title>T</title></item></channel></rss>"


def rss_page(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=RSS_BODY, headers={"content-type": "application/rss+xml"})


def gaps(times: list[float]) -> list[float]:
    return [b - a for a, b in itertools.pairwise(times)]


def test_two_hosts_are_paced_independently():
    ft = FakeTime()
    seen: list[tuple[str, float]] = []

    def handler(request):
        seen.append((request.url.host, ft.now))
        return rss_page(request) if request.url.host == "rbi.org.in" else ok_page(request)

    client = make_client(handler, ft)
    for _ in range(3):
        client.get(URL)
        client.get(RSS_URL, expect="rss")
    www = [t for h, t in seen if h == "www.rbi.org.in"]
    bare = [t for h, t in seen if h == "rbi.org.in"]
    assert len(www) == len(bare) == 3
    assert all(g >= 3.0 for g in gaps(www))
    assert all(g >= 3.0 for g in gaps(bare))
    # the other host's first request does not wait behind www's timer
    assert bare[0] == www[0]


def test_redirect_hop_is_paced_against_its_own_host():
    ft = FakeTime()
    seen: list[tuple[str, float]] = []

    def handler(request):
        seen.append((request.url.host, ft.now))
        if request.url.host == "rbi.org.in":
            return httpx.Response(
                301, headers={"location": "https://www.rbi.org.in/notifications_rss.xml"}
            )
        if request.url.path.endswith(".xml"):
            return rss_page(request)
        return ok_page(request)

    client = make_client(handler, ft)
    client.get(URL)
    result = client.get(RSS_URL, expect="rss")
    assert result.status == "ok"
    www = [t for h, t in seen if h == "www.rbi.org.in"]
    assert len(www) == 2
    assert www[1] - www[0] >= 3.0  # the hop to www waited its turn


@pytest.mark.parametrize(
    "body",
    [
        RSS_BODY.replace(b"<rss>", b"<!DOCTYPE rss><rss>"),
        RSS_BODY.replace(b"<channel>", b"<!ENTITY x 'y'><channel>"),
        RSS_BODY.replace(b"<rss>", b"<!doctype rss><rss>"),
        RSS_BODY.replace(b"</channel>", b" " * (2 * 1024 * 1024) + b"</channel>"),
    ],
    ids=["doctype", "entity", "doctype-lower", "over-2mb"],
)
def test_rss_guard_rejects(body):
    with pytest.raises(ContentError):
        content_sha256(body)


def test_rss_parse_error_is_content_error():
    with pytest.raises(ContentError):
        content_sha256(b"<?xml version='1.0'?><rss><channel><item><title>T</item></rss>")


def test_xml_declared_html_is_hashed_as_html():
    page = b"<html><body><p>Hello world</p></body></html>"
    declared = b"<?xml version='1.0' encoding='utf-8'?>" + page
    assert content_sha256(declared) == content_sha256(page)


def test_refused_host_is_a_value_error():
    from inforce.ingest.http import RefusedHost

    def handler(request):
        return httpx.Response(302, headers={"location": "https://rbidocs.rbi.org.in/x.PDF"})

    with pytest.raises(RefusedHost):
        make_client(handler).get(URL)
    assert issubclass(RefusedHost, ValueError)


def test_listing_footer_change_is_unchanged():
    """The Master Directions listing has no main region; its content area decides the hash.

    Between the 2026-12-21 and 2026-12-22 fetches only the site footer changed ("More Links"
    gained a colon, "(652 kb)" became "(652 KB)"); the content area was identical.
    """
    a = fixture("md_list.html")
    assert b'role="main"' not in a and b"content_area" in a

    def with_footer(page: bytes, footer: bytes) -> bytes:
        return page.replace(b"</body>", b'<div id="footer">' + footer + b"</div></body>")

    old = with_footer(a, b'<h2><span class="blue">More</span> Links</h2><li>(652 kb)</li>')
    new = with_footer(a, b'<h2><span class="blue">More</span> Links :</h2><li>(652 KB)</li>')
    assert content_sha256(old) == content_sha256(new)
    edited = new.replace(b"Relief/Savings Bonds", b"Relief/Savings Bonds 2")
    assert content_sha256(edited) != content_sha256(new)


def test_main_region_wins_over_content_area():
    page = (b'<html><body><div class="content_area"><p>area</p>'
            b'<div role="main"><p>main text</p></div></div></body></html>')
    other = page.replace(b"<p>area</p>", b"<p>other</p>")
    assert content_sha256(page) == content_sha256(other)


# ---- _is_rss needs a whole tag name; guard_rss needs UTF-8 -------------------------------


@pytest.mark.parametrize(
    "tag", [b"<feedback>", b"<channels>", b"<rssfeed>", b"<feed-link>"]
)
def test_html_with_lookalike_tags_is_hashed_as_html(tag):
    close = tag.replace(b"<", b"</")
    page = b"<html><body>" + tag + b"Hello world" + close + b"</body></html>"
    plain = b"<html><body><p>Hello world</p></body></html>"
    assert content_sha256(page) == content_sha256(plain)


@pytest.mark.parametrize(
    "head",
    [b'<rss version="2.0">', b"<rss>", b"<rss\n>", b'<feed xmlns="x">', b"<channel/>"],
)
def test_is_rss_accepts_whole_tags(head):
    from inforce.ingest.http import _is_rss

    assert _is_rss(b"<?xml version='1.0'?>" + head)


def test_guard_rss_returns_text_without_bom():
    from inforce.ingest.http import guard_rss

    body = fixture("notif_rss.xml")
    assert body.startswith(b"\xef\xbb\xbf")
    text = guard_rss(body)
    assert text.startswith("<?xml") and "﻿" not in text[:1]


@pytest.mark.parametrize(
    "body",
    [
        # UTF-16 hides "<!DOCTYPE" from a byte search
        "<?xml version='1.0' encoding='utf-16'?><!DOCTYPE rss><rss><channel></channel></rss>"
        .encode("utf-16"),
        "<?xml version='1.0'?><rss><channel></channel></rss>".encode("utf-16-le"),  # no BOM
        "<?xml version='1.0' encoding='latin-1'?><rss><channel><item><title>Caf\xe9</title>"
        "</item></channel></rss>".encode("latin-1"),
        b"<?xml version='1.0' encoding='windows-1252'?><rss><channel></channel></rss>",
        "<?xml version='1.0'?><rss><channel></channel></rss>".encode("utf-32"),
    ],
    ids=["utf16-doctype", "utf16le-no-bom", "latin1", "declares-cp1252", "utf32"],
)
def test_guard_rss_refuses_non_utf8(body):
    from inforce.ingest.http import guard_rss, parse_xml

    with pytest.raises(ContentError, match="UTF-8"):
        guard_rss(body)
    with pytest.raises(ContentError, match="UTF-8"):
        parse_xml(body)


def test_neither_the_text_nor_the_hash_includes_the_archive_menu():
    # A real page keeps its year-and-month archive menu inside the main region. It is over
    # 500 words on a full page, so counting it would make a cover page look like full text.
    body = (FIX / "nt12848.html").read_bytes()
    text = main_text(body)
    assert "Short title and commencement" in text
    assert "All Months" not in text
    assert content_sha256(body) == hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_a_new_year_in_the_archive_menu_does_not_change_the_hash():
    body = (FIX / "nt12848.html").read_bytes()
    start = body.index(b'<h2 class="accordionButton year"')
    year = body[start : body.index(b"</div></span>", start)]
    assert b"2026" in year
    later = body[:start] + year.replace(b"2026", b"2027") + body[start:]
    assert later != body
    assert content_sha256(later) == content_sha256(body)


def test_nested_menu_divs_are_left_out_and_the_text_after_them_is_kept():
    # One menu with nested divs and words between their closing tags, then real text.
    page = (
        b'<body><div role="main"><p>before</p>'
        b'<div class="grid_1 archives"><div><div>January</div>February</div>March</div>'
        b"<p>after</p></div><p>footer</p></body>"
    )
    assert main_text(page) == "before after"
