"""Plain data types shared across stages."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

CompanyStatus = Literal["qualified", "flagged", "dropped", "waiting_for_credits"]
ContactStatus = Literal["none", "pending", "found", "not_found"]
RuleResult = Literal["answered", "not_answered", "short_circuit"]


@dataclass
class FetchResult:
    """What every Fetcher returns (BetterFetch and the shadow scraper alike)."""
    url: str
    ok: bool
    text: str = ""
    footer: str = ""
    links: list[dict[str, str]] = field(default_factory=list)  # [{"url":..., "text":...}]
    status: int | None = None
    ms: int = 0
    chars: int = 0
    credits: int = 0
    error: str | None = None          # machine code, e.g. "timeout", "blocked", "http_404"
    error_detail: str | None = None   # human-readable reason
    fetcher: str = ""                 # which fetcher produced it: "ours" or "betterfetch" (free-first, D101)

    @property
    def footer_present(self) -> bool:
        return bool(self.footer.strip())


@dataclass
class NewsItem:
    source_id: str
    source_kind: str
    title: str
    url: str
    summary: str = ""
    publisher: str | None = None
    publisher_url: str | None = None
    published_at: datetime | None = None
    fetch_article: bool = False


@dataclass
class Candidate:
    """A company found in the news, before Stage 2."""
    name: str
    funding_stage: str  # series_a ... or "unknown"
    stage_quote: str | None
    amount: str | None
    item: NewsItem
    b2b_signal: str = "unclear"
    domain: str | None = None
    domain_method: str | None = None
    verify_note: str | None = None


@dataclass
class Fact:
    question_id: str
    field: str
    value: Any
    quote: str | None
    source_url: str
    provenance: Literal["page", "api", "discovery", "absence"] = "page"


@dataclass
class PageAttempt:
    url: str
    path_label: str
    for_questions: list[str]
    ok: bool
    error: str | None = None
    error_detail: str | None = None
    credits: int = 0
    status: int | None = None


@dataclass
class QuestionOutcome:
    question_id: str
    result: RuleResult
    facts: list[Fact]
    note: str | None = None
    unanswered_outcome: str | None = None  # from if_unanswered when not answered
    fetches_used: int = 0


@dataclass
class CompanyVerdict:
    status: CompanyStatus
    rank: int | None
    flags: list[str]
    reason: str | None
    questions: dict[str, QuestionOutcome]
    pages: list[PageAttempt]
    credits_used: int = 0
