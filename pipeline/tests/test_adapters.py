"""Adapters with mocked HTTP (respx): BetterFetch, Hunter, alerts, guard, config, Stage 1."""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone

import httpx
import pytest
import respx

from pipeline.alerts.dispatcher import Alert, Dispatcher
from pipeline.config import ConfigError, load_settings
from pipeline.contacts.hunter import Hunter, HunterQuotaExhausted, pick_contact
from pipeline.discovery.extract_news import dedupe_in_run, stage1_filter
from pipeline.extract.guard import filter_facts, normalize, quote_on_page
from pipeline.fetchers.base import CreditsExhausted
from pipeline.fetchers.betterfetch import BetterFetch
from pipeline.models import Candidate, Fact, NewsItem

from .conftest import CONFIG, empty_env

BF = "https://betterfetch.co"


def bf(settings):
    return BetterFetch("k", settings.pipeline.betterfetch, client=httpx.Client(), sleep=lambda s: None)


# ── BetterFetch ────────────────────────────────────────────────────────────

@respx.mock
def test_betterfetch_sends_only_main_content_false_and_parses(settings):
    html = "<html><body><main>Hi</main><footer>SOC 2 Type II · © 2026 X</footer></body></html>"
    route = respx.post(f"{BF}/api/v1/scrape").respond(200, json={
        "success": True, "creditsUsed": 1,
        "data": {"markdown": "# Hi\n\nSOC 2 Type II · © 2026 X", "html": html,
                 "links": ["https://x.io/careers"], "metadata": {"statusCode": 200}}},
        headers={"X-Betterfetch-Credits-Remaining": "41"})
    c = bf(settings)
    r = c.fetch("https://x.io/")
    body = json.loads(route.calls[0].request.content)
    assert body["onlyMainContent"] is False
    assert "markdown" in body["formats"] and "links" in body["formats"]
    assert route.calls[0].request.headers["authorization"] == "Bearer k"
    assert r.ok and r.credits == 1 and "SOC 2" in r.footer and r.links[0]["url"] == "https://x.io/careers"
    assert c.last_balance == 41


@respx.mock
def test_betterfetch_402_confirmed_by_account_raises(settings):
    respx.post(f"{BF}/api/v1/scrape").respond(402, json={"success": False, "errorCode": "credits_exhausted"})
    respx.get(f"{BF}/api/v1/account").respond(200, json={"success": True, "account": {"creditsBalance": 0}})
    with pytest.raises(CreditsExhausted):
        bf(settings).fetch("https://x.io/")


@respx.mock
def test_betterfetch_402_but_account_has_credits_is_not_out(settings):
    respx.post(f"{BF}/api/v1/scrape").respond(402, json={"success": False, "errorCode": "credits_exhausted"})
    respx.get(f"{BF}/api/v1/account").respond(200, json={"success": True, "account": {"creditsBalance": 50}})
    r = bf(settings).fetch("https://x.io/")
    assert not r.ok and r.error == "credits_unclear"


@respx.mock
def test_betterfetch_blocked_and_timeout_are_page_failures(settings):
    respx.post(f"{BF}/api/v1/scrape").mock(side_effect=[
        httpx.Response(200, json={"success": False, "errorCode": "blocked_amazon"}),
        httpx.Response(504, json={"success": False, "errorCode": "timeout"}),
    ])
    c = bf(settings)
    a, b = c.fetch("https://x.io/"), c.fetch("https://x.io/careers")
    assert (a.ok, a.error) == (False, "blocked") and (b.ok, b.error) == (False, "timeout")


@respx.mock
def test_betterfetch_target_404_is_skipped(settings):
    respx.post(f"{BF}/api/v1/scrape").respond(200, json={
        "success": True, "creditsUsed": 1, "data": {"markdown": "Not found", "metadata": {"statusCode": 404}}})
    r = bf(settings).fetch("https://x.io/careers")
    assert not r.ok and r.error == "http_404"


# ── Hunter ─────────────────────────────────────────────────────────────────

@respx.mock
def test_hunter_account_and_quota():
    respx.get("https://api.hunter.io/v2/account").respond(200, json={"data": {
        "plan_name": "Free", "requests": {"credits": {"used": 12, "available": 50, "remaining": 38}}}})
    respx.get("https://api.hunter.io/v2/domain-search").respond(429, json={})
    h = Hunter("k", client=httpx.Client())
    assert h.remaining()[0] == 38
    with pytest.raises(HunterQuotaExhausted):
        h.domain_search("x.io", load_settings(CONFIG, env=empty_env()).icp)


def test_pick_contact_hierarchy_then_fallback(settings):
    icp = settings.icp
    emails = [
        {"value": "ceo@x.io", "position": "Co-founder & CEO", "seniority": "executive", "confidence": 95},
        {"value": "cto@x.io", "position": "CTO", "seniority": "executive", "confidence": 80},
        {"value": "sec@x.io", "position": "Head of Security", "seniority": "senior", "confidence": 70},
    ]
    c = pick_contact(emails, icp)
    assert c.email == "sec@x.io" and c.match_type == "hierarchy"
    assert pick_contact(emails[:2], icp).email == "cto@x.io"
    assert pick_contact(emails[:1], icp).email == "ceo@x.io"
    fb = pick_contact([{"value": "vp@x.io", "position": "VP Sales", "seniority": "executive", "confidence": 60}], icp)
    assert fb.match_type == "fallback"
    assert pick_contact([], icp) is None


# ── Guard ──────────────────────────────────────────────────────────────────

def test_guard_normalizes_markdown_and_quotes():
    page = normalize("**Acme** is [SOC 2 Type II](https://x) certified—and ISO 27001.")
    assert quote_on_page("Acme is SOC 2 Type II certified", page)
    assert quote_on_page("Acme is SOC 2 ... ISO 27001", page)
    assert not quote_on_page("Acme is HIPAA compliant", page)


def test_guard_drops_list_items_not_on_page():
    f = Fact("certified", "certifications", ["SOC 2", "HIPAA"], "SOC 2 certified", "u")
    kept, dropped = filter_facts([f], "We are SOC 2 certified.")
    assert kept[0].value == ["SOC 2"] and dropped


# ── Config ─────────────────────────────────────────────────────────────────

def test_bad_evidence_map_fails_fast(tmp_path):
    for f in CONFIG.glob("*.yaml"):
        shutil.copy(f, tmp_path / f.name)
    p = tmp_path / "evidence_map.yaml"
    p.write_text(p.read_text().replace("{ field: certifications, op: non_empty }",
                                       "{ field: certs_typo, op: non_empty }", 1))
    with pytest.raises(ConfigError, match="unknown fields"):
        load_settings(tmp_path, env=empty_env())


# ── Stage 1 ────────────────────────────────────────────────────────────────

def cand(name, stage, signal="unclear", ts=0):
    it = NewsItem("s", "rss", f"{name} raises", f"https://n/{name}{ts}",
                  published_at=datetime.fromtimestamp(ts, tz=timezone.utc))
    return Candidate(name, stage, None, None, it, signal)


def test_stage1_filter_and_dedupe(settings):
    keep, rej = stage1_filter([cand("A", "series_a"), cand("B", "seed"), cand("C", "unknown"),
                               cand("D", "series_b", "no"), cand("E", "series_d_plus")], settings.icp)
    assert [c.name for c in keep] == ["A", "C"]
    assert len(rej) == 3
    d = dedupe_in_run([cand("Acme Inc", "unknown", ts=5), cand("Acme", "series_a", ts=1)])
    assert len(d) == 1 and d[0].funding_stage == "series_a"


# ── Alerts ─────────────────────────────────────────────────────────────────

class FailingSmtp:
    def __enter__(self):
        raise OSError("smtp down")

    def __exit__(self, *a):
        return False


@respx.mock
def test_alert_failures_never_raise_and_missing_channels_skip():
    env = empty_env()
    assert Dispatcher(env).channels() == []
    env.slack_webhook_url = "https://hooks.slack.test/x"
    env.gmail_smtp_user, env.gmail_app_password, env.alert_emails = "me@gmail.com", "pw", ["a@b.co"]
    respx.post("https://hooks.slack.test/x").respond(500)
    d = Dispatcher(env, http=httpx.Client(), smtp_factory=FailingSmtp)
    res = d.send(Alert("run_failed", "t", ["x"]))
    assert res == {"slack": False, "email": False}


# ── Shared POC fixture (also run by dashboard/tests/poc.test.ts) ───────────

def test_pick_contact_shared_fixture(settings):
    from .conftest import FIX
    cases = json.loads((FIX / "hunter_cases.json").read_text())
    for c in cases:
        got = pick_contact(c["emails"], settings.icp)
        if c["expect"] is None:
            assert got is None, c["name"]
        else:
            assert (got.email, got.match_type) == (c["expect"]["email"], c["expect"]["match_type"]), c["name"]
