"""Postgres access for the pipeline (psycopg 3). All SQL lives here."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..models import CompanyVerdict, Fact

MIGRATIONS = Path(__file__).parent / "migrations"

# Statuses only the system sets (D19: a person can't set these by hand).
SYSTEM_ONLY = {"queued", "waiting_for_credits"}


def connect(url: str) -> psycopg.Connection:
    # prepare_threshold=None: safe with Supabase's transaction pooler (pgbouncer).
    return psycopg.connect(url, autocommit=True, row_factory=dict_row, prepare_threshold=None)


def migrate(conn: psycopg.Connection) -> list[str]:
    conn.execute("create table if not exists schema_migrations (name text primary key, applied_at timestamptz default now())")
    done = {r["name"] for r in conn.execute("select name from schema_migrations").fetchall()}
    applied = []
    for f in sorted(MIGRATIONS.glob("*.sql")):
        if f.name in done:
            continue
        with conn.transaction():
            conn.execute(f.read_text())
            conn.execute("insert into schema_migrations (name) values (%s)", (f.name,))
        applied.append(f.name)
    return applied


def _j(v: Any) -> Jsonb:
    return Jsonb(v)


class Store:
    def __init__(self, conn: psycopg.Connection):
        self.c = conn

    # ── orgs ───────────────────────────────────────────────────────────────
    def ensure_org(self, slug: str, name: str, kind: str = "client") -> str:
        row = self.c.execute(
            "insert into organizations (slug, name, kind) values (%s, %s, %s) "
            "on conflict (slug) do update set name = excluded.name returning id", (slug, name, kind)).fetchone()
        return str(row["id"])

    # ── runs ───────────────────────────────────────────────────────────────
    def create_run(self, run_date: date, trigger: str, github_run_url: str | None) -> str:
        row = self.c.execute(
            "insert into runs (run_date, trigger, github_run_url) values (%s, %s, %s) returning id",
            (run_date, trigger, github_run_url)).fetchone()
        return str(row["id"])

    def update_run(self, run_id: str, **fields: Any) -> None:
        if not fields:
            return
        cols = []
        vals = []
        for k, v in fields.items():
            cols.append(f"{k} = %s")
            vals.append(_j(v) if isinstance(v, (dict, list)) else v)
        cols.append("heartbeat_at = now()")
        self.c.execute(f"update runs set {', '.join(cols)} where id = %s", (*vals, run_id))

    def fail_stale_runs(self, older_than_minutes: int = 180) -> int:
        """A run that crashed hard (runner killed) stays 'running': close it."""
        cur = self.c.execute(
            "update runs set status = 'failed', finished_at = now(), "
            "errors = errors || %s::jsonb where status = 'running' and heartbeat_at < now() - make_interval(mins => %s)",
            (json.dumps([{"error": "run stopped responding (killed or timed out)"}]), older_than_minutes))
        return cur.rowcount

    def record_credit_check(self, provider: str, balance: float | None, detail: dict | None = None) -> None:
        self.c.execute("insert into credit_checks (provider, balance, detail) values (%s, %s, %s)",
                       (provider, balance, _j(detail or {})))

    # ── companies ──────────────────────────────────────────────────────────
    def company_by_domain(self, domain: str) -> dict | None:
        return self.c.execute("select * from companies where domain = %s", (domain,)).fetchone()

    def known_article(self, url: str) -> bool:
        return self.c.execute("select 1 from funding_events where article_url = %s", (url,)).fetchone() is not None

    def last_event(self, company_id: str) -> dict | None:
        return self.c.execute(
            "select * from funding_events where company_id = %s order by coalesce(published_at, created_at) desc limit 1",
            (company_id,)).fetchone()

    def processed_today(self, run_date: date) -> set[str]:
        rows = self.c.execute(
            "select c.domain from run_companies rc join companies c on c.id = rc.company_id "
            "where rc.run_date = %s and rc.system_status not in ('queued', 'waiting_for_credits')", (run_date,)).fetchall()
        return {r["domain"] for r in rows}

    def count_status(self, status: str) -> int:
        return int(self.c.execute("select count(*) as n from companies where status = %s", (status,)).fetchone()["n"])

    def queue(self) -> list[dict]:
        """Companies waiting from earlier runs, oldest first (processed before new discovery)."""
        return self.c.execute(
            "select * from companies where status in ('waiting_for_credits', 'queued') "
            "order by coalesce(queued_at, first_seen_at) asc").fetchall()

    def add_company(self, *, org_id: str | None, name: str, domain: str, stage: str | None, amount: str | None,
                    source_url: str, domain_method: str | None) -> str:
        row = self.c.execute(
            """insert into companies (org_id, name, domain, funding_stage, funding_amount, source_url, domain_method,
                                      status, queued_at)
               values (%s, %s, %s, %s, %s, %s, %s, 'queued', now())
               on conflict (domain) do update set
                 funding_stage = coalesce(excluded.funding_stage, companies.funding_stage),
                 funding_amount = coalesce(excluded.funding_amount, companies.funding_amount),
                 source_url = excluded.source_url,
                 queued_at = now(),
                 status = case when companies.status_set_by = 'user' then companies.status else 'queued' end
               returning id""",
            (org_id, name, domain, None if stage == "unknown" else stage, amount, source_url, domain_method)).fetchone()
        return str(row["id"])

    def add_funding_event(self, company_id: str, *, round_: str | None, amount: str | None, url: str,
                          title: str, published_at: datetime | None, source: str, quote: str | None) -> None:
        self.c.execute(
            """insert into funding_events (company_id, round, amount, article_url, article_title, published_at, source, quote)
               values (%s, %s, %s, %s, %s, %s, %s, %s) on conflict (article_url) do nothing""",
            (company_id, round_, amount, url, title, published_at, source, quote))

    def seeded_facts(self, company_id: str) -> list[Fact]:
        """News-article stage evidence for Q3 (seed_from_discovery)."""
        ev = self.last_event(company_id)
        if not ev or not ev["round"] or ev["round"] == "unknown" or not ev["quote"]:
            return []
        return [Fact("stage", "funding_stage", ev["round"], ev["quote"], ev["article_url"], "discovery")]

    def set_status(self, company_id: str, new_status: str, *, rank: int | None, flags: list[str],
                   reason: str | None, run_id: str | None, by: str = "system", user_id: str | None = None,
                   note: str | None = None) -> bool:
        """Changes status unless a person set it and this is the system (D19). Audited."""
        cur = self.c.execute("select status, status_set_by from companies where id = %s for update",
                             (company_id,)).fetchone()
        if cur is None:
            return False
        if by == "system" and cur["status_set_by"] == "user":
            return False  # a later run never overwrites a status a person set
        set_by = "system" if by == "system" else "user"
        self.c.execute(
            """update companies set status = %s, rank = %s, flags = %s, status_reason = %s, status_set_by = %s,
                 status_updated_at = now(), last_run_id = coalesce(%s, last_run_id) where id = %s""",
            (new_status, rank, _j(flags), reason, set_by, run_id, company_id))
        if cur["status"] != new_status:
            self.c.execute(
                "insert into status_changes (company_id, from_status, to_status, changed_by, user_id, run_id, note) "
                "values (%s, %s, %s, %s, %s, %s, %s)",
                (company_id, cur["status"], new_status, by, user_id, run_id, note or reason))
        return True

    def mark_processed(self, company_id: str, run_id: str, error: str | None = None) -> None:
        self.c.execute(
            "update companies set last_processed_at = now(), last_run_id = %s, attempts = attempts + 1, "
            "last_error = %s where id = %s", (run_id, error, company_id))

    def record_run_company(self, run_id: str, company_id: str, run_date: date, *, status: str, rank: int | None,
                           flags: list[str], reason: str | None, pages: int, credits: int,
                           error: str | None = None) -> None:
        self.c.execute(
            """insert into run_companies (run_id, company_id, run_date, system_status, rank, flags, reason,
                                          pages_fetched, credits_used, error)
               values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               on conflict (company_id, run_date) do update set run_id = excluded.run_id,
                 system_status = excluded.system_status, rank = excluded.rank, flags = excluded.flags,
                 reason = excluded.reason, pages_fetched = run_companies.pages_fetched + excluded.pages_fetched,
                 credits_used = run_companies.credits_used + excluded.credits_used, error = excluded.error""",
            (run_id, company_id, run_date, status, rank, _j(flags), reason, pages, credits, error))

    def save_assessment(self, run_id: str, company_id: str, verdict: CompanyVerdict,
                        questions: dict[str, str]) -> None:
        with self.c.transaction():
            self.c.execute("delete from evidence where company_id = %s and run_id = %s", (company_id, run_id))
            self.c.execute("delete from page_fetches where company_id = %s and run_id = %s", (company_id, run_id))
            for qid, o in verdict.questions.items():
                answer: dict[str, Any] = {}
                for f in o.facts:
                    if f.provenance != "absence":
                        answer.setdefault(f.field, f.value)
                ev = self.c.execute(
                    """insert into evidence (company_id, run_id, question_id, question, result, answer, note, outcome,
                                             fetches_used) values (%s, %s, %s, %s, %s, %s, %s, %s, %s) returning id""",
                    (company_id, run_id, qid, questions.get(qid, qid), o.result, _j(answer), o.note,
                     o.unanswered_outcome, o.fetches_used)).fetchone()
                for f in o.facts:
                    self.c.execute(
                        "insert into evidence_facts (evidence_id, field, value, quote, source_url, provenance) "
                        "values (%s, %s, %s, %s, %s, %s)",
                        (ev["id"], f.field, _j(f.value), f.quote, f.source_url, f.provenance))
            for p in verdict.pages:
                self.c.execute(
                    """insert into page_fetches (company_id, run_id, url, label, for_questions, ok, status, error,
                                                 error_detail, credits) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (company_id, run_id, p.url, p.path_label, _j(p.for_questions), p.ok, p.status, p.error,
                     p.error_detail, p.credits))

    # ── contacts ───────────────────────────────────────────────────────────
    def companies_needing_contact(self) -> list[dict]:
        """Qualified companies without a contact: pending first (oldest), then new."""
        return self.c.execute(
            "select * from companies where status = 'qualified' and contact_status in ('pending', 'none') "
            "order by case contact_status when 'pending' then 0 else 1 end, rank nulls last, status_updated_at asc"
        ).fetchall()

    def set_contact_status(self, company_id: str, status: str) -> None:
        self.c.execute("update companies set contact_status = %s where id = %s", (status, company_id))

    def save_contact(self, company_id: str, c: dict) -> None:
        self.c.execute(
            """insert into contacts (company_id, first_name, last_name, position, email, confidence, seniority,
                                     department, match_type, matched_tier)
               values (%(company_id)s, %(first_name)s, %(last_name)s, %(position)s, %(email)s, %(confidence)s,
                       %(seniority)s, %(department)s, %(match_type)s, %(matched_tier)s)
               on conflict (company_id, email) do update set position = excluded.position,
                 confidence = excluded.confidence, match_type = excluded.match_type,
                 matched_tier = excluded.matched_tier, found_at = now()""",
            {**c, "company_id": company_id})
        self.set_contact_status(company_id, "found")

    # ── comparison ─────────────────────────────────────────────────────────
    def save_comparison(self, run_id: str, company_id: str, row: Any, bf_path: str | None,
                        ours_path: str | None) -> None:
        self.c.execute(
            """insert into fetch_comparisons (run_id, company_id, url, label, bf, ours, questions, disagreement,
                                              bf_raw_path, ours_raw_path)
               values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               on conflict (run_id, company_id, url) do nothing""",
            (run_id, company_id, row.url, row.label, _j(row.primary), _j(row.shadow), _j(row.questions),
             row.disagreement, bf_path, ours_path))

    def save_company_comparison(self, run_id: str, company_id: str, bf_status: str, ours_status: str) -> None:
        self.c.execute(
            """insert into company_comparisons (run_id, company_id, bf_status, ours_status, agree)
               values (%s, %s, %s, %s, %s) on conflict (run_id, company_id) do update
               set ours_status = excluded.ours_status, agree = excluded.agree""",
            (run_id, company_id, bf_status, ours_status, bf_status == ours_status))

    def raw_paths_older_than(self, days: int) -> list[dict]:
        return self.c.execute(
            "select id, bf_raw_path, ours_raw_path from fetch_comparisons where created_at < now() - make_interval(days => %s) "
            "and (bf_raw_path is not null or ours_raw_path is not null) limit 1000", (days,)).fetchall()

    def clear_raw_paths(self, ids: list[str]) -> None:
        if ids:
            self.c.execute("update fetch_comparisons set bf_raw_path = null, ours_raw_path = null where id = any(%s)",
                           (ids,))

    # ── alerts ─────────────────────────────────────────────────────────────
    def alert_sent_today(self, kind: str, channel: str) -> bool:
        return self.c.execute(
            "select 1 from alerts_sent where kind = %s and channel = %s and day = %s and ok",
            (kind, channel, datetime.now(timezone.utc).date())).fetchone() is not None

    def record_alert(self, kind: str, channel: str, ok: bool, error: str | None = None) -> None:
        self.c.execute("insert into alerts_sent (kind, day, channel, ok, error) values (%s, %s, %s, %s, %s)",
                       (kind, datetime.now(timezone.utc).date(), channel, ok, error))
