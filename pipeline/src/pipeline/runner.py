"""Composes the stages and owns the run lifecycle.

Exit codes: 0 completed · 2 stopped_no_credits (GitHub emails the repo owner) · 1 failed.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .alerts.dispatcher import Alert
from .config import Settings
from .log import context, log
from .stages.base import RunContext, Stage
from .stages.discover import Discover
from .stages.enrich_contacts import EnrichContacts
from .stages.qualify import Qualify
from .stages.store_output import StoreOutput

EXIT_OK, EXIT_FAILED, EXIT_NO_CREDITS = 0, 1, 2
RUN_TZ = ZoneInfo("Asia/Kolkata")  # D4: the run is scheduled for 8 AM IST

DEFAULT_STAGES: list[Stage] = [Discover(), Qualify(), EnrichContacts(), StoreOutput()]
# Phase 2: DEFAULT_STAGES.append(DraftOutreach())


def run_pipeline(settings: Settings, store, *, betterfetch, llm, hunter=None, shadow_fetcher=None, free_fetcher=None,
                 discovery_http=None, job_boards=None, raw_store=None, research_raw_store=None, alerts=None, trigger: str = "schedule",
                 limit: int | None = None, stages: list[Stage] | None = None,
                 github_run_url: str | None = None) -> int:
    run_date = datetime.now(RUN_TZ).date()
    store.fail_stale_runs()
    run_id = store.create_run(run_date, trigger, github_run_url)
    org_id = store.ensure_org(settings.icp.client.org_slug, settings.icp.client.name)
    executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="shadow") if shadow_fetcher else None
    ctx = RunContext(settings=settings, store=store, run_id=run_id, run_date=run_date, trigger=trigger,
                     limit=limit or settings.pipeline.shortlist_size, betterfetch=betterfetch, hunter=hunter,
                     llm=llm, shadow_fetcher=shadow_fetcher, free_fetcher=free_fetcher, discovery_http=discovery_http, job_boards=job_boards,
                     raw_store=raw_store, research_raw_store=research_raw_store, alerts=alerts, executor=executor, org_id=org_id)
    code = EXIT_OK
    with context(run_id=run_id):
        log.info("run_start", trigger=trigger, run_date=str(run_date), shortlist_size=ctx.limit,
                 shadow=settings.shadow_enabled and shadow_fetcher is not None, free_first=free_fetcher is not None)
        try:
            _prechecks(ctx)
            for st in stages or DEFAULT_STAGES:
                with context(stage=st.name):
                    st.run(ctx)
                store.update_run(run_id)  # heartbeat
            status = "stopped_no_credits" if (ctx.credits_out or ctx.credits_out_at_start) else "completed"
            code = EXIT_NO_CREDITS if status == "stopped_no_credits" else EXIT_OK
        except Exception as e:
            log.exception("run_failed", error=str(e))
            ctx.error("run", f"{type(e).__name__}: {e}")
            status = "failed"
            code = EXIT_FAILED
        finally:
            if executor:
                executor.shutdown(wait=False, cancel_futures=True)
        _finish(ctx, status)
    return code


def _prechecks(ctx: RunContext) -> None:
    s = ctx.settings
    bf = s.pipeline.betterfetch
    acct = ctx.betterfetch.account()
    bal = int(acct.get("creditsBalance", 0))
    ctx.credits_before = bal
    ctx.store.record_credit_check("betterfetch", bal, {k: acct.get(k) for k in
                                                      ("planId", "monthlyCredits", "creditsResetAt", "maxConcurrency")})
    ctx.store.update_run(ctx.run_id, credits_before=bal)
    need = ctx.limit * bf.estimated_pages_per_company
    log.info("betterfetch_balance", balance=bal, estimated_need=need, plan=acct.get("planId"),
             resets_at=acct.get("creditsResetAt"))
    if bal <= 0:
        ctx.credits_out_at_start = True
        ctx.stopped_at = datetime.now(timezone.utc).isoformat()
        log.error("betterfetch_balance_zero_no_scraping")
    elif bal < need:
        log.warn("betterfetch_balance_below_estimated_need", balance=bal, estimated_need=need)
    if 0 < bal < bf.low_balance_threshold and ctx.alerts:
        days = _days_left(bal, ctx.limit, bf.estimated_pages_per_company)
        ctx.alerts.send(Alert("credits_low", "Page-fetch credits are low",
                              [f"BetterFetch balance: {bal} page credits (about {days} days of runs).",
                               f"Resets at: {acct.get('creditsResetAt')}",
                               "Top up: https://betterfetch.co/pricing"]))
    if ctx.hunter:
        try:
            rem, detail = ctx.hunter.remaining()
            ctx.hunter_before = rem
            ctx.store.record_credit_check("hunter", rem, detail)
            ctx.store.update_run(ctx.run_id, hunter_remaining_before=rem)
            log.info("hunter_quota", remaining=rem, plan=detail.get("plan"), reset_date=detail.get("reset_date"))
        except Exception as e:
            log.warn("hunter_account_check_failed", error=str(e))
            ctx.error("prechecks", f"Hunter account check failed: {e}")


def _days_left(balance: int, shortlist: int, pages_per_company: int) -> int:
    per_day = max(1, shortlist * pages_per_company)
    return balance // per_day


def _finish(ctx: RunContext, status: str) -> None:
    store = ctx.store
    credits_after = None
    try:
        credits_after = ctx.betterfetch.balance() if ctx.betterfetch else None
        if credits_after is not None:
            store.record_credit_check("betterfetch", credits_after, {})
    except Exception as e:
        log.warn("betterfetch_balance_check_failed", error=str(e))
    try:
        waiting = store.count_status("waiting_for_credits")
    except Exception:
        waiting = ctx.counts["waiting"]
    summary = {
        "found": ctx.found, "shortlisted": len(ctx.shortlist), **ctx.counts,
        "waiting_total": waiting,
        "credits_before": ctx.credits_before, "credits_after": credits_after,
        "hunter_before": ctx.hunter_before, "hunter_after": ctx.hunter_after, "hunter_used": ctx.hunter_used,
        "contact_pending": ctx.contact_pending, "errors": len(ctx.errors),
    }
    try:
        store.update_run(
            ctx.run_id, status=status, finished_at=datetime.now(timezone.utc),
            stopped_at=ctx.stopped_at, credits_after=credits_after, credits_used=ctx.counts["credits_used"],
            hunter_remaining_after=ctx.hunter_after if ctx.hunter_after is not None else ctx.hunter_before,
            hunter_used=ctx.hunter_used, found=ctx.found, shortlisted=len(ctx.shortlist),
            qualified=ctx.counts["qualified"], flagged=ctx.counts["flagged"], dropped=ctx.counts["dropped"],
            waiting=waiting, contact_pending=ctx.contact_pending, errors=ctx.errors, summary=summary)
    except Exception as e:
        log.exception("run_update_failed", error=str(e))
    log.info("run_summary", status=status, **summary)

    if not ctx.alerts:
        return
    if status == "stopped_no_credits":
        ctx.alerts.send(Alert("credits_out", "Scraping stopped: page-fetch credits ran out", [
            f"Stopped at: {ctx.stopped_at}",
            f"Companies waiting: {waiting} (processed first on the next run once credits are available)",
            f"BetterFetch balance: {credits_after}",
            "Top up: https://betterfetch.co/pricing",
        ]))
    elif status == "failed":
        ctx.alerts.send(Alert("run_failed", "Pipeline run failed", [
            f"Run {ctx.run_id} ({ctx.trigger}) failed.",
            *[f"- [{e.get('stage')}] {e.get('error')}" for e in ctx.errors[-5:]],
        ]))
