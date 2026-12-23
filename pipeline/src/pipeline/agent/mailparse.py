"""Turns one raw email into what the agent needs: ids for threading, the sender, and the new text only."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email import message_from_bytes, policy
from email.utils import getaddresses, parsedate_to_datetime

_IDS = re.compile(r"<[^<>\s]+>")
# Where a quoted copy of our email starts: "On Tue, ... wrote:", "-----Original Message-----", "From: ...", or "> ".
_QUOTE_START = re.compile(r"^(On .{5,200} wrote:\s*$|-{2,}\s*Original Message\s*-{2,}|From:\s.+|>.*)", re.M)
_AUTO_SUBJECT = re.compile(r"^(automatic reply|auto(matic)?[- ]?reply|out of (the )?office|ooo\b|away:|undeliverable|"
                           r"delivery status notification|mail delivery (failed|subsystem)|returned mail)", re.I)


@dataclass
class Parsed:
    message_id: str
    in_reply_to: str | None
    references: list[str] = field(default_factory=list)
    from_addr: str = ""
    to_addrs: list[str] = field(default_factory=list)
    subject: str = ""
    sent_at: datetime | None = None
    text: str = ""                 # the prospect's new words, quoted history removed
    auto_reply: bool = False       # decided from headers and sender, before any model sees it
    auto_reason: str | None = None


def ids_in(value: str | None) -> list[str]:
    return _IDS.findall(value or "")


def strip_quoted(text: str) -> str:
    m = _QUOTE_START.search(text)
    new = text[: m.start()] if m else text
    return re.sub(r"\n{3,}", "\n\n", new).strip()


def _body(msg) -> str:
    part = msg.get_body(preferencelist=("plain",))
    if part is not None:
        return part.get_content()
    part = msg.get_body(preferencelist=("html",))
    if part is None:
        return ""
    html = part.get_content()
    return re.sub(r"[ \t]+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"(?i)<br\s*/?>|</p>", "\n", html)))


def parse(raw: bytes) -> Parsed:
    msg = message_from_bytes(raw, policy=policy.default)
    frm = (getaddresses([str(msg.get("From", ""))]) or [("", "")])[0][1].lower()
    try:
        sent = parsedate_to_datetime(str(msg.get("Date"))) if msg.get("Date") else None
    except (TypeError, ValueError):
        sent = None
    if sent is not None and sent.tzinfo is None:
        sent = sent.replace(tzinfo=timezone.utc)
    subject = str(msg.get("Subject", "")).strip()
    auto, why = False, None
    auto_sub = str(msg.get("Auto-Submitted", "")).lower()
    if auto_sub and auto_sub != "no":
        auto, why = True, f"Auto-Submitted: {auto_sub}"
    elif msg.get("X-Autoreply") or msg.get("X-Autorespond"):
        auto, why = True, "auto-reply header"
    elif str(msg.get("Precedence", "")).lower() in ("auto_reply", "bulk", "junk"):
        auto, why = True, f"Precedence: {msg.get('Precedence')}"
    elif frm.startswith(("mailer-daemon@", "postmaster@")) or str(msg.get_content_type()) == "multipart/report":
        auto, why = True, "bounce"
    elif _AUTO_SUBJECT.search(subject):
        auto, why = True, "auto-reply subject"
    return Parsed(
        message_id=(ids_in(str(msg.get("Message-ID", ""))) or [""])[0],
        in_reply_to=(ids_in(str(msg.get("In-Reply-To", ""))) or [None])[0],
        references=ids_in(str(msg.get("References", ""))),
        from_addr=frm,
        to_addrs=[a.lower() for _, a in getaddresses([str(msg.get("To", ""))]) if a],
        subject=subject,
        sent_at=sent,
        text=strip_quoted(_body(msg)),
        auto_reply=auto,
        auto_reason=why,
    )
