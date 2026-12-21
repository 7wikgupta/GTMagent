"""Stage 4: Store + output. Rows are written as each company finishes (so a crash
loses nothing); this stage drains shadow work, prunes raw texts and closes the run."""
from __future__ import annotations

from ..log import context, log
from ..drafting.job import cleanup
from .base import RunContext
from .qualify import Qualify


class StoreOutput:
    name = "store"

    def run(self, ctx: RunContext) -> None:
        s = ctx.settings
        with context(stage=self.name):
            if ctx.shadow_pending:
                Qualify.flush_shadow(ctx, wait=s.pipeline.shadow.drain_timeout_s)
                if ctx.shadow_pending:
                    log.warn("shadow_abandoned", companies=len(ctx.shadow_pending))
            if ctx.raw_store:
                try:
                    old = ctx.store.raw_paths_older_than(s.pipeline.raw_texts.retention_days)
                    paths = [p for r in old for p in (r["bf_raw_path"], r["ours_raw_path"]) if p]
                    if paths:
                        ctx.raw_store.delete(paths)
                        ctx.store.clear_raw_paths([str(r["id"]) for r in old])
                        log.info("raw_texts_pruned", objects=len(paths))
                except Exception as e:
                    log.warn("raw_prune_failed", error=str(e)[:200])
            cleanup(ctx.store, ctx.research_raw_store, s.pipeline.research.retention_days)
