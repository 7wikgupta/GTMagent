"""Evidence Map rules, every row × every branch, via the real loop with fixture HTML.

Rows: Q1 certified (short-circuit YES), Q2 B2B SaaS (short-circuit NO), Q3 stage.
Branches: sufficient / short-circuit / unanswered / limit hit.
"""
from __future__ import annotations

import pytest

from pipeline.fetchers.base import CreditsExhausted
from pipeline.models import Fact
from pipeline.qualify.loop import ExtractionFailed, Qualifier
from pipeline.signals.base import SignalResult

from .conftest import FixtureFetcher, extractor

B = "https://beta.io"


@pytest.fixture
def emap(settings):
    """Most tests here aim at one rule, so Q1 stays on the homepage. D47 tests raise it."""
    settings.evidence.question("certified").fetch_limit = 1
    return settings.evidence


B2B_BETA = {"b2b_saas": {
    "buyer": ("finance teams", "spend management for finance teams"),
    "buyer_type": ("business", "Beta Ops helps CFOs and finance teams"),
    "is_software": (True, "Beta Ops: spend management for finance teams"),
}}


def run(emap, settings, routes, answers, domain="beta.io", seeded=None, job_boards=None, **kw):
    f = FixtureFetcher(routes)
    q = Qualifier(emap, f, extractor(answers, settings, **kw), job_boards=job_boards)
    return q.run("Beta Ops", domain, seeded), f


# ── Q1: Already certified? ─────────────────────────────────────────────────

def test_q1_short_circuit_certified_is_dropped_and_stops(emap, settings):
    answers = {"https://acme.dev/": {
        "certified": {"certifications": (["SOC 2 Type II", "ISO 27001"],
                                         "Acme Cloud is SOC 2 Type II certified and ISO 27001 compliant")},
        "b2b_saas": {"buyer": ("engineering teams", "incident management for engineering teams"),
                     "buyer_type": ("business", "incident management for engineering teams"),
                     "is_software": (True, "incident management for engineering teams")}}}
    res, f = run(emap, settings, {"https://acme.dev/": "home_certified.html"}, answers, domain="acme.dev")
    assert res.verdict.status == "dropped"
    assert res.verdict.reason == "Already certified"
    assert res.verdict.questions["certified"].result == "short_circuit"
    assert f.calls == ["https://acme.dev/"]  # stopped: no further pages


def test_q1_absence_on_fetched_page_with_footer_is_answered_no(emap, settings):
    answers = {f"{B}/": B2B_BETA, f"{B}/careers": {"stage": {"open_roles_count": (7, "7 open roles")}}}
    res, _ = run(emap, settings, {f"{B}/": "home_clean.html", f"{B}/careers": "careers_many.html"}, answers)
    q1 = res.verdict.questions["certified"]
    assert q1.result == "answered"
    assert q1.facts[-1].provenance == "absence"
    assert res.verdict.status == "qualified" and res.verdict.rank == 1


def test_q1_hidden_text_is_not_evidence(emap, settings):
    # The fixture hides "we are SOC 2 certified" with display:none: the cleaner removes it,
    # so a model "finding" it fails the guard.
    answers = {f"{B}/": {**B2B_BETA, "certified": {"certifications": (["SOC 2"], "we are SOC 2 certified")}},
               f"{B}/careers": {"stage": {"open_roles_count": (7, "7 open roles")}}}
    res, _ = run(emap, settings, {f"{B}/": "home_clean.html", f"{B}/careers": "careers_many.html"}, answers)
    assert res.verdict.status == "qualified"
    assert res.pages[0].discarded  # hallucination guard fired


def test_q1_unanswered_without_footer_qualifies_with_flag(emap, settings):
    g = "https://gamma.io"
    answers = {f"{g}/": {"b2b_saas": {"buyer": ("marketing leaders", "Marketing leaders at B2B companies"),
                                      "buyer_type": ("business", "Marketing leaders at B2B companies"),
                                      "is_software": (True, "analytics for marketing teams")}},
               f"{g}/careers": {"stage": {"funding_stage": ("series_a", "analytics for marketing teams")}}}
    res, _ = run(emap, settings, {f"{g}/": "home_nofooter.html", f"{g}/careers": "careers_few.html"},
                 answers, domain="gamma.io")
    assert res.verdict.questions["certified"].result == "not_answered"
    assert res.verdict.status == "qualified" and res.verdict.rank == 2
    assert any("Certification status unknown" in fl for fl in res.verdict.flags)


def test_q1_limit_homepage_counts_so_security_never_fetched(emap, settings):
    res, f = run(emap, settings, {f"{B}/": "home_clean.html"}, {f"{B}/": B2B_BETA})
    assert f"{B}/security" not in f.calls and f"{B}/trust" not in f.calls
    assert res.verdict.questions["certified"].fetches_used == 1


def test_q1_shipped_config_checks_security_and_trust_pages():
    from pipeline.config import load_settings

    from .conftest import CONFIG, empty_env
    q = load_settings(CONFIG, env=empty_env()).evidence.question("certified")
    assert q.fetch_limit == 3 and [p.page for p in q.where_it_lives] == ["homepage", "/security", "/trust"]


def test_q1_certification_only_on_security_page_drops(emap, settings):
    emap.question("certified").fetch_limit = 3
    answers = {f"{B}/": B2B_BETA,
               f"{B}/security": {"certified": {"certifications": (["SOC 2 Type II"], "SOC 2 Type II certified")}}}
    res, _ = run(emap, settings, {f"{B}/": "home_clean.html", f"{B}/security": "home_certified.html"}, answers)
    assert res.verdict.status == "dropped" and res.verdict.reason == "Already certified"


def test_q1_trust_center_without_readable_certification_is_flagged(emap, settings):
    emap.question("certified").fetch_limit = 3
    seed = [Fact("stage", "funding_stage", "series_b", "raises $40M Series B", "https://techcrunch.com/x", "discovery")]
    res, _ = run(emap, settings, {f"{B}/": "home_clean.html", f"{B}/trust": "trust_center.html"},
                 {f"{B}/": B2B_BETA}, seeded=seed)
    assert res.verdict.status == "qualified" and res.verdict.rank == 2
    assert "trust center" in res.verdict.flags[0]


# ── Q2: B2B SaaS? ──────────────────────────────────────────────────────────

def test_q2_consumer_short_circuits_to_dropped(emap, settings):
    d = "https://delta.app"
    answers = {f"{d}/": {"b2b_saas": {"buyer": ("busy families", "the meal-planning app for busy families"),
                                      "buyer_type": ("consumer", "the meal-planning app for busy families"),
                                      "is_software": (True, "the meal-planning app")}}}
    res, f = run(emap, settings, {f"{d}/": "home_consumer.html"}, answers, domain="delta.app")
    assert res.verdict.status == "dropped" and res.verdict.reason == "Not B2B SaaS"
    assert f.calls == [f"{d}/"]


def test_q2_not_software_short_circuits(emap, settings):
    answers = {f"{B}/": {"b2b_saas": {"is_software": (False, "Beta Ops helps CFOs and finance teams")}}}
    res, _ = run(emap, settings, {f"{B}/": "home_clean.html"}, answers)
    assert res.verdict.status == "dropped"


def test_q2_unanswered_limit_hit_goes_to_manual_review(emap, settings):
    e = "https://epsilon.ai"
    res, f = run(emap, settings, {f"{e}/": "home_vague.html", f"{e}/product": "home_clean.html"}, {},
                 domain="epsilon.ai")
    assert f"{e}/product" not in f.calls  # limit 1, homepage counted
    assert res.verdict.questions["b2b_saas"].result == "not_answered"
    assert res.verdict.status == "flagged" and res.verdict.rank == 3


def test_q2_fetch_limit_raised_in_config_fetches_product(emap, settings):
    emap.question("b2b_saas").fetch_limit = 2
    e = "https://epsilon.ai"
    answers = {f"{e}/product": B2B_BETA}
    res, f = run(emap, settings, {f"{e}/": "home_vague.html", f"{e}/product": "home_clean.html"}, answers,
                 domain="epsilon.ai")
    assert f"{e}/product" in f.calls
    assert res.verdict.questions["b2b_saas"].result == "answered"


# ── Q3: Right stage? ───────────────────────────────────────────────────────

def test_q3_sufficient_from_careers_open_roles(emap, settings):
    answers = {f"{B}/": B2B_BETA, f"{B}/careers": {"stage": {"open_roles_count": (7, "7 open roles")}}}
    res, f = run(emap, settings, {f"{B}/": "home_clean.html", f"{B}/careers": "careers_many.html"}, answers)
    assert res.verdict.questions["stage"].result == "answered"
    assert f"{B}/pricing" not in f.calls  # enough evidence → left the loop


def test_q3_seeded_from_news_needs_no_fetch(emap, settings):
    seed = [Fact("stage", "funding_stage", "series_b", "raises $40M Series B", "https://techcrunch.com/x", "discovery")]
    res, f = run(emap, settings, {f"{B}/": "home_clean.html"}, {f"{B}/": B2B_BETA}, seeded=seed)
    assert res.verdict.status == "qualified" and res.verdict.rank == 1
    assert f.calls == [f"{B}/"]


def test_q3_second_page_answers(emap, settings):
    answers = {f"{B}/": B2B_BETA,
               f"{B}/careers": {"stage": {"open_roles_count": (2, "2 open roles")}},
               f"{B}/pricing": {"stage": {"enterprise_tier": (True, "Enterprise: custom pricing, SSO and SLA")}}}
    res, f = run(emap, settings, {f"{B}/": "home_clean.html", f"{B}/careers": "careers_few.html",
                                  f"{B}/pricing": "pricing_enterprise.html"}, answers)
    assert f.calls == [f"{B}/", f"{B}/careers", f"{B}/pricing"]
    assert res.verdict.status == "qualified" and res.verdict.rank == 1


def test_q3_limit_hit_unanswered_qualifies_lower_rank(emap, settings):
    answers = {f"{B}/": B2B_BETA, f"{B}/careers": {"stage": {"open_roles_count": (2, "2 open roles")}}}
    res, f = run(emap, settings, {f"{B}/": "home_clean.html", f"{B}/careers": "careers_few.html",
                                  f"{B}/pricing": "pricing_basic.html", f"{B}/customers": "pricing_basic.html"},
                 answers)
    assert f"{B}/customers" not in f.calls  # limit 2 reached
    assert res.verdict.questions["stage"].result == "not_answered"
    assert res.verdict.status == "qualified" and res.verdict.rank == 2


def test_q3_failed_page_is_skipped_with_reason_and_next_page_tried(emap, settings):
    answers = {f"{B}/": B2B_BETA,
               f"{B}/pricing": {"stage": {"enterprise_tier": (True, "Enterprise: custom pricing, SSO and SLA")}}}
    res, f = run(emap, settings, {f"{B}/": "home_clean.html", f"{B}/careers": ("error", "blocked"),
                                  f"{B}/pricing": "pricing_enterprise.html"}, answers)
    assert res.verdict.questions["stage"].result == "answered"
    skipped = [p for p in res.verdict.pages if not p.ok]
    assert skipped and skipped[0].error_detail == "blocked by site"


def test_q3_unanswered_note_explains_skipped_pages(emap, settings):
    res, _ = run(emap, settings, {f"{B}/": "home_clean.html", f"{B}/careers": ("error", "blocked"),
                                  f"{B}/pricing": ("error", "timeout"), f"{B}/customers": ("error", "timeout")},
                 {f"{B}/": B2B_BETA})
    note = res.verdict.questions["stage"].note
    assert "couldn't fetch /careers: blocked by site" in note


class FakeBoards:
    def __init__(self):
        self.lookups = 0

    def is_board_url(self, url):
        return "greenhouse.io" in url

    def lookup(self, links):
        if any("greenhouse.io/zetasec" in l["url"] for l in links):
            self.lookups += 1
            return SignalResult("greenhouse", True, open_roles=12, board_url="https://boards.greenhouse.io/zetasec",
                                api_url="https://boards-api.greenhouse.io/v1/boards/zetasec/jobs")
        return None


def test_q3_job_board_api_counts_roles_without_page_credit(emap, settings):
    z = "https://zeta.dev"
    answers = {f"{z}/": {"b2b_saas": {"buyer": ("security teams", "Security teams at SaaS companies use Zeta"),
                                      "buyer_type": ("business", "Security teams at SaaS companies use Zeta"),
                                      "is_software": (True, "API security for developer teams")}}}
    boards = FakeBoards()
    res, f = run(emap, settings, {f"{z}/": "home_greenhouse.html"}, answers, domain="zeta.dev", job_boards=boards)
    assert f.calls == [f"{z}/"]
    stage = res.verdict.questions["stage"]
    assert stage.result == "answered"
    assert any(x.provenance == "api" and x.value == 12 for x in stage.facts)


# ── Global limits and reuse ────────────────────────────────────────────────

def test_global_extra_page_cap(emap, settings):
    emap.global_.extra_page_cap = 1
    answers = {f"{B}/": B2B_BETA, f"{B}/careers": {"stage": {"open_roles_count": (2, "2 open roles")}}}
    res, f = run(emap, settings, {f"{B}/": "home_clean.html", f"{B}/careers": "careers_few.html",
                                  f"{B}/pricing": "pricing_enterprise.html"}, answers)
    assert len(f.calls) == 2


def test_never_fetches_same_url_twice(emap, settings):
    # Make Q2 also look at /careers: it must reuse the page, not refetch it.
    emap.question("b2b_saas").where_it_lives[1].page = "/careers"
    emap.question("b2b_saas").where_it_lives[1].link_match = None
    emap.question("b2b_saas").fetch_limit = 2
    e = "https://beta.io"
    res, f = run(emap, settings, {f"{e}/": "home_vague.html", f"{e}/careers": "careers_few.html"}, {})
    assert len(f.calls) == len(set(f.calls))


def test_credits_exhausted_propagates(emap, settings):
    with pytest.raises(CreditsExhausted):
        run(emap, settings, {f"{B}/": "home_clean.html", f"{B}/careers": "CREDITS"}, {f"{B}/": B2B_BETA})


def test_extraction_failure_raises_for_retry(emap, settings):
    with pytest.raises(ExtractionFailed):
        run(emap, settings, {f"{B}/": "home_clean.html"}, {}, raise_for={f"{B}/"})


def test_homepage_failure_flags_with_reason(emap, settings):
    res, _ = run(emap, settings, {f"{B}/": ("error", "blocked")}, {})
    assert res.verdict.status == "flagged"
    assert "couldn't fetch homepage: blocked by site" in res.verdict.questions["b2b_saas"].note


# ── Careers link matching on the shipped config ────────────────────────────

@pytest.mark.parametrize("links, want", [
    ([{"url": "https://earendil.com/join/", "text": "Join"}], "https://earendil.com/join/"),
    ([{"url": "https://beta.io/team", "text": "Join our team"}], "https://beta.io/team"),
    ([{"url": "https://beta.io/company/careers", "text": "Careers"}], "https://beta.io/company/careers"),
    ([{"url": "https://beta.io/join-waitlist", "text": "Join"}], None),   # a sign-up page, not careers
    ([{"url": "https://beta.io/signup", "text": "Join now"}], None),
])
def test_careers_link_match(links, want):
    from pipeline.config import load_settings

    from .conftest import CONFIG, empty_env
    q = load_settings(CONFIG, env=empty_env()).evidence.question("stage")
    ref = q.where_it_lives[0]
    domain = links[0]["url"].split("/")[2]
    qual = Qualifier.__new__(Qualifier)
    qual.job_boards = None
    assert qual._resolve(ref, domain, links) == (want or f"https://{domain}/careers")
