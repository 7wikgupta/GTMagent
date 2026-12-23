"""The worker's copy of the Phase 3 send guard (D87). Same rules as dashboard/src/lib/mail/{allowlist,guard}.ts,
kept equal by one shared case file (evals/shared/send_guard_cases.json) that both test suites run.

One difference, on purpose: a reply must carry In-Reply-To and References to stay in the thread, so those two
headers (and only those) are allowed here. Every other custom header is still refused.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

PUBLIC_DOMAINS = {
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com", "ymail.com",
    "rocketmail.com", "icloud.com", "me.com", "mac.com", "aol.com", "proton.me", "protonmail.com", "pm.me", "gmx.com",
    "gmx.net", "gmx.de", "mail.com", "zoho.com", "zohomail.com", "yandex.com", "yandex.ru", "qq.com", "163.com", "126.com",
    "rediffmail.com", "hey.com", "fastmail.com", "tutanota.com", "tuta.io", "web.de", "mail.ru", "inbox.com", "outlook.in",
    "yahoo.co.in", "yahoo.co.uk", "hotmail.co.uk", "live.in",
}
_ADDRESS = re.compile(r'^[^\s@<>(),;:"]+@[a-z0-9-]+(\.[a-z0-9-]+)+$', re.I)
_DOMAIN = re.compile(r"^@[a-z0-9-]+(\.[a-z0-9-]+)+$", re.I)
THREADING_HEADERS = {"in-reply-to", "references"}


class AllowlistError(ValueError):
    pass


class SendBlocked(Exception):
    pass


@dataclass
class Allowlist:
    addresses: list[str] = field(default_factory=list)
    domains: list[str] = field(default_factory=list)


def parse_allowlist(raw: str | None) -> Allowlist:
    out = Allowlist()
    for e in [x.strip().lower() for x in (raw or "").split(",") if x.strip()]:
        if _DOMAIN.match(e):
            if e[1:] in PUBLIC_DOMAINS:
                raise AllowlistError(f"TEST_INBOX_ALLOWLIST: {e} is a public email domain. List exact addresses instead.")
            out.domains.append(e[1:])
        elif _ADDRESS.match(e):
            out.addresses.append(e)
        else:
            raise AllowlistError(f"TEST_INBOX_ALLOWLIST: “{e}” is neither an address nor “@domain”.")
    return out


def is_allowed(address: str | None, lst: Allowlist) -> bool:
    a = (address or "").strip().lower()
    if not _ADDRESS.match(a):
        return False
    return a in lst.addresses or a.split("@")[1] in lst.domains


@dataclass
class Ctx:
    inbox: str | None
    allowlist: Allowlist
    enabled: bool
    do_not_contact: set[str] = field(default_factory=set)   # lower-cased intended recipients


def _inbox(ctx: Ctx) -> str:
    if not ctx.enabled:
        raise SendBlocked("Sending is turned off (SENDING_ENABLED isn't true).")
    inbox = (ctx.inbox or "").strip().lower()
    if not inbox:
        raise SendBlocked("No test inbox is set, so nothing can be sent.")
    if not is_allowed(inbox, ctx.allowlist):
        raise SendBlocked("The test inbox is no longer on the allowlist.")
    return inbox


def _extra(v) -> bool:
    return v is not None and v != "" and v != []


def assert_safe_send(m: dict, ctx: Ctx, *, intended: str | None = None) -> None:
    """m: {from, to: [{name, address}], cc, bcc, replyTo, subject, text, messageId, envelope: {from, to: []}, headers}."""
    inbox = _inbox(ctx)
    if _extra(m.get("cc")) or _extra(m.get("bcc")):
        raise SendBlocked("CC and BCC are never allowed.")
    to = m.get("to") or []
    if len(to) != 1 or str(to[0].get("address", "")).strip().lower() != inbox:
        raise SendBlocked("The email must go to the test inbox, and only to it.")
    env_to = (m.get("envelope") or {}).get("to") or []
    if len(env_to) != 1 or str(env_to[0]).strip().lower() != inbox:
        raise SendBlocked("The delivery address must be the test inbox, and only it.")
    extra = [h for h in (m.get("headers") or {}) if h.lower() not in THREADING_HEADERS]
    if extra:
        raise SendBlocked("No custom headers may be added.")
    if intended and intended.strip().lower() in ctx.do_not_contact:
        raise SendBlocked("This contact is on the do-not-contact list.")


def assert_safe_invite(attendees: list[str], ctx: Ctx, *, intended: str | None = None) -> None:
    """Runs before the Calendar API call: Google emails every attendee, so the invite is a send."""
    inbox = _inbox(ctx)
    if len(attendees) != 1 or attendees[0].strip().lower() != inbox:
        raise SendBlocked("The invite's only attendee must be the test inbox.")
    if intended and intended.strip().lower() in ctx.do_not_contact:
        raise SendBlocked("This contact is on the do-not-contact list.")
