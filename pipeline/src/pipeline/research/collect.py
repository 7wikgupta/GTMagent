"""Gathers raw results about one company and one contact. No judgement happens here.

Every source is optional: a failure or timeout is recorded and the rest carries on.
Errors are recorded as types, never messages, because messages can quote names or URLs.
"""
from __future__ import annotations

import html
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable
from urllib.parse import quote_plus

import httpx

from ..config import ResearchCfg, SourceCfg
from ..log import log
from ..sources.adapters import GoogleNewsSource, _strip_html, _when
from .last30days import ToolRun, build_plan, company_args, person_args, run_tool

NEWS_RETRY_S = 3.0
BRAVE_URL = "https://api.search.brave.com/res/v1/web/search"


@dataclass
class Subject:
    company: str
    domain: str
    first_name: str
    last_name: str
    position: str = ""
    buyer: str = ""          # from Phase 1 evidence; helps tell same-name companies apart

    @property
    def person(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()


@dataclass
class Item:
    search: str              # company | person: which search found it
    source_type: str         # jobs | hackernews | youtube | news | web
    title: str
    text: str
    url: str
    author: str | None
    published_at: date | None


@dataclass
class Collected:
    items: list[Item] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def status(self) -> str:
        good = [s for s in self.sources if s["state"] in ("ok", "no-results")]
        bad = [s for s in self.sources if s["state"] not in ("ok", "no-results", "skipped")]
        return "failed" if not good else "partial" if bad else "ok"


def parse_date(v: Any) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def items_from_tool(run: ToolRun) -> list[Item]:
    """Reads the raw profile of the pinned commit: items_by_source → normalized items."""
    out = []
    for source, rows in run.items.items():
        for r in rows:
            out.append(Item(run.kind, source, (r.get("title") or "").strip(),
                            (r.get("body") or r.get("snippet") or "").strip(), r.get("url") or "",
                            r.get("author"), parse_date(r.get("published_at"))))
    return out


def _tool(kind: str, s: Subject, cfg: ResearchCfg, runner: Callable[..., ToolRun]):
    if kind == "company":
        sources = tuple(cfg.company_sources)
        args, query = company_args(s.company, s.domain), f"{s.company} {s.domain}"
        ask = f"What did {s.company} ({s.domain}) announce, launch or hire for in the last {cfg.days} days?"
    else:
        sources = tuple(cfg.person_sources)
        args, query = person_args(s.person, s.company, s.domain), f"{s.person} {s.company}"
        ask = f"What has {s.person} of {s.company} published or said publicly in the last {cfg.days} days?"
    run = runner(kind, args, sources=sources, plan=build_plan(kind, query, ask, sources),
                 timeout_s=cfg.tool_timeout_s, days=cfg.days)
    rows = []
    for name in sources:
        st = run.source_status.get(name) or {}
        state = st.get("state") or (run.error or "not-run")
        rows.append({"source": name, "search": kind, "state": state, "results": st.get("items_returned") or 0,
                     "seconds": round(run.seconds, 1)})
    return items_from_tool(run), rows, run.report


def _google_news(kind: str, s: Subject, cfg: ResearchCfg, http: httpx.Client):
    who = f'"{s.company}" ("{s.domain}" OR startup OR funding OR software)' if kind == "company" \
        else f'"{s.person}" "{s.company}"'
    src = GoogleNewsSource(SourceCfg(id="research_news", kind="google_news_rss"), http, "Mozilla/5.0")
    # Called directly: GoogleNewsSource.items() logs the query, and that can name a person.
    url = (f"https://news.google.com/rss/search?q={quote_plus(who + f' when:{cfg.days}d')}"
           "&hl=en-US&gl=US&ceid=US:en")
    try:
        feed = src._feed(url)
    except httpx.HTTPError:      # it throttles briefly now and then
        time.sleep(NEWS_RETRY_S)
        feed = src._feed(url)
    out = []
    for e in feed.entries[:15]:
        when = _when(e)
        out.append(Item(kind, "news", e.get("title", "").strip(), _strip_html(e.get("summary", ""))[:600],
                        e.get("link", ""), None, when.date() if when else None))
    return out, [asdict(i) | {"published_at": str(i.published_at)} for i in out]


def _plain(s: str | None) -> str:
    """Brave marks matches with <strong> and encodes quotes; left in, no copied quote would ever match."""
    return html.unescape(re.sub(r"</?\w+[^>]*>", "", s or "")).strip()


def _brave(kind: str, s: Subject, cfg: ResearchCfg, http: httpx.Client, key: str, today: date):
    q = f'"{s.company}" {s.domain}' if kind == "company" else f'"{s.person}" "{s.company}"'
    r = http.get(BRAVE_URL, headers={"X-Subscription-Token": key, "Accept": "application/json"}, timeout=20,
                 params={"q": q, "count": 20, "freshness": f"{today - timedelta(days=cfg.days)}to{today}"})
    r.raise_for_status()
    rows = (r.json().get("web") or {}).get("results") or []
    out = [Item(kind, "web", _plain(x.get("title")), _plain(x.get("description")), x.get("url", ""), None,
                parse_date(x.get("page_age"))) for x in rows]
    return out, rows


def collect(s: Subject, cfg: ResearchCfg, *, brave_key: str | None = None, brave_used: int = 0,
            http: httpx.Client | None = None, runner: Callable[..., ToolRun] = run_tool,
            on_source: Callable[[list[dict]], None] | None = None, today: date | None = None) -> Collected:
    today = today or datetime.now(timezone.utc).date()
    http = http or httpx.Client(follow_redirects=True, timeout=20)
    out = Collected()

    def simple(name: str, kind: str, fn):
        t0 = time.monotonic()
        try:
            items, raw = fn()
            row = {"state": "ok" if items else "no-results", "results": len(items)}
        except Exception as e:
            log.warn("research_source_failed", source=name, search=kind, error=type(e).__name__)
            items, raw, row = [], None, {"state": "timeout" if isinstance(e, httpx.TimeoutException) else "error",
                                         "results": 0}
        return items, [{"source": name, "search": kind, **row, "seconds": round(time.monotonic() - t0, 1)}], raw

    jobs: dict[str, Callable[[], tuple]] = {}
    if cfg.company_sources:         # an empty list skips last30days for that search
        jobs["tool_company"] = lambda: _tool("company", s, cfg, runner)
    if cfg.person_sources:
        jobs["tool_person"] = lambda: _tool("person", s, cfg, runner)
    if cfg.google_news:
        for k in ("company", "person"):
            jobs[f"news_{k}"] = lambda k=k: simple("news", k, lambda: _google_news(k, s, cfg, http))
    if brave_key and brave_used + 2 <= cfg.brave_monthly_limit:
        for k in ("company", "person"):
            jobs[f"web_{k}"] = lambda k=k: simple("web", k, lambda: _brave(k, s, cfg, http, brave_key, today))
    else:
        why = "monthly limit reached" if brave_key else "no key"
        out.sources.append({"source": "web", "search": "both", "state": "skipped", "results": 0, "note": why})

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(fn): name for name, fn in jobs.items()}
        for fut in as_completed(futures):   # this thread, so on_source may use the database
            name = futures[fut]
            try:
                items, rows, raw = fut.result()
            except Exception as e:
                log.warn("research_source_failed", source=name, error=type(e).__name__)
                items, rows, raw = [], [{"source": name, "search": name.split("_")[-1], "state": "error",
                                         "results": 0}], None
            out.items += items
            out.sources += rows
            if raw:
                out.raw[name] = raw
            if on_source:
                on_source(out.sources)
    for row in out.sources:
        log.info("research_source", source=row["source"], search=row["search"], state=row["state"],
                 results=row["results"])
    return out
