"""Stage 2: Qualify. BetterFetch-driven loop per company; shadow logged on the side."""
from __future__ import annotations

from concurrent.futures import wait as futures_wait
from datetime import datetime, timezone

from ..extract.gemini import PageExtractor
from ..fetchers.base import CreditsExhausted
from ..log import context, log
from ..models import FetchResult
from ..qualify import compare
from ..qualify.loop import ExtractionFailed, Qualifier, ShadowRunner, norm_url
from .base import RunContext

MAX_ATTEMPTS = 3  # assessment errors (not credits) before a company is flagged for a human


class Qualify:
    name = "qualify"

    def run(self, ctx: RunContext) -> None:
        s = ctx.settings
        store = ctx.store
        extractor = PageExtractor(ctx.llm, s.pipeline.gemini)
        shadow = None
        if s.shadow_enabled and ctx.shadow_fetcher is not None and ctx.executor is not None:
            shadow = ShadowRunner(ctx.shadow_fetcher, PageExtractor(ctx.llm, s.pipeline.gemini), ctx.executor)
        q = Qualifier(s.evidence, ctx.betterfetch, extractor, ctx.job_boards, shadow)
        qtext = {x.id: x.question for x in s.evidence.questions}

        with context(stage=self.name):
            if ctx.credits_out_at_start:
                self._mark_waiting(ctx, ctx.shortlist, "BetterFetch balance was 0 at run start")
                return

            done_today = store.processed_today(ctx.run_date)
            for i, comp in enumerate(ctx.shortlist):
                cid, domain = str(comp["id"]), comp["domain"]
                if domain in done_today:
                    log.info("skip_already_processed_today", company=domain)
                    continue
                with context(company=domain):
                    log.info("company_start", name=comp["name"], position=i + 1, of=len(ctx.shortlist))
                    carried = store.seeded_facts(cid)
                    try:
                        res = q.run(comp["name"], domain, carried)
                    except CreditsExhausted as e:
                        ctx.credits_out = True
                        ctx.stopped_at = datetime.now(timezone.utc).isoformat()
                        log.error("credits_exhausted_mid_run", balance=e.balance, detail=str(e))
                        self._mark_waiting(ctx, ctx.shortlist[i:], "Page-fetch credits ran out during the run")
                        break
                    except ExtractionFailed as e:
                        self._assessment_error(ctx, comp, f"AI extraction failed: {e}")
                        continue
                    except Exception as e:  # one company's failure never kills the run
                        log.exception("company_failed", error=str(e))
                        self._assessment_error(ctx, comp, f"{type(e).__name__}: {e}")
                        continue

                    v = res.verdict
                    store.save_assessment(ctx.run_id, cid, v, qtext)
                    changed = store.set_status(cid, v.status, rank=v.rank, flags=v.flags, reason=v.reason,
                                               run_id=ctx.run_id)
                    store.record_run_company(ctx.run_id, cid, ctx.run_date, status=v.status, rank=v.rank,
                                             flags=v.flags, reason=v.reason,
                                             pages=len([p for p in v.pages if p.ok and p.credits]),
                                             credits=v.credits_used)
                    store.mark_processed(cid, ctx.run_id)
                    ctx.counts[{"qualified": "qualified", "flagged": "flagged", "dropped": "dropped"}[v.status]] += 1
                    ctx.counts["credits_used"] += v.credits_used
                    log.info("company_done", status=v.status, rank=v.rank, flags=v.flags, reason=v.reason,
                             credits=v.credits_used, status_written=changed)
                    if shadow:
                        carried_all = [f for o in v.questions.values() for f in o.facts
                                       if f.provenance in ("api", "discovery")]
                        ctx.shadow_pending.append((cid, res, carried_all))
                        self.flush_shadow(ctx, wait=0)
            store.update_run(ctx.run_id, credits_used=ctx.counts["credits_used"])

    # ── helpers ────────────────────────────────────────────────────────────
    def _mark_waiting(self, ctx: RunContext, comps: list[dict], why: str) -> None:
        for comp in comps:
            cid = str(comp["id"])
            ctx.store.set_status(cid, "waiting_for_credits", rank=None, flags=[], reason=why, run_id=ctx.run_id)
            ctx.store.record_run_company(ctx.run_id, cid, ctx.run_date, status="waiting_for_credits", rank=None,
                                         flags=[], reason=why, pages=0, credits=0)
            ctx.counts["waiting"] += 1

    def _assessment_error(self, ctx: RunContext, comp: dict, msg: str) -> None:
        cid = str(comp["id"])
        ctx.counts["errors"] += 1
        ctx.error(self.name, msg, company=comp["domain"])
        ctx.store.mark_processed(cid, ctx.run_id, error=msg)
        attempts = int(comp.get("attempts") or 0) + 1
        if attempts >= MAX_ATTEMPTS:
            reason = f"Couldn't assess automatically after {attempts} attempts ({msg}); needs manual review"
            ctx.store.set_status(cid, "flagged", rank=3, flags=[reason], reason=reason, run_id=ctx.run_id)
            ctx.store.record_run_company(ctx.run_id, cid, ctx.run_date, status="flagged", rank=3, flags=[reason],
                                         reason=reason, pages=0, credits=0, error=msg)
            ctx.counts["flagged"] += 1
        else:
            # Stays queued: retried first on the next run.
            ctx.store.record_run_company(ctx.run_id, cid, ctx.run_date, status="queued", rank=None, flags=[],
                                         reason="Will retry next run", pages=0, credits=0, error=msg)

    @staticmethod
    def flush_shadow(ctx: RunContext, wait: float) -> None:
        """Write comparison rows for shadow work that has finished. Never raises."""
        s = ctx.settings
        still: list = []
        if wait:
            futs = [t.future for _, res, _ in ctx.shadow_pending for t in res.shadow_tasks]
            futures_wait(futs, timeout=wait)
        for cid, res, carried in ctx.shadow_pending:
            try:
                done, pending = compare.collect(res.shadow_tasks, timeout=0)
                if pending:
                    still.append((cid, res, carried))
                    continue
                by_url = {norm_url(t.url): sp for t, sp in done}
                primary_by_url = {norm_url(p.url): p for p in res.pages}
                for t, sp in done:
                    p = primary_by_url.get(norm_url(t.url))
                    if p is not None:
                        row = compare.build_row(s.evidence, p, sp)
                    else:
                        att = next((a for a in res.verdict.pages if norm_url(a.url) == norm_url(t.url)), None)
                        fr = FetchResult(url=t.url, ok=False, error=att.error if att else "not fetched",
                                         status=att.status if att else None)
                        row = compare.build_row_primary_failed(s.evidence, t.url, t.label, fr, sp, t.questions)
                    bf_path = ours_path = None
                    if ctx.raw_store:
                        bf_path = ctx.raw_store.put(ctx.run_id, cid, row.url, "betterfetch", row.primary_text)
                        ours_path = ctx.raw_store.put(ctx.run_id, cid, row.url, "ours", row.shadow_text)
                    ctx.store.save_comparison(ctx.run_id, cid, row, bf_path, ours_path)
                v = res.verdict
                bf_status = v.status if v.rank is None else f"{v.status}:{v.rank}"
                ours = compare.shadow_status(s.evidence, list(by_url.values()), v.pages, carried)
                ctx.store.save_company_comparison(ctx.run_id, cid, bf_status, ours)
            except Exception as e:
                log.warn("shadow_compare_failed", company_id=cid, error=str(e)[:300])
        ctx.shadow_pending = still
