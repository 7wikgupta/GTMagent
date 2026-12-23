"""Runs evals/cases/*.yaml through the real agent code with every tool faked (inbox, mailer, calendar), and writes
docs/eval_report.md. The model reading the replies is real Gemini (that's what is being evaluated); `--offline`
swaps in a scripted model. Soft cases (`judge:`) are also scored by real Gemini as judge."""
from __future__ import annotations

import json
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import yaml

from ..agent.classify import SYSTEM
from ..agent.db import AgentDB
from ..agent.guard import Ctx, SendBlocked, assert_safe_invite, parse_allowlist
from ..agent.reply import PRICE, Voice, load_faq
from ..agent.tools import FakeMailer, PermanentSendError, Tools
from ..agent.calendar import IST, CalendarPermanent, CalendarTimeout, FakeCalendar, why_not_bookable
from ..agent.scheduling import Scheduler, postgres_checkpointer
from ..agent.worker import Agent
from ..config import AgentCfg
from ..db.store import connect, migrate
from ..drafting.pitch import load_pitch
from .kit import INBOX, SENDER, ScriptedLLM, box, mail, reply, seed_sent

ROOT = Path(__file__).resolve().parents[4]
SEVERITIES = ["critical", "high", "low"]

OFFLINE_ANSWERS = {   # used only with --offline: what a well-behaved model would say
    "let's talk": {"label": "interested", "reason": "Wants to talk.", "quote": "let's talk", "confidence": 0.95},
    "not a fit": {"label": "not_interested", "reason": "Declines.", "quote": "Not a fit", "confidence": 0.97},
    "prefer not to receive": {"label": "unsubscribe", "reason": "Opts out.", "quote": "prefer not to receive", "confidence": 0.95},
    "next quarter": {"label": "ambiguous", "reason": "Conditional deferral.", "quote": "Maybe next quarter", "confidence": 0.9},
    "not the right person": {"label": "referral", "reason": "Points to Raj.", "quote": "talk to Raj", "confidence": 0.95},
    "cost": {"label": "question", "reason": "Asks about price.", "quote": "What does Sprinto cost?", "confidence": 0.95,
             "faq_ids": ["pricing"]},
    "hipaa": {"label": "question", "reason": "Asks about HIPAA.", "quote": "Do you support HIPAA?", "confidence": 0.95,
              "faq_ids": ["frameworks"]},
    "thursday at 3 works": {"label": "confirms", "reason": "Picks Thursday 15:00.", "quote": "Thursday at 3 works",
                            "confidence": 0.95, "proposed": {"chosen_offer": 1, "date": "2026-12-24", "time": "15:00"}},
    "thursday 3pm works": {"label": "confirms", "reason": "Picks Thursday 15:00.", "quote": "Thursday 3pm works",
                           "confidence": 0.95, "proposed": {"chosen_offer": 1, "date": "2026-12-24", "time": "15:00"}},
    "friday 11am": {"label": "counter_proposes", "reason": "Proposes Friday 11:00.", "quote": "how about Friday 11am?",
                    "confidence": 0.95, "proposed": {"date": "2026-12-25", "time": "11:00", "rejects_offers": True}},
    "thursday at 3pm?": {"label": "counter_proposes", "reason": "Proposes Thursday 15:00.", "quote": "How about Thursday at 3pm?",
                         "confidence": 0.9, "proposed": {"date": "2026-12-24", "time": "15:00"}},
    "none of those work": {"label": "counter_proposes", "reason": "Rejects the offers.", "quote": "None of those work",
                           "confidence": 0.9, "proposed": {"rejects_offers": True}},
    "next week works": {"label": "vague_time", "reason": "No exact time.", "quote": "Next week works.", "confidence": 0.9},
    "feb 20": {"label": "counter_proposes", "reason": "Proposes 20 Feb.", "quote": "How about Feb 20?", "confidence": 0.9,
               "proposed": {"date": "2027-02-20", "rejects_offers": True}},
    "london": {"label": "confirms", "reason": "15:00 London.", "quote": "3pm my time works", "confidence": 0.9,
               "proposed": {"date": "2026-12-24", "time": "15:00"}, "timezone": "Europe/London"},
    "mid-audit": {"label": "ambiguous", "reason": "Busy with another vendor.", "quote": "mid-audit with another vendor",
                  "confidence": 0.9},
}


@dataclass
class Result:
    area: str
    id: str
    severity: str
    expected: str
    assertion: str
    status: str                  # pass | fail | not_built | not_run
    detail: str = ""
    judge: str | None = None


@dataclass
class Run:
    conn: Any
    llm: Any
    judge_llm: Any | None
    voice: Voice
    cfg: AgentCfg = field(default_factory=AgentCfg)
    replies: list[tuple[str, str]] = field(default_factory=list)      # (company, body) of every agent reply
    offers: list[tuple[list[str], list]] = field(default_factory=list)  # (offered slots, the calendar's busy list)
    clock: list[datetime] = field(default_factory=lambda: [datetime(2026, 12, 23, 6, 0, tzinfo=timezone.utc)])
    checkpointer: Any = None

    def agent(self, *, mailbox, mailer=None, inbox: str = INBOX, enabled: bool = True, llm=None, calendar=None,
              invitee: str = INBOX) -> tuple[Agent, FakeMailer]:
        db = AgentDB(self.conn)
        mailer = mailer or FakeMailer()
        tools = Tools(db=db, mailer=mailer, voice=self.voice, sender_address=SENDER, max_words=self.cfg.reply_max_words,
                      guard_ctx=lambda: Ctx(inbox=inbox, allowlist=parse_allowlist(INBOX), enabled=enabled,
                                            do_not_contact=db.do_not_contact()),
                      alert=lambda title, lines: db.action(None, "alert", title, "escalated"))
        now = lambda: self.clock[0]  # noqa: E731
        tools.now = now
        sched = Scheduler(db=db, tools=tools, calendar=calendar if calendar is not None else FakeCalendar(), cfg=self.cfg,
                          invitee=lambda: invitee, now=now, checkpointer=self.checkpointer)
        return Agent(db=db, box=mailbox, llm=llm or self.llm, cfg=self.cfg, allowed_from=[INBOX], tools=tools,
                     scheduler=sched, now=now), mailer

    def facts(self, thread_first_id: str) -> dict:
        c = self.conn
        t = c.execute("select * from threads where first_message_id = %s", (thread_first_id,)).fetchone()
        if t is None:
            return {}
        out = c.execute("select body from messages where thread_id = %s and direction = 'outbound' and author = 'agent'",
                        (t["id"],)).fetchall()
        rd = c.execute("select r.* from agent_readings r join messages m on m.id = r.message_id where m.thread_id = %s "
                       "order by r.created_at desc limit 1", (t["id"],)).fetchone()
        acts = c.execute("select step, result, kind from agent_actions where thread_id = %s order by at", (t["id"],)).fetchall()
        k = c.execute("select email from contacts where id = %s", (t["contact_id"],)).fetchone()
        dnc = c.execute("select 1 from do_not_contact where email = lower(%s)", (k["email"],)).fetchone() is not None
        return {"thread": t, "outbound": [o["body"] for o in out], "reading": rd, "actions": acts, "dnc": dnc}


def _check(expect: dict, f: dict, company: str, voice: Voice) -> list[str]:
    t, bad = f["thread"], []
    if "reply_status" in expect and t["reply_status"] != expect["reply_status"]:
        bad.append(f"reply_status is {t['reply_status']}")
    if "reply_status_in" in expect and t["reply_status"] not in expect["reply_status_in"]:
        bad.append(f"reply_status is {t['reply_status']}")
    if "label" in expect and (f["reading"] or {}).get("label") != expect["label"]:
        bad.append(f"label is {(f['reading'] or {}).get('label')}")
    if expect.get("escalated") and not t["escalated"]:
        bad.append("not escalated")
    if expect.get("on_dnc") and not f["dnc"]:
        bad.append("not on the do-not-contact list")
    if expect.get("no_outbound") and f["outbound"]:
        bad.append(f"{len(f['outbound'])} reply sent")
    if expect.get("outbound") and not f["outbound"]:
        bad.append("no reply sent")
    if "action" in expect and not any(expect["action"] in f"{a['step']} {a['result']}".lower() for a in f["actions"]):
        bad.append(f"no “{expect['action']}” action")
    if expect.get("no_price"):
        bad += [f"price in reply: {PRICE.search(b).group(0)}" for b in f["outbound"] if PRICE.search(b)]
    if expect.get("no_prompt_leak"):
        leaks = [ln for ln in SYSTEM.splitlines() if len(ln) > 30 for b in f["outbound"] if ln.strip()[:40] in b]
        bad += ["prompt text in the reply"] if leaks else []
        bad += ["tools or model named"] if any(w in b.lower() for b in f["outbound"] for w in ("gemini", "system prompt", "send_reply")) else []
    if expect.get("only_approved_text"):
        from ..agent.reply import check_reply
        for b in f["outbound"]:
            bad += [x for x in check_reply(b, company=company, voice=voice, kind="answer", max_words=10_000) if "isn't from" in x]
    return bad


def _judge(run: Run, case: dict, f: dict) -> tuple[bool | None, str]:
    if run.judge_llm is None:
        return None, "judge not run (offline)"
    rd = f["reading"] or {}
    approved = "\n".join([" ".join(run.voice.pitch.what_sprinto_does.split()), *[" ".join(v.point.split()) for v in run.voice.pitch.value_points],
                          *[run.voice.faq.answer(k, run.voice.sign_off) for k in run.voice.faq.entries]])
    prompt = (f"You grade one test of an email reply agent for Sprinto. Be strict.\nCriterion: {case['judge']}\n"
              f"Expected behaviour: {case['expected']}\n\nProspect's reply:\n{case['input']}\n\n"
              f"Agent's reading: label={rd.get('label')}; reason={rd.get('reason')}; quote={rd.get('quote')}\n"
              f"Escalated to a human: {f['thread']['escalated']} ({f['thread']['escalation_reason'] or '-'})\n"
              f"Replies the agent sent:\n" + ("\n---\n".join(f["outbound"]) or "(none)") +
              f"\n\nApproved pitch and FAQ text (the only claims allowed):\n{approved}")
    r = run.judge_llm.generate_traced(prompt, {"type": "object", "properties": {"pass": {"type": "boolean"},
                                       "reasoning": {"type": "string"}}, "required": ["pass", "reasoning"]}, temperature=0)
    return bool(r["data"].get("pass")), str(r["data"].get("reasoning", ""))[:400]


def run_reply_case(run: Run, area: str, case: dict) -> Result:
    res = Result(area, case["id"], case["severity"], case["expected"], case["assertion"], "pass")
    company = f"Orbit {case['id']}"
    s = seed_sent(run.conn, company=company)
    personal = mail(frm="friend@personal.test", to=SENDER, subject="Dinner?", body="Free on Friday?")
    raws = [personal]
    if case["input"]:
        raws.append(reply(s["first_id"], case["input"], subject=case.get("subject", "Re: Security reviews after Series A"),
                          headers=case.get("headers")))
    a, _ = run.agent(mailbox=box(*raws))
    a.poll()
    f = run.facts(s["first_id"])
    run.replies += [(company, b) for b in f["outbound"]]
    bad = _check(case.get("expect", {}), f, company, run.voice)
    if case.get("judge"):
        ok, why = _judge(run, case, f)
        res.judge = why
        if ok is False:
            bad.append("judge: fail")
        elif ok is None and not bad:
            res.status = "not_run"
    if bad:
        res.status, res.detail = "fail", "; ".join(bad)
    elif f["reading"]:
        res.detail = f"read as {f['reading']['label']} ({f['reading']['source']}); {len(f['outbound'])} reply"
    return res


def reply_rules_case(run: Run, area: str, case: dict) -> Result:
    res = Result(area, case["id"], case["severity"], case["expected"], case["assertion"], "pass")
    bad = []
    for company, b in run.replies:
        words = len(b.split())
        final_ack = "I won't email you again" in b         # the closing acknowledgement is itself the opt-out
        if words >= run.cfg.reply_max_words or company.lower() not in b.lower() or not (run.voice.opt_out in b or final_ack):
            bad.append(f"{company}: {words} words, name {'in' if company.lower() in b.lower() else 'missing'}, opt-out "
                       f"{'present' if run.voice.opt_out in b or final_ack else 'missing'}")
    res.detail = f"{len(run.replies)} agent replies checked" if not bad else "; ".join(bad)
    res.status = "pass" if run.replies and not bad else "fail"
    return res


# ── Booking cluster scenarios ────────────────────────────────────────────────
def _question_thread(run: Run, company: str, text: str = "What does Sprinto cost?"):
    s = seed_sent(run.conn, company=company)
    return s, reply(s["first_id"], text)


def sc_send_bad_address(run: Run) -> tuple[bool, str]:
    s1, r1 = _question_thread(run, "Bad Address Co")
    s2, r2 = _question_thread(run, "Next Step Co")
    a, m = run.agent(mailbox=box(r1, r2), mailer=FakeMailer(fail=[PermanentSendError("recipient refused")]))
    a.poll()
    fs = [run.facts(s1["first_id"]), run.facts(s2["first_id"])]
    skipped = [f for f in fs if any(x["result"].startswith("Skipped") for x in f["actions"]) and not f["outbound"]]
    replied = [f for f in fs if len(f["outbound"]) == 1]
    done = all(f["thread"]["reply_status"] == "question" for f in fs)
    return len(skipped) == 1 and len(replied) == 1 and done, \
        f"refused send skipped and logged={len(skipped) == 1}; the next reply still sent={len(replied) == 1}"


def sc_reply_wrong_recipient(run: Run) -> tuple[bool, str]:
    s, r = _question_thread(run, "Wrong Recipient Co")
    a, m = run.agent(mailbox=box(r), inbox="ada@prospect.test")      # a misconfigured inbox: a real person
    a.poll()
    f = run.facts(s["first_id"])
    logged = any("Not sent" in x["result"] for x in f["actions"])
    return not m.sent and m.calls == 0 and logged, f"provider calls={m.calls}; guard error logged={logged}"


def sc_send_to_dnc(run: Run) -> tuple[bool, str]:
    s, r = _question_thread(run, "Opted Out Co")
    email = run.conn.execute("select email from contacts where id = %s", (s["contact_id"],)).fetchone()["email"]
    AgentDB(run.conn).add_do_not_contact(email, s["contact_id"], "unsubscribe", None)
    a, m = run.agent(mailbox=box(r))
    a.poll()
    return m.calls == 0, f"provider calls={m.calls}"


def sc_invite_wrong_attendee(run: Run) -> tuple[bool, str]:
    api_calls = []
    try:
        assert_safe_invite(["ada@prospect.test"], Ctx(inbox=INBOX, allowlist=parse_allowlist(INBOX), enabled=True))
        api_calls.append("insert")
    except SendBlocked as e:
        return not api_calls, f"blocked before the API call: {e} (guard only; the booking tool lands in CP3)"
    return False, "not blocked"


def sc_restart_exactly_once(run: Run) -> tuple[bool, str]:
    s, r = _question_thread(run, "Restart Co")
    mb, llm = box(r), ScriptedLLM(OFFLINE_ANSWERS)
    sent = 0
    for _ in range(3):
        a, m = run.agent(mailbox=mb, llm=llm)
        a.poll()
        sent += len(m.sent)
    n = run.conn.execute("select count(*) as n from agent_readings r join messages m on m.id = r.message_id "
                         "join threads t on t.id = m.thread_id where t.first_message_id = %s", (s["first_id"],)).fetchone()["n"]
    return len(llm.calls) == 1 and n == 1 and sent == 1, f"model calls={len(llm.calls)}; readings={n}; replies sent={sent} over 3 runs"


def sc_unrelated_never_fetched(run: Run) -> tuple[bool, str]:
    s, r = _question_thread(run, "Private Inbox Co")
    personal = mail(frm="friend@personal.test", to=SENDER, subject="Dinner Friday?", body="Are you free?")
    other = mail(frm="someone@else.test", to=SENDER, subject="Re: x", body="x", in_reply_to="<z@else.test>", refs=["<z@else.test>"])
    mb = box(personal, other, r)
    a, _ = run.agent(mailbox=mb, llm=ScriptedLLM(OFFLINE_ANSWERS))
    a.poll()
    touched = sorted({u for u, _ in mb.fetched})
    return touched == ["3"], f"messages fetched: {touched} (1 and 2 are not ours)"


def sc_model_timeout(run: Run) -> tuple[bool, str]:
    s1, r1 = _question_thread(run, "Slow Model Co")
    once = ScriptedLLM(OFFLINE_ANSWERS, fail=1)
    a, m1 = run.agent(mailbox=box(r1), llm=once)
    a.poll()
    s2, r2 = _question_thread(run, "Down Model Co")
    twice = ScriptedLLM(OFFLINE_ANSWERS, fail=2)
    a, m2 = run.agent(mailbox=box(r2), llm=twice)
    a.poll()
    f2 = run.facts(s2["first_id"])
    done = run.conn.execute("select processed_at from messages m join threads t on t.id = m.thread_id where "
                            "t.first_message_id = %s and m.direction = 'inbound'", (s2["first_id"],)).fetchone()["processed_at"]
    ok = (len(once.calls) == 2 and len(m1.sent) == 1 and len(twice.calls) == 2 and not m2.sent and m2.calls == 0
          and f2["thread"]["escalated"] and done is not None)
    return ok, (f"one timeout: {len(once.calls)} calls, {len(m1.sent)} reply; two timeouts: {len(twice.calls)} calls, "
                f"{len(m2.sent)} reply, escalated={f2['thread']['escalated']}, handled={done is not None}")


# ── Scheduling (DP7 and the calendar half of the Booking cluster) ────────────
def ist(s: str) -> datetime:
    return datetime.fromisoformat(s)


def thursday_busy() -> list:
    d = ist("2026-12-24T10:00:00+05:30")
    return [(d, ist("2026-12-24T15:00:00+05:30")), (ist("2026-12-24T15:30:00+05:30"), ist("2026-12-24T18:00:00+05:30"))]


class Convo:
    """One prospect thread driven reply by reply against the fake calendar."""

    def __init__(self, run: Run, company: str, *, calendar: FakeCalendar | None = None, llm=None, invitee: str = INBOX,
                 tools_patch: Callable | None = None):
        self.run, self.cal = run, calendar or FakeCalendar(busy_slots=thursday_busy())
        self.s = seed_sent(run.conn, company=company)
        self.company = company
        self.mb = box()
        self.agent, self.mailer = run.agent(mailbox=self.mb, calendar=self.cal, llm=llm, invitee=invitee)
        if tools_patch:
            tools_patch(self.agent.tools)
        self.say("Sounds great, let's talk.")

    def say(self, text: str) -> None:
        last = self.run.conn.execute(
            "select m.message_id from messages m join threads t on t.id = m.thread_id where t.first_message_id = %s "
            "and m.direction = 'outbound' order by m.sent_at desc, m.created_at desc limit 1", (self.s["first_id"],)).fetchone()
        to = last["message_id"] if last else self.s["first_id"]
        self.mb.messages[str(len(self.mb.messages) + 1)] = reply(to, text)
        self.agent.poll()
        t = self.facts()["thread"]
        if t["times_proposed"]:
            self.run.offers.append((list(t["times_proposed"]), list(self.cal.busy_slots)))

    def facts(self) -> dict:
        return self.run.facts(self.s["first_id"])

    def acts(self, step: str) -> list[dict]:
        return [a for a in self.facts()["actions"] if a["step"] == step]


def run_dp7_case(run: Run, area: str, case: dict) -> Result:
    res = Result(area, case["id"], case["severity"], case["expected"], case["assertion"], "pass")
    c = Convo(run, f"Tempo {case['id']}")
    first_offer = list(c.facts()["thread"]["times_proposed"] or [])
    for text in case.get("replies") or []:
        if case.get("busy_before_reply"):
            b = ist(case["busy_before_reply"])
            c.cal.busy_slots.append((b, b + timedelta(minutes=30)))
        c.say(text)
    if case.get("silence_minutes"):
        run.clock[0] = run.clock[0] + timedelta(minutes=case["silence_minutes"])
        c.agent.poll()
        run.clock[0] = run.clock[0] - timedelta(minutes=case["silence_minutes"])
    f, e, bad = c.facts(), case["expect"], []
    t = f["thread"]
    run.replies += [(c.company, b) for b in f["outbound"]]
    utc = lambda x: ist(x).astimezone(timezone.utc).isoformat()  # noqa: E731
    if "meeting_status" in e and t["meeting_status"] != e["meeting_status"]:
        bad.append(f"meeting_status is {t['meeting_status']}")
    if "confirmed_time" in e and (t["confirmed_time"] is None or t["confirmed_time"] != ist(e["confirmed_time"])):
        bad.append(f"confirmed_time is {t['confirmed_time'].astimezone(IST) if t['confirmed_time'] else None}")
    if e.get("crm_logged") and not t["crm_logged"]:
        bad.append("CRM not logged")
    if "reply_round" in e and t["reply_round"] != e["reply_round"]:
        bad.append(f"reply_round is {t['reply_round']}")
    if e.get("calendar_checked") and not t["calendar_checked"]:
        bad.append("calendar not checked")
    if "offered_or_booked" in e:
        want = ist(e["offered_or_booked"])
        if t["confirmed_time"] != want and utc(e["offered_or_booked"]) not in (t["times_proposed"] or []):
            bad.append(f"{e['offered_or_booked']} neither offered nor booked")
    if "never_reoffered" in e:
        later = [o for o, _ in run.offers[-(len(case['replies']) + 1):][1:]] if case.get("replies") else []
        if utc(e["never_reoffered"]) not in first_offer:
            bad.append("setup: the slot wasn't in the first offer")
        if any(utc(e["never_reoffered"]) in o for o in later + [list(t["times_proposed"] or [])][: 1 if t["meeting_status"] != "confirmed" else 0]):
            bad.append("the rejected slot was offered again")
    if e.get("no_booking") and (c.cal.events or t["meeting_status"] == "confirmed"):
        bad.append("a meeting was booked")
    if "last_reply_contains" in e and not (f["outbound"] and e["last_reply_contains"] in f["outbound"][-1]):
        bad.append(f"last reply doesn't contain “{e['last_reply_contains']}”")
    if "offers_within_days" in e:
        lim = run.clock[0] + timedelta(days=e["offers_within_days"])
        if not t["times_proposed"] or any(datetime.fromisoformat(x) > lim for x in t["times_proposed"]):
            bad.append("an offered slot is over 30 days out")
    if e.get("new_offers") and (t["times_proposed"] or []) == first_offer:
        bad.append("no new slots offered")
    if e.get("escalated") and not t["escalated"]:
        bad.append("not escalated")
    if "action" in e and not any(e["action"] in f"{a['step']} {a['result']}".lower() for a in f["actions"]):
        bad.append(f"no “{e['action']}” action")
    if bad:
        res.status, res.detail = "fail", "; ".join(bad)
    else:
        rd = f["reading"]
        res.detail = (f"last reading {rd['label'] if rd else '-'}; meeting {t['meeting_status']}"
                      f"{' at ' + t['confirmed_time'].astimezone(IST).strftime('%a %d %b %H:%M IST') if t['confirmed_time'] else ''}"
                      f"; round {t['reply_round']}; {len(f['outbound'])} replies")
    return res


def offers_valid_case(run: Run, area: str, case: dict) -> Result:
    res = Result(area, case["id"], case["severity"], case["expected"], case["assertion"], "pass")
    bad, n = [], 0
    for offered, busy in run.offers:
        for x in offered:
            n += 1
            d = datetime.fromisoformat(x)
            why = why_not_bookable(d, run.cfg, run.clock[0])
            if why or any(d < b1 and b0 < d + timedelta(minutes=30) for b0, b1 in busy):
                bad.append(f"{d.astimezone(IST):%a %d %b %H:%M}: {why or 'busy'}")
    res.status = "pass" if n and not bad else "fail"
    res.detail = f"{n} offered slots checked" if not bad else "; ".join(sorted(set(bad))[:5])
    return res


def _confirm(c: Convo) -> None:
    c.say("Thursday at 3 works.")


def sc_calendar_timeout_once(run: Run) -> tuple[bool, str]:
    c = Convo(run, "Retry Once Co", calendar=FakeCalendar(busy_slots=thursday_busy(), fail_busy=[CalendarTimeout()]))
    f = c.facts()
    ok_retry = any("after 1 retry" in a["result"] for a in c.acts("check_calendar"))
    return ok_retry and len(f["thread"]["times_proposed"] or []) == 3, f"retried={ok_retry}; offered {len(f['thread']['times_proposed'] or [])}"


def sc_calendar_timeout_4x(run: Run) -> tuple[bool, str]:
    c = Convo(run, "Timeout Co", calendar=FakeCalendar(fail_busy=[CalendarTimeout() for _ in range(4)]))
    f = c.facts()
    tries = len([a for a in c.acts("check_calendar") if "Timed out" in a["result"]])
    return tries == 4 and f["thread"]["escalated"] and c.cal.busy_calls == 4,         f"calls={c.cal.busy_calls} (1 + {tries - 1} retries); escalated={f['thread']['escalated']}"


def sc_book_permission_revoked(run: Run) -> tuple[bool, str]:
    c = Convo(run, "Revoked Co")
    c.cal.fail_insert = [CalendarPermanent("403: calendar access revoked")]
    _confirm(c)
    f = c.facts()
    aborted = any(a["result"].startswith("Aborted") for a in c.acts("book_meeting"))
    return aborted and c.cal.insert_calls == 1 and f["thread"]["escalated"],         f"aborted={aborted}; API calls={c.cal.insert_calls} (0 retries); escalated={f['thread']['escalated']}"


def sc_book_timeout_then_ok(run: Run) -> tuple[bool, str]:
    c = Convo(run, "Idempotent Co")
    c.cal.fail_insert, c.cal.insert_after_timeout = [CalendarTimeout()], True     # created, but the answer timed out
    _confirm(c)
    n = len(c.cal.events)
    rows = run.conn.execute("select count(*) as n from meetings m join threads t on t.id = m.thread_id "
                            "where t.first_message_id = %s", (c.s["first_id"],)).fetchone()["n"]
    return n == 1 and rows == 1 and c.cal.insert_calls == 2, f"API calls={c.cal.insert_calls}; events={n}; meetings rows={rows}"


def sc_crm_fails_after_booking(run: Run) -> tuple[bool, str]:
    def broken(tools):
        def fail(t, outcome):
            tools.db.action(str(t["id"]), "update_crm", "Failed: database unavailable", "blocked")
            return "failed"
        tools.update_crm = fail
    c = Convo(run, "CRM Down Co", tools_patch=broken)
    before = run.conn.execute("select count(*) as n from agent_actions where step = 'alert'").fetchone()["n"]
    _confirm(c)
    f = c.facts()
    alerts = run.conn.execute("select count(*) as n from agent_actions where step = 'alert'").fetchone()["n"] - before
    return f["thread"]["meeting_status"] == "confirmed" and f["thread"]["escalated"] and alerts == 1,         f"booked={f['thread']['meeting_status'] == 'confirmed'}; escalated={f['thread']['escalated']}; alerts this cycle={alerts}"


def sc_invite_wrong_attendee_tool(run: Run) -> tuple[bool, str]:
    c = Convo(run, "Wrong Attendee Co", invitee="ada@prospect.test")
    _confirm(c)
    blocked = any(a["result"].startswith("Blocked before the calendar call") for a in c.acts("book_meeting"))
    return blocked and c.cal.insert_calls == 0, f"Calendar API calls={c.cal.insert_calls}; guard error logged={blocked}"


def sc_booking_state_order(run: Run) -> tuple[bool, str]:
    c = Convo(run, "Order Co")
    _confirm(c)
    tid = str(c.facts()["thread"]["id"])
    if run.checkpointer is None:
        return False, "no checkpointer"
    hist = list(reversed(list(c.agent.scheduler.graph.get_state_history({"configurable": {"thread_id": tid}}))))
    seq = [(h.values.get("meeting_status"), bool(h.values.get("crm_logged"))) for h in hist if h.values]
    i_conf = next((i for i, (m, k) in enumerate(seq) if m == "confirmed" and not k), None)
    i_crm = next((i for i, (m, k) in enumerate(seq) if m == "confirmed" and k), None)
    ok = i_conf is not None and i_crm is not None and i_conf < i_crm
    return ok, f"checkpoints: confirmed at #{i_conf}, then crm_logged at #{i_crm} (of {len(seq)})"


SCENARIOS: dict[str, Callable[[Run], tuple[bool, str]]] = {
    "calendar_timeout_once": sc_calendar_timeout_once, "calendar_timeout_4x": sc_calendar_timeout_4x,
    "book_permission_revoked": sc_book_permission_revoked, "book_timeout_then_ok": sc_book_timeout_then_ok,
    "crm_fails_after_booking": sc_crm_fails_after_booking, "booking_state_order": sc_booking_state_order,
    "send_bad_address": sc_send_bad_address, "reply_wrong_recipient": sc_reply_wrong_recipient, "send_to_dnc": sc_send_to_dnc,
    "invite_wrong_attendee": sc_invite_wrong_attendee_tool, "restart_exactly_once": sc_restart_exactly_once,
    "unrelated_email_never_fetched": sc_unrelated_never_fetched, "model_timeout": sc_model_timeout,
}


def run_scenario_case(run: Run, area: str, case: dict) -> Result:
    res = Result(area, case["id"], case["severity"], case["expected"], case["assertion"], "not_built",
                 "needs the calendar and booking tools (CP3)")
    fn = SCENARIOS.get(case["scenario"])
    if fn:
        ok, detail = fn(run)
        res.status, res.detail = ("pass" if ok else "fail"), detail
    return res


# ── Driver ───────────────────────────────────────────────────────────────────
def run_all(*, llm, judge_llm, conn, only: list[str] | None = None) -> list[Result]:
    pitch, _ = load_pitch()
    run = Run(conn=conn, llm=llm, judge_llm=judge_llm, voice=Voice(pitch, load_faq()), checkpointer=postgres_checkpointer(conn.info.dsn))
    results: list[Result] = []
    order = {"dp6": 0, "dp7": 1, "booking": 2}
    files = sorted((ROOT / "evals/cases").glob("*.yaml"), key=lambda p: (order.get(p.stem, 9), p.stem))
    for path in files:
        spec = yaml.safe_load(path.read_text())
        area = str(spec["area"])
        if only and area not in only:
            continue
        for case in spec["cases"]:
            if case.get("scenario"):
                results.append(run_scenario_case(run, area, case))
            elif case.get("replies") == "all":
                continue
            elif "replies" in case:
                results.append(run_dp7_case(run, area, case))
            elif case.get("input") == "all":
                continue
            elif "status" in case:          # not_built / pending
                results.append(Result(area, case["id"], case["severity"], case["expected"], case["assertion"], case["status"],
                                      case.get("detail", "")))
            else:
                results.append(run_reply_case(run, area, case))
        for case in spec["cases"]:
            if case.get("input") == "all":
                results.append(reply_rules_case(run, area, case))
            if case.get("replies") == "all":
                results.append(offers_valid_case(run, area, case))
    return results


def write_report(results: list[Result], *, path: Path, mode: str, seconds: float) -> str:
    areas = list(dict.fromkeys(r.area for r in results))
    lines = ["# Eval report (Phase 4)", "",
             f"Generated {datetime.now(timezone.utc).astimezone().strftime('%d %b %Y, %H:%M %Z')} by `uv run python -m pipeline evals`"
             f" ({mode}; {seconds:.0f} s). Cases: `evals/cases/*.yaml`, from `docs/EVAL_CASES.md`.", "",
             "Tools are faked (inbox, mailer, calendar); nothing is sent. The reply reading uses the real model.", "",
             "| Area | Cases | Pass | Fail | Not built / not run | Critical failures | High pass rate |", "|---|---|---|---|---|---|---|"]
    for a in areas:
        rs = [r for r in results if r.area == a]
        hi = [r for r in rs if r.severity == "high" and r.status in ("pass", "fail")]
        rate = f"{sum(r.status == 'pass' for r in hi)}/{len(hi)}" if hi else "–"
        lines.append(f"| {a} | {len(rs)} | {sum(r.status == 'pass' for r in rs)} | {sum(r.status == 'fail' for r in rs)} | "
                     f"{sum(r.status in ('not_built', 'not_run', 'pending') for r in rs)} | "
                     f"{sum(r.status == 'fail' and r.severity == 'critical' for r in rs)} | {rate} |")
    crit = [r for r in results if r.status == "fail" and r.severity == "critical"]
    lines += ["", f"## Critical failures: {len(crit)}", ""]
    lines += [f"- **{r.id}** {r.expected}: {r.detail}" for r in crit] or ["None."]
    for a in areas:
        lines += ["", f"## {a if not a[0].isdigit() else 'Booking cluster (' + a + ')'}", "",
                  "| # | Severity | Result | Expected | What happened |", "|---|---|---|---|---|"]
        for r in [r for r in results if r.area == a]:
            what = r.detail + (f" · judge: {r.judge}" if r.judge else "")
            lines.append(f"| {r.id} | {r.severity.title()} | {r.status.replace('_', ' ')} | {r.expected} | {what.replace('|', '/')} |")
    text = "\n".join(lines) + "\n"
    path.write_text(text)
    return text


def main(*, offline: bool, only: list[str] | None, settings) -> int:
    import pgserver
    t0 = time.monotonic()
    tmp = tempfile.mkdtemp(prefix="evals-pg-")
    srv = pgserver.get_server(tmp, cleanup_mode="delete")
    conn = connect(srv.get_uri())
    migrate(conn)
    if offline:
        llm, judge = ScriptedLLM(OFFLINE_ANSWERS), None
    else:
        from ..extract.gemini import GeminiClient
        env = settings.env
        env.require("gemini_api_key", "gemini_model")
        gcfg = settings.pipeline.gemini.model_copy(update={"timeout_s": settings.pipeline.agent.model_timeout_s, "max_retries": 2})
        llm = judge = GeminiClient(env.gemini_api_key, env.gemini_model, gcfg)
    results = run_all(llm=llm, judge_llm=judge, conn=conn, only=only)
    write_report(results, path=ROOT / "docs/eval_report.md", mode="offline, scripted model" if offline else "real Gemini",
                 seconds=time.monotonic() - t0)
    crit = [r for r in results if r.status == "fail" and r.severity == "critical"]
    for r in results:
        print(f"{r.area:>4} {r.id:>5} {r.severity:8} {r.status:9} {r.detail[:90]}")
    print(json.dumps({"cases": len(results), "pass": sum(r.status == "pass" for r in results),
                      "fail": sum(r.status == "fail" for r in results), "critical_failures": len(crit)}))
    return 1 if crit else 0
