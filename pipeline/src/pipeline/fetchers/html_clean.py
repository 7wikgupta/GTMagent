"""HTML → clean text, footer text and links. Used by the shadow scraper, and by
the BetterFetch adapter to find the footer in the HTML it returns."""
from __future__ import annotations

import re
from urllib.parse import urljoin, urldefrag

from bs4 import BeautifulSoup, Tag

DROP_TAGS = ["script", "style", "noscript", "template", "svg", "iframe", "canvas", "object", "embed", "head"]
HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)
FOOTER_HINT = re.compile(r"(^|[-_\s])(site-?)?footer([-_\s]|$)", re.I)
FOOTER_TEXT_HINT = re.compile(r"©|\(c\)\s*\d{4}|all rights reserved", re.I)


def _soup(html: str) -> BeautifulSoup:
    try:
        return BeautifulSoup(html, "lxml")
    except Exception:  # pragma: no cover - lxml missing
        return BeautifulSoup(html, "html.parser")


def _is_hidden(el: Tag) -> bool:
    if not isinstance(el, Tag) or el.attrs is None:
        return False
    if el.has_attr("hidden") or el.get("aria-hidden") == "true":
        return True
    style = el.get("style") or ""
    return bool(HIDDEN_STYLE.search(style))


def _text(el: Tag) -> str:
    txt = el.get_text("\n", strip=True)
    lines = [re.sub(r"[ \t ]+", " ", ln).strip() for ln in txt.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def find_footer(soup: BeautifulSoup) -> Tag | None:
    cands = soup.find_all("footer")
    if not cands:
        cands = soup.find_all(attrs={"role": "contentinfo"})
    if not cands:
        cands = [el for el in soup.find_all(["div", "section"])
                 if FOOTER_HINT.search(" ".join(el.get("class") or []) + " " + (el.get("id") or ""))]
    return cands[-1] if cands else None


def clean_html(html: str, base_url: str) -> tuple[str, str, list[dict[str, str]]]:
    """Returns (text, footer_text, links). Links keep their anchor text."""
    soup = _soup(html)
    links: list[dict[str, str]] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        absu = urldefrag(urljoin(base_url, href))[0]
        if absu in seen:
            continue
        seen.add(absu)
        links.append({"url": absu, "text": a.get_text(" ", strip=True)[:120]})

    for t in soup(DROP_TAGS):
        t.decompose()
    for el in list(soup.find_all(True)):
        if el.attrs is not None and _is_hidden(el):
            el.decompose()

    footer_el = find_footer(soup)
    footer = _text(footer_el) if footer_el else ""
    body = soup.body or soup
    text = _text(body)
    return text, footer, links


def footer_from_html(html: str) -> str:
    soup = _soup(html)
    for t in soup(DROP_TAGS):
        t.decompose()
    el = find_footer(soup)
    return _text(el) if el else ""


def footer_from_markdown(md: str, tail_chars: int = 2500) -> str:
    """Fallback when no footer element is available: the page tail, but only if it
    looks like a real page bottom (copyright line)."""
    tail = md[-tail_chars:]
    return tail if FOOTER_TEXT_HINT.search(tail) else ""
