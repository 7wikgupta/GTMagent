"""BetterFetch: the primary (production) fetcher. Docs: https://betterfetch.co/docs/scrape

- Always onlyMainContent=false: the footer holds certification badges (Evidence Map Q1).
- 402 credits_exhausted → confirmed with GET /api/v1/account → CreditsExhausted.
- Any other failure → FetchResult(ok=False) with a reason; the loop skips the page (D14).
"""
from __future__ import annotations

import random
import time
from typing import Any

import httpx

from ..config import BetterFetchCfg
from ..log import log
from ..models import FetchResult
from .base import CreditsExhausted
from .html_clean import footer_from_html, footer_from_markdown


class BetterFetchError(Exception):
    pass


class BetterFetch:
    name = "betterfetch"

    def __init__(self, api_key: str, cfg: BetterFetchCfg, client: httpx.Client | None = None,
                 sleep=time.sleep):
        self.cfg = cfg
        self._sleep = sleep
        self._http = client or httpx.Client(timeout=cfg.http_timeout_s)
        self._headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        self.last_balance: int | None = None

    # ── account ────────────────────────────────────────────────────────────
    def account(self) -> dict[str, Any]:
        r = self._http.get(f"{self.cfg.base_url}/api/v1/account", headers=self._headers)
        if r.status_code == 401:
            raise BetterFetchError("BetterFetch API key rejected (401)")
        r.raise_for_status()
        body = r.json()
        # Real shape: {"success": true, "account": {"creditsBalance": ..., ...}}
        data = body.get("account") if isinstance(body.get("account"), dict) else body
        self.last_balance = int(data.get("creditsBalance", 0))
        return data

    def balance(self) -> int:
        return int(self.account().get("creditsBalance", 0))

    # ── scrape ─────────────────────────────────────────────────────────────
    def fetch(self, url: str) -> FetchResult:
        body = {
            "url": url,
            "formats": ["markdown", "links", "html"],
            "onlyMainContent": False,
            "timeout": self.cfg.timeout_ms,
        }
        if self.cfg.render:
            body["render"] = True

        attempt = 0
        t0 = time.monotonic()
        while True:
            attempt += 1
            try:
                r = self._http.post(f"{self.cfg.base_url}/api/v1/scrape", headers=self._headers, json=body)
            except httpx.TimeoutException:
                if attempt <= self.cfg.max_retries:
                    self._backoff(attempt)
                    continue
                return self._fail(url, t0, "timeout", None, "BetterFetch request timed out")
            except httpx.HTTPError as e:
                if attempt <= self.cfg.max_retries:
                    self._backoff(attempt)
                    continue
                return self._fail(url, t0, "network", None, str(e))

            remaining = r.headers.get("X-Betterfetch-Credits-Remaining")
            if remaining is not None and remaining.isdigit():
                self.last_balance = int(remaining)

            payload: dict[str, Any] = {}
            try:
                payload = r.json()
            except ValueError:
                pass
            code = payload.get("errorCode")

            if r.status_code == 402 or code == "credits_exhausted":
                self._raise_if_really_out(code)
                # Account says credits remain: treat as a transient error.
                if attempt <= self.cfg.max_retries:
                    self._backoff(attempt)
                    continue
                return self._fail(url, t0, "credits_unclear", 402, "402 but account shows credits")

            if r.status_code == 401:
                raise BetterFetchError("BetterFetch API key rejected (401)")

            if r.status_code == 429 or code == "rate_limited":
                if attempt <= self.cfg.max_retries + 2:
                    ra = r.headers.get("Retry-After")
                    self._sleep(min(float(ra), 60) if ra and ra.replace(".", "").isdigit() else 2 ** attempt)
                    continue
                return self._fail(url, t0, "rate_limited", 429, "BetterFetch rate limit")

            if r.status_code >= 500 and r.status_code != 504:
                if attempt <= self.cfg.max_retries:
                    self._backoff(attempt)
                    continue
                return self._fail(url, t0, "http_5xx", r.status_code, f"BetterFetch {r.status_code}")

            if r.status_code == 504 or code == "timeout":
                return self._fail(url, t0, "timeout", 504, "site did not respond in time")

            if r.status_code == 400 and code == "ssrf_blocked":
                return self._fail(url, t0, "ssrf_blocked", 400, "address not allowed")

            if not payload.get("success"):
                if code and code.startswith("blocked"):
                    return self._fail(url, t0, "blocked", r.status_code, f"blocked by site ({code})")
                return self._fail(url, t0, code or f"http_{r.status_code}", r.status_code,
                                  payload.get("error") or payload.get("message") or "fetch failed")

            data = payload.get("data") or {}
            meta = data.get("metadata") or {}
            target_status = meta.get("statusCode")
            md = data.get("markdown") or ""
            credits = int(payload.get("creditsUsed") or 0)
            ms = int((time.monotonic() - t0) * 1000)
            if isinstance(target_status, int) and target_status >= 400:
                code = "http_404" if target_status == 404 else (
                    "http_403" if target_status == 403 else f"http_{target_status}")
                return FetchResult(url=url, ok=False, status=target_status, ms=ms, credits=credits,
                                   error=code, error_detail=f"site returned {target_status}")
            if not md.strip():
                return FetchResult(url=url, ok=False, status=target_status, ms=ms, credits=credits,
                                   error="empty", error_detail="page returned no text")

            html = data.get("html") or ""
            footer = footer_from_html(html) if html else ""
            if not footer:
                footer = footer_from_markdown(md)
            links = [_link(x) for x in (data.get("links") or [])]
            return FetchResult(url=url, ok=True, text=md, footer=footer, links=[l for l in links if l],
                               status=target_status or r.status_code, ms=ms, chars=len(md), credits=credits)

    # ── helpers ────────────────────────────────────────────────────────────
    def _raise_if_really_out(self, code: str | None) -> None:
        try:
            bal = self.balance()
        except Exception as e:  # account check failed: trust the 402
            log.warn("betterfetch_account_check_failed", error=str(e))
            raise CreditsExhausted(0, "402 credits_exhausted (account check failed)")
        if bal <= 0:
            raise CreditsExhausted(bal, f"402 {code or ''}; account balance {bal}")
        log.warn("betterfetch_402_but_balance_positive", balance=bal)

    def _backoff(self, attempt: int) -> None:
        self._sleep(min(2 ** attempt + random.random(), 30))

    @staticmethod
    def _fail(url: str, t0: float, code: str, status: int | None, detail: str) -> FetchResult:
        return FetchResult(url=url, ok=False, status=status, ms=int((time.monotonic() - t0) * 1000),
                           error=code, error_detail=detail)


def _link(x: Any) -> dict[str, str] | None:
    if isinstance(x, str):
        return {"url": x, "text": ""}
    if isinstance(x, dict) and x.get("url"):
        return {"url": x["url"], "text": str(x.get("text") or "")}
    return None
