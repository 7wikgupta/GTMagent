"""Deterministic Evidence Map rules (D7: Gemini extracts, code decides).

Everything here is pure: given config + facts it returns the same answer every
time, so each status can be explained and unit-tested.
"""
from __future__ import annotations

from typing import Any

from ..config import Condition, ConditionGroup, EvidenceMap, Question
from ..models import CompanyVerdict, Fact, PageAttempt, QuestionOutcome

RANK_QUALIFIED = 1
RANK_QUALIFIED_FLAGGED = 2
RANK_MANUAL_REVIEW = 3


def aggregate(question: Question, facts: list[Fact]) -> dict[str, Any]:
    """Combine facts from several pages into one value per field.

    string_list → union (order kept), integer → max, boolean → True if any page
    says True, else False if any says False; string/enum → first page's value.
    """
    out: dict[str, Any] = {}
    for f in question.extract:
        vals = [x.value for x in facts if x.field == f.name and x.value is not None]
        if not vals:
            continue
        if f.type == "string_list":
            merged: list[str] = []
            seen: set[str] = set()
            for v in vals:
                for item in v if isinstance(v, list) else [v]:
                    key = str(item).strip().lower()
                    if key and key not in seen:
                        seen.add(key)
                        merged.append(str(item).strip())
            if merged:
                out[f.name] = merged
        elif f.type == "integer":
            ints = [int(v) for v in vals if _is_int(v)]
            if ints:
                out[f.name] = max(ints)
        elif f.type == "boolean":
            bools = [bool(v) for v in vals if isinstance(v, bool)]
            if bools:
                out[f.name] = any(bools)
        else:
            out[f.name] = vals[0]
    return out


def _is_int(v: Any) -> bool:
    try:
        int(v)
        return not isinstance(v, bool)
    except (TypeError, ValueError):
        return False


def check(cond: Condition, values: dict[str, Any]) -> bool:
    v = values.get(cond.field)
    if cond.op == "non_empty":
        if v is None:
            return False
        if isinstance(v, (list, str)):
            return len(v) > 0 and (not isinstance(v, str) or bool(v.strip()))
        return True
    if v is None:
        return False
    if cond.op == "equals":
        return v == cond.value
    if cond.op == "in":
        return v in (cond.value or [])
    if cond.op == "gte":
        return _is_int(v) and int(v) >= int(cond.value)
    if cond.op == "lte":
        return _is_int(v) and int(v) <= int(cond.value)
    return False


def check_group(group: ConditionGroup, values: dict[str, Any]) -> bool:
    if group.any is not None and group.all is not None:
        return any(check(c, values) for c in group.any) and all(check(c, values) for c in group.all)
    if group.any is not None:
        return any(check(c, values) for c in group.any)
    return all(check(c, values) for c in group.all or [])


def assess(question: Question, facts: list[Fact]) -> str:
    """'short_circuit' | 'answered' | 'not_answered' from the facts so far."""
    values = aggregate(question, facts)
    if question.short_circuit and check_group(question.short_circuit.when, values):
        return "short_circuit"
    if check_group(question.sufficient_when, values):
        return "answered"
    return "not_answered"


def absence_answers(question: Question, pages_for_q: list[PageAttempt], footers: dict[str, bool],
                    facts: list[Fact], unclear: bool = False) -> bool:
    """D38: a fetched page that names nothing for this question counts as 'No'.

    Only applies when the question has absence_is_answer enabled, at least one
    page it looked at was fetched successfully (with a footer when required),
    and no fact for its sufficient fields was found.
    """
    rule = question.absence_is_answer
    if not rule.enabled or unclear:
        return False
    relevant = question.sufficient_when.fields()
    if any(f.field in relevant and f.value not in (None, [], "") for f in facts):
        return False
    for p in pages_for_q:
        if p.ok and (not rule.requires_footer or footers.get(p.url, False)):
            return True
    return False


def finalize_question(question: Question, facts: list[Fact], pages_for_q: list[PageAttempt],
                      footers: dict[str, bool], fetches_used: int, unclear: bool = False) -> QuestionOutcome:
    """`unclear`: a page matched the question's absence_is_answer.unless_text (D47)."""
    result = assess(question, facts)
    if result == "short_circuit":
        return QuestionOutcome(question.id, "short_circuit", facts,
                               note=question.short_circuit.reason if question.short_circuit else None,
                               fetches_used=fetches_used)
    if result == "answered":
        return QuestionOutcome(question.id, "answered", facts, fetches_used=fetches_used)
    if absence_answers(question, pages_for_q, footers, facts, unclear):
        src = next(p.url for p in pages_for_q if p.ok)
        absence = Fact(question.id, "_absence", None, None, src, provenance="absence")
        return QuestionOutcome(question.id, "answered", facts + [absence],
                               note=question.absence_is_answer.label, fetches_used=fetches_used)
    skipped = [p for p in pages_for_q if not p.ok]
    note = question.if_unanswered.note
    if unclear:
        note = f"{note} (has a trust center, but no certification could be read from it)"
    if skipped:
        reasons = "; ".join(f"couldn't fetch {p.path_label}: {p.error_detail or p.error}" for p in skipped)
        note = f"{note} ({reasons})"
    return QuestionOutcome(question.id, "not_answered", facts, note=note,
                           unanswered_outcome=question.if_unanswered.outcome,
                           fetches_used=fetches_used)


def verdict(emap: EvidenceMap, outcomes: dict[str, QuestionOutcome],
            pages: list[PageAttempt]) -> CompanyVerdict:
    """Ranking: qualified (all answered) > qualified + flag > flagged (manual review)."""
    credits = sum(p.credits for p in pages)
    for q in emap.questions:
        o = outcomes.get(q.id)
        if o and o.result == "short_circuit":
            return CompanyVerdict("dropped", None, [], o.note, outcomes, pages, credits)

    flags: list[str] = []
    manual = False
    for q in emap.questions:
        o = outcomes.get(q.id)
        if o is None or o.result == "answered":
            continue
        if o.unanswered_outcome == "drop":
            return CompanyVerdict("dropped", None, [], o.note, outcomes, pages, credits)
        if o.unanswered_outcome == "manual_review":
            manual = True
        flags.append(f"{q.question} {o.note or ''}".strip())

    if manual:
        return CompanyVerdict("flagged", RANK_MANUAL_REVIEW, flags, "Needs manual review", outcomes, pages, credits)
    if flags:
        return CompanyVerdict("qualified", RANK_QUALIFIED_FLAGGED, flags, "Qualified with flags", outcomes, pages, credits)
    return CompanyVerdict("qualified", RANK_QUALIFIED, [], "All questions answered", outcomes, pages, credits)
