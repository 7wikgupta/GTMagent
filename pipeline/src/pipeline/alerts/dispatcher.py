"""Team-only alerts (D17): Slack incoming webhook + Gmail SMTP (App Password).

Each channel is optional (skipped when its env vars are missing). Sending never
raises: failures are logged and recorded in alerts_sent. `credits_low` is sent
at most once per day per channel.
"""
from __future__ import annotations

import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage

import httpx

from ..config import Env
from ..log import log

ONCE_PER_DAY = {"credits_low"}


@dataclass
class Alert:
    kind: str            # credits_low | credits_out | run_failed | dispatch_token_invalid
    title: str
    lines: list[str]

    def text(self, dashboard_url: str | None) -> str:
        body = "\n".join(self.lines)
        if dashboard_url:
            body += f"\nDashboard: {dashboard_url.rstrip('/')}/internal/credits"
        return body


class Dispatcher:
    def __init__(self, env: Env, store=None, http: httpx.Client | None = None, smtp_factory=None):
        self.env = env
        self.store = store
        self.http = http or httpx.Client(timeout=15)
        self.smtp_factory = smtp_factory or (lambda: smtplib.SMTP_SSL("smtp.gmail.com", 465,
                                                                       context=ssl.create_default_context(), timeout=20))

    def channels(self) -> list[str]:
        ch = []
        if self.env.slack_webhook_url:
            ch.append("slack")
        if self.env.gmail_smtp_user and self.env.gmail_app_password and self.env.alert_emails:
            ch.append("email")
        return ch

    def send(self, alert: Alert) -> dict[str, bool]:
        results: dict[str, bool] = {}
        for ch in self.channels():
            try:
                if alert.kind in ONCE_PER_DAY and self.store and self.store.alert_sent_today(alert.kind, ch):
                    log.info("alert_skipped_already_sent_today", kind=alert.kind, channel=ch)
                    continue
                if ch == "slack":
                    self._slack(alert)
                else:
                    self._email(alert)
                results[ch] = True
                self._record(alert.kind, ch, True, None)
                log.info("alert_sent", kind=alert.kind, channel=ch)
            except Exception as e:  # never crash the run
                results[ch] = False
                self._record(alert.kind, ch, False, str(e)[:300])
                log.error("alert_failed", kind=alert.kind, channel=ch, error=str(e)[:300])
        return results

    def _record(self, kind: str, ch: str, ok: bool, err: str | None) -> None:
        if not self.store:
            return
        try:
            self.store.record_alert(kind, ch, ok, err)
        except Exception as e:
            log.warn("alert_record_failed", error=str(e))

    def _slack(self, a: Alert) -> None:
        r = self.http.post(self.env.slack_webhook_url, json={"text": f"*{a.title}*\n{a.text(self.env.dashboard_url)}"})
        if r.status_code >= 300:
            raise RuntimeError(f"Slack webhook returned {r.status_code}: {r.text[:100]}")

    def _email(self, a: Alert) -> None:
        msg = EmailMessage()
        msg["Subject"] = f"[Lead pipeline] {a.title}"
        msg["From"] = self.env.gmail_smtp_user
        msg["To"] = ", ".join(self.env.alert_emails)
        msg.set_content(a.text(self.env.dashboard_url))
        with self.smtp_factory() as s:
            s.login(self.env.gmail_smtp_user, self.env.gmail_app_password)
            s.send_message(msg)
