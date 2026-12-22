"""Polite HTTP client for www.rbi.org.in, with challenge detection.

Rules: an honest user agent, at least 3 s between requests
per host, conditional GETs, never fetch rbidocs.rbi.org.in, and never retry or work
around a challenge page or a 403/418/429.
"""

from __future__ import annotations

import hashlib
import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Literal
from urllib.parse import urlsplit

import httpx

USER_AGENT = "inforce-research/0.1 (non-commercial research project)"

BLOCKING_CODES = frozenset({403, 418, 429})
RETRY_DELAYS_S = (30.0, 120.0)
RBIDOCS_HOST = "rbidocs.rbi.org.in"
RSS_MAX_BYTES = 2 * 1024 * 1024
_RSS_FORBIDDEN = re.compile(r"<!(DOCTYPE|ENTITY)", re.IGNORECASE)
_XML_ENCODING = re.compile(r"""^\s*<\?xml[^>]*?\bencoding\s*=\s*["']([^"']+)["']""")
_RSS_TAG = re.compile(rb"<(rss|feed|channel)[\s>/]")

Expect = Literal["html", "rss"]
FetchStatus = Literal["ok", "not_modified", "blocked", "gone", "not_html"]


class Blocked(Exception):
    """RBI served a challenge or a blocking status; the run must stop."""

    def __init__(self, url: str) -> None:
        super().__init__(f"blocked by RBI at {url}")
        self.url = url


class ContentError(ValueError):
    """The page has no usable content: nothing to hash, or a feed that fails the RSS guard."""


class RefusedHost(ValueError):
    """A request (or a redirect hop) would go to rbidocs.rbi.org.in, which is never fetched."""

    def __init__(self) -> None:
        super().__init__("rbidocs PDFs are never fetched")


@dataclass(frozen=True)
class FetchResult:
    url: str
    status: FetchStatus
    http_status: int
    body: bytes | None
    etag: str | None
    last_modified: str | None


def is_challenge(body: bytes, expect: Expect) -> bool:
    if b"/TSPD/" in body or b"bobcmn" in body:
        return True
    return expect == "html" and b'class="page_title"' not in body


# ---------------------------------------------------------------- content hash

_VOID = frozenset(
    ["area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"]
)


def _is_main(attrs: list[tuple[str, str | None]]) -> bool:
    return ("role", "main") in attrs


def _is_content_area(attrs: list[tuple[str, str | None]]) -> bool:
    # The Master Directions listing has no main region; its rows sit in div.content_area,
    # outside the site menu and footer (whose wording changes between fetches).
    return any(k == "class" and "content_area" in (v or "").split() for k, v in attrs)


def _is_archive_menu(attrs: list[tuple[str, str | None]]) -> bool:
    # The year-and-month "Archives" sidebar of a notification page, inside its main region.
    return any(k == "class" and "archives" in (v or "").split() for k, v in attrs)


class _TextExtractor(HTMLParser):
    """Collects visible text, skipping script and style.

    With a ``region`` test only text inside the first ``div`` whose attributes pass it
    counts; otherwise only text inside ``<body>`` counts. Text inside a ``div`` that passes
    ``drop`` is left out.
    """

    def __init__(
        self,
        region: Callable[[list[tuple[str, str | None]]], bool] | None,
        drop: Callable[[list[tuple[str, str | None]]], bool] | None = None,
    ) -> None:
        super().__init__(convert_charrefs=True)
        self.region = region
        self.main_only = region is not None
        self.parts: list[str] = []
        self.has_main = False
        self._skip = 0
        self._body = 0
        self._main_depth = 0  # >0 while inside the main div (counts nested divs)
        self._main_done = False
        self.drop = drop
        self._drop_depth = 0  # >0 while inside a dropped div (counts nested divs)

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self._body += 1
        if tag in ("script", "style"):
            self._skip += 1
        if tag == "div":
            if self._drop_depth or (self.drop is not None and self.drop(attrs)):
                self._drop_depth += 1
            if self._main_depth:
                self._main_depth += 1
            elif not self._main_done and self.region is not None and self.region(attrs):
                self.has_main = True
                self._main_depth = 1

    def handle_startendtag(self, tag, attrs):
        # self-closing: no depth change (a self-closed <div/> never counts in HTML5 parsing,
        # but RBI pages are not XHTML-strict; treat it as an empty element)
        pass

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        if tag == "div" and self._drop_depth:
            self._drop_depth -= 1
        if tag == "div" and self._main_depth:
            self._main_depth -= 1
            if not self._main_depth:
                self._main_done = True
        if tag == "body" and self._body:
            self._body -= 1

    def handle_data(self, data):
        if self._skip or self._drop_depth:
            return
        inside = self._main_depth > 0 if self.main_only else self._body > 0
        if inside:
            self.parts.append(data)


def _collapse(parts: list[str]) -> str:
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def _html_text(body: bytes, drop: Callable | None = None) -> str:
    text = body.decode("utf-8", errors="replace")
    # div[role=main], else div.content_area (the Master Directions listing), else <body>
    for region in (_is_main, _is_content_area):
        probe = _TextExtractor(region, drop)
        probe.feed(text)
        probe.close()
        if probe.has_main:
            return _collapse(probe.parts)
    fallback = _TextExtractor(None, drop)
    fallback.feed(text)
    fallback.close()
    return _collapse(fallback.parts)


def guard_rss(body: bytes | str) -> str:
    """Check a feed before parsing and return its text (without a byte-order mark).

    Refused: over 2 MB; not UTF-8 (strict decoding, no NUL characters, no other declared
    encoding), so that a UTF-16 feed cannot hide a declaration from the check; and any
    DOCTYPE or ENTITY declaration. The stdlib XML parser does not defend against entity
    expansion, so a feed that declares anything is refused outright; RBI's feed declares
    nothing. Parse the returned text, which is exactly what was checked.
    """
    try:
        data = body.encode("utf-8") if isinstance(body, str) else body
        if len(data) > RSS_MAX_BYTES:
            raise ContentError(f"feed is {len(data)} bytes, over the {RSS_MAX_BYTES}-byte cap")
        text = data.decode("utf-8").removeprefix("\ufeff")
    except UnicodeError as exc:
        raise ContentError(f"feed is not UTF-8: {exc}") from exc
    if "\x00" in text:
        raise ContentError("feed is not UTF-8: it has NUL characters (UTF-16 or UTF-32?)")
    declared = _XML_ENCODING.match(text)
    if declared and declared.group(1).strip().lower().replace("_", "-") not in ("utf-8", "utf8"):
        raise ContentError(f"feed is not UTF-8: it declares {declared.group(1)!r}")
    if _RSS_FORBIDDEN.search(text):
        raise ContentError("feed carries a DOCTYPE or ENTITY declaration")
    return text


def parse_xml(body: bytes | str) -> ET.Element:
    """Guarded XML parse for feeds: guard_rss first, and ParseError becomes ContentError."""
    text = guard_rss(body)
    try:
        return ET.fromstring(text)
    except ET.ParseError as exc:
        raise ContentError(f"feed is not well-formed XML: {exc}") from exc


def _rss_text(body: bytes) -> str:
    root = parse_xml(body)
    lines = []
    for item in root.iter("item"):
        fields = [(item.findtext(tag) or "").strip() for tag in ("title", "link", "pubDate")]
        lines.append("\t".join(fields))
    return "\n".join(lines)


def _is_rss(body: bytes) -> bool:
    # An XML declaration alone is not enough: XHTML pages may carry one too. The tag name
    # must be whole (followed by ">", whitespace or "/"), so <feedback> is not a feed.
    return _RSS_TAG.search(body[:2048].lower()) is not None


def main_text(body: bytes) -> str:
    """The page's own text: its main region (else content area, else body) without the archive
    menu, which gains an entry every year. content_sha256 hashes exactly this for HTML."""
    return _html_text(body, drop=_is_archive_menu)


def content_sha256(body: bytes) -> str:
    """Hash of the page content, ignoring rotating chrome (scripts, styles, menus).

    HTML: ``main_text``, that is the text of ``div[role=main]``, else of ``div.content_area``,
    else the ``<body>`` text, without the archive menu, with ``<script>`` and ``<style>``
    removed and whitespace collapsed. RSS: item
    titles, links and dates.
    Raises ContentError instead of hashing an empty string.
    """
    text = _rss_text(body) if _is_rss(body) else main_text(body)
    if not text.strip():
        raise ContentError("no content to hash: no div[role=main] and no <body> text")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------- client


def _guard_host(request: httpx.Request) -> None:
    if request.url.host.lower() == RBIDOCS_HOST:
        raise RefusedHost()


class PoliteClient:
    def __init__(
        self,
        transport: httpx.BaseTransport | None = None,
        min_interval_s: float = 3.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        # Redirects are followed inside one get(). Every hop goes through the request hooks,
        # so a hop is refused if it points at rbidocs and is paced against its own host's
        # timer like any other request. Redirect responses themselves are not
        # challenge-checked: only the final response's status and body are classified.
        self._http = httpx.Client(
            transport=transport,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
            timeout=60.0,
            event_hooks={"request": [_guard_host, self._pace], "response": [self._mark]},
        )
        self._min_interval_s = min_interval_s
        self._clock = clock
        self._sleep = sleep
        self._last: dict[str, float] = {}

    def close(self) -> None:
        self._http.close()

    def _wait_turn(self, host: str) -> None:
        last = self._last.get(host)
        if last is not None:
            wait = self._min_interval_s - (self._clock() - last)
            if wait > 0:
                self._sleep(wait)

    def _pace(self, request: httpx.Request) -> None:
        """Request hook: wait until min_interval_s has passed since this host's last response."""
        self._wait_turn(request.url.host.lower())

    def _mark(self, response: httpx.Response) -> None:
        """Response hook: start this host's interval (also for redirect hops)."""
        self._last[response.request.url.host.lower()] = self._clock()

    def _send(self, url: str, headers: dict[str, str]) -> httpx.Response:
        host = (urlsplit(url).hostname or "").lower()
        attempt = 0
        while True:
            try:
                response = self._http.get(url, headers=headers)
            except httpx.TransportError as exc:
                try:
                    failed = exc.request.url.host.lower()  # may be a redirect hop's host
                except RuntimeError:  # no request attached
                    failed = host
                self._last[failed] = self._clock()
                if attempt >= len(RETRY_DELAYS_S):
                    raise
                self._sleep(RETRY_DELAYS_S[attempt])
                attempt += 1
                continue
            # restart the final host's interval once the whole body has arrived
            self._last[response.request.url.host.lower()] = self._clock()
            return response

    def get(
        self,
        url: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
        expect: Expect = "html",
    ) -> FetchResult:
        if (urlsplit(url).hostname or "").lower() == RBIDOCS_HOST:
            raise RefusedHost()
        headers: dict[str, str] = {}
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified
        response = self._send(url, headers)
        code = response.status_code

        def result(status: FetchStatus, body: bytes | None = None) -> FetchResult:
            return FetchResult(
                url=url,
                status=status,
                http_status=code,
                body=body,
                etag=response.headers.get("etag"),
                last_modified=response.headers.get("last-modified"),
            )

        if code == 304:
            return result("not_modified")
        if code in BLOCKING_CODES:
            return result("blocked")
        if code in (404, 410):
            return result("gone")
        if code >= 400:
            raise httpx.HTTPStatusError(
                f"unexpected HTTP {code} for {url}", request=response.request, response=response
            )
        body = response.content
        ctype = response.headers.get("content-type", "").lower()
        looks_html = "html" in ctype
        if ctype and expect == "html" and not looks_html:
            return result("not_html")
        if is_challenge(body, expect):
            return result("blocked")
        if expect == "rss" and looks_html:
            return result("not_html")
        return result("ok", body)
