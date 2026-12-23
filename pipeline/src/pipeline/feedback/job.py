"""Background steps after a review, run by .github/workflows/feedback.yml (public logs: ids and counts only)."""
from __future__ import annotations

from typing import Any

from ..config import Settings
from ..log import log
from . import lesson as ls
from .retrieve import find_similar_corrections

MAX_ATTEMPTS = 3


def run_lesson(feedback_id: str, settings: Settings, store: Any, llm: Any) -> str:
    """Writes the lesson, embedding and search text for one record. Returns its new lesson_status."""
    cfg = settings.pipeline.feedback
    r = store.feedback_for_lesson(feedback_id)
    if r is None or r["lesson_status"] != "pending":
        return r["lesson_status"] if r else "missing"
    if r["lesson_source"] == "team" and r["lesson"]:     # corrected by our team: keep it, just re-embed
        text = ls.embed_text(r, r["lesson"])
        store.save_lesson(feedback_id, status="done", lesson=r["lesson"], search=text,
                          embedding=llm.embed(text, model=cfg.embedding_model, dims=cfg.embedding_dims))
        return "done"
    try:
        res = llm.generate_traced(ls.build_prompt(r), ls.SCHEMA, system=ls.SYSTEM, temperature=0.2)
    except Exception as e:
        attempts = int((r["lesson_meta"] or {}).get("attempts", 0)) + 1
        status = "failed" if attempts >= MAX_ATTEMPTS else "pending"
        store.save_lesson(feedback_id, status=status, meta={"attempts": attempts, "error": type(e).__name__},
                          flag=f"Gemini call failed {attempts} times" if status == "failed" else None)
        log.warn("lesson_failed", attempts=attempts)
        return status
    d = res["data"]
    labels = list(dict.fromkeys(ls.code_labels(r) + [x for x in d.get("change_labels") or [] if x in ls.LABELS]))
    meta = {"prompt_version": ls.PROMPT_VERSION, "model": llm.model, "raw": res["raw"],
            "tokens_in": res["tokens_in"], "tokens_out": res["tokens_out"]}
    common = {"labels": labels, "gemini_cosmetic": bool(d.get("cosmetic")), "meta": meta}
    # DP5: a small edit that changes no meaning is noise: no lesson, never retrieved.
    small = r["action"] == "edited" and float(r["words_changed_share"]) < cfg.cosmetic_share
    if small and not d.get("meaning_changed", True):
        store.save_lesson(feedback_id, status="none", cosmetic_rule=True, **common)
        log.info("lesson_skipped_cosmetic")
        return "none"
    lesson = " ".join((d.get("lesson") or "").split())
    flag = ls.sanity(lesson, r, cfg.lesson_max_words) or (
        None if d.get("agrees_with_note", True) else "lesson may contradict the reviewer's note")
    if flag:
        store.save_lesson(feedback_id, status="flagged", flag=flag, **common)
        log.warn("lesson_flagged")
        return "flagged"
    vec = llm.embed(ls.embed_text(r, lesson), model=cfg.embedding_model, dims=cfg.embedding_dims)
    store.save_lesson(feedback_id, status="done", lesson=lesson, embedding=vec, search=ls.embed_text(r, lesson),
                      **common)
    log.info("lesson_saved", words=len(lesson.split()))
    return "done"


def run_retrieval(draft_id: str, settings: Settings, store: Any, llm: Any, trigger: str = "debug") -> dict | None:
    q = store.retrieval_query(draft_id)
    if q is None:
        return None
    got = find_similar_corrections(store, llm, settings.pipeline.feedback, q, trigger=trigger)
    log.info("retrieval_logged", candidates=len(got["candidates"]), returned=len(got["results"]))
    return got


def run_pending(settings: Settings, store: Any, llm: Any) -> int:
    """Catches any record whose job never started (e.g. the dispatch failed)."""
    ids = store.pending_lessons()
    for fid in ids:
        run_lesson(fid, settings, store, llm)
    return len(ids)
