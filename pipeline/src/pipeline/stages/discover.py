"""Stage 1: Discover. News → candidates → Stage 1 rubric → dedupe → domains → shortlist."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..discovery.domain_resolver import DomainResolver
from ..discovery.extract_news import dedupe_in_run, extract_candidates, stage1_filter
from ..log import context, log
from ..sources.adapters import build_sources, collect_items
from .base import RunContext


class Discover:
    name = "discover"

    def run(self, ctx: RunContext) -> None:
        s = ctx.settings
        store = ctx.store
        with context(stage=self.name):
            queue = store.queue()
            done_today = store.processed_today(ctx.run_date)
            queue = [c for c in queue if c["domain"] not in done_today]
            log.info("queue_loaded", waiting=len(queue))

            # When credits are 0 discovery still runs and new companies are queued.
            slots = ctx.limit if ctx.credits_out_at_start else max(0, ctx.limit - len(queue))

            new_rows: list[dict] = []
            if slots > 0:
                new_rows = self._discover(ctx, slots, done_today | {c["domain"] for c in queue})
            ctx.shortlist = (queue[: ctx.limit] if not ctx.credits_out_at_start else queue) + new_rows
            log.info("shortlist_ready", from_queue=min(len(queue), ctx.limit), new=len(new_rows),
                     total=len(ctx.shortlist))

    def _discover(self, ctx: RunContext, need: int, exclude: set[str]) -> list[dict]:
        s = ctx.settings
        store = ctx.store
        sources = build_sources(s.sources, ctx.discovery_http.client, s.pipeline.discovery_http.user_agent)
        items, errs = collect_items(sources, s.sources)
        ctx.errors.extend(errs)
        items = [it for it in items if not store.known_article(it.url)]
        log.info("news_items", count=len(items))
        if not items:
            return []

        cands = extract_candidates(items, ctx.llm, s.pipeline.gemini)
        kept, rejected = stage1_filter(cands, s.icp)
        for c, why in rejected:
            log.info("stage1_rejected", company=c.name, reason=why)
        kept = dedupe_in_run(kept)
        ctx.found = len(kept)
        kept.sort(key=lambda c: (c.funding_stage == "unknown",
                                 -(c.item.published_at.timestamp() if c.item.published_at else 0)))

        resolver = DomainResolver(ctx.llm, ctx.discovery_http)
        max_attempts = int(need * s.pipeline.domain_candidates_multiplier) + 1
        rediscover_cutoff = datetime.now(timezone.utc) - timedelta(days=s.pipeline.rediscover_after_days)
        out: list[dict] = []
        seen: set[str] = set(exclude)
        for c in kept[:max_attempts]:
            if len(out) >= need:
                break
            with context(company=c.name):
                try:
                    r = resolver.resolve(c)
                except Exception as e:  # one candidate never kills discovery
                    log.warn("domain_resolve_error", error=str(e))
                    continue
                if not r or not r.domain or r.domain in seen:
                    continue
                existing = store.company_by_domain(r.domain)
                if existing and not self._eligible_again(existing, c, store, rediscover_cutoff):
                    log.info("dedupe_known_company", domain=r.domain)
                    seen.add(r.domain)
                    continue
                seen.add(r.domain)
                cid = store.add_company(org_id=ctx.org_id, name=c.name, domain=r.domain, stage=c.funding_stage,
                                        amount=c.amount, source_url=c.item.url, domain_method=r.domain_method)
                store.add_funding_event(cid, round_=c.funding_stage, amount=c.amount, url=c.item.url,
                                        title=c.item.title, published_at=c.item.published_at,
                                        source=c.item.publisher or c.item.source_id, quote=c.stage_quote)
                log.info("shortlisted", domain=r.domain, stage=c.funding_stage, method=r.domain_method,
                         verify=r.verify_note)
                out.append(store.company_by_domain(r.domain))
        return out

    @staticmethod
    def _eligible_again(existing: dict, c, store, cutoff: datetime) -> bool:
        """D31: re-eligible after N days, and only on a new funding event."""
        last = existing.get("last_processed_at") or existing.get("first_seen_at")
        if last and last > cutoff:
            return False
        ev = store.last_event(str(existing["id"]))
        if ev is None:
            return True
        new_round = c.funding_stage != "unknown" and c.funding_stage != (ev.get("round") or "unknown")
        newer = bool(c.item.published_at and ev.get("published_at") and c.item.published_at > ev["published_at"])
        return new_round or newer
