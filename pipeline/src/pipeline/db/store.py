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


def migrate(conn: psycopg.Connection, upto: str | None = None) -> list[str]:
    """Applies pending migrations in order. `upto` (e.g. "003") stops after the file starting with it."""
    conn.execute("create table if not exists schema_migrations (name text primary key, applied_at timestamptz default now())")
    done = {r["name"] for r in conn.execute("select name from schema_migrations").fetchall()}
    applied = []
    for f in sorted(MIGRATIONS.glob("*.sql")):
        if upto and f.name[:len(upto)] > upto:
            break
        if f.name in done:
            continue
        with conn.transaction():
            conn.execute(f.read_text())
            conn.execute("insert into schema_migrations (name) values (%s)", (f.name,))
        applied.append(f.name)
    return applied


def _vec(v: list[float] | None) -> str | None:
    """pgvector's text form; psycopg has no vector type of its own."""
    return None if v is None else "[" + ",".join(f"{x:.7g}" for x in v) + "]"


def _j(v: Any) -> Jsonb:
    return Jsonb(v)


class Store:
    def __init__(self, conn: psycopg.Connection):
        self.c = conn
        self._phase3: bool | None = None

    @property
    def phase3(self) -> bool:
        """True once migration 003 (review, send, capture) is applied. Until then drafting works as in Phase 2."""
        if self._phase3 is None:
            self._phase3 = bool(self.c.execute(
                "select to_regclass('public.feedback_records') is not null as ok").fetchone()["ok"])
        return self._phase3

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

    # ── Phase 2: drafting jobs ─────────────────────────────────────────────
    def claim_draft_job(self, job_id: str) -> dict | None:
        """Only one worker can move a job out of 'queued'."""
        got = self.c.execute(
            "update draft_jobs set state = 'researching', started_at = now(), heartbeat_at = now() "
            "where id = %s and state = 'queued' returning id", (job_id,)).fetchone()
        if not got:
            return None
        # The contact's email address is left out on purpose: nothing in this job needs it.
        if not self.phase3:     # before migration 003: no redrafts
            return self.c.execute(
                """select j.id, j.contact_id, j.company_id, c.name as company_name, c.domain, c.funding_stage,
                          c.status as company_status, k.first_name, k.last_name, k.position, k.matched_tier,
                          null::uuid as replaces_draft_id,
                          exists (select 1 from drafts d where d.contact_id = k.id) as has_draft,
                          (select count(*) from drafts d where d.contact_id = k.id) as drafts_so_far
                   from draft_jobs j join companies c on c.id = j.company_id join contacts k on k.id = j.contact_id
                   where j.id = %s""", (job_id,)).fetchone()
        return self.c.execute(
            """select j.id, j.contact_id, j.company_id, c.name as company_name, c.domain, c.funding_stage,
                      c.status as company_status, k.first_name, k.last_name, k.position, k.matched_tier,
                      j.replaces_draft_id,
                      exists (select 1 from drafts d where d.contact_id = k.id
                              and d.id is distinct from j.replaces_draft_id) as has_draft,
                      (select count(*) from drafts d where d.contact_id = k.id) as drafts_so_far
               from draft_jobs j join companies c on c.id = j.company_id join contacts k on k.id = j.contact_id
               where j.id = %s""", (job_id,)).fetchone()

    def update_draft_job(self, job_id: str, state: str | None, progress: dict) -> None:
        self.c.execute("update draft_jobs set state = coalesce(%s, state), progress = %s, heartbeat_at = now() "
                       "where id = %s", (state, _j(progress), job_id))

    def _save_trace(self, job_id: str, draft_id: str | None, t: dict) -> None:
        self.c.execute(
            "insert into draft_traces (job_id, draft_id, decision, research, generation, timings) "
            "values (%s, %s, %s, %s, %s, %s)",
            (job_id, draft_id, _j(t["decision"]), _j(t["research"]), _j(t["generation"]), _j(t["timings"])))

    def fail_draft_job(self, job_id: str, error: str, detail: str, trace: dict) -> None:
        with self.c.transaction():
            self.c.execute("update draft_jobs set state = 'draft_failed', error = %s, error_detail = %s, "
                           "finished_at = now(), heartbeat_at = now() where id = %s", (error, detail, job_id))
            self._save_trace(job_id, None, trace)

    def save_draft(self, job: dict, email: Any, trace: dict, *, kind: str, hook: dict, signal_id: str | None,
                   angle: str, stage: str, contact_level: str | None, proof_point_id: str | None,
                   research_run_id: str | None, prompt_version: str, model: str) -> str:
        """Draft, sentences, trace and job state together, or not at all."""
        claims, used = [], {"research_fact": [], "evidence": []}
        for i, s in enumerate(email.sentences):
            ids = [{"type": x["type"], "id": x["id"]} for x in s.sources if x["type"] in used]
            if ids:
                claims.append({"position": i, "claim": s.text, "sources": ids})
            for x in ids:
                if x["id"] not in used[x["type"]]:
                    used[x["type"]].append(x["id"])
        extra = ", replaces_draft_id" if self.phase3 else ""     # column added by migration 003
        with self.c.transaction():
            did = str(self.c.execute(
                f"""insert into drafts (job_id, contact_id, company_id, research_run_id, subject, body, word_count,
                     sign_off, signal_id, angle, stage, contact_level, value_point_id, proof_point_id, personalisation,
                     personalisation_hook, claims_used, research_fact_ids, evidence_ids, prompt_version, model{extra})
                   values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                     {", %s" if extra else ""})
                   returning id""",
                (job["id"], job["contact_id"], job["company_id"], research_run_id, email.subject, email.body,
                 email.words, email.sign_off, signal_id, angle, stage, contact_level, angle, proof_point_id, kind,
                 _j(hook), _j(claims), _j(used["research_fact"]), _j(used["evidence"]), prompt_version,
                 model, *([job.get("replaces_draft_id")] if extra else []))).fetchone()["id"])
            for i, s in enumerate(email.sentences):
                self.c.execute("insert into draft_sentences (draft_id, position, text, role, sources, why) "
                               "values (%s, %s, %s, %s, %s, %s)", (did, i, s.text, s.role, _j(s.sources), s.why))
            self._save_trace(str(job["id"]), did, trace)
            self.c.execute("update draft_jobs set state = 'pending', finished_at = now(), heartbeat_at = now() "
                           "where id = %s", (job["id"],))
        return did

    def rejected_draft(self, draft_id: str) -> dict | None:
        """What a redraft is given (D74): the rejected email and the reviewer's reason and note."""
        return self.c.execute(
            "select d.subject, d.body, f.reason, f.note from drafts d join feedback_records f on f.draft_id = d.id "
            "where d.id = %s and d.status = 'rejected' and f.action = 'rejected'", (draft_id,)).fetchone()

    # ── Phase 3: lessons and retrieval ─────────────────────────────────────
    def feedback_for_lesson(self, feedback_id: str) -> dict | None:
        r = self.c.execute(
            """select id, draft_id, company_id, action, reason, note, raw_subject, raw_body, final_subject,
                      final_body, sentence_changes, words_changed_share, recipient_change, contact_level, stage,
                      angle, lesson_status, lesson_meta, lesson, lesson_source, context->>'buyer' as buyer
               from feedback_records_v where id = %s""", (feedback_id,)).fetchone()
        return r

    def save_lesson(self, feedback_id: str, *, status: str, lesson: str | None = None,
                    embedding: list[float] | None = None, search: str | None = None, labels: list[str] | None = None,
                    gemini_cosmetic: bool | None = None, meta: dict | None = None, flag: str | None = None,
                    cosmetic_rule: bool = False) -> None:
        self.c.execute(
            """update feedback_records set lesson_status = %s, lesson = %s, lesson_flag = %s,
                 embedding = %s::vector, search_text = case when %s::text is null then null
                                                       else to_tsvector('english', %s::text) end,
                 change_labels = coalesce(%s, change_labels), gemini_cosmetic = coalesce(%s, gemini_cosmetic),
                 lesson_meta = lesson_meta || %s,
                 cosmetic = cosmetic or %s,
                 cosmetic_source = case when not cosmetic and %s then 'rule' else cosmetic_source end
               where id = %s""",
            (status, lesson, flag, _vec(embedding), search, search, _j(labels) if labels is not None else None,
             gemini_cosmetic, _j(meta or {}), cosmetic_rule, cosmetic_rule, feedback_id))

    def pending_lessons(self) -> list[str]:
        return [str(r["id"]) for r in self.c.execute(
            "select id from feedback_records where lesson_status = 'pending' "
            "and review_submitted_at < now() - interval '5 minutes' order by review_submitted_at").fetchall()]

    def retrieval_query(self, draft_id: str) -> Any:
        from ..feedback.retrieve import Query
        d = self.c.execute("select id, company_id, subject, body, stage, angle, coalesce(contact_level, 'fallback') "
                           "as contact_level from drafts where id = %s", (draft_id,)).fetchone()
        if not d:
            return None
        buyer = self.buyer(str(d["company_id"])) or ""
        return Query(str(d["id"]), d["contact_level"], d["stage"], d["angle"],
                     "\n".join(x for x in [buyer, d["subject"], d["body"]] if x))

    _RETRIEVABLE = """contact_level = %(level)s and action in ('edited', 'rejected') and not cosmetic
        and lesson_status = 'done' and lesson is not null and embedding is not null
        and review_submitted_at > now() - make_interval(days => %(days)s) and draft_id <> %(draft)s"""

    def retrieval_candidates(self, q: Any, vec: list[float], cfg: Any) -> tuple[list[str], list[str], dict]:
        """The top N by meaning and the top N by exact words, among records that pass the hard filter."""
        p = {"level": q.contact_level, "days": cfg.window_days, "draft": q.draft_id, "vec": _vec(vec),
             "n": cfg.candidates, "text": q.text}
        sem = [str(r["id"]) for r in self.c.execute(
            f"select id from feedback_records where {self._RETRIEVABLE} "
            "order by embedding <=> %(vec)s::vector limit %(n)s", p).fetchall()]
        txt = [str(r["id"]) for r in self.c.execute(
            f"""with q as (select to_tsquery('english', coalesce(string_agg(quote_literal(lexeme), ' | '), ''))
                           as tq from unnest(to_tsvector('english', %(text)s)))
                select id from feedback_records, q where {self._RETRIEVABLE} and search_text @@ q.tq
                order by ts_rank_cd(search_text, q.tq) desc limit %(n)s""", p).fetchall()]
        ids = list(dict.fromkeys(sem + txt))
        rows = {}
        if ids:
            for r in self.c.execute(
                    """with q as (select to_tsquery('english', coalesce(string_agg(quote_literal(lexeme), ' | '), ''))
                                  as tq from unnest(to_tsvector('english', %(text)s)))
                       select id, reviewer_role, angle, stage, lesson, 1 - (embedding <=> %(vec)s::vector) as similarity,
                              ts_rank_cd(search_text, q.tq) as text_score
                       from feedback_records, q where id = any(%(ids)s::uuid[])""", {**p, "ids": ids}).fetchall():
                rows[str(r["id"])] = r
        return sem, txt, rows

    def log_retrieval(self, draft_id: str, trigger: str, query: str, params: dict, candidates: list, results: list
                      ) -> str:
        return str(self.c.execute(
            "insert into retrieval_logs (draft_id, trigger, query_text, params, candidates, results) "
            "values (%s, %s, %s, %s, %s, %s) returning id",
            (draft_id, trigger, query, _j(params), _j(candidates), _j(results))).fetchone()["id"])

    # ── Phase 2: research ──────────────────────────────────────────────────
    def reusable_research(self, contact_id: str, days: int) -> dict | None:
        return self.c.execute(
            "select id, research_status from research_runs where contact_id = %s "
            "and research_status in ('ok', 'partial') and started_at > now() - make_interval(days => %s) "
            "order by started_at desc limit 1", (contact_id, days)).fetchone()

    def start_research(self, company_id: str, contact_id: str, commit: str) -> str:
        return str(self.c.execute(
            "insert into research_runs (company_id, contact_id, tool_commit) values (%s, %s, %s) returning id",
            (company_id, contact_id, commit)).fetchone()["id"])

    def finish_research(self, run_id: str, status: str, sources: list[dict], raw_path: str | None,
                        facts: list[Any], company_id: str) -> None:
        with self.c.transaction():
            self.c.execute("update research_runs set research_status = %s, sources = %s, raw_path = %s, "
                           "finished_at = now() where id = %s", (status, _j(sources), raw_path, run_id))
            for f in facts:
                self.c.execute(
                    """insert into research_facts (research_run_id, company_id, text, quote, source_url, source_type,
                         published_at, about, authored_by_person, sensitive_topic, relevance, signals, kept, drop_reason)
                       values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (run_id, company_id, f.text, f.quote, f.source_url, f.source_type, f.published_at, f.about,
                     f.authored_by_person, f.sensitive_topic, f.relevance, _j(f.signals), f.kept, f.drop_reason))

    def usable_research_facts(self, run_id: str, days: int) -> list[dict]:
        # The date is checked again because research can be reused days later.
        return self.c.execute(
            "select * from research_facts where research_run_id = %s and kept "
            "and published_at >= current_date - %s::int order by relevance desc, published_at desc, id",
            (run_id, days)).fetchall()

    def latest_evidence_facts(self, company_id: str) -> list[dict]:
        """Facts from the newest run that assessed this company."""
        return self.c.execute(
            """select f.id, f.field, f.value, f.quote, f.source_url, f.provenance
               from evidence_facts f join evidence e on e.id = f.evidence_id
               where e.company_id = %s and e.run_id = (select run_id from evidence where company_id = %s
                                                       order by created_at desc limit 1)
               order by e.question_id, f.field, f.id""", (company_id, company_id)).fetchall()

    def buyer(self, company_id: str) -> str | None:
        return next((str(r["value"]) for r in self.latest_evidence_facts(company_id) if r["field"] == "buyer"), None)

    def funding_events(self, company_id: str) -> list[dict]:
        return self.c.execute("select article_title, article_url, published_at from funding_events "
                              "where company_id = %s", (company_id,)).fetchall()

    def record_source_usage(self, sources: list[str]) -> None:
        for s in sorted(set(sources)):
            self.c.execute("insert into source_usage (source, calls) values (%s, %s)", (s, sources.count(s)))

    def source_calls_this_month(self, source: str) -> int:
        return int(self.c.execute(
            "select coalesce(sum(calls), 0) as n from source_usage where source = %s "
            "and used_at >= date_trunc('month', now())", (source,)).fetchone()["n"])

    def old_research_raw(self, days: int) -> list[dict]:
        return self.c.execute(
            "select id, raw_path from research_runs where raw_path is not null "
            "and started_at < now() - make_interval(days => %s) limit 1000", (days,)).fetchall()

    def clear_research_raw(self, ids: list[str]) -> None:
        self.c.execute("update research_runs set raw_path = null where id = any(%s::uuid[])", (ids,))

    def delete_old_person_facts(self, days: int) -> int:
        """Facts about people that no draft used. Traces of failed attempts can quote them, so those go too."""
        self.c.execute("delete from draft_traces where draft_id is null "
                       "and created_at < now() - make_interval(days => %s)", (days,))
        return self.c.execute(
            """delete from research_facts f where f.about = 'person_professional'
               and f.created_at < now() - make_interval(days => %s)
               and not exists (select 1 from drafts d where d.research_fact_ids ? f.id::text)""", (days,)).rowcount
