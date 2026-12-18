"""Fetcher comparison rows (fetch_comparisons) and the hypothetical shadow status.

Comparison is for internal evaluation only; nothing here feeds production.
"""
from __future__ import annotations

from concurrent.futures import wait
from dataclasses import dataclass
from typing import Any

from ..config import EvidenceMap
from ..models import Fact, FetchResult, PageAttempt
from ..rules import engine
from .loop import PrimaryPage, ShadowPage, ShadowTask, norm_url


@dataclass
class ComparisonRow:
    url: str
    label: str
    primary: dict[str, Any]
    shadow: dict[str, Any]
    questions: dict[str, Any]
    disagreement: bool
    primary_text: str
    shadow_text: str


def _fetch_summary(r: FetchResult | None, error: str | None = None) -> dict[str, Any]:
    if r is None:
        return {"ok": False, "status": None, "error": error or "no result", "ms": None, "chars": 0,
                "footer_present": False, "links": 0, "credits": 0}
    return {"ok": r.ok, "status": r.status, "error": r.error if not r.ok else error, "ms": r.ms,
            "chars": r.chars, "footer_present": r.footer_present, "links": len(r.links), "credits": r.credits}


def _canon(v: Any) -> Any:
    if isinstance(v, list):
        return sorted(str(x).strip().lower() for x in v)
    if isinstance(v, str):
        return v.strip().lower()
    return v


def _per_question(emap: EvidenceMap, qids: list[str], facts: list[Fact]) -> dict[str, Any]:
    out = {}
    for qid in qids:
        q = emap.question(qid)
        qf = [f for f in facts if f.question_id == qid]
        values = engine.aggregate(q, qf)
        out[qid] = {
            "answer": values,
            "quotes": {f.field: f.quote for f in qf},
            "rule": engine.assess(q, qf),
        }
    return out


def build_row(emap: EvidenceMap, p: PrimaryPage, s: ShadowPage) -> ComparisonRow:
    qids = p.questions
    pq = _per_question(emap, qids, p.facts) if p.result.ok else {
        qid: {"answer": {}, "quotes": {}, "rule": "not_answered"} for qid in qids}
    sq = _per_question(emap, qids, s.facts) if s.result and s.result.ok else {
        qid: {"answer": {}, "quotes": {}, "rule": "not_answered"} for qid in qids}
    questions: dict[str, Any] = {}
    disagree = False
    for qid in qids:
        a, b = pq[qid], sq[qid]
        agree = a["rule"] == b["rule"] and {k: _canon(v) for k, v in a["answer"].items()} == {
            k: _canon(v) for k, v in b["answer"].items()}
        disagree |= not agree
        questions[qid] = {"betterfetch": a, "ours": b, "agree": agree}
    return ComparisonRow(
        url=p.url, label=p.label, primary=_fetch_summary(p.result), shadow=_fetch_summary(s.result, s.error),
        questions=questions, disagreement=disagree,
        primary_text=_raw(p.result), shadow_text=_raw(s.result),
    )


def build_row_primary_failed(emap: EvidenceMap, url: str, label: str, primary: FetchResult | None,
                             s: ShadowPage, qids: list[str]) -> ComparisonRow:
    """Primary failed on this URL (no PrimaryPage), shadow may have succeeded."""
    sq = _per_question(emap, qids, s.facts) if s.result and s.result.ok else {}
    questions = {qid: {"betterfetch": {"answer": {}, "quotes": {}, "rule": "not_answered"},
                       "ours": sq.get(qid, {"answer": {}, "quotes": {}, "rule": "not_answered"}),
                       "agree": sq.get(qid, {}).get("rule", "not_answered") == "not_answered"} for qid in qids}
    return ComparisonRow(url, label, _fetch_summary(primary), _fetch_summary(s.result, s.error), questions,
                         any(not v["agree"] for v in questions.values()) or bool(s.result and s.result.ok),
                         _raw(primary), _raw(s.result))


def _raw(r: FetchResult | None) -> str:
    if not r or not r.ok:
        return ""
    return r.text + ("\n\n=== FOOTER ===\n" + r.footer if r.footer else "")


def shadow_status(emap: EvidenceMap, shadow_pages: list[ShadowPage], primary_attempts: list[PageAttempt],
                  carried: list[Fact]) -> str:
    """The status the shadow's answers WOULD give on the same pages (hypothetical).

    `carried` = facts that don't come from a fetched page (news article, job-board
    API); they are the same for both fetchers.
    """
    facts: dict[str, list[Fact]] = {q.id: [f for f in carried if f.question_id == q.id]
                                    for q in emap.questions}
    by_url = {norm_url(s.url): s for s in shadow_pages}
    q_pages: dict[str, list[PageAttempt]] = {q.id: [] for q in emap.questions}
    footers: dict[str, bool] = {}
    for att in primary_attempts:
        s = by_url.get(norm_url(att.url))
        if s is None:
            # Not a page fetch (job-board API): same for both fetchers.
            for qid in att.for_questions:
                q_pages[qid].append(att)
            continue
        ok = bool(s.result and s.result.ok)
        satt = PageAttempt(att.url, att.path_label, att.for_questions, ok,
                           None if ok else (s.result.error if s.result else "error"))
        for qid in att.for_questions:
            q_pages[qid].append(satt)
        if ok:
            footers[att.url] = s.result.footer_present
            for f in s.facts:
                facts.setdefault(f.question_id, []).append(f)
    outcomes = {q.id: engine.finalize_question(q, facts[q.id], q_pages[q.id], footers,
                                               len([p for p in q_pages[q.id] if p.ok]))
                for q in emap.questions}
    v = engine.verdict(emap, outcomes, [])
    return v.status if v.rank is None else f"{v.status}:{v.rank}"


def collect(tasks: list[ShadowTask], timeout: float | None) -> tuple[list[tuple[ShadowTask, ShadowPage]], list[ShadowTask]]:
    """Return (finished, unfinished). timeout=0 → don't wait at all."""
    futs = [t.future for t in tasks]
    if timeout:
        wait(futs, timeout=timeout)
    done, pending = [], []
    for t in tasks:
        if t.future.done():
            try:
                done.append((t, t.future.result()))
            except Exception as e:
                done.append((t, ShadowPage(t.url, t.label, None, error=f"shadow crashed: {e}")))
        else:
            pending.append(t)
    return done, pending
