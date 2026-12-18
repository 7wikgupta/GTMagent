"""Stage 1 source adapters: one interface (`items()`), one adapter per source kind."""
from __future__ import annotations

import calendar
from datetime import datetime, timedelta, timezone
from typing import Protocol
from urllib.parse import quote_plus

import feedparser
import httpx

from ..config import SourceCfg, Sources
from ..log import log
from ..models import NewsItem


class SourceAdapter(Protocol):
    id: str

    def items(self) -> list[NewsItem]: ...


def _when(entry) -> datetime | None:
    t = entry.get("published_parsed") or entry.get("updated_parsed")
    return datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc) if t else None


def _strip_html(s: str) -> str:
    from bs4 import BeautifulSoup
    return BeautifulSoup(s or "", "html.parser").get_text(" ", strip=True)


class RssSource:
    def __init__(self, cfg: SourceCfg, http: httpx.Client, ua: str):
        self.id = cfg.id
        self.cfg = cfg
        self.http = http
        self.ua = ua

    def _feed(self, url: str):
        r = self.http.get(url, headers={"User-Agent": self.ua}, timeout=30, follow_redirects=True)
        r.raise_for_status()
        return feedparser.parse(r.content)

    def items(self) -> list[NewsItem]:
        feed = self._feed(self.cfg.url or "")
        out = []
        for e in feed.entries:
            out.append(NewsItem(self.id, self.cfg.kind, e.get("title", "").strip(), e.get("link", ""),
                                _strip_html(e.get("summary", ""))[:1500], published_at=_when(e),
                                fetch_article=self.cfg.fetch_article))
        return out


class TechCrunchSource(RssSource):
    def items(self) -> list[NewsItem]:
        out = super().items()
        for it in out:
            it.publisher = "TechCrunch"
            it.publisher_url = "https://techcrunch.com"
        return out


class GoogleNewsSource(RssSource):
    """Google News RSS search. Item links are news.google.com redirects, so the
    article itself is never fetched; title + description + <source> only."""

    def items(self) -> list[NewsItem]:
        out: list[NewsItem] = []
        for q in self.cfg.queries:
            url = (f"https://news.google.com/rss/search?q={quote_plus(q)}"
                   f"&hl={self.cfg.hl}&gl={self.cfg.gl}&ceid={quote_plus(self.cfg.ceid)}")
            try:
                feed = self._feed(url)
            except httpx.HTTPError as e:
                log.warn("source_query_failed", source=self.id, query=q, error=str(e))
                continue
            for e in feed.entries:
                src = e.get("source") or {}
                title = e.get("title", "").strip()
                publisher = src.get("title")
                if publisher and title.endswith(" - " + publisher):
                    title = title[: -len(" - " + publisher)]
                out.append(NewsItem(self.id, self.cfg.kind, title, e.get("link", ""),
                                    _strip_html(e.get("summary", ""))[:1000], publisher=publisher,
                                    publisher_url=src.get("href"), published_at=_when(e), fetch_article=False))
        return out


class DealroomSource:
    """Slot for Dealroom (D9): no access yet. Enable once an API key exists."""

    def __init__(self, cfg: SourceCfg):
        self.id = cfg.id

    def items(self) -> list[NewsItem]:
        log.info("source_unavailable", source=self.id, reason="Dealroom adapter not configured (no API access)")
        return []


def build_sources(cfg: Sources, http: httpx.Client, ua: str) -> list[SourceAdapter]:
    out: list[SourceAdapter] = []
    for s in cfg.sources:
        if not s.enabled:
            continue
        if s.kind == "techcrunch_rss":
            out.append(TechCrunchSource(s, http, ua))
        elif s.kind == "google_news_rss":
            out.append(GoogleNewsSource(s, http, ua))
        elif s.kind == "rss":
            out.append(RssSource(s, http, ua))
        elif s.kind == "dealroom":
            out.append(DealroomSource(s))
    return out


def collect_items(sources: list[SourceAdapter], cfg: Sources, now: datetime | None = None) -> tuple[list[NewsItem], list[dict]]:
    """Pull every source; one failing source never stops the others."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=cfg.max_item_age_hours)
    kws = [k.lower() for k in cfg.prefilter_keywords]
    items: list[NewsItem] = []
    errors: list[dict] = []
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    for s in sources:
        try:
            got = s.items()
        except Exception as e:
            log.warn("source_failed", source=s.id, error=str(e))
            errors.append({"stage": "discover", "source": s.id, "error": str(e)[:300]})
            continue
        kept = 0
        for it in got:
            if it.published_at and it.published_at < cutoff:
                continue
            blob = f"{it.title} {it.summary}".lower()
            if kws and not any(k in blob for k in kws):
                continue
            tkey = " ".join(it.title.lower().split())
            if it.url in seen_urls or tkey in seen_titles:
                continue
            seen_urls.add(it.url)
            seen_titles.add(tkey)
            items.append(it)
            kept += 1
        log.info("source_pulled", source=s.id, items=len(got), kept=kept)
    return items, errors
