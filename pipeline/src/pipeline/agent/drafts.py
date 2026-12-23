"""Draft jobs on the worker (D104): seconds instead of a GitHub Actions runner start-up.

The dashboard queues a job; this thread picks it up within `poll_s`. The claim in
Store.claim_draft_job is atomic, so if GitHub Actions also starts (the dashboard's fallback when the
job is still queued after 30 s), only one of them runs it. Own database connection and own thread:
a 20-second draft never delays a reply.
"""
from __future__ import annotations

import threading
from typing import Any, Callable

from ..log import log


class DraftPoller(threading.Thread):
    def __init__(self, store: Any, run_job: Callable[[str], bool], poll_s: float = 2.0):
        super().__init__(name="drafts", daemon=True)
        self.store, self.run_job, self.poll_s = store, run_job, poll_s
        self.stop = threading.Event()

    def queued(self) -> list[str]:
        rows = self.store.c.execute(
            "select id from draft_jobs where state = 'queued' order by created_at limit 5").fetchall()
        return [str(r["id"]) for r in rows]

    def once(self) -> int:
        n = 0
        for job_id in self.queued():
            try:
                if self.run_job(job_id):
                    n += 1
            except Exception as e:      # one bad job never stops the poller; the job's own heartbeat goes stale
                log.warn("worker_draft_failed", job_id=job_id, error=type(e).__name__)
        return n

    def run(self) -> None:
        log.info("draft_poller_started", poll_seconds=self.poll_s)
        while not self.stop.is_set():
            try:
                self.once()
            except Exception as e:
                log.warn("draft_poll_failed", error=type(e).__name__)
            self.stop.wait(self.poll_s)
