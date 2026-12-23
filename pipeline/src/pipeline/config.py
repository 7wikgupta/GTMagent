"""Loads and validates config/*.yaml plus environment variables.

A bad config raises ConfigError at startup, before any credits are spent (D5).
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG_DIR = REPO_ROOT / "config"


class ConfigError(Exception):
    pass


# ── Evidence Map ────────────────────────────────────────────────────────────

FieldType = Literal["string", "string_list", "integer", "boolean", "enum"]
Op = Literal["non_empty", "equals", "in", "gte", "lte"]
Outcome = Literal["qualify_with_flag", "manual_review", "drop"]


class ExtractField(BaseModel):
    name: str
    type: FieldType
    description: str
    values: list[str] | None = None

    @model_validator(mode="after")
    def _enum_needs_values(self) -> "ExtractField":
        if self.type == "enum" and not self.values:
            raise ValueError(f"enum field '{self.name}' needs `values`")
        return self


class Condition(BaseModel):
    field: str
    op: Op
    value: Any = None


class ConditionGroup(BaseModel):
    any: list[Condition] | None = None
    all: list[Condition] | None = None

    @model_validator(mode="after")
    def _one_of(self) -> "ConditionGroup":
        if not self.any and not self.all:
            raise ValueError("condition group needs `any` or `all`")
        return self

    def fields(self) -> set[str]:
        return {c.field for c in (self.any or []) + (self.all or [])}


class PageRef(BaseModel):
    page: str  # "homepage" or a path like "/careers"
    section: str | None = None
    link_match: str | None = None

    @field_validator("page")
    @classmethod
    def _page_shape(cls, v: str) -> str:
        if v != "homepage" and not v.startswith("/"):
            raise ValueError("page must be 'homepage' or start with '/'")
        return v

    @field_validator("link_match")
    @classmethod
    def _regex_ok(cls, v: str | None) -> str | None:
        if v is not None:
            re.compile(v)
        return v


class AbsenceRule(BaseModel):
    enabled: bool = False
    requires_footer: bool = True
    label: str = "Not found on the page"
    # A page matching this means "can't tell", so absence is not an answer (D47).
    unless_text: str | None = None

    @field_validator("unless_text")
    @classmethod
    def _regex_ok(cls, v: str | None) -> str | None:
        if v is not None:
            re.compile(v)
        return v


class UnansweredRule(BaseModel):
    outcome: Outcome
    note: str


class ShortCircuit(BaseModel):
    when: ConditionGroup
    reason: str


class Question(BaseModel):
    id: str
    question: str
    data_that_answers_it: str
    where_it_lives: list[PageRef] = Field(min_length=1)
    fetch_limit: int = Field(ge=0)
    extract: list[ExtractField] = Field(min_length=1)
    sufficient_when: ConditionGroup
    absence_is_answer: AbsenceRule = AbsenceRule()
    if_unanswered: UnansweredRule
    short_circuit: ShortCircuit | None = None
    seed_from_discovery: bool = False
    use_job_board_apis: bool = False

    @model_validator(mode="after")
    def _fields_exist(self) -> "Question":
        names = {f.name for f in self.extract}
        used = self.sufficient_when.fields()
        if self.short_circuit:
            used |= self.short_circuit.when.fields()
        missing = used - names
        if missing:
            raise ValueError(f"question '{self.id}' rules use unknown fields: {sorted(missing)}")
        return self

    def field(self, name: str) -> ExtractField:
        return next(f for f in self.extract if f.name == name)


class EvidenceGlobal(BaseModel):
    extra_page_cap: int = Field(ge=0, default=4)
    max_failed_fetches_per_company: int = Field(ge=0, default=4)


class EvidenceMap(BaseModel):
    global_: EvidenceGlobal = Field(alias="global", default_factory=EvidenceGlobal)
    questions: list[Question] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> "EvidenceMap":
        ids = [q.id for q in self.questions]
        if len(ids) != len(set(ids)):
            raise ValueError("question ids must be unique")
        return self

    def question(self, qid: str) -> Question:
        return next(q for q in self.questions if q.id == qid)


# ── ICP ─────────────────────────────────────────────────────────────────────

class PocTier(BaseModel):
    tier: str
    title_regex: str

    @field_validator("title_regex")
    @classmethod
    def _regex_ok(cls, v: str) -> str:
        re.compile(v, re.I)
        return v


class Stage1(BaseModel):
    description: str
    allowed_stages: list[str]
    keep_unknown_stage: bool = True
    excluded_stages: list[str] = []
    drop_if_b2b_signal: list[str] = ["no"]


class HunterSearch(BaseModel):
    seniority: list[str] = ["executive", "senior"]
    department: list[str] = ["executive", "it", "legal", "management"]
    limit: int = Field(default=10, ge=1, le=10)


class PocFallback(BaseModel):
    enabled: bool = True
    seniority_order: list[str] = ["executive", "senior"]


class Client(BaseModel):
    name: str
    org_slug: str


class ICP(BaseModel):
    client: Client
    stage1: Stage1
    stage2_signals: list[str] = []
    poc_hierarchy: list[PocTier] = Field(min_length=1)
    poc_fallback: PocFallback = PocFallback()
    hunter: HunterSearch = HunterSearch()


# ── Sources ─────────────────────────────────────────────────────────────────

class SourceCfg(BaseModel):
    id: str
    kind: Literal["techcrunch_rss", "google_news_rss", "rss", "dealroom"]
    enabled: bool = True
    url: str | None = None
    queries: list[str] = []
    fetch_article: bool = False
    hl: str = "en-US"
    gl: str = "US"
    ceid: str = "US:en"


class SignalToggle(BaseModel):
    enabled: bool = False


class Sources(BaseModel):
    max_item_age_hours: int = 72
    prefilter_keywords: list[str] = []
    sources: list[SourceCfg]
    signals: dict[str, SignalToggle] = {}


# ── Pipeline ────────────────────────────────────────────────────────────────

class BetterFetchCfg(BaseModel):
    base_url: str = "https://betterfetch.co"
    timeout_ms: int = 45000
    http_timeout_s: float = 60
    max_retries: int = 2
    estimated_pages_per_company: int = 5
    low_balance_threshold: int = 200
    render: bool = False


class ShadowCfg(BaseModel):
    enabled: bool = True
    timeout_s: float = 20
    drain_timeout_s: float = 60
    user_agent: str
    per_domain_delay_s: float = 2.0
    respect_robots_txt: bool = True
    max_bytes: int = 3_000_000


class DiscoveryHttpCfg(BaseModel):
    user_agent: str
    timeout_s: float = 20
    per_domain_delay_s: float = 1.5


class GeminiCfg(BaseModel):
    max_page_chars: int = 60000
    temperature: float = 0
    max_retries: int = 3
    timeout_s: float | None = None     # per call; None = the library default
    discovery_batch_size: int = 15


class HunterCfg(BaseModel):
    base_url: str = "https://api.hunter.io/v2"


class RawTextsCfg(BaseModel):
    bucket: str = "raw-pages"
    retention_days: int = 90


class ResearchCfg(BaseModel):
    days: int = Field(default=30, ge=1, le=30)   # fixed rule: never older than 30 days
    reuse_days: int = 7
    tool_timeout_s: float = 90
    company_sources: list[str] = ["jobs"]
    person_sources: list[str] = []      # empty: the person search skips last30days
    google_news: bool = True
    brave_monthly_limit: int = 900
    max_items: int = 40
    min_relevance: int = 1
    raw_bucket: str = "research-raw"
    retention_days: int = Field(default=30, ge=1, le=30)


class DraftingCfg(BaseModel):
    max_drafts_per_day: int = 20
    max_words: int = 150
    max_company_facts: int = 2
    max_facts_in_prompt: int = 8
    temperature: float = 0.4


class FeedbackCfg(BaseModel):
    """Phase 3 lessons and retrieval (D59, D64, D65)."""
    embedding_model: str = "gemini-embedding-2"
    embedding_dims: int = 768                      # must match vector(768) in 003_review.sql
    lesson_max_words: int = 40
    cosmetic_share: float = 0.03                   # under this, an edit with no change in meaning is cosmetic
    k: int = 3
    window_days: int = 90
    candidates: int = 20                           # per method, before fusion
    min_similarity: float = 0.35                   # cosine; below this a record is never returned
    rrf_k: int = 60
    angle_boost: float = 0.5                       # extra fused score, as a share of a first-place rank
    stage_boost: float = 0.25


class AgentCfg(BaseModel):
    """Phase 4 reply agent (D83–D88). Caps and windows are set here, never improvised (rule 7)."""
    poll_seconds: int = Field(default=10, ge=2)
    run_draft_jobs: bool = True       # D104: the worker also runs draft jobs (GitHub Actions is the fallback)
    draft_poll_seconds: float = Field(default=2.0, ge=0.5)
    search_days: int = 3              # the inbox search looks only at mail from the last N days
    header_search: bool = False       # In-Reply-To search times out on Gmail; search FROM the test inbox instead
    heartbeat_seconds: int = Field(default=30, ge=5)
    counter_proposal_cap: int = Field(default=2, ge=1)
    silence_minutes: int = Field(default=10, ge=1)
    reply_max_words: int = Field(default=120, ge=20)
    slots_to_offer: int = Field(default=3, ge=1)
    slot_minutes: int = Field(default=30, ge=15)
    work_start_hour: int = 10          # IST, weekdays
    work_end_hour: int = 18
    work_end_hour_abroad: int = 21    # a prospect who states their own timezone can book until 21:00 IST (D97)
    max_days_ahead: int = 30
    timezone: str = "Asia/Kolkata"
    meeting_title: str = "Sprinto intro call"
    model_timeout_s: float = 20        # a reply waits at most ~45 s for the model, then a human takes it
    model_retries: int = 1
    min_confidence: float = 0.55       # below this, a reading becomes "ambiguous" (don't force a label)
    # Cost per conversation in ₹ (evidence slide). List-price estimates; the free tier actually costs ₹0.
    usd_per_m_tokens_in: float = 0.30
    usd_per_m_tokens_out: float = 2.50
    inr_per_usd: float = 85.0


class FetchCfg(BaseModel):
    """How qualification fetches pages (D101-D102)."""
    free_first: bool = True           # our own scraper first; BetterFetch only when it fails or the page is thin
    min_free_chars: int = Field(default=500, ge=0)   # a free page shorter than this goes to BetterFetch
    # Before a company is qualified, these questions are re-checked with BetterFetch on every page the free
    # scraper answered them from: in 79 compared pages it missed 2 certifications BetterFetch found (23 Dec).
    confirm_with_paid: list[str] = ["certified"]
    company_workers: int = Field(default=4, ge=1, le=16)   # companies qualified in parallel


class PipelineCfg(BaseModel):
    shortlist_size: int = Field(default=10, ge=1)
    rediscover_after_days: int = 180
    domain_candidates_multiplier: float = 2.5
    betterfetch: BetterFetchCfg = BetterFetchCfg()
    shadow: ShadowCfg
    discovery_http: DiscoveryHttpCfg
    gemini: GeminiCfg = GeminiCfg()
    hunter: HunterCfg = HunterCfg()
    raw_texts: RawTextsCfg = RawTextsCfg()
    research: ResearchCfg = ResearchCfg()
    drafting: DraftingCfg = DraftingCfg()
    feedback: FeedbackCfg = FeedbackCfg()
    agent: AgentCfg = AgentCfg()
    fetch: FetchCfg = FetchCfg()


# ── Env ─────────────────────────────────────────────────────────────────────

def _supabase_base(url: str | None) -> str | None:
    """Project URL, also when the Data API URL (…supabase.co/rest/v1/) was pasted."""
    if not url:
        return url
    return re.sub(r"/(rest|storage|auth)/v1/?$", "", url.strip().rstrip("/"))


class Env(BaseModel):
    database_url: str | None
    gemini_api_key: str | None
    gemini_model: str | None
    betterfetch_api_key: str | None
    hunter_api_key: str | None
    supabase_url: str | None
    supabase_service_role_key: str | None
    slack_webhook_url: str | None
    gmail_smtp_user: str | None
    gmail_app_password: str | None
    alert_emails: list[str]
    dashboard_url: str | None
    github_run_url: str | None
    shadow_enabled_override: bool | None
    brave_api_key: str | None = None
    # Phase 4 worker (never committed; host env or .env)
    sender_smtp_user: str | None = None
    sender_smtp_app_password: str | None = None
    test_inbox_address: str | None = None
    test_inbox_allowlist: str | None = None
    sending_enabled: bool = False
    google_calendar_id: str | None = None
    google_client_id: str | None = None
    google_client_secret: str | None = None
    google_refresh_token: str | None = None

    @classmethod
    def load(cls) -> "Env":
        def g(name: str) -> str | None:
            v = os.environ.get(name, "").strip()
            return v or None

        shadow = g("SHADOW_FETCHER_ENABLED")
        run_url = None
        if g("GITHUB_RUN_ID") and g("GITHUB_REPOSITORY"):
            server = g("GITHUB_SERVER_URL") or "https://github.com"
            run_url = f"{server}/{g('GITHUB_REPOSITORY')}/actions/runs/{g('GITHUB_RUN_ID')}"
        return cls(
            database_url=g("DATABASE_URL"),
            gemini_api_key=g("GEMINI_API_KEY"),
            gemini_model=g("GEMINI_MODEL"),
            betterfetch_api_key=g("BETTERFETCH_API_KEY"),
            hunter_api_key=g("HUNTER_API_KEY"),
            supabase_url=_supabase_base(g("SUPABASE_URL")),
            supabase_service_role_key=g("SUPABASE_SERVICE_ROLE_KEY"),
            slack_webhook_url=g("SLACK_WEBHOOK_URL"),
            gmail_smtp_user=g("GMAIL_SMTP_USER"),
            gmail_app_password=g("GMAIL_APP_PASSWORD"),
            alert_emails=[e.strip() for e in (g("ALERT_EMAILS") or "").split(",") if e.strip()],
            dashboard_url=g("DASHBOARD_URL"),
            github_run_url=run_url,
            brave_api_key=g("BRAVE_API_KEY"),
            sender_smtp_user=g("SENDER_SMTP_USER"),
            sender_smtp_app_password=(g("SENDER_SMTP_APP_PASSWORD") or "").replace(" ", "") or None,
            test_inbox_address=g("TEST_INBOX_ADDRESS"),
            test_inbox_allowlist=g("TEST_INBOX_ALLOWLIST"),
            sending_enabled=(g("SENDING_ENABLED") or "") == "true",
            google_calendar_id=g("GOOGLE_CALENDAR_ID"),
            google_client_id=g("GOOGLE_CLIENT_ID"),
            google_client_secret=g("GOOGLE_CLIENT_SECRET"),
            google_refresh_token=g("GOOGLE_REFRESH_TOKEN"),
            shadow_enabled_override=None if shadow is None else shadow.lower() in ("1", "true", "yes", "on"),
        )

    def require(self, *names: str) -> None:
        missing = [n for n in names if not getattr(self, n)]
        if missing:
            raise ConfigError("Missing required env vars: " + ", ".join(n.upper() for n in missing))


class Settings(BaseModel):
    evidence: EvidenceMap
    icp: ICP
    sources: Sources
    pipeline: PipelineCfg
    env: Env

    @property
    def shadow_enabled(self) -> bool:
        if self.env.shadow_enabled_override is not None:
            return self.env.shadow_enabled_override
        return self.pipeline.shadow.enabled


def _read_yaml(path: Path) -> dict:
    if not path.exists():
        raise ConfigError(f"Config file not found: {path}")
    try:
        data = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        raise ConfigError(f"Invalid YAML in {path.name}: {e}") from e
    if not isinstance(data, dict):
        raise ConfigError(f"{path.name} must be a mapping at the top level")
    return data


def load_settings(config_dir: Path | None = None, env: Env | None = None) -> Settings:
    d = Path(os.environ.get("CONFIG_DIR") or config_dir or DEFAULT_CONFIG_DIR)
    parts = {
        "evidence": (EvidenceMap, "evidence_map.yaml"),
        "icp": (ICP, "icp.yaml"),
        "sources": (Sources, "sources.yaml"),
        "pipeline": (PipelineCfg, "pipeline.yaml"),
    }
    loaded: dict[str, Any] = {}
    for key, (model, fname) in parts.items():
        try:
            loaded[key] = model.model_validate(_read_yaml(d / fname))
        except ValidationError as e:
            raise ConfigError(f"{fname} is invalid:\n{e}") from e
    return Settings(**loaded, env=env or Env.load())
