"""Company website domain from a news item (D27).

1. Article outbound links (when the article is fetchable, e.g. TechCrunch):
   Gemini picks the company's own link from the article's external links.
2. Otherwise Gemini + Google Search grounding.
Every candidate is then verified with a free plain-HTTP homepage check.
"""
from __future__ import annotations

import difflib
import re
from urllib.parse import urlsplit

import httpx

from ..extract.gemini import LLM
from ..extract.schemas import LINK_PICK_SCHEMA
from ..fetchers.html_clean import clean_html
from ..fetchers.shadow import PoliteHttp
from ..log import log
from ..models import Candidate
from .extract_news import name_key

# Domains that are never a company's own site.
NOT_COMPANY = re.compile(
    r"(^|\.)(techcrunch|google|news\.google|twitter|x|linkedin|facebook|instagram|youtube|crunchbase|pitchbook|"
    r"wikipedia|medium|substack|github|apple|play\.google|bloomberg|reuters|forbes|businesswire|prnewswire|"
    r"globenewswire|wsj|nytimes|cnbc|venturebeat|axios|theinformation|sifted|tech\.eu|yourstory|inc42|"
    r"entrackr|economictimes|livemint|a16z|sequoiacap|accel|indexventures|lsvp|gv|kleinerperkins|ycombinator|"
    r"bit\.ly|t\.co|tiktok|wordpress|wp|gravatar|amazon|amazonaws|cloudfront|doubleclick|digg)\.[a-z.]+$", re.I)

DOMAIN_RX = re.compile(r"\b((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24})\b", re.I)


def bare_domain(url_or_host: str) -> str | None:
    s = url_or_host.strip().lower()
    if "://" not in s:
        s = "https://" + s
    host = urlsplit(s).hostname or ""
    host = host.removeprefix("www.")
    if not host or "." not in host:
        return None
    return host


class DomainResolver:
    def __init__(self, llm: LLM, http: PoliteHttp):
        self.llm = llm
        self.http = http

    def resolve(self, c: Candidate) -> Candidate | None:
        domain, method = None, None
        if c.item.fetch_article:
            domain = self._from_article(c)
            method = "article_link" if domain else None
        if not domain:
            domain = self._from_grounding(c)
            method = "search_grounding" if domain else None
        if not domain:
            log.info("domain_not_found", company=c.name)
            return None
        ok, final_domain, note = self.verify(c.name, domain)
        if not ok:
            log.info("domain_verify_failed", company=c.name, domain=domain, note=note)
            return None
        c.domain, c.domain_method, c.verify_note = final_domain, method, note
        return c

    # 1. article links
    def _from_article(self, c: Candidate) -> str | None:
        url = c.item.url
        try:
            if not self.http.allowed(url):
                return None
            r = self.http.get(url)
            if r.status_code >= 400:
                return None
        except httpx.HTTPError:
            return None
        _, _, links = clean_html(r.text, str(r.url))
        art_host = bare_domain(str(r.url)) or ""
        cands: dict[str, str] = {}
        for l in links:
            d = bare_domain(l["url"])
            if not d or d == art_host or d.endswith("." + art_host) or NOT_COMPANY.search(d):
                continue
            cands.setdefault(d, l.get("text", ""))
        if not cands:
            return None
        # Fast path: a link whose domain clearly matches the company name.
        key = name_key(c.name)
        for d in cands:
            if key and key == re.sub(r"[^a-z0-9]", "", d.split(".")[0]):
                return d
        listing = "\n".join(f"- https://{d}  (link text: {t[:60]!r})" for d, t in list(cands.items())[:40])
        prompt = (f"A news article says: \"{c.item.title}\".\nCompany: {c.name}\n"
                  f"External links in the article:\n{listing}\n\n"
                  "Which link is the company's own website? Return null if none is clearly it "
                  "(investor, customer and partner sites are not the company's site).")
        try:
            data = self.llm.generate_json(prompt, LINK_PICK_SCHEMA)
        except Exception as e:
            log.warn("link_pick_failed", company=c.name, error=str(e))
            return None
        picked = bare_domain(data.get("url") or "") if data.get("url") else None
        return picked if picked in cands else None

    # 2. grounding
    def _from_grounding(self, c: Candidate) -> str | None:
        ctx = c.item.title + (f" ({c.amount})" if c.amount else "")
        prompt = (f"What is the official website domain of the company \"{c.name}\"? Context: {ctx}. "
                  "Search the web. Answer with only the bare domain (like example.com) on the first line, "
                  "or NONE if you cannot confirm it.")
        try:
            text, _sources = self.llm.grounded(prompt)
        except Exception as e:
            log.warn("grounding_failed", company=c.name, error=str(e))
            return None
        first = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
        if not first or "none" in first.lower():
            return None
        m = DOMAIN_RX.search(first)
        if not m:
            return None
        d = bare_domain(m.group(1))
        if not d or NOT_COMPANY.search(d):
            return None
        return d

    # verification
    def verify(self, name: str, domain: str) -> tuple[bool, str, str]:
        """Homepage must mention the company name; if the site blocks plain HTTP,
        the domain itself must closely match the name."""
        key = name_key(name)
        stem = re.sub(r"[^a-z0-9]", "", domain.split(".")[0])
        sim = difflib.SequenceMatcher(None, key, stem).ratio() if key else 0
        url = f"https://{domain}/"
        try:
            r = self.http.get(url)
        except httpx.HTTPError as e:
            ok = sim >= 0.8
            return ok, domain, f"homepage unreachable ({type(e).__name__}); name/domain similarity {sim:.2f}"
        final = bare_domain(str(r.url)) or domain
        if r.status_code >= 400:
            ok = sim >= 0.8 and r.status_code in (401, 403, 429, 503)
            return ok, final, f"homepage HTTP {r.status_code}; name/domain similarity {sim:.2f}"
        text, footer, _ = clean_html(r.text[:2_000_000], str(r.url))
        page = re.sub(r"[^a-z0-9]", "", (text + footer).lower())
        if key and key in page:
            return True, final, "company name found on homepage"
        if sim >= 0.9:
            return True, final, f"name not in page text (likely JS-rendered); domain matches name ({sim:.2f})"
        return False, final, f"company name not found on {final}"
