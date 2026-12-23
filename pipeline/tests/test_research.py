"""Research: isolation, parsing a saved fixture, and every rule that drops a fact."""
from __future__ import annotations

import json
from datetime import date, timedelta

import httpx
import pytest

from pipeline.research import last30days as l30
from pipeline.research.collect import Item, Subject, collect, items_from_tool
from pipeline.research.facts import author_matches, extract_facts, funding_facts, prefilter, url_works
from pipeline.drafting.pitch import load_pitch

from .conftest import CONFIG, FIX

TODAY = date(2026, 12, 20)
S = Subject("Beta Ops", "beta.io", "Ada", "Example", "CTO", "finance teams")
SIGNALS = load_pitch(CONFIG)[0].signals


@pytest.fixture
def cfg(settings):
    return settings.pipeline.research


def item(**kw):
    base = dict(search="company", source_type="news", title="Beta Ops opens a London office",
                text="Beta Ops said it is expanding to the UK.", url="https://news.example/1", author=None,
                published_at=TODAY - timedelta(days=3))
    return Item(**{**base, **kw})


def fact(**kw):
    base = dict(item=0, text="Beta Ops opened a London office.", quote="expanding to the UK", about="company",
                is_match=True, authored_by_person=False, sensitive_topic=False, relevance=2, signals=[])
    return {**base, **kw}


class LLM:
    model = "fake"

    def __init__(self, *facts):
        self.facts, self.prompts = list(facts), []

    def generate_traced(self, prompt, schema, *, system=None, temperature=None):
        self.prompts.append(prompt)
        return {"data": {"facts": self.facts}, "raw": "{}", "tokens_in": 1, "tokens_out": 1, "seconds": 0}


def judge_one(cfg, it, row, works=lambda u: True):
    facts, _ = extract_facts([it], S, cfg, SIGNALS, LLM(row), today=TODAY, works=works)
    assert len(facts) == 1
    return facts[0]


# ── the tool ────────────────────────────────────────────────────────────────

def test_child_process_gets_no_keys(monkeypatch):
    for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "BRAVE_API_KEY", "OPENAI_API_KEY", "DATABASE_URL"):
        monkeypatch.setenv(k, "secret-value")
    env = l30.child_env("/tmp/x")
    assert "secret-value" not in env.values() and not [k for k in env if k.endswith("_KEY")]
    assert env["LAST30DAYS_REASONING_PROVIDER"] == "local" and env["HOME"] == "/tmp/x"


def test_pinned_commit_is_recorded():
    assert len(l30.pinned_commit()) == 40


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch):
    monkeypatch.setattr("pipeline.research.collect.NEWS_RETRY_S", 0)


def test_unused_results_are_still_accounted_for(cfg):
    facts, _ = extract_facts([item(), item(search="person", url="https://b.example", title="Another")], S, cfg, SIGNALS, LLM(),
                             today=TODAY, works=lambda u: True)
    assert [f.drop_reason for f in facts] == ["no clear relevance"] * 2
    text = {f.about: f.text for f in facts}
    assert text["company"] and text["person_professional"] is None      # nothing kept about the person


def fixture_run(kind, *_a, **_k):
    if kind == "company":
        return l30.ToolRun("company", False, 90, error="timeout")
    return l30.ToolRun(kind, True, 5, json.loads((FIX / "last30days_person.json").read_text()))


def test_parses_saved_tool_output():
    items = items_from_tool(fixture_run("person"))
    assert [i.source_type for i in items] == ["youtube", "youtube"]
    assert items[0].published_at == date(2026, 12, 10) and items[1].published_at is None


def test_one_failed_search_is_partial_and_the_rest_is_kept(cfg):
    cfg.company_sources, cfg.person_sources = ["jobs", "hackernews"], ["hackernews", "youtube"]  # the saved fixture's sources
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    got = collect(S, cfg, http=http, runner=fixture_run, today=TODAY)
    assert got.status == "partial" and len(got.items) == 2
    states = {(s["source"], s["search"]): s["state"] for s in got.sources}
    assert states[("jobs", "company")] == "timeout" and states[("news", "company")] == "error"
    assert states[("web", "both")] == "skipped"          # no Brave key


def test_brave_used_only_with_a_key_and_under_its_limit(cfg):
    seen = []

    def reply(r):
        seen.append(r.url.host)
        if "brave" in r.url.host:
            return httpx.Response(200, json={"web": {"results": [
                {"title": "Beta Ops news", "description": "x", "url": "https://a.example", "page_age": "2026-12-12T00:00:00"}]}})
        return httpx.Response(200, text="<rss><channel></channel></rss>")
    http = httpx.Client(transport=httpx.MockTransport(reply))
    got = collect(S, cfg, brave_key="k", http=http, runner=fixture_run, today=TODAY)
    assert sum("brave" in h for h in seen) == 2 and any(i.source_type == "web" for i in got.items)
    seen.clear()
    collect(S, cfg, brave_key="k", brave_used=cfg.brave_monthly_limit, http=http, runner=fixture_run, today=TODAY)
    assert not any("brave" in h for h in seen)


def test_brave_markup_is_removed_so_quotes_match(cfg):
    row = {"title": "Beta Ops raises $9M", "url": "https://a.example", "page_age": "2026-12-12T00:00:00",
           "description": "<strong>Beta Ops</strong>, a &quot;spend&quot; startup, raised $9M"}
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(
        200, json={"web": {"results": [row]}}) if "brave" in r.url.host else httpx.Response(500)))
    got = collect(S, cfg, brave_key="k", http=http, runner=fixture_run, today=TODAY)
    it = next(i for i in got.items if i.source_type == "web" and i.search == "company")
    assert it.text == 'Beta Ops, a "spend" startup, raised $9M'
    assert judge_one(cfg, it, fact(quote="Beta Ops, a \"spend\" startup, raised $9M")).kept


@pytest.mark.parametrize("title,url,kept", [
    ("Beta Ops raises $9M", "https://news.example/1", True),
    ("Another startup launches", "https://news.example/2", False),      # Beta Ops only in the sidebar
    ("Our new research project", "https://beta.io/blog/x", True)])      # the company's own site
def test_web_pages_must_be_about_the_company(cfg, title, url, kept):
    it = item(source_type="web", title=title, url=url)
    f = judge_one(cfg, it, fact())
    assert f.kept is kept and (kept or f.drop_reason == "only mentions the company in passing")


# ── filtering ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kw,reason", [
    ({"url": ""}, "no source URL"),
    ({"published_at": None}, "no date"),
    ({"published_at": TODAY - timedelta(days=31)}, "older than 30 days"),
])
def test_dropped_before_gemini_sees_it(cfg, kw, reason):
    ok, dropped = prefilter([item(**kw)], cfg, TODAY)
    assert not ok and dropped[0].drop_reason == reason and not dropped[0].kept


def test_unscreened_person_results_store_no_text(cfg):
    _, dropped = prefilter([item(search="person", published_at=None, title="Something private")], cfg, TODAY)
    assert dropped[0].text is None and dropped[0].source_url is None


def test_good_company_fact_is_kept(cfg):
    f = judge_one(cfg, item(), fact(signals=["new_market_or_regulated_vertical", "made_up"]))
    assert f.kept and f.signals == ["new_market_or_regulated_vertical"] and f.source_url == "https://news.example/1"


@pytest.mark.parametrize("row,reason", [
    ({"quote": "raised a billion"}, "quote not found in the source"),
    ({"is_match": False}, "about a different company or person"),
    ({"relevance": 0}, "no clear relevance"),
])
def test_company_fact_dropped(cfg, row, reason):
    assert judge_one(cfg, item(), fact(**row)).drop_reason == reason


def test_dead_link_dropped(cfg):
    assert judge_one(cfg, item(), fact(), works=lambda u: False).drop_reason == "source link doesn't work"


def test_url_rules():
    codes = {"/ok": 200, "/bot": 403, "/gone": 404}
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(codes[r.url.path])))
    assert url_works("https://a.example/ok", http) and url_works("https://a.example/bot", http)
    assert not url_works("https://a.example/gone", http) and not url_works("javascript:x", http)


PERSON = dict(about="person_professional", authored_by_person=True, text="Ada argued questionnaires repeat themselves.",
              quote="security questionnaires ask the same forty things")


def talk(**kw):
    i = items_from_tool(fixture_run("person"))[0]
    for k, v in kw.items():
        setattr(i, k, v)
    return i


def test_contacts_own_talk_is_kept(cfg):
    f = judge_one(cfg, talk(), fact(**PERSON, signals=["questionnaire_pain"]))
    assert f.kept and f.authored_by_person


def test_post_about_the_contact_is_dropped_even_if_gemini_says_authored(cfg):
    it = talk(source_type="web", title="A profile of Ada Example", url="https://blog.example/p")
    f = judge_one(cfg, it, fact(**PERSON))
    assert f.drop_reason == "not written by the contact" and f.text is None and f.source_url is None


def test_same_name_at_another_company_is_dropped(cfg):
    it = talk(text="security questionnaires ask the same forty things", title="Ada Example on questionnaires")
    assert judge_one(cfg, it, fact(**PERSON)).drop_reason == "couldn't confirm it's the same person"


@pytest.mark.parametrize("row", [
    {"sensitive_topic": True},                                        # Gemini's label
    {"text": "Ada wrote about her divorce.", "sensitive_topic": False},   # code catches what Gemini missed
])
def test_sensitive_fact_keeps_no_text(cfg, row):
    f = judge_one(cfg, talk(), fact(**{**PERSON, **row}))
    assert f.sensitive_topic and not f.kept
    assert (f.text, f.quote, f.source_url) == (None, None, None)


@pytest.mark.parametrize("url,title,ok", [
    ("https://www.linkedin.com/posts/ada-example-12ab_topic-activity-1", "Post", True),
    ("https://www.linkedin.com/posts/bob-other_ada-example-activity-1", "Post", False),
    ("https://x.com/someone/status/1", "Ada Example on X: \"hello\"", True),
    ("https://x.com/someone/status/1", "Bob on X: thanks Ada Example", False),
])
def test_author_match(url, title, ok):
    assert author_matches(item(source_type="web", url=url, title=title), S) is ok


def test_recent_funding_news_becomes_a_fact(cfg):
    from datetime import datetime, timezone
    ev = lambda d: {"article_title": "Beta raises", "article_url": "https://n.example", "published_at":
                    datetime(2026, 12, d, tzinfo=timezone.utc) if d else None}
    assert funding_facts([ev(15)], cfg, TODAY)[0].signals == ["fresh_funding"]
    assert funding_facts([ev(None)], cfg, TODAY) == []



def test_empty_source_list_skips_the_tool(cfg):
    """D99: the person search has no last30days sources, so the tool runs only for the company."""
    cfg.person_sources = []
    calls = []
    def runner(kind, *a, **kw):
        calls.append(kind)
        return fixture_run(kind, *a, **kw)
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    got = collect(S, cfg, http=http, runner=runner, today=TODAY)
    assert calls == ["company"]
    assert not any(s["search"] == "person" and s["source"] in ("hackernews", "youtube") for s in got.sources)


def test_shipped_config_drops_hackernews_and_youtube():
    from pipeline.config import load_settings

    from .conftest import CONFIG, empty_env
    r = load_settings(CONFIG, env=empty_env()).pipeline.research
    assert r.company_sources == ["jobs"] and r.person_sources == []
