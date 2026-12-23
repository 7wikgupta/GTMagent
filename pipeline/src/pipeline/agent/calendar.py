"""The demo calendar: which 30-minute slots are bookable, and the calendar client (fake for CP3, Google next).

Bookable (phase4-prompt.md): weekdays, 10:00–18:00 IST, 30-minute slots, from tomorrow up to 30 days out.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Protocol
from zoneinfo import ZoneInfo

from ..config import AgentCfg

IST = ZoneInfo("Asia/Kolkata")


class CalendarTimeout(Exception):
    """Temporary: retry (check_calendar and book_meeting up to 3 times)."""


class CalendarPermanent(Exception):
    """Permission revoked or a permanent API error: abort, zero retries, escalate."""


class Calendar(Protocol):
    def busy(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]: ...
    def insert_event(self, *, event_id: str, start: datetime, end: datetime, title: str, attendees: list[str]) -> str: ...


def event_id_for(thread_id: str) -> str:
    """One event id per thread, so a retried booking can never create a second event (8.5).
    Google event ids: base32hex characters (a–v, 0–9), 5–1024 long."""
    h = hashlib.sha256(f"sprinto-agent:{thread_id}".encode()).hexdigest()
    return "sa" + "".join(c if c in "0123456789abcdef" else "0" for c in h)[:30]


def fmt_ist(dt: datetime) -> str:
    """How every time looks to the prospect: day, date, time, IST (fixed rule 8)."""
    d = dt.astimezone(IST)
    return f"{d:%a} {d.day} {d:%b}, {d:%H:%M} IST"


def window(cfg: AgentCfg, now: datetime) -> tuple[datetime, datetime]:
    today = now.astimezone(IST).date()
    start = datetime.combine(today + timedelta(days=1), time(0), IST)
    return start, datetime.combine(today + timedelta(days=cfg.max_days_ahead + 1), time(0), IST)


def why_not_bookable(slot: datetime, cfg: AgentCfg, now: datetime, *, abroad: bool = False) -> str | None:
    s = slot.astimezone(IST)
    lo, hi = window(cfg, now)
    if s < lo:
        return "in the past or today (bookable from tomorrow)"
    if s + timedelta(minutes=cfg.slot_minutes) > hi:
        return f"more than {cfg.max_days_ahead} days out"
    if s.weekday() >= 5:
        return "on a weekend"
    end_h = cfg.work_end_hour_abroad if abroad else cfg.work_end_hour
    e = s + timedelta(minutes=cfg.slot_minutes)
    if not (time(cfg.work_start_hour) <= s.time() and e.date() == s.date() and (e.hour, e.minute) <= (end_h, 0)):
        return f"outside {cfg.work_start_hour}:00–{end_h}:00 IST"
    if s.minute % cfg.slot_minutes or s.second:
        return f"not on a {cfg.slot_minutes}-minute boundary"
    return None


def _overlaps(a0: datetime, a1: datetime, busy: list[tuple[datetime, datetime]]) -> bool:
    return any(a0 < b1 and b0 < a1 for b0, b1 in busy)


def free_slots(cal: Calendar, cfg: AgentCfg, now: datetime, *, exclude: set[str] = frozenset(),
               days: int | None = None) -> list[datetime]:
    """Every free, bookable slot in the window (one free/busy call)."""
    lo, hi = window(cfg, now)
    if days:
        hi = min(hi, lo + timedelta(days=days))
    busy = cal.busy(lo, hi)
    out, d = [], lo.date()
    step = timedelta(minutes=cfg.slot_minutes)
    while datetime.combine(d, time(0), IST) < hi:
        t = datetime.combine(d, time(cfg.work_start_hour), IST)
        while t + step <= datetime.combine(d, time(cfg.work_end_hour), IST):
            if not why_not_bookable(t, cfg, now) and not _overlaps(t, t + step, busy) and \
                    t.astimezone(timezone.utc).isoformat() not in exclude:
                out.append(t)
            t += step
        d += timedelta(days=1)
    return out


def is_free(cal: Calendar, slot: datetime, cfg: AgentCfg) -> bool:
    end = slot + timedelta(minutes=cfg.slot_minutes)
    return not _overlaps(slot, end, cal.busy(slot, end))


def pick_offers(slots: list[datetime], n: int) -> list[datetime]:
    """n slots on different days where possible, preferring the earliest (a varied, easy choice)."""
    by_day: dict[date, list[datetime]] = {}
    for s in slots:
        by_day.setdefault(s.astimezone(IST).date(), []).append(s)
    picks: list[datetime] = []
    hours = [11, 15, 12, 16, 10, 14]
    for i, (d, day_slots) in enumerate(sorted(by_day.items())):
        want = hours[i % len(hours)]
        picks.append(min(day_slots, key=lambda s: abs(s.astimezone(IST).hour - want)))
        if len(picks) == n:
            break
    for s in slots:                                   # fewer days than n: fill from what's left
        if len(picks) == n:
            break
        if s not in picks:
            picks.append(s)
    return sorted(picks)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


@dataclass
class FakeCalendar:
    """CP3 and the evals. Scripted failures: list of exceptions raised by the next calls (per method)."""
    busy_slots: list[tuple[datetime, datetime]] = field(default_factory=list)
    events: dict[str, dict] = field(default_factory=dict)
    fail_busy: list[Exception] = field(default_factory=list)
    fail_insert: list[Exception] = field(default_factory=list)
    insert_after_timeout: bool = False                 # the API created the event, then the response timed out
    busy_calls: int = 0
    insert_calls: int = 0

    def busy(self, start, end):
        self.busy_calls += 1
        if self.fail_busy:
            raise self.fail_busy.pop(0)
        return [(a, b) for a, b in self.busy_slots if a < end and start < b] + \
               [(e["start"], e["end"]) for e in self.events.values() if e["start"] < end and start < e["end"]]

    def insert_event(self, *, event_id, start, end, title, attendees):
        self.insert_calls += 1
        if self.fail_insert:
            err = self.fail_insert.pop(0)
            if self.insert_after_timeout and isinstance(err, CalendarTimeout):
                self.events.setdefault(event_id, {"start": start, "end": end, "title": title, "attendees": attendees})
            raise err
        if event_id in self.events:                    # Google answers 409: the event already exists
            return event_id
        self.events[event_id] = {"start": start, "end": end, "title": title, "attendees": attendees}
        return event_id


class DbCalendar:
    """Backup demo calendar (D98): busy times are the meetings we've booked; the invite is a calendar email (.ics,
    METHOD:REQUEST) sent through the same send guard, so its only recipient is the test inbox."""

    def __init__(self, conn, *, send_invite):
        self.c, self.send_invite = conn, send_invite
        self.sent: set[str] = set()

    def busy(self, start, end):
        rows = self.c.execute("select starts_at from meetings where calendar_status <> 'cancelled' and "
                              "starts_at < %s and starts_at + interval '30 minutes' > %s", (end, start)).fetchall()
        return [(r["starts_at"], r["starts_at"] + timedelta(minutes=30)) for r in rows]

    def insert_event(self, *, event_id, start, end, title, attendees):
        if event_id in self.sent or self.c.execute("select 1 from meetings where calendar_event_id = %s",
                                                   (event_id,)).fetchone():
            return event_id                              # already created: never a second invite
        self.send_invite(event_id=event_id, start=start, end=end, title=title, attendees=attendees)
        self.sent.add(event_id)
        return event_id


def ics(*, event_id: str, start: datetime, end: datetime, title: str, organizer: str, attendee: str, domain: str) -> str:
    z = lambda d: d.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")  # noqa: E731
    return "\r\n".join([
        "BEGIN:VCALENDAR", "PRODID:-//Sprinto outreach//EN", "VERSION:2.0", "METHOD:REQUEST", "BEGIN:VEVENT",
        f"UID:{event_id}@{domain}", f"DTSTAMP:{z(datetime.now(timezone.utc))}", f"DTSTART:{z(start)}", f"DTEND:{z(end)}",
        f"SUMMARY:{title}", f"ORGANIZER:mailto:{organizer}",
        f"ATTENDEE;ROLE=REQ-PARTICIPANT;PARTSTAT=NEEDS-ACTION;RSVP=TRUE:mailto:{attendee}",
        "STATUS:CONFIRMED", "SEQUENCE:0", "END:VEVENT", "END:VCALENDAR", ""])
