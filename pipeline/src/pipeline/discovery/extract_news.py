"""Gemini extraction of company + funding stage from news items, then the Stage 1 filter."""
from __future__ import annotations

import re

from ..config import ICP, GeminiCfg
from ..extract.gemini import LLM
from ..extract.guard import normalize, quote_on_page
from ..extract.schemas import DISCOVERY_SCHEMA
from ..log import log
from ..models import Candidate, NewsItem

SYSTEM = (
    "You read startup news headlines and summaries. For each item decide whether it announces that ONE "
    "named company raised money, and extract the company name, the funding round and the amount as stated. "
    "funding_stage must be 'unknown' unless the text names the round. stage_quote must be copied exactly from "
    "the item text and name the round. b2b_software_signal: 'yes' if the company clearly sells software to "
    "businesses, 'no' if it clearly does not (consumer app, biotech, hardware, fund, services), else 'unclear'. "
    "Use only the given text."
)


def extract_candidates(items: list[NewsItem], llm: LLM, cfg: GeminiCfg) -> list[Candidate]:
    out: list[Candidate] = []
    bs = cfg.discovery_batch_size
    for i in range(0, len(items), bs):
        batch = items[i: i + bs]
        lines = []
        for j, it in enumerate(batch):
            lines.append(f"[{j}] TITLE: {it.title}\n    TEXT: {it.summary[:600]}")
        prompt = "Items:\n" + "\n".join(lines)
        try:
            data = llm.generate_json(prompt, DISCOVERY_SCHEMA, system=SYSTEM)
        except Exception as e:
            log.warn("discovery_extract_failed", batch_start=i, error=str(e))
            continue
        for row in data.get("items") or []:
            j = row.get("index")
            if not isinstance(j, int) or not 0 <= j < len(batch):
                continue
            it = batch[j]
            if not row.get("is_funding_news") or not (row.get("company_name") or "").strip():
                continue
            stage = row.get("funding_stage") or "unknown"
            quote = row.get("stage_quote")
            # Guard: the stage must be stated in the item text, else it's unknown.
            if stage != "unknown" and not quote_on_page(quote, normalize(f"{it.title}\n{it.summary}")):
                stage, quote = "unknown", None
            out.append(Candidate(row["company_name"].strip(), stage, quote, row.get("amount"), it,
                                 row.get("b2b_software_signal") or "unclear"))
    return out


def stage1_filter(cands: list[Candidate], icp: ICP) -> tuple[list[Candidate], list[tuple[Candidate, str]]]:
    keep, rejected = [], []
    s1 = icp.stage1
    for c in cands:
        if c.funding_stage in s1.excluded_stages:
            rejected.append((c, f"stage {c.funding_stage} outside {s1.description}"))
        elif c.funding_stage == "unknown" and not s1.keep_unknown_stage:
            rejected.append((c, "stage not stated"))
        elif c.funding_stage not in s1.allowed_stages and c.funding_stage != "unknown":
            rejected.append((c, f"stage {c.funding_stage} not allowed"))
        elif c.b2b_signal in s1.drop_if_b2b_signal:
            rejected.append((c, "not B2B software per news item"))
        else:
            keep.append(c)
    return keep, rejected


def name_key(name: str) -> str:
    n = name.lower()
    n = re.sub(r"\b(inc|inc\.|ltd|llc|corp|co|gmbh|labs?|technologies|technology|hq|the)\b", " ", n)
    return re.sub(r"[^a-z0-9]+", "", n)


def dedupe_in_run(cands: list[Candidate]) -> list[Candidate]:
    """Same company from several articles: keep the one with a stated stage, newest."""
    best: dict[str, Candidate] = {}
    for c in cands:
        k = name_key(c.name)
        if not k:
            continue
        cur = best.get(k)
        if cur is None or _score(c) > _score(cur):
            best[k] = c
    return list(best.values())


def _score(c: Candidate) -> tuple:
    ts = c.item.published_at.timestamp() if c.item.published_at else 0
    return (c.funding_stage != "unknown", ts)
