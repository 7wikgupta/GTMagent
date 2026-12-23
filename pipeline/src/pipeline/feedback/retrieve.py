"""Hybrid retrieval of past corrections (D59): meaning (embeddings) + exact words (full text), merged with RRF.

Built and logged now; drafting doesn't use the results until Apply (D75).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..config import FeedbackCfg


@dataclass
class Query:
    draft_id: str
    contact_level: str
    stage: str
    angle: str
    text: str          # the new company's description + the new raw draft


def fuse(semantic: list[str], textual: list[str], rows: dict[str, dict], q: Query, cfg: FeedbackCfg,
         k: int) -> tuple[list[dict], list[dict]]:
    """Returns (every candidate with its ranks and scores, the final top k).

    Fused score = sum of 1 / (rrf_k + rank) over both lists, plus boosts for the same angle and stage.
    Anything under the minimum similarity is dropped. Client-role lessons come first, then team ones (D65).
    """
    first = 1 / (cfg.rrf_k + 1)
    out = []
    for fid, r in rows.items():
        sr = semantic.index(fid) + 1 if fid in semantic else None
        tr = textual.index(fid) + 1 if fid in textual else None
        score = sum(1 / (cfg.rrf_k + x) for x in (sr, tr) if x)
        boosts = []
        if r["angle"] == q.angle:
            score += cfg.angle_boost * first
            boosts.append("angle")
        if r["stage"] == q.stage:
            score += cfg.stage_boost * first
            boosts.append("stage")
        sim = float(r["similarity"])
        out.append({"feedback_id": fid, "semantic_rank": sr, "text_rank": tr, "similarity": round(sim, 4),
                    "text_score": round(float(r.get("text_score") or 0), 4), "boosts": boosts,
                    "fused": round(score, 6), "reviewer_role": r["reviewer_role"], "angle": r["angle"],
                    "stage": r["stage"], "lesson": r["lesson"],
                    "dropped": "below minimum similarity" if sim < cfg.min_similarity else None})
    out.sort(key=lambda c: -c["fused"])
    kept = [c for c in out if not c["dropped"]]
    top = sorted(kept, key=lambda c: (c["reviewer_role"] != "client", -c["fused"]))[:k]
    return out, top


def find_similar_corrections(store: Any, llm: Any, cfg: FeedbackCfg, q: Query, *, k: int | None = None,
                             trigger: str = "debug") -> dict:
    """Up to k past lessons for a new draft, logged in retrieval_logs. Returns the log row."""
    k = k or cfg.k
    vec = llm.embed(q.text, model=cfg.embedding_model, dims=cfg.embedding_dims)
    semantic, textual, rows = store.retrieval_candidates(q, vec, cfg)
    candidates, top = fuse(semantic, textual, rows, q, cfg, k)
    params = {"k": k, "window_days": cfg.window_days, "min_similarity": cfg.min_similarity, "rrf_k": cfg.rrf_k,
              "candidates": cfg.candidates, "angle_boost": cfg.angle_boost, "stage_boost": cfg.stage_boost,
              "contact_level": q.contact_level, "stage": q.stage, "angle": q.angle,
              "embedding_model": cfg.embedding_model}
    log_id = store.log_retrieval(q.draft_id, trigger, q.text, params, candidates, top)
    return {"id": log_id, "results": top, "candidates": candidates}
