"""CLI.

  python -m pipeline run [--limit N] [--trigger manual|local|schedule] [--no-shadow]
  python -m pipeline draft --job ID   # research + draft one email (started by the dashboard button)
  python -m pipeline migrate
  python -m pipeline check          # validate config + reach every API (no credits spent)
  python -m pipeline allow-domain <domain or exact address> <client|team> [--org-slug S --org-name N]
  python -m pipeline set-plan <org-slug> <free|paid>
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

from .config import REPO_ROOT, ConfigError, load_settings
from .log import log, setup


def _clients(settings, no_shadow: bool):
    import httpx

    from .alerts.dispatcher import Dispatcher
    from .contacts.hunter import Hunter
    from .extract.gemini import GeminiClient
    from .fetchers.betterfetch import BetterFetch
    from .fetchers.shadow import PoliteHttp, ShadowFetcher
    from .signals.job_boards import build_job_boards
    from .storage.raw_texts import RawTextStore

    env, p = settings.env, settings.pipeline
    out = {
        "betterfetch": BetterFetch(env.betterfetch_api_key, p.betterfetch),
        "llm": GeminiClient(env.gemini_api_key, env.gemini_model, p.gemini),
        "hunter": Hunter(env.hunter_api_key, p.hunter.base_url) if env.hunter_api_key else None,
        "discovery_http": PoliteHttp(p.discovery_http.user_agent, p.discovery_http.timeout_s,
                                     p.discovery_http.per_domain_delay_s),
        "job_boards": build_job_boards(settings.sources.signals,
                                       httpx.Client(follow_redirects=True, timeout=20,
                                                    headers={"User-Agent": p.discovery_http.user_agent})),
        "shadow_fetcher": None,
        "raw_store": None,
    }
    out["free_fetcher"] = None
    if p.fetch.free_first:
        # D101: our scraper fetches first. The shadow comparison would only repeat it, so it is off.
        out["free_fetcher"] = ShadowFetcher(PoliteHttp(p.shadow.user_agent, p.shadow.timeout_s,
                                                       p.shadow.per_domain_delay_s, p.shadow.respect_robots_txt,
                                                       p.shadow.max_bytes))
    elif settings.shadow_enabled and not no_shadow:
        out["shadow_fetcher"] = ShadowFetcher(PoliteHttp(p.shadow.user_agent, p.shadow.timeout_s,
                                                         p.shadow.per_domain_delay_s, p.shadow.respect_robots_txt,
                                                         p.shadow.max_bytes))
    if env.supabase_url and env.supabase_service_role_key:
        rs = RawTextStore(env.supabase_url, env.supabase_service_role_key, p.raw_texts.bucket)
        try:
            rs.ensure_bucket()
            out["raw_store"] = rs
        except Exception as e:
            log.warn("raw_store_unavailable", error=str(e)[:200])
    return out, Dispatcher


def cmd_run(args) -> int:
    from .db.store import Store, connect, migrate
    from .runner import EXIT_FAILED, run_pipeline

    settings = load_settings()
    settings.env.require("database_url", "gemini_api_key", "gemini_model", "betterfetch_api_key")
    if not settings.env.hunter_api_key:
        log.warn("hunter_key_missing", effect="qualified companies will be marked contact pending")
    conn = connect(settings.env.database_url)
    migrate(conn)
    store = Store(conn)
    clients, Dispatcher = _clients(settings, args.no_shadow)
    alerts = Dispatcher(settings.env, store)
    try:
        return run_pipeline(settings, store, alerts=alerts, trigger=args.trigger, limit=args.limit,
                            research_raw_store=_research_raw_store(settings), github_run_url=settings.env.github_run_url, **clients)
    except Exception as e:  # failure before the run row exists (e.g. DB down)
        log.exception("run_crashed", error=str(e))
        return EXIT_FAILED


def _research_raw_store(settings):
    from .storage.raw_texts import RawTextStore
    env = settings.env
    if not (env.supabase_url and env.supabase_service_role_key):
        return None
    rs = RawTextStore(env.supabase_url, env.supabase_service_role_key, settings.pipeline.research.raw_bucket)
    try:
        rs.ensure_bucket()
        return rs
    except Exception as e:
        log.warn("research_raw_store_unavailable", error=type(e).__name__)
        return None


def cmd_draft(args) -> int:
    from .db.store import Store, connect
    from .drafting.job import run_draft_job
    from .drafting.pitch import load_pitch
    from .extract.gemini import GeminiClient

    try:
        settings = load_settings()
        settings.env.require("database_url", "gemini_api_key", "gemini_model")
        pitch, blockers = load_pitch()
        llm = GeminiClient(settings.env.gemini_api_key, settings.env.gemini_model, settings.pipeline.gemini)
        ok = run_draft_job(args.job, settings, Store(connect(settings.env.database_url)), llm, pitch, blockers,
                           raw_store=_research_raw_store(settings))
        return 0 if ok else 1
    except Exception as e:      # no traceback: these logs are public
        log.error("draft_command_failed", error=type(e).__name__)
        return 1


def _local_env() -> None:
    """On the laptop, read the repo's .env (a host's own env settings always win). Values are never printed."""
    from pathlib import Path

    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[3] / ".env", override=False)


def _draft_poller(settings, poll_s: float):
    """D104: the worker also runs draft jobs, on its own thread and database connection."""
    from .agent.drafts import DraftPoller
    from .db.store import Store, connect
    from .drafting.job import run_draft_job
    from .drafting.pitch import load_pitch
    from .extract.gemini import GeminiClient

    env = settings.env
    store = Store(connect(env.database_url))
    llm = GeminiClient(env.gemini_api_key, env.gemini_model, settings.pipeline.gemini)
    raw_store = _research_raw_store(settings)

    def run_job(job_id: str) -> bool:
        pitch, blockers = load_pitch()      # read per job, like a fresh GitHub run would
        return run_draft_job(job_id, settings, store, llm, pitch, blockers, raw_store=raw_store)

    return DraftPoller(store, run_job, poll_s)


def cmd_agent(args) -> int:
    """Phase 4 worker: reads replies to our emails every few seconds and acts on them. One copy at a time."""
    from .agent.db import AgentDB
    from .agent.inbox import ImapMailbox
    from .agent.worker import Agent, run_forever
    from .db.store import connect
    from .extract.gemini import GeminiClient

    _local_env()
    settings = load_settings()
    env = settings.env
    env.require("database_url", "gemini_api_key", "gemini_model", "sender_smtp_user", "sender_smtp_app_password")
    conn = connect(env.database_url)
    if not conn.execute("select to_regclass('public.threads') is not null as ok").fetchone()["ok"]:
        log.error("agent_tables_missing", hint="migration 004 is not applied to this database")
        return 1
    db = AgentDB(conn)
    if not db.take_lock():
        log.error("agent_already_running", hint="another worker (laptop or VM) holds the lock")
        return 1
    allowed = [a.strip().lower() for a in (env.test_inbox_allowlist or "").split(",") if "@" in a and not a.strip().startswith("@")]
    from .agent.guard import Ctx, parse_allowlist
    from .agent.reply import Voice, load_faq
    from .agent.tools import SmtpMailer, Tools
    from .alerts.dispatcher import Alert, Dispatcher
    from .drafting.pitch import load_pitch

    alerts = Dispatcher(env)
    tools = Tools(
        db=db, mailer=SmtpMailer(env.sender_smtp_user, env.sender_smtp_app_password),
        voice=Voice(load_pitch()[0], load_faq()), sender_address=env.sender_smtp_user,
        max_words=settings.pipeline.agent.reply_max_words,
        guard_ctx=lambda: Ctx(inbox=env.test_inbox_address, allowlist=parse_allowlist(env.test_inbox_allowlist),
                              enabled=env.sending_enabled, do_not_contact=db.do_not_contact()),
        alert=lambda title, lines: alerts.send(Alert("agent_escalated", title, lines)))
    agent = Agent(db=db, tools=tools, box=ImapMailbox(env.sender_smtp_user, env.sender_smtp_app_password),
                  llm=GeminiClient(env.gemini_api_key, env.gemini_model, settings.pipeline.gemini.model_copy(update={
                      "timeout_s": settings.pipeline.agent.model_timeout_s,
                      "max_retries": 0})),   # the agent retries itself (classify), so the count is visible
                  cfg=settings.pipeline.agent, allowed_from=allowed)
    from .agent.calendar import DbCalendar
    from .agent.scheduling import Scheduler, postgres_checkpointer
    agent.scheduler = Scheduler(db=db, tools=tools, calendar=DbCalendar(conn, send_invite=tools.send_invite),
                                cfg=settings.pipeline.agent, invitee=lambda: env.test_inbox_address, now=agent.now,
                                checkpointer=postgres_checkpointer(env.database_url))
    cfg = settings.pipeline.agent
    drafts = None
    if cfg.run_draft_jobs and not args.once:
        drafts = _draft_poller(settings, cfg.draft_poll_seconds)
        drafts.start()
    log.info("agent_started", poll_seconds=cfg.poll_seconds, sending_enabled=env.sending_enabled, calendar="backup (db + .ics)",
             drafts=drafts is not None)
    if args.once:
        log.info("agent_poll_done", handled=agent.poll())
        return 0
    run_forever(agent, beat_every=cfg.heartbeat_seconds, poll_every=cfg.poll_seconds)
    return 0


def cmd_evals(args) -> int:
    """Phase 4 eval harness: evals/cases/*.yaml -> docs/eval_report.md. Exit 1 on any Critical failure."""
    from .evals.harness import main
    _local_env()
    return main(offline=args.offline, only=args.only, settings=load_settings())


def cmd_feedback(args) -> int:
    """After a review: the lesson for one record, retrieval for one draft, or any lessons left pending."""
    from .db.store import Store, connect
    from .extract.gemini import GeminiClient
    from .feedback.job import run_lesson, run_pending, run_retrieval

    try:
        settings = load_settings()
        settings.env.require("database_url", "gemini_api_key", "gemini_model")
        llm = GeminiClient(settings.env.gemini_api_key, settings.env.gemini_model, settings.pipeline.gemini)
        store = Store(connect(settings.env.database_url))
        if args.lesson:
            log.info("lesson_status", status=run_lesson(args.lesson, settings, store, llm))
        if args.retrieve:
            run_retrieval(args.retrieve, settings, store, llm, trigger="debug")
        log.info("pending_lessons_done", count=run_pending(settings, store, llm))
        return 0
    except Exception as e:      # no traceback: these logs are public
        log.error("feedback_command_failed", error=type(e).__name__)
        return 1


def cmd_migrate(_args) -> int:
    from .db.store import connect, migrate
    settings = load_settings()
    settings.env.require("database_url")
    applied = migrate(connect(settings.env.database_url), upto=getattr(_args, "upto", None))
    log.info("migrations_applied", applied=applied)
    return 0


def cmd_check(_args) -> int:
    """Config + connectivity check. Costs no page or Hunter credits."""
    settings = load_settings()
    log.info("config_ok", questions=[q.id for q in settings.evidence.questions],
             sources=[s.id for s in settings.sources.sources if s.enabled], shadow=settings.shadow_enabled)
    ok = True
    clients, Dispatcher = _clients(settings, no_shadow=True)
    checks = {
        "betterfetch": lambda: clients["betterfetch"].account().get("creditsBalance"),
        "hunter": lambda: clients["hunter"].remaining()[0] if clients["hunter"] else "not configured",
        "gemini": lambda: clients["llm"].generate_json('Return {"ok": true}', {
            "type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}),
        "database": lambda: __import__("pipeline.db.store", fromlist=["connect"]).connect(
            settings.env.database_url).execute("select 1 as ok").fetchone(),
    }
    for name, fn in checks.items():
        try:
            log.info("check_ok", service=name, result=fn())
        except Exception as e:
            ok = False
            log.error("check_failed", service=name, error=str(e)[:300])
    log.info("alert_channels", channels=Dispatcher(settings.env).channels())
    return 0 if ok else 1


def cmd_allow_domain(args) -> int:
    from .db.store import Store, connect, migrate
    settings = load_settings()
    conn = connect(settings.env.database_url)
    migrate(conn)
    st = Store(conn)
    if args.role == "team":
        org = st.ensure_org(args.org_slug or "internal-team", args.org_name or "Internal team", kind="internal")
    else:
        org = st.ensure_org(args.org_slug or settings.icp.client.org_slug, args.org_name or settings.icp.client.name)
    conn.execute("insert into allowed_domains (domain, org_id, role) values (%s, %s, %s) "
                 "on conflict (domain) do update set org_id = excluded.org_id, role = excluded.role",
                 (args.domain.lower().lstrip("@"), org, args.role))
    # People who already signed in keep a copy of their role: bring them in line.
    entry = args.domain.lower().lstrip("@")
    if "@" in entry:   # one exact address
        match, params = "lower(email) = %s", (entry,)
    else:              # whole domain, except addresses that have their own rule
        match = ("split_part(lower(email), '@', 2) = %s "
                 "and lower(email) not in (select domain from allowed_domains where domain like '%%@%%')")
        params = (entry,)
    synced = conn.execute(f"update users set role = %s, org_id = %s where {match} and (role <> %s or org_id <> %s)",
                          (args.role, org, *params, args.role, org)).rowcount
    log.info("domain_allowed", domain=args.domain, role=args.role, org_id=org, existing_users_updated=synced)
    return 0


def cmd_set_plan(args) -> int:
    from .db.store import connect
    settings = load_settings()
    n = connect(settings.env.database_url).execute(
        "update organizations set plan = %s where slug = %s", (args.plan, args.org_slug)).rowcount
    log.info("plan_set", org=args.org_slug, plan=args.plan, updated=n)
    return 0 if n else 1


def main(argv: list[str] | None = None) -> int:
    load_dotenv(REPO_ROOT / ".env")
    setup()
    ap = argparse.ArgumentParser(prog="python -m pipeline")
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("run", help="run the daily pipeline")
    r.add_argument("--limit", type=int, default=None, help="shortlist size for this run (default: config)")
    r.add_argument("--trigger", default="local", choices=["schedule", "manual", "local"])
    r.add_argument("--no-shadow", action="store_true", help="disable the shadow fetcher for this run")
    d = sub.add_parser("draft", help="research and draft one email for a queued job")
    d.add_argument("--job", required=True)
    f = sub.add_parser("feedback", help="lessons and retrieval after a review (Phase 3)")
    f.add_argument("--lesson", help="feedback record id")
    f.add_argument("--retrieve", help="draft id to run retrieval for")
    ag = sub.add_parser("agent", help="Phase 4 reply agent (long-running worker)")
    ag.add_argument("--once", action="store_true", help="one inbox check, then exit")
    ev = sub.add_parser("evals", help="Phase 4 eval harness (tools faked; writes docs/eval_report.md)")
    ev.add_argument("--offline", action="store_true", help="scripted model instead of Gemini; no judge")
    ev.add_argument("--only", nargs="*", help='areas, e.g. DP6 8')
    m = sub.add_parser("migrate")
    m.add_argument("--upto", help='stop after this migration, e.g. "003" (applies 003 but not 004)')
    sub.add_parser("check")
    a = sub.add_parser("allow-domain")
    a.add_argument("domain")
    a.add_argument("role", choices=["client", "team"])
    a.add_argument("--org-slug")
    a.add_argument("--org-name")
    p = sub.add_parser("set-plan")
    p.add_argument("org_slug")
    p.add_argument("plan", choices=["free", "paid"])
    args = ap.parse_args(argv)
    cmd = args.cmd or "run"
    if cmd == "run" and not hasattr(args, "limit"):
        args = ap.parse_args(["run", *(argv or [])])
    try:
        return {"run": cmd_run, "draft": cmd_draft, "feedback": cmd_feedback, "agent": cmd_agent, "evals": cmd_evals, "migrate": cmd_migrate, "check": cmd_check, "allow-domain": cmd_allow_domain,
                "set-plan": cmd_set_plan}[cmd](args)
    except ConfigError as e:
        log.error("config_error", error=str(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
