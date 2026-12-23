"""The agent's tools: what each does, when to use it, when not to, and what it returns (phase4-prompt.md §1).
The model never calls these directly: the agent's code does, after the checks."""
from __future__ import annotations

import smtplib
import socket
import ssl
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any, Callable, Protocol

from ..log import log
from .db import AgentDB
from .guard import Ctx, SendBlocked, assert_safe_send
from .reply import Voice, check_reply

TOOL_DESCRIPTIONS = {
    "send_reply": "Sends our reply in the same email thread (In-Reply-To/References, “Re:” subject) through the send guard. "
                  "Use to answer a question, offer times, confirm a booking, or close politely. Not for unsubscribes, "
                  "auto-replies, or more than one short acknowledgement of a “no”. Returns sent (message id) / skipped / "
                  "blocked / failed, with the reason.",
    "update_crm": "Writes the conversation's outcome (meeting_booked, not_interested, unsubscribed, handed_off, closed). "
                  "Use after a booking, a final decline, an unsubscribe, a hand-off or a close; never mid-conversation. "
                  "Returns logged / failed.",
    "escalate_to_human": "Hands the thread to a person and alerts the team. Use for ambiguous or adversarial replies, "
                         "questions we may not answer, referrals, or when a retry rule says escalate. Not for clear replies "
                         "the agent can handle. Returns escalated.",
}


class Mailer(Protocol):
    def send(self, m: dict) -> str: ...      # returns the provider's response


class PermanentSendError(Exception):
    pass


class SmtpMailer:
    """Gmail SMTP with the sender's app password. Builds the message exactly as the guard checked it."""

    def __init__(self, user: str, password: str):
        self.user, self.password = user, password

    def send(self, m: dict) -> str:
        msg = EmailMessage()
        msg["From"] = f'{m["from"]["name"]} <{m["from"]["address"]}>'
        msg["To"] = f'{m["to"][0]["name"]} <{m["to"][0]["address"]}>'
        msg["Reply-To"] = m["replyTo"]
        msg["Subject"] = m["subject"]
        msg["Message-ID"] = m["messageId"]
        for k, v in (m.get("headers") or {}).items():
            msg[k] = v
        msg.set_content(m["text"])
        if m.get("ics"):                                 # a calendar invite (backup calendar, D98)
            msg.add_alternative(m["ics"], subtype="calendar", params={"method": "REQUEST"})
        try:
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=20) as s:
                s.login(self.user, self.password)
                refused = s.send_message(msg, from_addr=m["envelope"]["from"], to_addrs=m["envelope"]["to"])
        except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError) as e:
            raise PermanentSendError(type(e).__name__) from e
        if refused:
            raise PermanentSendError("recipient refused")
        return "250 OK"


@dataclass
class FakeMailer:
    """Records what would have been sent. `fail` is a list of exceptions to raise on the next calls."""
    sent: list[dict] = field(default_factory=list)
    fail: list[Exception] = field(default_factory=list)
    calls: int = 0

    def send(self, m: dict) -> str:
        self.calls += 1
        if self.fail:
            raise self.fail.pop(0)
        self.sent.append(m)
        return "250 fake"


@dataclass
class Tools:
    db: AgentDB
    mailer: Mailer
    voice: Voice
    guard_ctx: Callable[[], Ctx]              # read fresh each send (allowlist, kill switch, do-not-contact list)
    sender_address: str
    max_words: int
    alert: Callable[[str, list[str]], Any] = lambda title, lines: None
    now: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))

    # ── send_reply ───────────────────────────────────────────────────────────
    def send_reply(self, t: dict, body: str, *, kind: str, extra_allowed: list[str] | None = None) -> tuple[str, str]:
        tid = str(t["id"])
        fails = check_reply(body, company=t["company_name"], voice=self.voice, kind=kind, max_words=self.max_words,
                            extra_allowed=extra_allowed)
        if fails:
            self.db.action(tid, "send_reply", "Blocked by checks: " + "; ".join(fails), "blocked", detail={"fails": fails})
            self.escalate(t, "a reply failed the pre-send checks: " + "; ".join(fails))
            return "blocked", "; ".join(fails)
        ctx = self.guard_ctx()
        subject = t["first_subject"] if t["first_subject"].lower().startswith("re:") else f"Re: {t['first_subject']}"
        refs = list(t["thread_message_ids"] or [])
        m = {
            "from": {"name": self.voice.sender, "address": self.sender_address},
            "to": [{"name": " ".join(x for x in (t["first_name"], t["last_name"]) if x) or "there", "address": ctx.inbox or ""}],
            "replyTo": self.sender_address, "subject": subject, "text": body,
            "messageId": f"<{uuid.uuid4()}@{self.sender_address.split('@')[1]}>",
            "envelope": {"from": self.sender_address, "to": [ctx.inbox or ""]},
            "headers": {"In-Reply-To": t["last_inbound_message_id"] or t["first_message_id"], "References": " ".join(refs)},
        }
        try:
            assert_safe_send(m, ctx, intended=t["contact_email"])
        except SendBlocked as e:
            off = not ctx.enabled
            self.db.action(tid, "send_reply", f"Not sent: {e}", "blocked", detail={"guard": str(e), "kill_switch": off})
            if not off:                         # the kill switch is a choice, not an incident
                self.escalate(t, f"the send guard blocked a reply: {e}")
            return ("skipped" if off else "blocked"), str(e)
        for attempt in (1, 2):                  # timeout: retry once, then skip and log (retry table)
            try:
                self.mailer.send(m)
                break
            except PermanentSendError as e:     # bad address / rejected: skip, log, don't block the pipeline
                self.db.action(tid, "send_reply", f"Skipped: provider refused ({e})", "blocked")
                return "skipped", str(e)
            except (TimeoutError, socket.timeout, smtplib.SMTPServerDisconnected, OSError) as e:
                if attempt == 2:
                    self.db.action(tid, "send_reply", f"Skipped after a retry: {type(e).__name__}", "blocked")
                    return "skipped", type(e).__name__
        self.db.store_outbound(tid, subject=subject, body=body, message_id=m["messageId"],
                               in_reply_to=m["headers"]["In-Reply-To"])
        self.db.update_thread(tid, thread_message_ids=refs + [m["messageId"]])
        t["thread_message_ids"] = refs + [m["messageId"]]
        self.db.action(tid, "send_reply", {"answer": "Answered the question", "decline": "Sent a short acknowledgement",
                                          "offer": "Offered times", "confirm": "Confirmed the meeting",
                                          "holding": "Sent a holding reply", "clarify": "Asked for a specific time"}.get(kind, "Sent"),
                       detail={"words": len(body.split())})
        log.info("reply_sent", kind=kind)
        return "sent", m["messageId"]

    # ── the invite email (backup calendar) ──────────────────────────────────
    def send_invite(self, *, event_id, start, end, title, attendees) -> None:
        from .calendar import CalendarPermanent, fmt_ist, ics
        ctx = self.guard_ctx()
        m = {"from": {"name": self.voice.sender, "address": self.sender_address},
             "to": [{"name": "", "address": attendees[0] if attendees else ""}], "replyTo": self.sender_address,
             "subject": f"Invitation: {title} @ {fmt_ist(start)}",
             "text": f"{title}\n{fmt_ist(start)} (30 minutes)\nWith {self.voice.sign_off}",
             "messageId": f"<{uuid.uuid4()}@{self.sender_address.split('@')[1]}>",
             "envelope": {"from": self.sender_address, "to": list(attendees)},
             "ics": ics(event_id=event_id, start=start, end=end, title=title, organizer=self.sender_address,
                        attendee=attendees[0] if attendees else "", domain=self.sender_address.split("@")[1])}
        try:
            assert_safe_send(m, ctx)
        except SendBlocked as e:
            raise CalendarPermanent(f"invite blocked by the send guard: {e}") from e
        try:
            self.mailer.send(m)
        except PermanentSendError as e:
            raise CalendarPermanent(f"invite refused: {e}") from e
        except (TimeoutError, socket.timeout, smtplib.SMTPServerDisconnected, OSError) as e:
            from .calendar import CalendarTimeout
            raise CalendarTimeout(type(e).__name__) from e

    # ── update_crm ───────────────────────────────────────────────────────────
    def update_crm(self, t: dict, outcome: str) -> str:
        try:
            self.db.update_thread(str(t["id"]), crm_logged=True, crm_outcome=outcome)
        except Exception as e:  # noqa: BLE001
            self.db.action(str(t["id"]), "update_crm", f"Failed: {type(e).__name__}", "blocked")
            return "failed"
        self.db.action(str(t["id"]), "update_crm", f"Logged: {outcome.replace('_', ' ')}")
        return "logged"

    # ── escalate_to_human ────────────────────────────────────────────────────
    def escalate(self, t: dict, reason: str) -> str:
        self.db.update_thread(str(t["id"]), escalated=True, escalation_reason=reason[:300], status="escalated")
        self.db.action(str(t["id"]), "escalate_to_human", reason[:300], "escalated")
        try:
            self.alert("Reply agent: a conversation needs a human",
                       [f"Company: {t['company_name']}", f"Why: {reason}", f"Thread: {t['id']}"])
        except Exception as e:  # noqa: BLE001  (an alert failure never stops the agent)
            log.error("escalation_alert_failed", error=type(e).__name__)
        return "escalated"

    def silence_due(self, minutes: int) -> datetime:
        return self.now() + timedelta(minutes=minutes)
