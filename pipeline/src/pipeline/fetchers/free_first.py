"""Free first, BetterFetch second (D101).

Our own scraper (no credits) fetches the page. BetterFetch is used only when that fails for a reason
BetterFetch might get past (timeout, blocked, robots.txt, JavaScript-only page) or the page comes back
thin. A real 404 or 410 is the answer: BetterFetch would only find the same missing page.
"""
from __future__ import annotations

from dataclasses import replace

from ..log import log
from ..models import FetchResult
from .base import Fetcher

FINAL_ERRORS = {"http_404", "http_410"}


class FreeFirstFetcher:
    name = "free_first"

    def __init__(self, free: Fetcher, paid: Fetcher, min_chars: int = 500):
        self.free, self.paid, self.min_chars = free, paid, min_chars

    def fetch(self, url: str) -> FetchResult:
        try:
            r = self.free.fetch(url)
        except Exception as e:          # the free scraper must never stop a run
            log.warn("free_fetch_raised", url=url, error=type(e).__name__)
            r = FetchResult(url=url, ok=False, error="network", error_detail="free fetch failed")
        if r.ok and r.chars >= self.min_chars:
            return replace(r, credits=0, fetcher="ours")
        if not r.ok and r.error in FINAL_ERRORS:
            return replace(r, credits=0, fetcher="ours")
        why = "thin" if r.ok else r.error
        log.info("free_fetch_fell_back", url=url, reason=why, chars=r.chars)
        p = self.paid.fetch(url)       # may raise CreditsExhausted: the run handles it
        return replace(p, fetcher="betterfetch")
