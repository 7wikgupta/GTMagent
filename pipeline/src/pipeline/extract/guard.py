"""Hallucination guard (D7): a fact survives only if its quote is really on the page."""
from __future__ import annotations

import re
import unicodedata

from ..models import Fact

_TRANS = str.maketrans({
    "‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
    " ": " ", "…": "...",
})
_MD = re.compile(r"[*_`#>|\[\]]+|\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_WS = re.compile(r"\s+")
MIN_QUOTE_CHARS = 3


def normalize(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).translate(_TRANS)
    s = _LINK.sub(r"\1", s)  # [text](url) → text
    s = _MD.sub(" ", s)
    return _WS.sub(" ", s).strip().lower()


def quote_on_page(quote: str | None, page_norm: str) -> bool:
    if not quote:
        return False
    parts = [normalize(p) for p in re.split(r"\.\.\.|…", quote)]
    parts = [p for p in parts if p]
    if not parts or sum(len(p) for p in parts) < MIN_QUOTE_CHARS:
        return False
    pos = 0
    for p in parts:
        i = page_norm.find(p, pos)
        if i < 0:
            return False
        pos = i + len(p)
    return True


def filter_facts(facts: list[Fact], page_text: str, footer: str = "") -> tuple[list[Fact], list[Fact]]:
    """Returns (kept, discarded). Only page-provenance facts are checked; API and
    absence facts are produced by code, not the model."""
    norm = normalize(page_text + "\n" + footer)
    squashed = norm.replace(" ", "")
    kept, dropped = [], []
    for f in facts:
        if f.provenance != "page":
            kept.append(f)
            continue
        if f.value in (None, "", []):
            continue
        if not quote_on_page(f.quote, norm):
            dropped.append(f)
            continue
        if isinstance(f.value, list):
            # Each list item (e.g. a certification name) must itself be on the page.
            items = [v for v in f.value if normalize(str(v)).replace(" ", "") in squashed]
            if not items:
                dropped.append(f)
                continue
            if len(items) != len(f.value):
                dropped.append(Fact(f.question_id, f.field, [v for v in f.value if v not in items],
                                    f.quote, f.source_url, f.provenance))
            f = Fact(f.question_id, f.field, items, f.quote, f.source_url, f.provenance)
        kept.append(f)
    return kept, dropped
