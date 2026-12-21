"""The shadow fetcher must never change production results or slow the run (D12/D13)."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

from pipeline.extract.gemini import PageExtractor
from pipeline.models import FetchResult
from pipeline.qualify import compare
from pipeline.qualify.loop import Qualifier, ShadowRunner

from .conftest import FakeLLM, FixtureFetcher, extractor
from .test_qualification_rules import B, B2B_BETA

ROUTES = {f"{B}/": "home_clean.html", f"{B}/careers": "careers_few.html", f"{B}/pricing": "pricing_enterprise.html"}
ANSWERS = {f"{B}/": B2B_BETA,
           f"{B}/careers": {"stage": {"open_roles_count": (2, "2 open roles")}},
           f"{B}/pricing": {"stage": {"enterprise_tier": (True, "Enterprise: custom pricing, SSO and SLA")}}}


def baseline(emap, settings):
    f = FixtureFetcher(ROUTES)
    return Qualifier(emap, f, extractor(ANSWERS, settings)).run("Beta Ops", "beta.io"), f


def with_shadow(emap, settings, shadow_fetcher, shadow_answers=None, shadow_raise=None):
    ex = ThreadPoolExecutor(max_workers=2)
    sh = ShadowRunner(shadow_fetcher, PageExtractor(FakeLLM(shadow_answers or ANSWERS, raise_for=shadow_raise),
                                                    settings.pipeline.gemini), ex)
    f = FixtureFetcher(ROUTES)
    t0 = time.monotonic()
    res = Qualifier(emap, f, extractor(ANSWERS, settings), shadow=sh).run("Beta Ops", "beta.io")
    return res, f, time.monotonic() - t0, ex


def same(a, b):
    return (a.verdict.status, a.verdict.rank, a.verdict.flags, {k: v.result for k, v in a.verdict.questions.items()}) == \
           (b.verdict.status, b.verdict.rank, b.verdict.flags, {k: v.result for k, v in b.verdict.questions.items()})


class Boom:
    name = "ours"

    def fetch(self, url):
        raise RuntimeError("shadow exploded")


def test_shadow_exception_does_not_change_production(emap, settings):
    base, fb = baseline(emap, settings)
    res, f, _, ex = with_shadow(emap, settings, Boom())
    assert same(base, res)
    assert f.calls == fb.calls
    done, pending = compare.collect(res.shadow_tasks, timeout=5)
    assert not pending and all(sp.error for _, sp in done)
    ex.shutdown()


def test_shadow_different_answers_do_not_change_production(emap, settings):
    base, _ = baseline(emap, settings)
    # Shadow "finds" a certification (and its page says so): production must still qualify.
    shadow_answers = {f"{B}/": {**B2B_BETA, "certified": {"certifications": (["SOC 2"], "Privacy · Terms")}}}
    sf = FixtureFetcher(ROUTES, name="ours")
    res, _, _, ex = with_shadow(emap, settings, sf, shadow_answers)
    assert same(base, res)
    assert res.verdict.status == "qualified"
    done, _ = compare.collect(res.shadow_tasks, timeout=5)
    by_url = {sp.url: sp for _, sp in done}
    assert set(by_url) == {p.url for p in res.verdict.pages}  # shadow followed the primary's exact path
    row = compare.build_row(emap, res.pages[1], by_url[res.pages[1].url])
    assert row.questions["stage"]["agree"] is False  # shadow gave no stage answer on /careers
    ex.shutdown()


def test_slow_shadow_does_not_slow_production(emap, settings):
    slow = FixtureFetcher(ROUTES, name="ours", delay=1.5)
    res, f, elapsed, ex = with_shadow(emap, settings, slow)
    assert elapsed < 1.0
    assert res.verdict.status == "qualified"
    done, pending = compare.collect(res.shadow_tasks, timeout=0)
    assert pending  # still running; production already finished
    ex.shutdown(wait=False, cancel_futures=True)


def test_shadow_extraction_error_is_ignored(emap, settings):
    base, _ = baseline(emap, settings)
    sf = FixtureFetcher(ROUTES, name="ours")
    res, _, _, ex = with_shadow(emap, settings, sf, shadow_raise={f"{B}/"})
    assert same(base, res)
    ex.shutdown()


def test_shadow_status_is_hypothetical_only(emap, settings):
    sf = FixtureFetcher({f"{B}/": "home_clean.html"}, name="ours")  # shadow 404s on careers/pricing
    res, _, _, ex = with_shadow(emap, settings, sf)
    done, _ = compare.collect(res.shadow_tasks, timeout=5)
    status = compare.shadow_status(emap, [sp for _, sp in done], res.verdict.pages, [])
    assert status == "qualified:2"          # shadow would have given a lower rank…
    assert res.verdict.rank == 1            # …but production is unaffected
    ex.shutdown()
