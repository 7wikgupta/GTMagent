"""Shared test doubles. No test makes a real network call."""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

import pytest

from pipeline.config import load_settings, Env
from pipeline.extract.gemini import PageExtractor
from pipeline.fetchers.base import CreditsExhausted
from pipeline.fetchers.html_clean import clean_html
from pipeline.models import FetchResult

FIX = Path(__file__).parent / "fixtures"
CONFIG = Path(__file__).resolve().parents[2] / "config"


def empty_env() -> Env:
    return Env(database_url=None, gemini_api_key=None, gemini_model=None, betterfetch_api_key=None,
               hunter_api_key=None, supabase_url=None, supabase_service_role_key=None, slack_webhook_url=None,
               gmail_smtp_user=None, gmail_app_password=None, alert_emails=[], dashboard_url=None,
               github_run_url=None, shadow_enabled_override=None)


@pytest.fixture
def settings():
    return load_settings(CONFIG, env=empty_env())


@pytest.fixture
def emap(settings):
    return settings.evidence


class FixtureFetcher:
    """url → fixture file name | ('error', code) | 'CREDITS' | callable."""

    def __init__(self, routes: dict[str, Any], name: str = "betterfetch", credits_per_page: int = 1,
                 delay: float = 0.0):
        self.routes = routes
        self.name = name
        self.calls: list[str] = []
        self.cpp = credits_per_page
        self.delay = delay

    def fetch(self, url: str) -> FetchResult:
        self.calls.append(url)
        if self.delay:
            time.sleep(self.delay)
        key = url.rstrip("/") if url.rstrip("/") in self.routes else url
        route = self.routes.get(key, self.routes.get(url))
        if route is None:
            return FetchResult(url=url, ok=False, status=404, error="http_404", error_detail="page not found (404)")
        if callable(route):
            return route(url)
        if route == "CREDITS":
            raise CreditsExhausted(0)
        if isinstance(route, tuple) and route[0] == "error":
            return FetchResult(url=url, ok=False, status=None, error=route[1], error_detail=route[1])
        html = (FIX / route).read_text()
        text, footer, links = clean_html(html, url)
        return FetchResult(url=url, ok=True, text=text, footer=footer, links=links, status=200, ms=5,
                           chars=len(text), credits=self.cpp)


class FakeLLM:
    """Returns canned extraction per page URL: {url: {qid: {field: (value, quote)}}}."""

    def __init__(self, answers: dict[str, dict[str, dict[str, tuple]]], raise_for: set[str] | None = None):
        self.answers = answers
        self.raise_for = raise_for or set()
        self.prompts: list[str] = []

    def generate_json(self, prompt: str, schema: dict, system: str | None = None) -> dict:
        self.prompts.append(prompt)
        url = re.search(r"Page URL: (\S+)", prompt).group(1)
        if url in self.raise_for:
            from pipeline.extract.gemini import GeminiError
            raise GeminiError("boom")
        page = self.answers.get(url, {})
        out: dict = {}
        for qid, qschema in schema["properties"].items():
            out[qid] = {}
            for field in qschema["properties"]:
                val, quote = page.get(qid, {}).get(field, (None, None))
                out[qid][field] = {"value": val, "quote": quote}
        return out

    def grounded(self, prompt: str):
        return "", []


def extractor(answers, settings, **kw) -> PageExtractor:
    return PageExtractor(FakeLLM(answers, **kw), settings.pipeline.gemini)
