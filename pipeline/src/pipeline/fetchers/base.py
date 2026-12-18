"""One interface for every page fetcher (BetterFetch primary, our shadow scraper)."""
from __future__ import annotations

from typing import Protocol

from ..models import FetchResult


class CreditsExhausted(Exception):
    """BetterFetch has no credits left. Stops all fetching for the run (D15)."""

    def __init__(self, balance: int | None = 0, detail: str = ""):
        super().__init__(detail or "BetterFetch credits exhausted")
        self.balance = balance


class Fetcher(Protocol):
    name: str

    def fetch(self, url: str) -> FetchResult: ...


# Human-readable reasons shown in the evidence trail ("Couldn't fetch /careers: …").
REASONS = {
    "timeout": "timed out",
    "blocked": "blocked by site",
    "rate_limited": "rate limited",
    "http_404": "page not found (404)",
    "http_403": "access denied by site (403)",
    "http_5xx": "site error",
    "robots_disallowed": "disallowed by robots.txt",
    "network": "network error",
    "ssrf_blocked": "address not allowed",
    "unauthorized": "fetcher API key rejected",
    "too_large": "page too large",
    "not_html": "not a web page",
    "empty": "page returned no text",
}


def reason(code: str | None, status: int | None = None) -> str:
    if code is None:
        return "unknown error"
    if code.startswith("http_") and code not in REASONS:
        return f"HTTP {status or code[5:]}"
    return REASONS.get(code, code.replace("_", " "))
