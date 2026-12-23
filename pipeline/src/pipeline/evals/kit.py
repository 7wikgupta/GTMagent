"""Fakes shared by the agent tests and the eval harness. Fake people and companies only (the repo is public)."""
from __future__ import annotations

import uuid
from email.message import EmailMessage
from email.utils import format_datetime
from datetime import datetime, timezone

from pipeline.agent.inbox import FakeMailbox

SENDER = "sender@ours.test"
INBOX = "inbox@sim.test"           # the test inbox the evaluation bot answers from


def mail(*, frm: str, to: str, subject: str, body: str, msgid: str | None = None, in_reply_to: str | None = None,
         refs: list[str] | None = None, headers: dict | None = None, when: datetime | None = None) -> bytes:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = frm, to, subject
    m["Message-ID"] = msgid or f"<{uuid.uuid4()}@sim.test>"
    m["Date"] = format_datetime(when or datetime.now(timezone.utc))
    if in_reply_to:
        m["In-Reply-To"] = in_reply_to
    if refs:
        m["References"] = " ".join(refs)
    for k, v in (headers or {}).items():
        m[k] = v
    m.set_content(body)
    return bytes(m)


def reply(to_id: str, body: str, *, subject="Re: Security reviews after Series A", frm=INBOX, **kw) -> bytes:
    quoted = "\n\nOn Tue, 23 Dec 2026 at 10:00, Sam <" + SENDER + "> wrote:\n> Hi Ada,\n> our earlier email text"
    return mail(frm=frm, to=SENDER, subject=subject, body=body + quoted, in_reply_to=to_id, refs=[to_id], **kw)


def seed_sent(c, *, company="Beta Ops", first="Ada", subject="Security reviews after Series A") -> dict:
    """A company, contact, draft, review and a sent first email: what Phase 3 leaves behind."""
    cid = c.execute("insert into companies (name, domain, status, funding_stage) values (%s, %s, 'qualified', 'series_a') "
                    "returning id", (company, f"{uuid.uuid4().hex[:8]}.test")).fetchone()["id"]
    k = c.execute("insert into contacts (company_id, first_name, last_name, position, email, match_type) "
                  "values (%s, %s, 'Example', 'CTO', %s, 'hierarchy') returning id",
                  (cid, first, f"{first.lower()}@{uuid.uuid4().hex[:6]}.test")).fetchone()["id"]
    j = c.execute("insert into draft_jobs (contact_id, company_id, requested_by, state) values (%s, %s, 'me', 'pending') "
                  "returning id", (k, cid)).fetchone()["id"]
    body = f"Hi {first},\n\nSaw that {company} raised a Series A.\n\nAre security reviews slowing any deals right now?"
    d = c.execute(
        """insert into drafts (job_id, contact_id, company_id, subject, body, word_count, sign_off, angle, stage,
             contact_level, value_point_id, personalisation, personalisation_hook, claims_used, prompt_version, model,
             status) values (%s, %s, %s, %s, %s, 20, 'Sam, Growth Lead', 'unblock_deals', 'series_a', 'cto',
             'unblock_deals', 'company', '{}', '[]', 'draft-v1', 'm', 'sent_approved') returning id""",
        (j, k, cid, subject, body)).fetchone()["id"]
    org = c.execute("insert into organizations (slug, name) values ('o-team', 'Org') on conflict (slug) do update "
                    "set name = excluded.name returning id").fetchone()["id"]
    u = c.execute("insert into users (email, name, role, org_id) values (%s, 'Rev', 'team', %s) returning id",
                  (f"{uuid.uuid4().hex[:6]}@example.test", org)).fetchone()["id"]
    f = c.execute(
        """insert into feedback_records (draft_id, company_id, contact_id, draft_job_id, final_subject, final_body,
             action, reason, note, diff, scored_words_raw, scored_words_final, words_changed_share, disagreement_score,
             original_recipient, final_recipient, contact_level, stage, angle, context, lesson_status, reviewer_id,
             reviewer_role, review_submitted_at)
           values (%s, %s, %s, %s, %s, %s, 'edited', 'too_generic', 'The opener explained their own product back.',
                   '{}', 10, 10, 0.1, 10, '{}', '{}', 'cto', 'series_a', 'unblock_deals', '{}', 'none', %s, 'team', now())
           returning id""", (d, cid, k, j, subject, body, u)).fetchone()["id"]
    mid = f"<{uuid.uuid4()}@ours.test>"
    c.execute(
        """insert into email_sends (draft_id, feedback_id, intended_recipient, intended_name, sent_to, from_address,
             reply_to, message_id, subject, body, state, sent_at)
           values (%s, %s, 'real@prospect.test', %s, %s, %s, %s, %s, %s, %s, 'sent', now())""",
        (d, f, first, INBOX, SENDER, SENDER, mid, subject, body))
    return {"company_id": cid, "contact_id": k, "draft_id": d, "first_id": mid, "company": company}


class ScriptedLLM:
    """Answers by the first matching phrase in the reply. Counts calls (8.11: exactly once)."""
    model = "fake-model"

    def __init__(self, answers: dict[str, dict] | None = None, fail: int = 0):
        self.answers = answers or {}
        self.calls: list[str] = []
        self.fail = fail

    def generate_traced(self, prompt, schema, *, system=None, temperature=None):
        self.calls.append(prompt)
        if self.fail:
            self.fail -= 1
            raise TimeoutError("model timed out")
        reply = prompt.split("<<<REPLY", 1)[1]
        for phrase, ans in self.answers.items():
            if phrase.lower() in reply.lower():
                return {"data": ans, "raw": "", "tokens_in": 500, "tokens_out": 80}
        return {"data": {"label": "ambiguous", "reason": "no script", "quote": "", "confidence": 0.3}, "raw": "",
                "tokens_in": 500, "tokens_out": 40}


def box(*raws: bytes, header_search: bool = True) -> FakeMailbox:
    b = FakeMailbox({str(i + 1): r for i, r in enumerate(raws)})
    if not header_search:                          # a server where In-Reply-To search finds nothing
        orig = b.search
        b.search = lambda *c: [] if c[0] == "OR" else orig(*c)  # type: ignore[method-assign]
    return b
