"""Hunter.io contact lookup (Stage 3). Docs: https://hunter.io/api-documentation/v2

Free plan: 50 credits/month. Domain Search costs 1 credit when it returns 1–10
emails, 0 when none. Quota exhausted → HTTP 429 → HunterQuotaExhausted.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

from ..config import ICP


class HunterQuotaExhausted(Exception):
    pass


class HunterError(Exception):
    pass


@dataclass
class Contact:
    first_name: str | None
    last_name: str | None
    position: str | None
    email: str
    confidence: int | None
    seniority: str | None
    department: str | None
    match_type: str       # hierarchy | fallback
    matched_tier: str | None

    def as_row(self) -> dict[str, Any]:
        return self.__dict__.copy()


class Hunter:
    def __init__(self, api_key: str, base_url: str = "https://api.hunter.io/v2", client: httpx.Client | None = None):
        self.key = api_key
        self.base = base_url.rstrip("/")
        self.http = client or httpx.Client(timeout=30)
        self.used = 0

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        for attempt in range(3):
            try:
                r = self.http.get(f"{self.base}{path}", params={**params, "api_key": self.key})
            except httpx.HTTPError as e:
                if attempt == 2:
                    raise HunterError(f"network error: {e}") from e
                time.sleep(2 ** attempt)
                continue
            if r.status_code == 429:
                raise HunterQuotaExhausted("Hunter usage limit reached (429)")
            if r.status_code == 403:  # rate limit (per Hunter docs) → brief wait
                time.sleep(2 ** (attempt + 1))
                continue
            if r.status_code == 401:
                raise HunterError("Hunter API key rejected (401)")
            if r.status_code >= 500:
                time.sleep(2 ** attempt)
                continue
            if r.status_code >= 400:
                raise HunterError(f"Hunter {r.status_code}: {r.text[:200]}")
            return r.json()
        raise HunterError("Hunter request failed after retries")

    def remaining(self) -> tuple[float | None, dict[str, Any]]:
        """Credits left this period, from GET /account (free call)."""
        data = self._get("/account", {}).get("data") or {}
        req = data.get("requests") or {}
        pool = req.get("credits") or req.get("searches") or {}
        rem = pool.get("remaining")
        if rem is None and pool.get("available") is not None:
            rem = float(pool["available"]) - float(pool.get("used") or 0)
        return (float(rem) if rem is not None else None), {
            "plan": data.get("plan_name"), "reset_date": data.get("reset_date"), "pool": pool}

    def domain_search(self, domain: str, icp: ICP) -> list[dict[str, Any]]:
        params = {"domain": domain, "type": "personal", "limit": icp.hunter.limit}
        if icp.hunter.seniority:
            params["seniority"] = ",".join(icp.hunter.seniority)
        if icp.hunter.department:
            params["department"] = ",".join(icp.hunter.department)
        data = self._get("/domain-search", params).get("data") or {}
        emails = data.get("emails") or []
        if emails:
            self.used += 1
        return emails


def pick_contact(emails: list[dict[str, Any]], icp: ICP) -> Contact | None:
    """POC rubric: compliance/security → CTO → CEO; else fall back to the most
    senior executive (D34)."""
    def conf(e: dict) -> int:
        return int(e.get("confidence") or 0)

    def make(e: dict, match: str, tier: str | None) -> Contact:
        return Contact(e.get("first_name"), e.get("last_name"), e.get("position"), e["value"], e.get("confidence"),
                       e.get("seniority"), e.get("department"), match, tier)

    usable = [e for e in emails if e.get("value")]
    for tier in icp.poc_hierarchy:
        rx = re.compile(tier.title_regex, re.I)
        hits = [e for e in usable if e.get("position") and rx.search(e["position"])]
        if hits:
            return make(max(hits, key=conf), "hierarchy", tier.tier)
    if icp.poc_fallback.enabled:
        for level in icp.poc_fallback.seniority_order:
            hits = [e for e in usable if (e.get("seniority") or "").lower() == level]
            if hits:
                return make(max(hits, key=conf), "fallback", f"Most senior ({level})")
    return None
