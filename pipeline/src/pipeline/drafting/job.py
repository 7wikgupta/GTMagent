"""One "Draft email" click, start to finish: research, choose the angle, write, check, save.

Runs in GitHub Actions, whose logs are public here: log only ids, counts and timings.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any, Callable

import httpx

from ..config import Settings
from ..log import context, log
from ..research.collect import Collected, Subject, collect
from ..research.facts import extract_facts, funding_facts, url_works
from ..research.last30days import pinned_commit
from . import checks as ck
from .angle import Decision, decide, evidence_sources, research_sources
from ..feedback.job import run_retrieval
from .generate import PROMPT_VERSION, SCHEMA, SYSTEM, VERIFY_SCHEMA, VERIFY_SYSTEM, build_prompt
from .pitch import Pitch

ATTEMPTS = 2     # the first try plus one retry


class DraftError(Exception):
    """Stops the job. `public` is shown to clients; `detail` only to the team."""

    def __init__(self, public: str, detail: str | None = None):
        super().__init__(public)
        self.public, self.detail = public, detail or public


def cleanup(store: Any, raw_store: Any, days: int) -> None:
    """D43 and spec 4f: raw research and unused facts about people go after 30 days."""
    try:
        old = store.old_research_raw(days)
        if old and raw_store:
            raw_store.delete([r["raw_path"] for r in old])
            store.clear_research_raw([str(r["id"]) for r in old])
        n = store.delete_old_person_facts(days)
        log.info("research_pruned", raw_files=len(old) if raw_store else 0, facts=n)
    except Exception as e:
        log.warn("research_prune_failed", error=type(e).__name__)


def _research(job: dict, settings: Settings, store: Any, llm: Any, pitch: Pitch, raw_store: Any,
              progress: Callable[..., None], collector: Callable[..., Collected], works: Callable[[str], bool]) -> dict:
    cfg = settings.pipeline.research
    prev = store.reusable_research(str(job["contact_id"]), cfg.reuse_days)
    if prev:
        return {"run_id": str(prev["id"]), "reused": True, "status": prev["research_status"]}
    subject = Subject(job["company_name"], job["domain"], job["first_name"] or "", job["last_name"] or "",
                      job["position"] or "", store.buyer(str(job["company_id"])) or "")
    run_id = store.start_research(str(job["company_id"]), str(job["contact_id"]), pinned_commit())
    status, sources, raw_path, meta = "failed", [], None, {}
    today = datetime.now(timezone.utc).date()
    facts = funding_facts(store.funding_events(str(job["company_id"])), cfg, today)
    try:
        got = collector(subject, cfg, brave_key=settings.env.brave_api_key,
                        brave_used=store.source_calls_this_month("web"),
                        on_source=lambda rows: progress(sources=rows))
        sources, status = got.sources, got.status
        store.record_source_usage([r["source"] for r in sources if r["state"] != "skipped"])
        if raw_store and got.raw:
            path = f"{run_id}.json.gz"
            raw_path = path if raw_store.put_object(path, json.dumps(got.raw, default=str)) else None
        found, meta = extract_facts(got.items, subject, cfg, pitch.signals, llm, today=today, works=works)
        known = {f.source_url for f in facts}
        facts += [f for f in found if not f.source_url or f.source_url not in known]
    except Exception as e:                       # research never blocks drafting
        log.warn("research_failed", error=type(e).__name__)
        status = "partial" if sources else "failed"
    store.finish_research(run_id, status, sources, raw_path, facts, str(job["company_id"]))
    log.info("research_done", status=status, kept=sum(f.kept for f in facts), dropped=sum(not f.kept for f in facts))
    return {"run_id": run_id, "reused": False, "status": status, "extraction": meta}


def _write(job: dict, pitch: Pitch, d: Decision, settings: Settings, llm: Any,
           attempts: list[dict], redraft: dict | None = None) -> ck.Email:
    cfg = settings.pipeline.drafting
    first = (job["first_name"] or "").strip()
    problems: list[str] = []
    for n in range(1, ATTEMPTS + 1):
        prompt = build_prompt(pitch, d, first_name=first, position=job["position"], company=job["company_name"],
                              max_words=cfg.max_words, max_company_facts=cfg.max_company_facts, problems=problems,
                              redraft=redraft)
        rec: dict[str, Any] = {"attempt": n, "system": SYSTEM, "prompt": prompt, "raw": None, "tokens_in": 0,
                               "tokens_out": 0, "checks": []}
        attempts.append(rec)
        try:
            res = llm.generate_traced(prompt, SCHEMA, system=SYSTEM, temperature=cfg.temperature)
            rec |= {k: res[k] for k in ("raw", "tokens_in", "tokens_out", "seconds")}
            email = ck.assemble(res["data"], pitch, d, first)
            rec["checks"] = ck.run_checks(email, pitch, d, cfg, first)
            if all(c["ok"] for c in rec["checks"]):
                v = llm.generate_traced(ck.verify_prompt(email), VERIFY_SCHEMA, system=VERIFY_SYSTEM, temperature=0)
                rec["tokens_in"] += v["tokens_in"]
                rec["tokens_out"] += v["tokens_out"]
                rec["verify_raw"] = v["raw"]
                rec["checks"].append(ck.verify_result(email, v["data"]))
            problems = [f"{c['label']}: {c['problem']}" for c in rec["checks"] if not c["ok"]]
        except Exception as e:
            problems = [f"Gemini call failed ({type(e).__name__})"]
        rec["problems"] = problems
        log.info("draft_attempt", attempt=n, ok=not problems,
                 failed_checks=[c["id"] for c in rec["checks"] if not c["ok"]])
        if not problems:
            return email
    raise DraftError("The draft didn't pass our checks twice, so it wasn't saved.", "; ".join(problems))


def run_draft_job(job_id: str, settings: Settings, store: Any, llm: Any, pitch: Pitch, blockers: list[str], *,
                  raw_store: Any = None, collector: Callable[..., Collected] = collect,
                  works: Callable[[str], bool] | None = None) -> bool:
    with context(job=job_id):
        job = store.claim_draft_job(job_id)
        if job is None:
            log.warn("draft_job_not_claimed", reason="missing, or already started")
            return False
        t0 = time.monotonic()
        state: dict[str, Any] = {}
        research: dict[str, Any] = {"run_id": None, "status": "failed", "reused": False}
        decision: Decision | None = None
        redraft: dict | None = None
        version = PROMPT_VERSION
        attempts: list[dict] = []
        timings: dict[str, float] = {}

        def progress(step: str | None = None, **kw: Any) -> None:
            state.update(kw)
            store.update_draft_job(job_id, step, state)

        def trace(draft_id: str | None = None) -> dict[str, Any]:
            timings["total_s"] = round(time.monotonic() - t0, 1)
            gen = {"prompt_version": version, "model": llm.model, "redraft_of": str(job["replaces_draft_id"]) if job.get("replaces_draft_id") else None,
                   "settings": {"temperature": settings.pipeline.drafting.temperature}, "attempts": attempts}
            return {"decision": decision.trace() if decision else {}, "research": research, "generation": gen,
                    "timings": timings}

        try:
            if blockers:
                raise DraftError("Our team is finishing setup for drafting.", f"pitch file: {', '.join(blockers)}")
            if job["company_status"] != "qualified" or job["has_draft"] or not (job["first_name"] or "").strip():
                raise DraftError("This contact can't be drafted for right now.",
                                 "company not qualified, a draft already exists, or the contact has no first name")
            if job.get("replaces_draft_id"):
                redraft = store.rejected_draft(str(job["replaces_draft_id"]))
                if redraft is None or job["drafts_so_far"] >= 2:
                    raise DraftError("This contact can't be drafted for again.",
                                     "the replaced draft isn't rejected, or the contact has 2 drafts already")
                version = f"{PROMPT_VERSION}+redraft"
            cleanup(store, raw_store, settings.pipeline.research.retention_days)
            http = httpx.Client(timeout=10)
            research = _research(job, settings, store, llm, pitch, raw_store, progress, collector,
                                 works or (lambda u: url_works(u, http)))
            timings["research_s"] = round(time.monotonic() - t0, 1)
            company = str(job["company_id"])
            ev = evidence_sources(store.latest_evidence_facts(company))
            rf = research_sources(store.usable_research_facts(research["run_id"], settings.pipeline.research.days))
            stage = job["funding_stage"] or next((e.value for e in ev if e.field_name == "funding_stage"), None)
            decision = decide(pitch, ev, rf, stage=stage, tier=job["matched_tier"], position=job["position"],
                              max_facts=settings.pipeline.drafting.max_facts_in_prompt)
            if not decision.facts:
                raise DraftError("There isn't enough verified information about this company to write an email.")
            progress("drafting", research_status=research["status"], facts_kept=len(rf), angle=decision.angle,
                     why=decision.why)
            email = _write(job, pitch, decision, settings, llm, attempts, redraft)
            timings["drafting_s"] = round(time.monotonic() - t0 - timings["research_s"], 1)
            kind, hook = ck.personalisation(email)
            proof = next((x["id"] for s in email.sentences for x in s.sources if x["type"] == "proof_point"), None)
            draft_id = store.save_draft(job, email, trace(), kind=kind, hook=hook, signal_id=decision.signal_id,
                             angle=decision.angle, stage=decision.stage, contact_level=decision.contact_level,
                             proof_point_id=proof, research_run_id=research["run_id"],
                             prompt_version=version, model=llm.model)
            log.info("draft_saved", words=email.words, personalisation=kind, attempts=len(attempts), **timings)
            try:     # D75: log what retrieval would return; the prompt doesn't use it yet
                if getattr(store, "phase3", True):     # needs migration 003
                    run_retrieval(draft_id, settings, store, llm, trigger="draft_job")
            except Exception as e:
                log.warn("retrieval_log_failed", error=type(e).__name__)
            return True
        except DraftError as e:
            store.fail_draft_job(job_id, e.public, e.detail, trace())
            log.warn("draft_failed", attempts=len(attempts))
        except Exception as e:
            store.fail_draft_job(job_id, "Something went wrong while drafting.", f"{type(e).__name__}: {e}"[:500],
                                 trace())
            log.error("draft_crashed", error=type(e).__name__)
        return False
