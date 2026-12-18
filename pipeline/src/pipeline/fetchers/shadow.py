"""Our own scraper, run in SHADOW mode only (D12/D13).

Plain HTTP + our own cleaning. Polite: robots.txt, a clear User-Agent, a delay
between requests to the same domain, a timeout, retry with backoff on transient
errors. Its results are logged for comparison and never reach production.
"""
from __future__ import annotations

import threading
import time
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from ..models import FetchResult
from .html_clean import clean_html


class PoliteHttp:
    """Shared by the shadow scraper and discovery (article + homepage checks)."""

    def __init__(self, user_agent: str, timeout_s: float, per_domain_delay_s: float,
                 respect_robots: bool = True, max_bytes: int = 3_000_000, client: httpx.Client | None = None):
        self.ua = user_agent
        self.delay = per_domain_delay_s
        self.respect_robots = respect_robots
        self.max_bytes = max_bytes
        self._http = client or httpx.Client(timeout=timeout_s, follow_redirects=True,
                                            headers={"User-Agent": user_agent,
                                                     "Accept": "text/html,application/xhtml+xml"})
        self._last: dict[str, float] = {}
        self._robots: dict[str, RobotFileParser | None] = {}
        self._lock = threading.Lock()

    @property
    def client(self) -> httpx.Client:
        return self._http

    def _wait_turn(self, host: str) -> None:
        with self._lock:
            now = time.monotonic()
            nxt = self._last.get(host, 0) + self.delay
            wait = max(0.0, nxt - now)
            self._last[host] = now + wait
        if wait:
            time.sleep(wait)

    def allowed(self, url: str) -> bool:
        if not self.respect_robots:
            return True
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        with self._lock:
            cached = self._robots.get(origin, "missing")
        if cached == "missing":
            rp: RobotFileParser | None = RobotFileParser()
            try:
                r = self._http.get(origin + "/robots.txt")
                if r.status_code >= 400:
                    rp = None  # no robots.txt → allowed
                else:
                    rp.parse(r.text.splitlines())
            except httpx.HTTPError:
                rp = None
            with self._lock:
                self._robots[origin] = rp
            cached = rp
        return cached is None or cached.can_fetch(self.ua, url)

    def get(self, url: str, retries: int = 1) -> httpx.Response:
        host = urlsplit(url).netloc
        attempt = 0
        while True:
            self._wait_turn(host)
            try:
                r = self._http.get(url)
            except (httpx.TimeoutException, httpx.NetworkError):
                attempt += 1
                if attempt > retries:
                    raise
                time.sleep(2 ** attempt)
                continue
            if r.status_code in (429, 502, 503) and attempt < retries:
                attempt += 1
                time.sleep(2 ** attempt)
                continue
            return r


class ShadowFetcher:
    name = "ours"

    def __init__(self, http: PoliteHttp):
        self.http = http

    def fetch(self, url: str) -> FetchResult:
        t0 = time.monotonic()

        def fail(code: str, detail: str, status: int | None = None) -> FetchResult:
            return FetchResult(url=url, ok=False, status=status, ms=int((time.monotonic() - t0) * 1000),
                               error=code, error_detail=detail)

        try:
            if not self.http.allowed(url):
                return fail("robots_disallowed", "disallowed by robots.txt")
            r = self.http.get(url)
        except httpx.TimeoutException:
            return fail("timeout", "timed out")
        except httpx.HTTPError as e:
            return fail("network", str(e)[:200])

        if r.status_code >= 400:
            code = {404: "http_404", 403: "http_403"}.get(r.status_code,
                                                         "http_5xx" if r.status_code >= 500 else f"http_{r.status_code}")
            return fail(code, f"site returned {r.status_code}", r.status_code)
        ctype = r.headers.get("content-type", "")
        if "html" not in ctype and "xml" not in ctype:
            return fail("not_html", f"content-type {ctype}", r.status_code)
        if len(r.content) > self.http.max_bytes:
            return fail("too_large", f"{len(r.content)} bytes", r.status_code)

        text, footer, links = clean_html(r.text, str(r.url))
        ms = int((time.monotonic() - t0) * 1000)
        if not text.strip():
            return FetchResult(url=url, ok=False, status=r.status_code, ms=ms, error="empty",
                               error_detail="page returned no text (likely needs JavaScript)")
        return FetchResult(url=url, ok=True, text=text, footer=footer, links=links, status=r.status_code,
                           ms=ms, chars=len(text), credits=0)
