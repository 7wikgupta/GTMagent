"""Phase 3, pipeline side: capture records are locked, lessons, redrafts, and hybrid retrieval.

Fake people and companies only (the repo is public).
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid

import psycopg
import pytest

from pipeline.config import FeedbackCfg
from pipeline.feedback import lesson as ls
from pipeline.feedback.job import run_lesson, run_pending, run_retrieval
from pipeline.feedback.retrieve import Query, fuse

from .test_drafting import FACT, LLM, answer, go, job, pitch  # noqa: F401  (fixtures)
from .test_runner_db import pg, store  # noqa: F401  (fixtures)


def vec(text: str, dims: int = 768) -> list[float]:
    """Deterministic bag-of-words embedding: texts sharing words point the same way."""
    v = [0.0] * dims
    for w in re.findall(r"[a-z]+", text.lower()):
        v[int(hashlib.md5(w.encode()).hexdigest(), 16) % dims] += 1
    n = sum(x * x for x in v) ** 0.5 or 1
    return [x / n for x in v]


class LessonLLM:
    model = "fake-model"

    def __init__(self, **answer_):
        self.answer = {"lesson": "For Series A companies, lead with the funding round and keep the claim modest.",
                       "meaning_changed": True, "cosmetic": False, "change_labels": ["tone"],
                       "agrees_with_note": True, **answer_}
        self.prompts, self.fail = [], 0

    def generate_traced(self, prompt, schema, *, system=None, temperature=None):
        self.prompts.append(prompt)
        if self.fail:
            self.fail -= 1
            raise RuntimeError("down")
        return {"data": self.answer, "raw": json.dumps(self.answer), "tokens_in": 1, "tokens_out": 1}

    def embed(self, text, *, model, dims):
        return vec(text, dims)


# ── seeding ─────────────────────────────────────────────────────────────────

def user(c, role="team"):
    org = c.execute("insert into organizations (slug, name) values (%s, 'Org') on conflict (slug) do update "
                    "set name = excluded.name returning id", (f"o-{role}",)).fetchone()["id"]
    return c.execute("insert into users (email, name, role, org_id) values (%s, 'Rev', %s, %s) returning id",
                     (f"{uuid.uuid4().hex[:6]}@example.test", role, org)).fetchone()["id"]


def draft(c, *, level="cto", body="Saw that Beta Ops raised a round.", angle="unblock_deals", stage="series_a"):
    cid = c.execute("insert into companies (name, domain, status) values ('Co', %s, 'qualified') returning id",
                    (f"{uuid.uuid4().hex[:8]}.test",)).fetchone()["id"]
    k = c.execute("insert into contacts (company_id, first_name, email, match_type) values (%s, 'Ada', %s, "
                  "'hierarchy') returning id", (cid, f"ada@{uuid.uuid4().hex[:6]}.test")).fetchone()["id"]
    j = c.execute("insert into draft_jobs (contact_id, company_id, requested_by, state) values (%s, %s, 'me', "
                  "'pending') returning id", (k, cid)).fetchone()["id"]
    return c.execute(
        """insert into drafts (job_id, contact_id, company_id, subject, body, word_count, sign_off, angle, stage,
             contact_level, value_point_id, personalisation, personalisation_hook, claims_used, prompt_version, model)
           values (%s, %s, %s, 'Subject', %s, 10, 'Sam, Growth Lead', %s, %s, %s, %s, 'company', '{}', '[]',
                   'draft-v1', 'm') returning id, company_id, contact_id, job_id""",
        (j, k, cid, body, angle, stage, level, angle)).fetchone()


def review(c, d, *, action="edited", level="cto", angle="unblock_deals", stage="series_a", role="team",
           share=0.4, days_ago=0, cosmetic=False, note="The opener explained their own product back to them.",
           status="pending"):
    final = None if action == "rejected" else ("Subject", "Hi Ada,\n\nA better email.")
    return str(c.execute(
        """insert into feedback_records (draft_id, company_id, contact_id, draft_job_id, final_subject, final_body,
             action, reason, note, cosmetic, cosmetic_source, diff, scored_words_raw, scored_words_final,
             words_changed_share, disagreement_score, original_recipient, final_recipient, contact_level, stage,
             angle, context, lesson_status, reviewer_id, reviewer_role, review_submitted_at)
           values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, '{}', 10, 10, %s, %s, '{}', '{}', %s, %s, %s,
                   '{"buyer": "finance teams"}', %s, %s, %s, now() - make_interval(days => %s)) returning id""",
        (d["id"], d["company_id"], d["contact_id"], d["job_id"], *(final or (None, None)), action,
         "typo_formatting" if cosmetic else "too_generic", note, cosmetic, "reviewer" if cosmetic else None,
         share if action == "edited" else 1, 100 if action == "rejected" else share * 100, level, stage, angle,
         "none" if cosmetic else status, user(c, role), role, days_ago)).fetchone()["id"])


def lessoned(store, d, lesson_text, **kw):  # noqa: F811
    fid = review(store.c, d, **kw)
    text = f"finance teams\nSubject\n{d['id']}\n{lesson_text}"
    store.save_lesson(fid, status="done", lesson=lesson_text, embedding=vec(lesson_text), search=lesson_text)
    return fid


# ── the capture record and the raw draft can't change ──────────────────────

def test_feedback_records_are_locked_except_the_lesson(store):  # noqa: F811
    c = store.c
    d = draft(c)
    fid = review(c, d)
    store.save_lesson(fid, status="done", lesson="Keep it short.", embedding=vec("x"), search="Keep it short.")
    for col, val in (("final_body", "changed"), ("note", "changed"), ("disagreement_score", 1)):
        with pytest.raises(psycopg.errors.RaiseException), c.transaction():
            c.execute(f"update feedback_records set {col} = %s where id = %s", (val, fid))
    with pytest.raises(psycopg.errors.RaiseException), c.transaction():
        c.execute("update drafts set body = 'rewritten' where id = %s", (d["id"],))
    v = c.execute("select raw_body, lesson from feedback_records_v where id = %s", (fid,)).fetchone()
    assert v == {"raw_body": "Saw that Beta Ops raised a round.", "lesson": "Keep it short."}


def test_a_cosmetic_edit_stays_cosmetic(store):  # noqa: F811
    fid = review(store.c, draft(store.c), cosmetic=True)
    with pytest.raises(psycopg.errors.RaiseException), store.c.transaction():
        store.c.execute("update feedback_records set cosmetic = false where id = %s", (fid,))


def test_scores_and_reasons_are_enforced(store):  # noqa: F811
    c = store.c
    with pytest.raises(psycopg.errors.CheckViolation), c.transaction():
        review(c, draft(c), action="rejected", note=None)
    with pytest.raises(psycopg.errors.CheckViolation), c.transaction():
        review(c, draft(c), action="approved", share=0.5)


# ── lessons ────────────────────────────────────────────────────────────────

def test_lesson_is_written_embedded_and_labelled(store, settings):  # noqa: F811
    fid = review(store.c, draft(store.c))
    llm = LessonLLM()
    assert run_lesson(fid, settings, store, llm) == "done"
    r = store.c.execute("select * from feedback_records where id = %s", (fid,)).fetchone()
    assert r["lesson"].startswith("For Series A") and r["embedding"] is not None and r["search_text"]
    assert r["change_labels"] == ["tone"] and r["lesson_meta"]["prompt_version"] == ls.PROMPT_VERSION
    assert "The opener explained their own product" in llm.prompts[0]


def test_a_team_corrected_lesson_is_kept_and_re_embedded(store, settings):  # noqa: F811
    fid = review(store.c, draft(store.c))
    store.c.execute("update feedback_records set lesson = 'Say larger companies, not enterprises.', lesson_source = "
                    "'team', lesson_edited_by = 'team@ours.test' where id = %s", (fid,))
    llm = LessonLLM()
    assert run_lesson(fid, settings, store, llm) == "done" and not llm.prompts
    r = store.c.execute("select lesson, embedding from feedback_records where id = %s", (fid,)).fetchone()
    assert r["lesson"] == "Say larger companies, not enterprises." and r["embedding"] is not None


def test_small_edits_with_no_change_in_meaning_get_no_lesson(store, settings):  # noqa: F811
    fid = review(store.c, draft(store.c), share=0.02)
    assert run_lesson(fid, settings, store, LessonLLM(meaning_changed=False, cosmetic=True)) == "none"
    r = store.c.execute("select * from feedback_records where id = %s", (fid,)).fetchone()
    assert (r["cosmetic"], r["cosmetic_source"], r["lesson"], r["gemini_cosmetic"]) == (True, "rule", None, True)


def test_reviewer_cosmetic_chip_never_calls_gemini(store, settings):  # noqa: F811
    fid = review(store.c, draft(store.c), cosmetic=True)
    llm = LessonLLM()
    assert run_lesson(fid, settings, store, llm) == "none" and not llm.prompts


@pytest.mark.parametrize("bad,flag", [
    ("", "empty lesson"),
    (" ".join(["word"] * 45), "over 40 words"),
    ("Avoid: saw that beta ops raised a round of funding to grow their sales team fast.", "copies the email"),
])
def test_bad_lessons_are_flagged_not_stored(store, settings, bad, flag):  # noqa: F811
    d = draft(store.c, body="Saw that Beta Ops raised a round of funding to grow their sales team fast.")
    fid = review(store.c, d)
    assert run_lesson(fid, settings, store, LessonLLM(lesson=bad)) == "flagged"
    r = store.c.execute("select lesson, lesson_flag from feedback_records where id = %s", (fid,)).fetchone()
    assert r["lesson"] is None and flag in r["lesson_flag"]


def test_lesson_that_contradicts_the_note_is_flagged(store, settings):  # noqa: F811
    fid = review(store.c, draft(store.c))
    assert run_lesson(fid, settings, store, LessonLLM(agrees_with_note=False)) == "flagged"


def test_gemini_failures_retry_then_flag(store, settings):  # noqa: F811
    fid = review(store.c, draft(store.c))
    llm = LessonLLM()
    llm.fail = 3
    assert [run_lesson(fid, settings, store, llm) for _ in range(3)] == ["pending", "pending", "failed"]


def test_pending_sweep_skips_records_still_in_their_first_minutes(store, settings):  # noqa: F811
    review(store.c, draft(store.c))
    assert run_pending(settings, store, LessonLLM()) == 0


# ── redraft after a reject (D74) ──────────────────────────────────────────

def reject(store, d_id, note="Too generic: it could be sent to any startup at all."):  # noqa: F811
    c = store.c
    d = c.execute("select id, company_id, contact_id, job_id from drafts where id = %s", (d_id,)).fetchone()
    c.execute("update drafts set status = 'rejected' where id = %s", (d_id,))
    review(c, d, action="rejected", note=note)


def redraft_job(store, d_id):  # noqa: F811
    d = store.c.execute("select contact_id, company_id from drafts where id = %s", (d_id,)).fetchone()
    return str(store.c.execute(
        "insert into draft_jobs (contact_id, company_id, requested_by, replaces_draft_id) values (%s, %s, 'me', %s) "
        "returning id", (d["contact_id"], d["company_id"], d_id)).fetchone()["id"])


def test_redraft_gets_the_reason_and_note_and_links_back(store, settings, pitch, job):  # noqa: F811
    assert go(store, settings, pitch, job(), LLM([FACT]))
    first = str(store.c.execute("select id from drafts").fetchone()["id"])
    reject(store, first)
    llm = LLM([FACT])
    assert go(store, settings, pitch, redraft_job(store, first), llm)
    second = store.c.execute("select * from drafts where replaces_draft_id is not null").fetchone()
    assert str(second["replaces_draft_id"]) == first and second["prompt_version"] == "draft-v1+redraft"
    prompt = next(p for p in llm.prompts if "WRITE, one sentence each" in p)
    assert "Reason: too generic" in prompt and "could be sent to any startup" in prompt


def test_no_redraft_unless_rejected_and_never_a_third(store, settings, pitch, job):  # noqa: F811
    assert go(store, settings, pitch, job(), LLM([FACT]))
    first = str(store.c.execute("select id from drafts").fetchone()["id"])
    assert not go(store, settings, pitch, redraft_job(store, first), LLM([FACT]))   # still pending
    reject(store, first)
    assert go(store, settings, pitch, redraft_job(store, first), LLM([FACT]))
    second = str(store.c.execute("select id from drafts where replaces_draft_id is not null").fetchone()["id"])
    reject(store, second)
    assert not go(store, settings, pitch, redraft_job(store, second), LLM([FACT]))
    assert store.c.execute("select count(*) as n from drafts").fetchone()["n"] == 2


# ── hybrid retrieval ───────────────────────────────────────────────────────

LESSON = "Don't explain the company's own product back to a CTO; open with their news instead."


def query(d, text, level="cto", angle="unblock_deals", stage="series_a"):
    return Query(str(d["id"]), level, stage, angle, text)


def test_near_duplicate_ranks_first(store, settings):  # noqa: F811
    c = store.c
    near = lessoned(store, draft(c), LESSON)
    lessoned(store, draft(c), "Keep subject lines under six words for finance buyers.")
    lessoned(store, draft(c), "Mention ISO 27001 only when the company sells to European banks.")
    new = draft(c)
    from pipeline.feedback.retrieve import find_similar_corrections
    res = find_similar_corrections(store, LessonLLM(), settings.pipeline.feedback,
                                   query(new, LESSON + " a CTO at a startup"))
    assert res["results"][0]["feedback_id"] == near
    top = res["results"][0]
    assert top["semantic_rank"] == 1 and top["text_rank"] == 1
    logged = c.execute("select * from retrieval_logs where id = %s", (res["id"],)).fetchone()
    assert logged["params"]["k"] == 3 and len(logged["candidates"]) >= 1 and not logged["applied"]


def test_other_levels_old_records_and_cosmetic_edits_are_never_returned(store, settings):  # noqa: F811
    from pipeline.feedback.retrieve import find_similar_corrections
    c = store.c
    lessoned(store, draft(c, level="ceo"), LESSON, level="ceo")
    lessoned(store, draft(c), LESSON, days_ago=91)
    cos = review(c, draft(c), cosmetic=True)
    c.execute("update feedback_records set lesson = %s, lesson_status = 'done', embedding = %s::vector, "
              "search_text = to_tsvector('english', %s) where id = %s",
              (LESSON, "[" + ",".join(map(str, vec(LESSON))) + "]", LESSON, cos))
    res = find_similar_corrections(store, LessonLLM(), settings.pipeline.feedback, query(draft(c), LESSON))
    assert res["results"] == [] and res["candidates"] == []


def test_retrieval_for_a_draft_is_logged(store, settings):  # noqa: F811
    lessoned(store, draft(store.c), LESSON)
    new = draft(store.c)
    got = run_retrieval(str(new["id"]), settings, store, LessonLLM())
    row = store.c.execute("select trigger, draft_id from retrieval_logs where id = %s", (got["id"],)).fetchone()
    assert row == {"trigger": "debug", "draft_id": new["id"]}


def test_client_lessons_come_before_team_ones(store, settings):  # noqa: F811
    from pipeline.feedback.retrieve import find_similar_corrections
    c = store.c
    team = lessoned(store, draft(c), LESSON, role="team")
    client = lessoned(store, draft(c), LESSON + " Keep it brief.", role="client")
    res = find_similar_corrections(store, LessonLLM(), settings.pipeline.feedback, query(draft(c), LESSON))
    assert [r["feedback_id"] for r in res["results"]] == [client, team]


def test_fusion_scores_boosts_and_minimum_similarity():
    cfg = FeedbackCfg(min_similarity=0.5)
    q = Query("d", "cto", "series_a", "unblock_deals", "")
    row = {"reviewer_role": "team", "lesson": "x", "text_score": 0}
    rows = {"a": {**row, "angle": "other", "stage": "seed", "similarity": 0.9},
            "b": {**row, "angle": "unblock_deals", "stage": "series_a", "similarity": 0.8},
            "c": {**row, "angle": "other", "stage": "seed", "similarity": 0.2}}
    cands, top = fuse(["a", "b", "c"], ["a"], rows, q, cfg, 3)
    by = {x["feedback_id"]: x for x in cands}
    assert by["a"]["fused"] == pytest.approx(2 / 61, abs=1e-6)
    assert by["b"]["fused"] == pytest.approx(1 / 62 + 0.75 / 61, abs=1e-6) and by["b"]["boosts"] == ["angle", "stage"]
    assert by["c"]["dropped"] and [x["feedback_id"] for x in top] == ["a", "b"]
