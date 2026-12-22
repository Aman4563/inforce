"""Polite HTTP client for www.rbi.org.in, with challenge detection.

Rules (plan Global Constraints): honest user agent, at least 3 s between requests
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

Expect = Literal["html", "rss"]
FetchStatus = Literal["ok", "not_modified", "blocked", "gone", "not_html"]


class Blocked(Exception):
    """RBI served a challenge or a blocking status; the run must stop."""

    def __init__(self, url: str) -> None:
        super().__init__(f"blocked by RBI at {url}")
        self.url = url


class ContentError(ValueError):
    """The page has no content to hash."""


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


class _TextExtractor(HTMLParser):
    """Collects visible text, skipping script and style.

    With ``main_only`` only text inside the first ``div[role=main]`` counts; otherwise
    only text inside ``<body>`` counts.
    """

    def __init__(self, main_only: bool) -> None:
        super().__init__(convert_charrefs=True)
        self.main_only = main_only
        self.parts: list[str] = []
        self.has_main = False
        self._skip = 0
        self._body = 0
        self._main_depth = 0  # >0 while inside the main div (counts nested divs)
        self._main_done = False

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self._body += 1
        if tag in ("script", "style"):
            self._skip += 1
        if tag == "div":
            if self._main_depth:
                self._main_depth += 1
            elif not self._main_done and ("role", "main") in attrs:
                self.has_main = True
                self._main_depth = 1

    def handle_startendtag(self, tag, attrs):
        # self-closing: no depth change (a self-closed <div/> never counts in HTML5 parsing,
        # but RBI pages are not XHTML-strict; treat it as an empty element)
        pass

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        if tag == "div" and self._main_depth:
            self._main_depth -= 1
            if not self._main_depth:
                self._main_done = True
        if tag == "body" and self._body:
            self._body -= 1

    def handle_data(self, data):
        if self._skip:
            return
        inside = self._main_depth > 0 if self.main_only else self._body > 0
        if inside:
            self.parts.append(data)


def _collapse(parts: list[str]) -> str:
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def _html_text(body: bytes) -> str:
    text = body.decode("utf-8", errors="replace")
    probe = _TextExtractor(main_only=True)
    probe.feed(text)
    probe.close()
    if probe.has_main:
        return _collapse(probe.parts)
    # no div[role=main] (listings, FAQs): fall back to the <body> text
    fallback = _TextExtractor(main_only=False)
    fallback.feed(text)
    fallback.close()
    return _collapse(fallback.parts)


def _rss_text(body: bytes) -> str:
    root = ET.fromstring(body)
    lines = []
    for item in root.iter("item"):
        fields = [(item.findtext(tag) or "").strip() for tag in ("title", "link", "pubDate")]
        lines.append("\t".join(fields))
    return "\n".join(lines)


def _is_rss(body: bytes) -> bool:
    head = body[:2048].lstrip().lower()
    return head.startswith(b"<?xml") or b"<rss" in head


def content_sha256(body: bytes) -> str:
    """Hash of the page content, ignoring rotating chrome (scripts, styles, menus).

    HTML: the text of ``div[role=main]``, else the ``<body>`` text, with ``<script>`` and
    ``<style>`` removed and whitespace collapsed. RSS: item titles, links and dates.
    Raises ContentError instead of hashing an empty string.
    """
    text = _rss_text(body) if _is_rss(body) else _html_text(body)
    if not text.strip():
        raise ContentError("no content to hash: no div[role=main] and no <body> text")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------- client


def _guard_host(request: httpx.Request) -> None:
    if request.url.host.lower() == RBIDOCS_HOST:
        raise ValueError("rbidocs PDFs are never fetched")


class PoliteClient:
    def __init__(
        self,
        transport: httpx.BaseTransport | None = None,
        min_interval_s: float = 3.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._http = httpx.Client(
            transport=transport,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
            timeout=60.0,
            event_hooks={"request": [_guard_host]},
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

    def _send(self, url: str, headers: dict[str, str]) -> httpx.Response:
        host = urlsplit(url).hostname or ""
        attempt = 0
        while True:
            self._wait_turn(host)
            try:
                response = self._http.get(url, headers=headers)
            except httpx.TransportError:
                self._last[host] = self._clock()
                if attempt >= len(RETRY_DELAYS_S):
                    raise
                self._sleep(RETRY_DELAYS_S[attempt])
                attempt += 1
                continue
            self._last[host] = self._clock()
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
            raise ValueError("rbidocs PDFs are never fetched")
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
