"""Reading the sender inbox, privately (fixed rule 4): only replies to our own emails are ever fetched.

Two searches, both read-only:
1. By header: In-Reply-To or References equal to one of our Message-IDs.
2. Fallback, for mail clients or servers where 1 finds nothing: messages FROM an allowlisted test-inbox address.
   For those, only the threading headers are fetched first; the body is fetched only if they point at one of ours.
Nothing else in this personal inbox is listed, fetched or sent to Gemini.
"""
from __future__ import annotations

import imaplib
import re
from dataclasses import dataclass
from typing import Protocol

from .mailparse import Parsed, ids_in, parse

THREAD_HEADERS = "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID IN-REPLY-TO REFERENCES)])"


class Mailbox(Protocol):
    def search(self, *criteria: str) -> list[str]: ...          # UIDs
    def fetch(self, uid: str, what: str) -> bytes: ...          # BODY.PEEK only: never marks anything read


@dataclass
class Found:
    uid: str
    parsed: Parsed
    thread_key: str        # which of our Message-IDs it answers


def _q(v: str) -> str:
    return '"' + v.replace("\\", "").replace('"', "") + '"'


def find_replies(box: Mailbox, ours: set[str], seen: set[str], from_allowed: list[str], since: str | None = None,
                 header_search: bool = True) -> list[Found]:
    """New replies to our Message-IDs. `seen` holds Message-IDs already stored (they're skipped without a body fetch)."""
    if not ours:
        return []
    uids: list[str] = []
    recent = ("SINCE", since) if since else ()     # a whole-inbox header search times out on a big Gmail
    for mid in sorted(ours) if header_search else []:   # Gmail's HEADER search is slow on a big inbox (23 Dec)
        uids += box.search("OR", "HEADER", "In-Reply-To", _q(mid), "HEADER", "References", _q(mid), *recent)
    for addr in from_allowed:                       # fallback: only the allowlisted test inbox's own messages
        uids += box.search("FROM", _q(addr), *recent)
    out: list[Found] = []
    for uid in dict.fromkeys(uids):                 # de-duplicated, in order
        head = box.fetch(uid, THREAD_HEADERS).decode("utf-8", "replace")
        mid = (ids_in(_header(head, "Message-ID")) or [""])[0]
        refs = ids_in(_header(head, "In-Reply-To")) + ids_in(_header(head, "References"))
        hit = next((r for r in refs if r in ours), None)
        if not hit or not mid or mid in seen or mid in ours:
            continue                                # not a reply to us, already handled, or our own message
        p = parse(box.fetch(uid, "(BODY.PEEK[])"))
        out.append(Found(uid=uid, parsed=p, thread_key=hit))
    return out


def _header(block: str, name: str) -> str:
    m = re.search(rf"^{name}:(.*(?:\r?\n[ \t].*)*)", block, re.I | re.M)
    return m.group(1) if m else ""


class ImapMailbox:
    """The real inbox (Gmail IMAP, app password). Selected read-only."""

    def __init__(self, user: str, password: str, host: str = "imap.gmail.com", folder: str = "INBOX"):
        self.user, self.password, self.host, self.folder = user, password, host, folder
        self.c: imaplib.IMAP4_SSL | None = None

    def _conn(self) -> imaplib.IMAP4_SSL:
        if self.c is None:
            c = imaplib.IMAP4_SSL(self.host, 993, timeout=60)
            c.login(self.user, self.password)
            c.select(self.folder, readonly=True)
            self.c = c
        else:
            self.c.noop()                            # refreshes the mailbox view so new mail shows up
        return self.c

    def search(self, *criteria: str) -> list[str]:
        try:
            typ, data = self._conn().uid("SEARCH", None, *criteria)
        except (imaplib.IMAP4.abort, OSError):
            self.close()
            typ, data = self._conn().uid("SEARCH", None, *criteria)
        return data[0].decode().split() if typ == "OK" and data and data[0] else []

    def fetch(self, uid: str, what: str) -> bytes:
        typ, got = self._conn().uid("FETCH", uid, what)
        return b"".join(p[1] for p in got if isinstance(p, tuple)) if typ == "OK" else b""

    def close(self) -> None:
        try:
            if self.c is not None:
                self.c.logout()
        except Exception:  # noqa: BLE001
            pass
        self.c = None


class FakeMailbox:
    """An in-memory inbox for tests and CP1. Records every fetch, so a test can prove what was never read."""

    def __init__(self, messages: dict[str, bytes]):
        self.messages = messages                     # uid -> raw email
        self.fetched: list[tuple[str, str]] = []

    def search(self, *criteria: str) -> list[str]:
        crit = [c.strip('"') for c in criteria]
        hits = []
        for uid, raw in self.messages.items():
            p = parse(raw)
            if crit[0] == "OR":
                mid = crit[3]
                if p.in_reply_to == mid or mid in p.references:
                    hits.append(uid)
            elif crit[0] == "FROM" and p.from_addr == crit[1].lower():
                hits.append(uid)
        return hits

    def fetch(self, uid: str, what: str) -> bytes:
        self.fetched.append((uid, what))
        raw = self.messages[uid]
        if what == THREAD_HEADERS:
            head = raw.split(b"\r\n\r\n", 1)[0] if b"\r\n\r\n" in raw else raw.split(b"\n\n", 1)[0]
            keep = [ln for ln in re.split(rb"\r?\n(?![ \t])", head) if re.match(rb"(?i)(message-id|in-reply-to|references):", ln)]
            return b"\r\n".join(keep)
        return raw
