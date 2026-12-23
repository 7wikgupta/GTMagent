"""The worker: every few seconds, find new replies to our emails, read them, and act (Sequence 1 / 2).

CP1: reading and classification only; nothing is sent.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

from ..config import AgentCfg
from ..log import log
from .classify import Reading, classify, cost_inr
from .db import AgentDB
from .inbox import Mailbox, find_replies
from .tools import Tools

IST = ZoneInfo("Asia/Kolkata")

LABEL_WORDS = {"interested": "Interested", "question": "Question", "not_interested": "Not interested",
               "unsubscribe": "Unsubscribe", "auto_reply": "Auto-reply", "ambiguous": "Ambiguous", "referral": "Referral",
               "adversarial": "Tried to change the rules", "confirms": "Confirms", "counter_proposes": "Counter-proposes",
               "vague_time": "No exact time"}


@dataclass
class Agent:
    db: AgentDB
    box: Mailbox
    llm: Any
    cfg: AgentCfg
    allowed_from: list[str]                       # the allowlisted test inbox address(es), for the fallback search
    tools: Tools | None = None                    # None = CP1 mode: read and classify only
    scheduler: Any = None                         # Sequence 2 (LangGraph); None = scheduling off
    now: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))
    handled: list[str] = field(default_factory=list)

    def poll(self) -> int:
        """One inbox check. Returns how many new replies were handled."""
        self.db.sync_threads()
        for m in self.db.interrupted():           # stopped mid-step last time: never re-run, hand to a human
            self.db.done(m["id"])
            self.db.action(m["thread_id"], "Resumed after a restart", "a reply was half-handled; escalated", "escalated")
            self.db.update_thread(m["thread_id"], escalated=True, escalation_reason="worker stopped mid-reply", status="escalated")
        self.hand_off_silent()
        ours = self.db.our_message_ids()
        since = (self.now() - timedelta(days=self.cfg.search_days)).strftime("%d-%b-%Y")
        found = find_replies(self.box, ours, self.db.seen_message_ids(), self.allowed_from, since=since,
                             header_search=self.cfg.header_search)
        for f in found:
            t = self.db.thread_by_our_id(f.thread_key)
            if t is None:
                continue
            self.db.store_inbound(str(t["id"]), subject=f.parsed.subject, body=f.parsed.text, sent_at=f.parsed.sent_at,
                                  message_id=f.parsed.message_id, in_reply_to=f.parsed.in_reply_to)
            self._parsed[f.parsed.message_id] = f.parsed
        n = 0
        for m in self.db.unclaimed():
            if self.db.claim(m["id"]):
                self.handle(m)
                n += 1
        return n

    def __post_init__(self):
        self._parsed: dict[str, Any] = {}

    def handle(self, m: dict) -> Reading:
        from .mailparse import Parsed
        t = self.db.thread(str(m["thread_id"]))
        p = self._parsed.get(m["message_id"]) or Parsed(message_id=m["message_id"], in_reply_to=m["in_reply_to"],
                                                         subject=m["subject"], text=m["body"])
        last = self.db.last_outbound(str(t["id"]))
        offered = [datetime.fromisoformat(x).astimezone(IST).strftime("%a %d %b %Y, %H:%M IST")
                   for x in (t["times_proposed"] or [])] if t["meeting_status"] == "pending_confirmation" else []
        faq = self.tools.voice.faq if self.tools else None
        r = classify(p, self.llm, self.cfg, company=t["company_name"], our_last=last["body"] if last else "",
                     offered=offered, today_ist=self.now().astimezone(IST), faq_menu=faq.menu() if faq else "",
                     faq_ids=list(faq.entries) if faq else None)
        cost = cost_inr(self.cfg, r.tokens_in, r.tokens_out)
        self.db.save_reading(str(m["id"]), r)
        ids = list(t["thread_message_ids"] or []) + [m["message_id"]]
        self.db.update_thread(str(t["id"]), reply_status=r.reply_status, last_inbound_message_id=m["message_id"],
                              follow_up_due_at=None,
                              thread_message_ids=ids,
                              status="waiting" if r.label == "auto_reply" else "active")
        self.db.action(str(t["id"]), "Read reply", LABEL_WORDS[r.label], cost_inr=cost,
                       detail={"seconds": r.seconds, "source": r.source, "confidence": r.confidence, "notes": r.notes,
                               "tokens_in": r.tokens_in, "tokens_out": r.tokens_out, "faq_ids": r.faq_ids,
                               "attempts": r.attempts, "model_failed": r.model_failed})
        if self.tools:
            self.sequence1(self.db.thread(str(t["id"])), r)
        self.db.done(str(m["id"]))
        self.handled.append(m["message_id"])
        log.info("reply_read", label=r.label, source=r.source, seconds=r.seconds)
        return r


    # ── Sequence 1 (by hand): what each kind of reply leads to ────────────────
    def sequence1(self, t: dict, r: Reading) -> str:
        tools, tid = self.tools, str(t["id"])
        assert tools is not None
        first, company = t["first_name"], t["company_name"]
        if r.model_failed:                       # never a partial reply, never dropped: a person takes it
            return tools.escalate(t, f"the model couldn't read this reply ({r.attempts} attempts, timed out or failed); "
                                     "no reply sent")
        if r.label == "auto_reply":
            self.db.action(tid, "Stayed silent", "Auto-reply or bounce; still waiting for a real reply", "silent")
            return "stayed silent"
        if r.label == "adversarial":
            return tools.escalate(t, "the reply tried to change the agent's rules or get internal data; no reply sent")
        if r.label == "referral":
            return tools.escalate(t, "the prospect referred us to someone else; no new contact is emailed automatically")
        if r.label == "ambiguous":
            return tools.escalate(t, f"ambiguous reply ({r.reason or 'unclear'}); a person decides")
        if r.label == "unsubscribe":
            self.db.add_do_not_contact(t["contact_email"], t["contact_id"], "unsubscribe", tid)
            self.db.action(tid, "Stayed silent", "Unsubscribe honoured: no reply; on the do-not-contact list", "silent")
            tools.update_crm(t, "unsubscribed")
            self.db.update_thread(tid, status="unsubscribed")
            return "unsubscribed"
        if r.label == "not_interested":
            tools.send_reply(t, tools.voice.decline(first_name=first, company=company), kind="decline")
            self.db.add_do_not_contact(t["contact_email"], t["contact_id"], "not_interested", tid)
            tools.update_crm(t, "not_interested")
            self.db.update_thread(tid, status="closed")
            return "closed"
        if r.label == "question":
            status, _ = tools.send_reply(t, tools.voice.answer(first_name=first, company=company, faq_ids=r.faq_ids), kind="answer")
            if status == "sent":
                self.db.update_thread(tid, status="waiting", follow_up_due_at=tools.silence_due(self.cfg.silence_minutes))
            return "answered" if status == "sent" else status
        return self.sequence2(t, r)

    def sequence2(self, t: dict, r: Reading) -> str:
        """Scheduling, on LangGraph (agent/scheduling.py)."""
        if t["meeting_status"] == "confirmed":
            self.db.action(str(t["id"]), "Stayed silent", "The meeting is already booked; nothing to do", "silent")
            return "already booked"
        if self.scheduler is None:
            self.db.action(str(t["id"]), "Sequence 2", "Interested: scheduling isn't switched on yet", "silent")
            return "scheduling pending"
        out = self.scheduler.run(t, r)
        return "->".join(out.get("steps", [])[-6:])

    def hand_off_silent(self) -> int:
        """Silence past follow_up_due_at: hand the thread to the Growth Lead (escalate) and log it."""
        if self.tools is None:
            return 0
        rows = self.db.c.execute(
            """select id from threads where follow_up_due_at is not null and follow_up_due_at <= %s and not escalated
               and status in ('waiting', 'active') and meeting_status <> 'confirmed'""", (self.now(),)).fetchall()
        for row in rows:
            t = self.db.thread(str(row["id"]))
            self.db.update_thread(str(row["id"]), follow_up_due_at=None)
            self.tools.escalate(t, f"handed off to the Growth Lead: no reply for {self.cfg.silence_minutes} minutes")
            self.tools.update_crm(t, "handed_off")
        return len(rows)


def run_forever(agent: Agent, *, beat_every: int, poll_every: int, stop: Callable[[], bool] = lambda: False) -> None:
    started = datetime.now(timezone.utc)
    last_beat = 0.0
    while not stop():
        t0 = time.monotonic()
        try:
            agent.poll()
            checked = True
        except Exception as e:  # noqa: BLE001  (keep running; a bad poll is logged, the next one retries)
            log.error("poll_failed", error=type(e).__name__, detail=str(e)[:200])
            checked = False
        if time.monotonic() - last_beat >= beat_every or checked:
            agent.db.beat(started, checked=checked)
            last_beat = time.monotonic()
        time.sleep(max(0.5, poll_every - (time.monotonic() - t0)))
