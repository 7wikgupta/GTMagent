"""Public job-board APIs: Greenhouse, Lever, Ashby. No auth, no page credits.

Used when a company's homepage or careers page links to one of them, to count
open roles (Evidence Map Q3).
"""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlsplit

import httpx

from .base import SignalResult


class _Board:
    name = ""
    enabled = True
    patterns: list[re.Pattern] = []

    def __init__(self, http: httpx.Client, enabled: bool = True):
        self.http = http
        self.enabled = enabled

    def detect(self, links: list[dict[str, str]]) -> str | None:
        for l in links:
            u = l.get("url", "")
            for p in self.patterns:
                m = p.search(u)
                if m:
                    ident = m.group(1)
                    if ident and ident.lower() not in ("embed", "jobs", "api"):
                        return ident
            if self.name == "greenhouse" and "greenhouse.io/embed/job_board" in u:
                q = parse_qs(urlsplit(u).query).get("for")
                if q:
                    return q[0]
        return None

    def _get_json(self, url: str) -> tuple[object | None, str | None]:
        try:
            r = self.http.get(url, timeout=20)
        except httpx.HTTPError as e:
            return None, f"network error: {e}"
        if r.status_code == 404:
            return None, "board not found"
        if r.status_code >= 400:
            return None, f"HTTP {r.status_code}"
        try:
            return r.json(), None
        except ValueError:
            return None, "invalid JSON"


class Greenhouse(_Board):
    name = "greenhouse"
    patterns = [re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/([A-Za-z0-9_-]+)")]

    def open_roles(self, ident: str) -> SignalResult:
        api = f"https://boards-api.greenhouse.io/v1/boards/{ident}/jobs"
        data, err = self._get_json(api)
        if err or not isinstance(data, dict):
            return SignalResult(self.name, False, api_url=api, detail=err)
        return SignalResult(self.name, True, open_roles=len(data.get("jobs") or []),
                            board_url=f"https://boards.greenhouse.io/{ident}", api_url=api)


class Lever(_Board):
    name = "lever"
    patterns = [re.compile(r"jobs\.(?:eu\.)?lever\.co/([A-Za-z0-9_.-]+)")]

    def open_roles(self, ident: str) -> SignalResult:
        api = f"https://api.lever.co/v0/postings/{ident}?mode=json"
        data, err = self._get_json(api)
        if err or not isinstance(data, list):
            return SignalResult(self.name, False, api_url=api, detail=err)
        return SignalResult(self.name, True, open_roles=len(data),
                            board_url=f"https://jobs.lever.co/{ident}", api_url=api)


class Ashby(_Board):
    name = "ashby"
    patterns = [re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)")]

    def open_roles(self, ident: str) -> SignalResult:
        api = f"https://api.ashbyhq.com/posting-api/job-board/{ident}"
        data, err = self._get_json(api)
        if err or not isinstance(data, dict):
            return SignalResult(self.name, False, api_url=api, detail=err)
        return SignalResult(self.name, True, open_roles=len(data.get("jobs") or []),
                            board_url=f"https://jobs.ashbyhq.com/{ident}", api_url=api)


class JobBoards:
    """Tries every enabled board adapter against a page's links."""

    def __init__(self, adapters: list[_Board]):
        self.adapters = [a for a in adapters if a.enabled]

    def is_board_url(self, url: str) -> bool:
        return any(a.detect([{"url": url}]) for a in self.adapters)

    def lookup(self, links: list[dict[str, str]]) -> SignalResult | None:
        for a in self.adapters:
            ident = a.detect(links)
            if ident:
                res = a.open_roles(ident)
                if res.available:
                    return res
        return None


def build_job_boards(toggles: dict, http: httpx.Client | None = None) -> JobBoards:
    http = http or httpx.Client(follow_redirects=True, headers={"Accept": "application/json"})

    def on(name: str) -> bool:
        t = toggles.get(name)
        return True if t is None else bool(t.enabled)

    return JobBoards([Greenhouse(http, on("greenhouse")), Lever(http, on("lever")), Ashby(http, on("ashby"))])
