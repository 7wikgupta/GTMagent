"""Sequence 2: scheduling, on LangGraph (D82). One graph run per prospect reply; the state object lives on the
threads row (004) and in LangGraph's Postgres checkpointer (thread_id = threads.id). Every node reads the row
first and writes back after, so a retry reruns only the failed step.

check_calendar → offer 3 free slots → wait → the reply:
  confirms → book_meeting → confirm → update_crm → end
  counter-proposes → record rejected slots, reply_round + 1 → check_calendar (never re-offer a rejected slot)
  cap reached → holding reply + escalate_to_human
"""
from __future__ import annotations

import operator
from datetime import datetime, time, timedelta, timezone
from typing import Annotated, Any, Callable, TypedDict
from zoneinfo import ZoneInfo

from langgraph.graph import END, START, StateGraph

from ..config import AgentCfg
from ..log import log
from .calendar import (IST, Calendar, CalendarPermanent, CalendarTimeout, event_id_for, fmt_ist, free_slots, is_free, iso,
                       pick_offers, why_not_bookable)
from .classify import Reading
from .db import AgentDB
from .guard import SendBlocked, assert_safe_invite
from .tools import Tools

TOOL_DESCRIPTIONS = {
    "check_calendar": "Checks whether one slot (IST) is free on the demo calendar, or lists free 30-minute slots in a "
                      "window. Use when the prospect is interested and we need times to offer, or when they propose or "
                      "confirm a time. Not for listing upcoming meetings, nor for dates in the past or over 30 days out. "
                      "Returns free / busy / no-calendar-access, or a list of free slots.",
    "book_meeting": "Creates a 30-minute event at a confirmed time and sends the invite (to the test inbox only). Use only "
                    "after the prospect clearly confirmed a time we offered or that check_calendar returned free. Not for "
                    "tentative or vague agreement. Returns booked (event id) / slot no longer free / failed.",
}
CAL_RETRIES = 3          # check_calendar and book_meeting timeouts (retry table)


class S(TypedDict, total=False):
    thread_id: str
    label: str
    proposed: dict | None
    timezone: str | None
    # the state object (mirrors threads)
    calendar_checked: bool
    times_proposed: list[str]
    times_rejected: list[str]
    reply_round: int
    meeting_status: str
    confirmed_time: str | None
    prospect_timezone: str | None
    crm_logged: bool
    escalated: bool
    # this run
    candidate: str | None
    note: str | None
    slots: list[str]
    reason: str
    clarify: bool
    steps: Annotated[list[str], operator.add]


class Scheduler:
    def __init__(self, *, db: AgentDB, tools: Tools, calendar: Calendar | None, cfg: AgentCfg, invitee: Callable[[], str | None],
                 now: Callable[[], datetime], checkpointer: Any = None):
        self.db, self.tools, self.cal, self.cfg, self.invitee, self.now = db, tools, calendar, cfg, invitee, now
        self.graph = self._build().compile(checkpointer=checkpointer)
        self.checkpointer = checkpointer

    # ── helpers ─────────────────────────────────────────────────────────────
    def _t(self, s: S) -> dict:
        return self.db.thread(s["thread_id"])

    def _save(self, s: S, **fields) -> dict:
        self.db.update_thread(s["thread_id"], **fields)
        return fields

    def _cal(self, fn, what: str, s: S):
        """Retry table for check_calendar: timeout → up to 3 retries, then escalate."""
        if self.cal is None:
            return None, "no calendar access"
        for attempt in range(1 + CAL_RETRIES):
            try:
                out = fn()
                if attempt:
                    self.db.action(s["thread_id"], "check_calendar", f"Succeeded after {attempt} retr{'y' if attempt == 1 else 'ies'}",
                                   detail={"retries": attempt})
                return out, None
            except CalendarTimeout:
                self.db.action(s["thread_id"], "check_calendar", f"Timed out ({what}), attempt {attempt + 1}", "blocked",
                               detail={"retries": attempt})
            except CalendarPermanent as e:
                return None, f"calendar error: {e}"
        return None, f"the calendar timed out {1 + CAL_RETRIES} times ({CAL_RETRIES} retries)"

    def _resolve(self, s: S) -> str | None:
        """The exact time the prospect means, in UTC ISO; None if they gave no specific time."""
        p = s.get("proposed") or {}
        offered = s.get("times_proposed") or []
        n = p.get("chosen_offer")
        if n and 1 <= int(n) <= len(offered):
            return offered[int(n) - 1]
        if not p.get("time"):
            return None
        tz = ZoneInfo(s.get("timezone") or s.get("prospect_timezone") or "Asia/Kolkata")
        try:
            hh, mm = (int(x) for x in str(p["time"]).split(":")[:2])
            if p.get("date"):
                d = datetime.fromisoformat(str(p["date"])).date()
            elif offered:                      # "3pm works": the day of our first offered slot, in their timezone
                d = datetime.fromisoformat(offered[0]).astimezone(tz).date()
            else:
                return None
            return iso(datetime.combine(d, time(hh, mm), tz))
        except (ValueError, TypeError):
            return None

    # ── nodes ───────────────────────────────────────────────────────────────
    def load(self, s: S) -> S:
        t = self._t(s)
        if s.get("timezone") and s.get("timezone") != t["prospect_timezone"]:
            self.db.update_thread(s["thread_id"], prospect_timezone=s["timezone"])
        return {"calendar_checked": t["calendar_checked"], "times_proposed": list(t["times_proposed"] or []),
                "times_rejected": list(t["times_rejected"] or []), "reply_round": t["reply_round"],
                "meeting_status": t["meeting_status"], "confirmed_time": iso(t["confirmed_time"]) if t["confirmed_time"] else None,
                "prospect_timezone": s.get("timezone") or t["prospect_timezone"], "crm_logged": t["crm_logged"],
                "escalated": t["escalated"], "candidate": None, "note": None, "clarify": s.get("label") == "vague_time",
                "steps": ["load"]}

    def resolve(self, s: S) -> S:
        cand = self._resolve(s)
        out: S = {"candidate": cand, "steps": ["resolve"]}
        rejected, rnd = list(s.get("times_rejected") or []), s.get("reply_round") or 0
        if s.get("label") == "counter_proposes":
            rejected = sorted(set(rejected) | set(s.get("times_proposed") or []))     # "none of those work"
            rnd += 1
            out.update(self._save(s, times_rejected=rejected, reply_round=rnd))
            self.db.action(s["thread_id"], "Counter-proposal", f"Round {rnd} of {self.cfg.counter_proposal_cap}; "
                           f"{len(s.get('times_proposed') or [])} offered slot(s) marked rejected")
            out.update(times_rejected=rejected, reply_round=rnd)
        if cand is None:
            d = (s.get("proposed") or {}).get("date")
            try:
                far = d and datetime.combine(datetime.fromisoformat(str(d)).date(), time(12), IST) > \
                    self.now() + timedelta(days=self.cfg.max_days_ahead)
            except ValueError:
                far = False
            if far:
                out["note"] = "I can only book up to 30 days ahead, so here are some nearer times."
            return out
        slot = datetime.fromisoformat(cand)
        abroad = bool(s.get("timezone") or s.get("prospect_timezone")) and \
            (s.get("timezone") or s.get("prospect_timezone")) != "Asia/Kolkata"
        why = why_not_bookable(slot, self.cfg, self.now(), abroad=abroad)
        if why:
            words = {"more than": "I can only book up to 30 days ahead, so here are some nearer times.",
                     "outside": f"{fmt_ist(slot)} is outside the hours I can book (weekdays, 10:00–18:00 IST), so here are "
                                "some times that are.",
                     "on a weekend": "That falls on a weekend, so here are some weekday times."}
            out["note"] = next((v for k, v in words.items() if why.startswith(k)), "Here are some other times that work.")
            out["candidate"] = None
            self.db.action(s["thread_id"], "check_calendar", f"{fmt_ist(slot)} not bookable: {why}", "silent")
            return out
        free, err = self._cal(lambda: is_free(self.cal, slot, self.cfg), "one slot", s)
        if err:
            out.update(candidate=None, reason=err)
            return out
        self.db.action(s["thread_id"], "check_calendar", f"{fmt_ist(slot)}: {'free' if free else 'busy'}")
        if not free:
            out.update(candidate=None, note="That time has just been taken, sorry. Here are some others.")
        return out

    def check_calendar(self, s: S) -> S:
        exclude = set(s.get("times_rejected") or [])
        slots, err = self._cal(lambda: free_slots(self.cal, self.cfg, self.now(), exclude=exclude), "free slots", s)
        if err:
            return {"reason": err, "slots": [], "steps": ["check_calendar"]}
        picks = [iso(x) for x in pick_offers(slots, self.cfg.slots_to_offer)]
        self.db.action(s["thread_id"], "check_calendar", f"{len(slots)} free slots; offering {len(picks)}",
                       detail={"offered": picks})
        return {"slots": picks, "calendar_checked": True, "steps": ["check_calendar"],
                **self._save(s, calendar_checked=True)}

    def offer(self, s: S) -> S:
        t = self._t(s)
        body, extra = self.tools.voice.offer(first_name=t["first_name"], company=t["company_name"],
                                             slots=[fmt_ist(datetime.fromisoformat(x)) for x in s["slots"]], note=s.get("note"),
                                             clarify=bool(s.get("clarify")))
        status, why = self.tools.send_reply(t, body, kind="clarify" if s.get("clarify") else "offer", extra_allowed=extra)
        if status != "sent":
            return {"steps": ["offer"], "reason": f"offer not sent: {why}"}
        saved = self._save(s, times_proposed=s["slots"], meeting_status="pending_confirmation", status="waiting",
                           follow_up_due_at=self.now() + timedelta(minutes=self.cfg.silence_minutes))
        return {"times_proposed": s["slots"], "meeting_status": "pending_confirmation", "steps": ["offer"],
                **{k: v for k, v in saved.items() if k in ("times_proposed",)}}

    def book(self, s: S) -> S:
        """book_meeting: invite guard first (no API call if it fails), once per thread, idempotent retries."""
        tid, slot = s["thread_id"], datetime.fromisoformat(s["candidate"])
        t = self._t(s)
        if self.db.c.execute("select 1 from meetings where thread_id = %s", (tid,)).fetchone():
            return {"reason": "a meeting already exists for this thread", "steps": ["book"]}
        attendees = [a for a in [self.invitee()] if a]
        try:
            assert_safe_invite(attendees, self.tools.guard_ctx(), intended=t["contact_email"])
        except SendBlocked as e:
            self.db.action(tid, "book_meeting", f"Blocked before the calendar call: {e}", "blocked")
            return {"reason": f"the invite guard blocked the booking: {e}", "steps": ["book"]}
        eid = event_id_for(tid)
        for attempt in range(1 + CAL_RETRIES):
            try:
                self.cal.insert_event(event_id=eid, start=slot, end=slot + timedelta(minutes=self.cfg.slot_minutes),
                                      title=f"{self.cfg.meeting_title}: {t['company_name']}", attendees=attendees)
                break
            except CalendarPermanent as e:                         # abort immediately, zero retries
                self.db.action(tid, "book_meeting", f"Aborted: {e} (no retry)", "blocked", detail={"retries": attempt})
                return {"reason": f"booking aborted: {e}", "steps": ["book"]}
            except CalendarTimeout:
                self.db.action(tid, "book_meeting", f"Timed out, attempt {attempt + 1}", "blocked", detail={"retries": attempt})
        else:
            return {"reason": f"booking timed out {1 + CAL_RETRIES} times", "steps": ["book"]}
        self.db.c.execute("insert into meetings (thread_id, starts_at, invite_sent, calendar_event_id, calendar_status) "
                          "values (%s, %s, true, %s, 'confirmed') on conflict (thread_id) do nothing", (tid, slot, eid))
        self.db.action(tid, "book_meeting", f"Booked {fmt_ist(slot)}", detail={"event_id": eid})
        saved = self._save(s, meeting_status="confirmed", confirmed_time=slot, follow_up_due_at=None)
        return {"meeting_status": "confirmed", "confirmed_time": iso(slot), "steps": ["book"],
                **{k: v for k, v in saved.items() if k == "meeting_status"}}

    def confirm(self, s: S) -> S:
        t = self._t(s)
        body, extra = self.tools.voice.confirm(first_name=t["first_name"], company=t["company_name"],
                                               when=fmt_ist(datetime.fromisoformat(s["confirmed_time"])))
        self.tools.send_reply(t, body, kind="confirm", extra_allowed=extra)   # skipped/failed: logged; booking stands
        return {"steps": ["confirm"]}

    def crm(self, s: S) -> S:
        if self.tools.update_crm(self._t(s), "meeting_booked") != "logged":
            return {"reason": "the meeting is booked but the CRM update failed; log it by hand", "steps": ["crm"]}
        self._save(s, status="meeting_booked")
        return {"crm_logged": True, "steps": ["crm"]}

    def holding(self, s: S) -> S:
        t = self._t(s)
        body, extra = self.tools.voice.holding(first_name=t["first_name"], company=t["company_name"])
        self.tools.send_reply(t, body, kind="holding", extra_allowed=extra)
        return {"reason": f"{self.cfg.counter_proposal_cap} counter-proposals without a time; holding reply sent",
                "steps": ["holding"]}

    def escalate(self, s: S) -> S:
        self.tools.escalate(self._t(s), s.get("reason") or "scheduling needs a person")
        return {"escalated": True, "steps": ["escalate"]}

    # ── edges ───────────────────────────────────────────────────────────────
    def _after_load(self, s: S) -> str:
        if s.get("label") in ("confirms", "counter_proposes"):
            return "resolve"
        return "check_calendar"

    def _after_resolve(self, s: S) -> str:
        if s.get("reason"):
            return "escalate"
        if s.get("candidate"):
            return "book"
        if s.get("label") == "counter_proposes" and (s.get("reply_round") or 0) >= self.cfg.counter_proposal_cap:
            return "holding"
        return "check_calendar"

    def _ok(self, nxt: str) -> Callable[[S], str]:
        return lambda s: "escalate" if s.get("reason") else nxt

    def _build(self) -> StateGraph:
        g = StateGraph(S)
        for name in ("load", "resolve", "check_calendar", "offer", "book", "confirm", "crm", "holding", "escalate"):
            g.add_node(name, getattr(self, name))
        g.add_edge(START, "load")
        g.add_conditional_edges("load", self._after_load, ["resolve", "check_calendar"])
        g.add_conditional_edges("resolve", self._after_resolve, ["book", "check_calendar", "holding", "escalate"])
        g.add_conditional_edges("check_calendar", self._ok("offer"), ["offer", "escalate"])
        g.add_conditional_edges("offer", self._ok("end"), {"end": END, "escalate": "escalate"})
        g.add_conditional_edges("book", self._ok("confirm"), ["confirm", "escalate"])
        g.add_edge("confirm", "crm")
        g.add_conditional_edges("crm", self._ok("end"), {"end": END, "escalate": "escalate"})
        g.add_edge("holding", "escalate")
        g.add_edge("escalate", END)
        return g

    def run(self, t: dict, r: Reading) -> dict:
        cfg = {"configurable": {"thread_id": str(t["id"])}}
        out = self.graph.invoke({"thread_id": str(t["id"]), "label": r.label, "proposed": r.proposed, "timezone": r.timezone,
                                 "reason": "", "slots": [], "steps": []}, cfg)
        log.info("scheduling_run", steps=out.get("steps"))
        return out


def postgres_checkpointer(dsn: str) -> Any:
    """LangGraph's checkpointer on our database, on its own connection (it pipelines queries, so it can't share the
    agent's). Its tables get row-level security like every other table."""
    import psycopg
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg.rows import dict_row
    conn = psycopg.connect(dsn, autocommit=True, prepare_threshold=None, row_factory=dict_row)
    cp = PostgresSaver(conn)
    cp.setup()
    for tbl in ("checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"):
        if conn.execute("select to_regclass(%s) is not null as ok", (f"public.{tbl}",)).fetchone()["ok"]:
            conn.execute(f"alter table {tbl} enable row level security")
    return cp
