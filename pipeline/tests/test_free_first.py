"""Free-first fetching (D101), the BetterFetch check before qualifying (D102)."""
from __future__ import annotations

import pytest

from pipeline.fetchers.free_first import FreeFirstFetcher
from pipeline.models import FetchResult
from pipeline.qualify.loop import Qualifier

from .conftest import FixtureFetcher, extractor


class Stub:
    def __init__(self, result=None, raises=None):
        self.result, self.raises, self.calls = result, raises, []

    def fetch(self, url):
        self.calls.append(url)
        if self.raises:
            raise self.raises
        return self.result


def ok(chars=2000, credits=0):
    return FetchResult(url="https://a.io/", ok=True, text="x" * chars, chars=chars, status=200, credits=credits)


def bad(code):
    return FetchResult(url="https://a.io/", ok=False, error=code)


def test_free_page_is_used_and_costs_nothing():
    free, paid = Stub(ok()), Stub(ok(credits=1))
    r = FreeFirstFetcher(free, paid, 500).fetch("https://a.io/")
    assert r.fetcher == "ours" and r.credits == 0 and paid.calls == []


@pytest.mark.parametrize("free", [ok(chars=100), bad("timeout"), bad("empty"), bad("http_403"), bad("blocked"),
                                  bad("robots_disallowed")])
def test_thin_or_failed_free_page_goes_to_betterfetch(free):
    paid = Stub(ok(credits=1))
    r = FreeFirstFetcher(Stub(free), paid, 500).fetch("https://a.io/")
    assert r.fetcher == "betterfetch" and r.credits == 1 and paid.calls == ["https://a.io/"]


@pytest.mark.parametrize("code", ["http_404", "http_410"])
def test_missing_page_is_final(code):
    paid = Stub(ok(credits=1))
    r = FreeFirstFetcher(Stub(bad(code)), paid, 500).fetch("https://a.io/")
    assert not r.ok and r.error == code and paid.calls == []


def test_free_scraper_crash_falls_back():
    paid = Stub(ok(credits=1))
    r = FreeFirstFetcher(Stub(raises=RuntimeError("boom")), paid, 500).fetch("https://a.io/")
    assert r.ok and r.fetcher == "betterfetch"


# ── D102: the check before qualifying ───────────────────────────────────────

CERT_QUOTE = "Acme Cloud is SOC 2 Type II certified and ISO 27001 compliant"
ANSWERS = {"https://beta.io/": {
    "certified": {"certifications": (["SOC 2 Type II"], CERT_QUOTE)},   # only on the certified page
    "b2b_saas": {"buyer": ("finance teams", "spend management for finance teams"),
                 "buyer_type": ("business", "Beta Ops helps CFOs and finance teams"),
                 "is_software": (True, "spend management for finance teams")},
    "stage": {"funding_stage": ("series_a", "spend management for finance teams")}}}


@pytest.fixture
def emap(settings):
    settings.evidence.question("certified").fetch_limit = 1
    return settings.evidence


def qualify(emap, settings, free_page, paid_page):
    free = FixtureFetcher({"https://beta.io/": free_page}, name="ours", credits_per_page=0)
    paid = FixtureFetcher({"https://beta.io/": paid_page})
    q = Qualifier(emap, FreeFirstFetcher(free, paid, 0), extractor(ANSWERS, settings),
                  confirm=paid, confirm_questions=["certified"])
    return q.run("Beta Ops", "beta.io", None), free, paid


def test_certification_missed_by_the_free_page_is_caught(emap, settings):
    res, _, paid = qualify(emap, settings, "home_clean.html", "home_certified.html")
    assert res.verdict.status == "dropped" and res.verdict.reason == "Already certified"
    assert paid.calls == ["https://beta.io/"] and res.verdict.credits_used == 1
    assert any("checked with BetterFetch" in p.path_label for p in res.verdict.pages)


def test_confirmed_company_stays_qualified_for_one_credit(emap, settings):
    res, free, paid = qualify(emap, settings, "home_clean.html", "home_clean.html")
    assert res.verdict.status == "qualified"
    assert free.calls[0] == "https://beta.io/" and paid.calls == ["https://beta.io/"]
    assert res.verdict.credits_used == 1


def test_dropped_company_is_never_confirmed(emap, settings):
    answers = {"https://beta.io/": {"b2b_saas": {"buyer_type": ("consumer", "Beta Ops helps CFOs and finance teams")}}}
    free = FixtureFetcher({"https://beta.io/": "home_clean.html"}, name="ours", credits_per_page=0)
    paid = FixtureFetcher({"https://beta.io/": "home_certified.html"})
    q = Qualifier(emap, FreeFirstFetcher(free, paid, 0), extractor(answers, settings),
                  confirm=paid, confirm_questions=["certified"])
    res = q.run("Beta Ops", "beta.io", None)
    assert res.verdict.status == "dropped" and paid.calls == [] and res.verdict.credits_used == 0
