"""Runner + store against a real (embedded) Postgres. No network.

Covers: credits exhausted mid-run / at start, exit codes, human status never
overwritten, same-day idempotency, Hunter only for qualified companies,
Hunter quota → contact pending, extraction failure → retried next run.
"""
from __future__ import annotations

import tempfile
import uuid

import pytest

from pipeline.contacts.hunter import HunterQuotaExhausted
from pipeline.db.store import Store, connect, migrate
from pipeline.runner import EXIT_NO_CREDITS, EXIT_OK, run_pipeline
from pipeline.stages.enrich_contacts import EnrichContacts
from pipeline.stages.qualify import Qualify
from pipeline.stages.store_output import StoreOutput

from .conftest import FakeLLM, FixtureFetcher

pgserver = pytest.importorskip("pgserver")


@pytest.fixture(scope="session")
def pg():
    srv = pgserver.get_server(tempfile.mkdtemp(), cleanup_mode="stop")
    yield srv
    srv.cleanup()


@pytest.fixture
def store(pg):
    admin = connect(pg.get_uri())
    name = "t_" + uuid.uuid4().hex[:10]
    admin.execute(f"create database {name}")
    uri = pg.get_uri().replace("/postgres?", f"/{name}?")
    conn = connect(uri)
    migrate(conn)
    yield Store(conn)
    conn.close()


class FakeBF(FixtureFetcher):
    def __init__(self, routes, balance=100):
        super().__init__(routes)
        self.bal = balance

    def account(self):
        return {"creditsBalance": self.bal, "planId": "free"}

    def balance(self):
        return self.bal


class FakeHunter:
    def __init__(self, remaining=10.0, quota_after=None):
        self.rem = remaining
        self.searched: list[str] = []
        self.quota_after = quota_after

    def remaining(self):
        return self.rem, {"plan": "free"}

    def domain_search(self, domain, icp):
        if self.quota_after is not None and len(self.searched) >= self.quota_after:
            raise HunterQuotaExhausted()
        self.searched.append(domain)
        return [{"value": f"ciso@{domain}", "first_name": "Sam", "last_name": "Lee", "position": "CISO",
                 "confidence": 92, "seniority": "executive", "department": "it"}]


class Alerts:
    def __init__(self):
        self.sent = []

    def send(self, a):
        self.sent.append(a.kind)
        return {}


def b2b(domain):
    return {f"https://{domain}/": {
        "b2b_saas": {"buyer": ("finance teams", "spend management for finance teams"),
                     "buyer_type": ("business", "Beta Ops helps CFOs and finance teams"),
                     "is_software": (True, "spend management for finance teams")},
        "stage": {"funding_stage": ("series_a", "spend management for finance teams")}}}


def queue_companies(store, domains, org=None):
    ids = []
    for d in domains:
        ids.append(store.add_company(org_id=org, name=d.split(".")[0].title(), domain=d, stage="series_a",
                                     amount=None, source_url=f"https://news/{d}", domain_method="test"))
    return ids


STAGES = [Qualify(), EnrichContacts(), StoreOutput()]  # discovery is exercised separately


def run(settings, store, bf, llm, hunter=None, alerts=None, limit=10):
    return run_pipeline(settings, store, betterfetch=bf, llm=llm, hunter=hunter, alerts=alerts, stages=STAGES,
                        trigger="local", limit=limit)


def shortlist_stage(store):
    """Qualify reads ctx.shortlist, normally filled by Discover; emulate with the queue."""
    class Q:
        name = "discover"

        def run(self, ctx):
            ctx.shortlist = store.queue()
    return Q()


def go(settings, store, bf, llm, **kw):
    return run_pipeline(settings, store, betterfetch=bf, llm=llm, stages=[shortlist_stage(store), *STAGES],
                        trigger="local", **kw)


def status(store, domain):
    return store.company_by_domain(domain)


# ── tests ──────────────────────────────────────────────────────────────────

def test_credits_run_out_mid_run(settings, store):
    queue_companies(store, ["a.io", "b.io", "c.io"])
    routes = {"https://a.io/": "home_clean.html", "https://b.io/": "CREDITS", "https://c.io/": "home_clean.html"}
    answers = {**b2b("a.io"), **b2b("c.io")}
    bf, hunter, alerts = FakeBF(routes), FakeHunter(), Alerts()
    code = go(settings, store, bf, FakeLLM(answers), hunter=hunter, alerts=alerts)
    assert code == EXIT_NO_CREDITS
    assert status(store, "a.io")["status"] == "qualified"
    assert status(store, "b.io")["status"] == "waiting_for_credits"   # never flagged/dropped
    assert status(store, "c.io")["status"] == "waiting_for_credits"
    assert "https://c.io/" not in bf.calls                             # all fetching stopped
    assert hunter.searched == ["a.io"]                                 # qualified ones still get contacts
    run_row = store.c.execute("select * from runs order by started_at desc limit 1").fetchone()
    assert run_row["status"] == "stopped_no_credits" and run_row["stopped_at"] is not None
    assert run_row["waiting"] == 2
    assert "credits_out" in alerts.sent


def test_waiting_companies_processed_first_next_run(settings, store):
    queue_companies(store, ["a.io"])
    go(settings, store, FakeBF({"https://a.io/": "CREDITS"}), FakeLLM({}))
    assert status(store, "a.io")["status"] == "waiting_for_credits"
    # Next day's run (same test day → clear today's record to emulate a new day).
    store.c.execute("update run_companies set run_date = run_date - 1")
    queue_companies(store, ["z.io"])
    bf = FakeBF({"https://a.io/": "home_clean.html", "https://z.io/": "home_clean.html"})
    code = go(settings, store, bf, FakeLLM({**b2b("a.io"), **b2b("z.io")}))
    assert code == EXIT_OK
    assert bf.calls[0] == "https://a.io/"
    assert status(store, "a.io")["status"] == "qualified"


def test_balance_zero_at_start_fetches_nothing(settings, store):
    queue_companies(store, ["a.io"])
    bf = FakeBF({"https://a.io/": "home_clean.html"}, balance=0)
    code = go(settings, store, bf, FakeLLM(b2b("a.io")))
    assert code == EXIT_NO_CREDITS
    assert bf.calls == []
    assert status(store, "a.io")["status"] == "waiting_for_credits"


def test_human_status_never_overwritten(settings, store):
    (cid,) = queue_companies(store, ["a.io"])
    store.set_status(cid, "dropped", rank=None, flags=[], reason="Not a fit", run_id=None, by="sam@sprinto.com",
                     note="checked manually")
    assert store.set_status(cid, "qualified", rank=1, flags=[], reason="x", run_id=None) is False
    # Rediscovered later: queued again by discovery, but the person's status stays.
    store.add_company(org_id=None, name="A", domain="a.io", stage="series_b", amount=None, source_url="u2",
                      domain_method="t")
    row = status(store, "a.io")
    assert row["status"] == "dropped" and row["status_set_by"] == "user"
    changes = store.c.execute("select * from status_changes where company_id = %s", (cid,)).fetchall()
    assert [c["changed_by"] for c in changes] == ["sam@sprinto.com"]


def test_same_day_rerun_creates_no_duplicates(settings, store):
    queue_companies(store, ["a.io"])
    routes = {"https://a.io/": "home_clean.html"}
    go(settings, store, FakeBF(routes), FakeLLM(b2b("a.io")), hunter=FakeHunter())
    bf2 = FakeBF(routes)
    go(settings, store, bf2, FakeLLM(b2b("a.io")), hunter=FakeHunter())
    assert bf2.calls == []  # already processed today
    n = lambda t: store.c.execute(f"select count(*) as n from {t}").fetchone()["n"]
    assert n("companies") == 1 and n("run_companies") == 1 and n("contacts") == 1
    assert n("evidence") == 3


def test_hunter_never_called_for_dropped_or_flagged(settings, store):
    queue_companies(store, ["drop.io", "flag.io", "ok.io"])
    routes = {"https://drop.io/": "home_consumer.html", "https://flag.io/": "home_vague.html",
              "https://ok.io/": "home_clean.html"}
    answers = {"https://drop.io/": {"b2b_saas": {"buyer_type": ("consumer", "the meal-planning app for busy families")}},
               **b2b("ok.io")}
    hunter = FakeHunter()
    go(settings, store, FakeBF(routes), FakeLLM(answers), hunter=hunter)
    assert status(store, "drop.io")["status"] == "dropped"
    assert status(store, "flag.io")["status"] == "flagged"
    assert hunter.searched == ["ok.io"]
    assert status(store, "flag.io")["contact_status"] == "none"


def test_hunter_quota_exhausted_marks_contact_pending(settings, store):
    queue_companies(store, ["a.io", "b.io"])
    routes = {"https://a.io/": "home_clean.html", "https://b.io/": "home_clean.html"}
    hunter = FakeHunter(quota_after=1)
    go(settings, store, FakeBF(routes), FakeLLM({**b2b("a.io"), **b2b("b.io")}), hunter=hunter)
    assert status(store, "a.io")["contact_status"] == "found"
    assert status(store, "b.io")["contact_status"] == "pending"
    # Next run retries pending contacts first.
    h2 = FakeHunter()
    go(settings, store, FakeBF(routes), FakeLLM({}), hunter=h2)
    assert h2.searched == ["b.io"]


def test_extraction_failure_keeps_company_queued_for_retry(settings, store):
    queue_companies(store, ["a.io"])
    routes = {"https://a.io/": "home_clean.html"}
    code = go(settings, store, FakeBF(routes), FakeLLM({}, raise_for={"https://a.io/"}))
    assert code == EXIT_OK
    row = status(store, "a.io")
    assert row["status"] == "queued" and row["attempts"] == 1 and "AI extraction failed" in row["last_error"]


def test_evidence_trail_records_skipped_page_reason(settings, store):
    queue_companies(store, ["a.io"])
    routes = {"https://a.io/": "home_clean.html", "https://a.io/careers": ("error", "blocked")}
    answers = {"https://a.io/": b2b("a.io")["https://a.io/"]}
    answers["https://a.io/"]["stage"] = {}
    go(settings, store, FakeBF(routes), FakeLLM(answers))
    pf = store.c.execute("select * from page_fetches where not ok and label = '/careers'").fetchall()
    assert pf and pf[0]["error_detail"] == "blocked by site"


# ── free-first (D101-D103) ──────────────────────────────────────────────────

class Free(FixtureFetcher):
    """Our scraper in tests: no credits; counts how many fetches overlap."""

    def __init__(self, routes, delay=0.0):
        super().__init__(routes, name="ours", credits_per_page=0, delay=delay)
        import threading
        self._lock, self.now, self.peak = threading.Lock(), 0, 0

    def fetch(self, url):
        with self._lock:
            self.now += 1
            self.peak = max(self.peak, self.now)
        try:
            return super().fetch(url)
        finally:
            with self._lock:
                self.now -= 1


def test_free_first_qualifies_in_parallel_and_pays_only_to_confirm(settings, store):
    settings.pipeline.fetch.min_free_chars = 0
    doms = ["a.io", "b.io", "c.io", "d.io"]
    queue_companies(store, doms)
    routes = {f"https://{d}/": "home_clean.html" for d in doms}
    answers = {k: v for d in doms for k, v in b2b(d).items()}
    free, bf = Free(routes, delay=0.2), FakeBF(routes)
    code = go(settings, store, bf, FakeLLM(answers), hunter=FakeHunter(), free_fetcher=free)
    assert code == EXIT_OK
    assert all(status(store, d)["status"] == "qualified" for d in doms)
    assert free.peak > 1                                       # companies ran at the same time
    assert sorted(bf.calls) == [f"https://{d}/" for d in doms]  # BetterFetch only for the certification check
    run_row = store.c.execute("select * from runs order by started_at desc limit 1").fetchone()
    assert run_row["credits_used"] == 4


def test_free_first_credits_run_out(settings, store):
    settings.pipeline.fetch.min_free_chars = 0
    settings.pipeline.fetch.company_workers = 1                # one at a time: the order is exact
    queue_companies(store, ["a.io", "b.io", "c.io"])
    free = Free({f"https://{d}/": "home_clean.html" for d in ("a.io", "b.io", "c.io")})
    bf = FakeBF({"https://a.io/": "home_clean.html", "https://b.io/": "CREDITS", "https://c.io/": "home_clean.html"})
    answers = {**b2b("a.io"), **b2b("b.io"), **b2b("c.io")}
    code = go(settings, store, bf, FakeLLM(answers), hunter=FakeHunter(), alerts=Alerts(), free_fetcher=free)
    assert code == EXIT_NO_CREDITS
    assert status(store, "a.io")["status"] == "qualified"
    assert status(store, "b.io")["status"] == "waiting_for_credits"
    assert status(store, "c.io")["status"] == "waiting_for_credits"
    assert "https://c.io/" not in free.calls                   # nothing more is fetched
