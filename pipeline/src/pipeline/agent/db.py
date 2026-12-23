"""The agent's reads and writes. Each inbound reply is stored once (unique Message-ID) and claimed once."""
from __future__ import annotations

import json
import socket
from typing import Any

import psycopg

LOCK_KEY = 4_004_004          # pg advisory lock: only one worker (laptop or VM) runs at a time


def _j(v: Any) -> str:
    return json.dumps(v, default=str)


class AgentDB:
    def __init__(self, conn: psycopg.Connection):
        self.c = conn

    # ── worker lifecycle ────────────────────────────────────────────────────
    def take_lock(self) -> bool:
        return bool(self.c.execute("select pg_try_advisory_lock(%s) as ok", (LOCK_KEY,)).fetchone()["ok"])

    def beat(self, started_at, checked: bool = False) -> None:
        self.c.execute(
            """insert into agent_heartbeat (id, host, started_at, beat_at, last_check_at)
               values (1, %s, %s, now(), case when %s then now() end)
               on conflict (id) do update set host = excluded.host, started_at = excluded.started_at, beat_at = now(),
                 last_check_at = case when %s then now() else agent_heartbeat.last_check_at end""",
            (socket.gethostname()[:40], started_at, checked, checked))

    # ── threads ─────────────────────────────────────────────────────────────
    def sync_threads(self) -> int:
        """A thread for every first email Phase 3 sent, with that email stored as its first message."""
        rows = self.c.execute(
            """select s.message_id, s.sent_at, s.subject, s.body, d.id as draft_id, d.contact_id, d.company_id
               from email_sends s join drafts d on d.id = s.draft_id
               where s.state = 'sent' and not exists (select 1 from threads t where t.first_message_id = s.message_id)"""
        ).fetchall()
        for r in rows:
            with self.c.transaction():
                t = self.c.execute(
                    """insert into threads (company_id, contact_id, draft_id, first_message_id, first_subject, status,
                         thread_message_ids) values (%s, %s, %s, %s, %s, 'waiting', %s)
                       on conflict (first_message_id) do nothing returning id""",
                    (r["company_id"], r["contact_id"], r["draft_id"], r["message_id"], r["subject"], _j([r["message_id"]]))
                ).fetchone()
                if t:
                    self.c.execute(
                        """insert into messages (thread_id, direction, author, subject, body, sent_at, message_id,
                             processed_at) values (%s, 'outbound', 'human', %s, %s, coalesce(%s, now()), %s, now())""",
                        (t["id"], r["subject"], r["body"], r["sent_at"], r["message_id"]))
        return len(rows)

    def our_message_ids(self) -> set[str]:
        """Message-IDs of our emails in threads that are still open: the only things the inbox search looks for."""
        return {r["message_id"] for r in self.c.execute(
            """select m.message_id from messages m join threads t on t.id = m.thread_id
               where m.direction = 'outbound' and t.status not in ('closed', 'unsubscribed')""").fetchall()}

    def seen_message_ids(self) -> set[str]:
        return {r["message_id"] for r in self.c.execute("select message_id from messages where direction = 'inbound'").fetchall()}

    def thread_by_our_id(self, message_id: str) -> dict | None:
        return self.c.execute(
            """select t.* from threads t join messages m on m.thread_id = t.id
               where m.message_id = %s and m.direction = 'outbound'""", (message_id,)).fetchone()

    def thread(self, thread_id: str) -> dict:
        return self.c.execute(
            """select t.*, c.name as company_name, k.first_name, k.last_name, k.email as contact_email
               from threads t join companies c on c.id = t.company_id join contacts k on k.id = t.contact_id
               where t.id = %s""", (thread_id,)).fetchone()

    def update_thread(self, thread_id: str, **fields: Any) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k} = %s" for k in fields)
        vals = [_j(v) if isinstance(v, (list, dict)) else v for v in fields.values()]
        self.c.execute(f"update threads set {cols}, updated_at = now() where id = %s", (*vals, thread_id))

    def last_outbound(self, thread_id: str) -> dict | None:
        return self.c.execute("select * from messages where thread_id = %s and direction = 'outbound' "
                              "order by sent_at desc limit 1", (thread_id,)).fetchone()

    # ── inbound replies: stored once, claimed once ────────────────────────
    def store_inbound(self, thread_id: str, *, subject: str, body: str, sent_at, message_id: str, in_reply_to: str | None
                      ) -> str | None:
        row = self.c.execute(
            """insert into messages (thread_id, direction, author, subject, body, sent_at, message_id, in_reply_to)
               values (%s, 'inbound', 'prospect', %s, %s, coalesce(%s, now()), %s, %s)
               on conflict (message_id) do nothing returning id""",
            (thread_id, subject, body, sent_at, message_id, in_reply_to)).fetchone()
        return str(row["id"]) if row else None

    def claim(self, message_row_id: str) -> bool:
        return self.c.execute(
            "update messages set processing_started_at = now() where id = %s and processing_started_at is null "
            "returning id", (message_row_id,)).fetchone() is not None

    def done(self, message_row_id: str) -> None:
        self.c.execute("update messages set processed_at = now() where id = %s", (message_row_id,))

    def unclaimed(self) -> list[dict]:
        return self.c.execute("select * from messages where direction = 'inbound' and processing_started_at is null "
                              "order by sent_at").fetchall()

    def interrupted(self) -> list[dict]:
        """Claimed but never finished (the worker stopped mid-step). Never re-run: a human takes over."""
        return self.c.execute("select * from messages where direction = 'inbound' and processing_started_at is not null "
                              "and processed_at is null").fetchall()

    def store_outbound(self, thread_id: str, *, subject: str, body: str, message_id: str, in_reply_to: str | None,
                       author: str = "agent") -> None:
        self.c.execute(
            """insert into messages (thread_id, direction, author, subject, body, sent_at, message_id, in_reply_to,
                 processing_started_at, processed_at) values (%s, 'outbound', %s, %s, %s, now(), %s, %s, now(), now())""",
            (thread_id, author, subject, body, message_id, in_reply_to))

    # ── do-not-contact (fixed rule 2) ───────────────────────────────────────
    def do_not_contact(self) -> set[str]:
        return {r["email"] for r in self.c.execute("select email from do_not_contact").fetchall()}

    def add_do_not_contact(self, email: str, contact_id, reason: str, thread_id: str) -> None:
        self.c.execute("insert into do_not_contact (email, contact_id, reason, thread_id) values (lower(%s), %s, %s, %s) "
                       "on conflict (email) do nothing", (email, contact_id, reason, thread_id))

    # ── what /live shows ────────────────────────────────────────────────────
    def save_reading(self, message_row_id: str, r) -> None:
        self.c.execute(
            """insert into agent_readings (message_id, label, reason, quote, confidence, source)
               values (%s, %s, %s, %s, %s, %s) on conflict (message_id) do nothing""",
            (message_row_id, r.label, r.reason or r.label, r.quote, r.confidence, r.source))

    def action(self, thread_id: str | None, step: str, result: str, kind: str = "step", cost_inr: float = 0,
               detail: dict | None = None) -> None:
        self.c.execute("insert into agent_actions (thread_id, step, result, kind, cost_inr, detail) values (%s, %s, %s, %s, %s, %s)",
                       (thread_id, step, result[:300], kind, cost_inr, _j(detail or {})))
        if thread_id and cost_inr:
            self.c.execute("update threads set cost_inr = cost_inr + %s where id = %s", (cost_inr, thread_id))
