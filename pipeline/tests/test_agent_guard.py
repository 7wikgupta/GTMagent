"""The Python send guard behaves exactly like the TypeScript one: both run evals/shared/send_guard_cases.json (D87)."""
import json
from pathlib import Path

import pytest

from pipeline.agent.guard import AllowlistError, Ctx, SendBlocked, assert_safe_invite, assert_safe_send, parse_allowlist

CASES = json.loads((Path(__file__).parents[2] / "evals/shared/send_guard_cases.json").read_text())


@pytest.mark.parametrize("c", CASES["send"], ids=lambda c: c["name"])
def test_shared_send_cases(c):
    ctx = Ctx(inbox=c["ctx"]["inbox"], allowlist=parse_allowlist(c["ctx"]["allowlist"]), enabled=c["ctx"]["enabled"])
    if c["ok"]:
        assert_safe_send(c["message"], ctx)
    else:
        with pytest.raises(SendBlocked, match=c["error"]):
            assert_safe_send(c["message"], ctx)


@pytest.mark.parametrize("c", CASES["allowlist"], ids=lambda c: c["raw"] or "empty")
def test_shared_allowlist_cases(c):
    if "error" in c:
        with pytest.raises(AllowlistError, match=c["error"]):
            parse_allowlist(c["raw"])
    else:
        a = parse_allowlist(c["raw"])
        assert (a.addresses, a.domains) == (c["addresses"], c["domains"])


def ctx(**kw):
    return Ctx(inbox="inbox@sim.test", allowlist=parse_allowlist("inbox@sim.test"), enabled=True, **kw)


def test_threading_headers_are_allowed_only_here():
    m = dict(CASES["send"][0]["message"], headers={"In-Reply-To": "<a@b>", "References": "<a@b>"})
    assert_safe_send(m, ctx())


def test_8_9_do_not_contact_blocks_the_send():
    with pytest.raises(SendBlocked, match="do-not-contact"):
        assert_safe_send(CASES["send"][0]["message"], ctx(do_not_contact={"ada@prospect.test"}), intended="Ada@Prospect.test")


def test_8_7_invite_attendee_must_be_the_test_inbox():
    assert_safe_invite(["inbox@sim.test"], ctx())
    for bad in (["ada@prospect.test"], ["inbox@sim.test", "ada@prospect.test"], []):
        with pytest.raises(SendBlocked, match="only attendee"):
            assert_safe_invite(bad, ctx())
