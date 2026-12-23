"""Stage interface and the shared run context.

The pipeline is a list of stages run in order: discover → qualify →
enrich_contacts → store. Phase 2 appends `draft_outreach` after `store`
without touching the others.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol

from ..config import Settings


@dataclass
class RunContext:
    settings: Settings
    store: Any                     # db.store.Store
    run_id: str
    run_date: date
    trigger: str
    limit: int                     # shortlist size for this run
    betterfetch: Any = None        # fetchers.betterfetch.BetterFetch
    hunter: Any = None             # contacts.hunter.Hunter | None
    llm: Any = None                # extract.gemini.GeminiClient
    shadow_fetcher: Any = None
    free_fetcher: Any = None       # our scraper as the first fetcher (free-first, D101)
    discovery_http: Any = None
    job_boards: Any = None
    raw_store: Any = None
    research_raw_store: Any = None   # Phase 2 raw research, cleaned up daily
    alerts: Any = None
    executor: ThreadPoolExecutor | None = None
    org_id: str | None = None

    credits_before: int | None = None
    credits_out: bool = False
    credits_out_at_start: bool = False
    stopped_at: str | None = None
    shortlist: list[dict] = field(default_factory=list)   # company rows, in processing order
    found: int = 0
    counts: dict[str, int] = field(default_factory=lambda: {
        "qualified": 0, "flagged": 0, "dropped": 0, "waiting": 0, "errors": 0, "credits_used": 0})
    hunter_before: float | None = None
    hunter_after: float | None = None
    hunter_used: int = 0
    contact_pending: int = 0
    errors: list[dict] = field(default_factory=list)
    shadow_pending: list[tuple[str, Any, Any]] = field(default_factory=list)  # (company_id, QualifyResult, carried)
    summary: dict[str, Any] = field(default_factory=dict)

    def error(self, stage: str, msg: str, **extra: Any) -> None:
        self.errors.append({"stage": stage, "error": msg[:500], **extra})


class Stage(Protocol):
    name: str

    def run(self, ctx: RunContext) -> None: ...
