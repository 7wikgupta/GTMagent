#!/usr/bin/env python3
"""Smoke test for the sending mailbox (D73): one email to itself over SMTP, then find it over IMAP.

    python3 scripts/smoke_sender.py            # reads SENDER_SMTP_USER and SENDER_SMTP_APP_PASSWORD from .env

- Sends exactly one plain-text email, from the sender to the same address, with a Message-ID we choose.
- Over IMAP it searches only by that Message-ID header, read-only, and reads only the matching message's
  Message-ID and Authentication-Results headers. It never lists, fetches or prints any other email.
- Never prints the password; the address is shown only as its domain.
Standard library only. Exit code 0 = pass.
"""
from __future__ import annotations

import imaplib
import os
import re
import smtplib
import sys
import time
import uuid
from email.message import EmailMessage
from email.utils import formatdate
from pathlib import Path

SMTP_HOST, SMTP_PORT = "smtp.gmail.com", 465
IMAP_HOST, IMAP_PORT = "imap.gmail.com", 993
FOLDERS = ("INBOX", '"[Gmail]/All Mail"')
WAIT_S = 90


def load_env() -> dict[str, str]:
    env = dict(os.environ)
    f = Path(__file__).resolve().parent.parent / ".env"
    if f.exists():
        for line in f.read_text().splitlines():
            m = re.match(r"\s*([A-Z_][A-Z0-9_]*)\s*=\s*(.*)", line)
            if m and m.group(1) not in env:
                env[m.group(1)] = m.group(2).split(" #")[0].strip().strip("'\"")
    return env


def scrub(text: str, *secrets: str) -> str:
    for s in secrets:
        if s:
            text = text.replace(s, "<redacted>")
    return text


def main() -> int:
    env = load_env()
    user = env.get("SENDER_SMTP_USER", "").strip()
    pw = env.get("SENDER_SMTP_APP_PASSWORD", "").replace(" ", "")
    if not user or not pw:
        print("FAIL setup: SENDER_SMTP_USER or SENDER_SMTP_APP_PASSWORD is not set")
        return 2
    domain = user.split("@")[-1]
    mid = f"<smoke-{uuid.uuid4()}@{domain}>"
    print(f"sender: <hidden>@{domain} · Message-ID: {mid}")

    # 1. SMTP: one email to itself.
    msg = EmailMessage()
    msg["From"], msg["To"] = user, user
    msg["Subject"] = "Sender smoke test"
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = mid
    msg.set_content("Smoke test of the sending mailbox. Safe to delete.\n")
    t0 = time.monotonic()
    try:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=30) as s:
            s.login(user, pw)
            refused = s.send_message(msg, from_addr=user, to_addrs=[user])
        if refused:
            print(f"FAIL smtp: recipient refused: {scrub(str(refused), user, pw)}")
            return 1
        print(f"PASS smtp: accepted by {SMTP_HOST}:{SMTP_PORT} in {time.monotonic() - t0:.1f}s")
    except Exception as e:  # noqa: BLE001 — report exactly what failed
        print(f"FAIL smtp: {type(e).__name__}: {scrub(str(e), user, pw)}")
        return 1

    # 2. IMAP: find it by our Message-ID only.
    try:
        im = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, timeout=30)
        im.login(user, pw)
    except Exception as e:  # noqa: BLE001
        print(f"FAIL imap login: {type(e).__name__}: {scrub(str(e), user, pw)}")
        return 1
    try:
        deadline = time.monotonic() + WAIT_S
        while True:
            for folder in FOLDERS:
                typ, _ = im.select(folder, readonly=True)
                if typ != "OK":
                    continue
                typ, data = im.uid("SEARCH", None, "HEADER", "Message-ID", f'"{mid}"')
                uids = data[0].split() if typ == "OK" and data and data[0] else []
                if not uids:
                    continue
                # Only the matched message, only two headers, without marking it read.
                typ, got = im.uid("FETCH", uids[0], "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID AUTHENTICATION-RESULTS)])")
                raw = b"".join(p[1] for p in got if isinstance(p, tuple)).decode(errors="replace")
                if mid not in raw:
                    continue
                auth = " ".join(raw.split())
                checks = {k: (re.search(rf"{k}=(\w+)", auth, re.I) or [None, "absent"])[1] for k in ("spf", "dkim", "dmarc")}
                print(f"PASS imap: found in {folder} after {time.monotonic() - t0:.0f}s · Message-ID kept unchanged"
                      f" · spf={checks['spf']} dkim={checks['dkim']} dmarc={checks['dmarc']}")
                return 0
            if time.monotonic() > deadline:
                print(f"FAIL imap: no message with Message-ID {mid} after {WAIT_S}s in {', '.join(FOLDERS)}")
                return 1
            time.sleep(5)
    except Exception as e:  # noqa: BLE001
        print(f"FAIL imap: {type(e).__name__}: {scrub(str(e), user, pw)}")
        return 1
    finally:
        try:
            im.logout()
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    sys.exit(main())
