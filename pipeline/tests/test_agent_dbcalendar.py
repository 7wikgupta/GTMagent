"""Backup calendar: a booking sends one .ics invite, to the test inbox only, through the send guard."""
from datetime import datetime, timezone

from pipeline.agent.calendar import DbCalendar
from pipeline.agent.guard import Ctx, parse_allowlist
from pipeline.agent.reply import Voice, load_faq
from pipeline.agent.tools import FakeMailer, Tools
from pipeline.agent.db import AgentDB
from pipeline.drafting.pitch import load_pitch

from .agent_kit import INBOX, SENDER
from .test_runner_db import pg, store  # noqa: F401


def test_invite_goes_once_to_the_test_inbox_only(store):  # noqa: F811
    m = FakeMailer()
    tools = Tools(db=AgentDB(store.c), mailer=m, voice=Voice(load_pitch()[0], load_faq()), sender_address=SENDER,
                  max_words=120, guard_ctx=lambda: Ctx(inbox=INBOX, allowlist=parse_allowlist(INBOX), enabled=True))
    cal = DbCalendar(store.c, send_invite=tools.send_invite)
    start = datetime(2026, 12, 24, 9, 30, tzinfo=timezone.utc)
    end = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
    cal.insert_event(event_id="saabc", start=start, end=end, title="Sprinto intro call", attendees=[INBOX])
    cal.insert_event(event_id="saabc", start=start, end=end, title="Sprinto intro call", attendees=[INBOX])
    assert len(m.sent) == 1 and m.sent[0]["envelope"]["to"] == [INBOX]
    assert "METHOD:REQUEST" in m.sent[0]["ics"] and "DTSTART:20261224T093000Z" in m.sent[0]["ics"]
    import pytest
    from pipeline.agent.calendar import CalendarPermanent
    with pytest.raises(CalendarPermanent):
        cal.insert_event(event_id="sadef", start=start, end=end, title="x", attendees=["ada@prospect.test"])
    assert len(m.sent) == 1
