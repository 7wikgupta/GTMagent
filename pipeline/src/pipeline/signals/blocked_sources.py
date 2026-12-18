"""G2, Indeed and Wellfound: disabled by design (D9).

They block scrapers on purpose, and none has a legitimate public API for this
use (checked 18 Dec 2026):
  - G2: API access is tied to vendor accounts (reviews of your own product).
  - Indeed: the Publisher (job search) API is retired; current APIs are for
    employers and ATS partners only.
  - Wellfound: no public API.
These adapters exist so the interface is complete and a licensed data source can
be dropped in later. They never make network calls.
"""
from __future__ import annotations

from .base import SignalResult


class _Unavailable:
    name = ""
    enabled = False
    why = ""

    def detect(self, links: list[dict[str, str]]) -> str | None:
        return None

    def open_roles(self, ident: str) -> SignalResult:
        return SignalResult(self.name, False, detail=self.why)


class G2(_Unavailable):
    name = "g2"
    why = "No public API for third parties; scraping violates G2's terms."


class Indeed(_Unavailable):
    name = "indeed"
    why = "Publisher API retired; scraping violates Indeed's terms."


class Wellfound(_Unavailable):
    name = "wellfound"
    why = "No public API; scraping violates Wellfound's terms."
