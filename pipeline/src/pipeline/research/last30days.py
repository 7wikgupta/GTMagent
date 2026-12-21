"""Runs the vendored last30days script as an isolated subprocess and returns its raw JSON.

The child gets an allowlisted environment, an empty HOME and a minimal PATH, so it can't
see our API keys, saved logins, browser cookies or the macOS Keychain. Its own LLM
reranking is pinned to local scoring, so nothing goes to a reasoning provider.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

VENDOR = Path(__file__).resolve().parents[3] / "vendor" / "last30days"
SCRIPT = VENDOR / "scripts" / "last30days.py"

# Free and keyless. Final list is decision D46.
KEYLESS_SOURCES = ("web", "jobs", "hackernews", "github", "reddit", "youtube")


@dataclass
class ToolRun:
    kind: str                       # company | person
    ok: bool
    seconds: float
    report: dict[str, Any] = field(default_factory=dict)
    error: str | None = None        # never holds tool output: it can name people

    @property
    def source_status(self) -> dict[str, Any]:
        return self.report.get("source_status") or {}

    @property
    def items(self) -> dict[str, list[dict]]:
        return self.report.get("items_by_source") or {}


def pinned_commit() -> str:
    for line in (VENDOR / "PINNED").read_text().splitlines():
        if line.startswith("commit:"):
            return line.split(":", 1)[1].strip()
    raise RuntimeError("PINNED has no commit")


def child_env(home: str) -> dict[str, str]:
    """Built from scratch: nothing is inherited, so no key can leak in."""
    return {
        "PATH": os.pathsep.join([str(Path(sys.executable).parent), "/usr/bin", "/bin"]),
        "HOME": home,
        "TMPDIR": home,
        "LANG": "en_US.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "LAST30DAYS_CONFIG_DIR": "",
        "LAST30DAYS_MEMORY_DIR": "",
        "LAST30DAYS_SKIP_KEYCHAIN": "1",
        "LAST30DAYS_REASONING_PROVIDER": "local",
        "LAST30DAYS_WEB_BACKEND": "keyless",
        "LAST30DAYS_LIBRARY_CONTEXT": "off",
        "LAST30DAYS_AUTO_CAPTURE": "0",
        "LAST30DAYS_NO_STAR_PROMPT": "1",
        "EXCLUDE_SOURCES": "tiktok,instagram,threads,polymarket,podcasts,youtube_comments",
    }


def company_args(name: str, domain: str) -> list[str]:
    return [name, "--official-site", domain, "--company", f"{name}:{domain}"]


def person_args(full_name: str, company: str, domain: str) -> list[str]:
    return [full_name, "--person", "--employer", f"{company}:{domain}"]


def build_plan(label: str, query: str, question: str, sources: tuple[str, ...]) -> str:
    """Our own query plan. Without one, the tool searches the bare name on two sources."""
    names = ["grounding" if x == "web" else x for x in sources]
    return json.dumps({
        "intent": "general", "freshness_mode": "strict_recent", "cluster_mode": "none",
        "subqueries": [{"label": label, "search_query": query, "ranking_query": question,
                        "sources": names, "weight": 1.0}]})


def run_tool(kind: str, args: list[str], *, plan: str | None = None, sources: tuple[str, ...] = KEYLESS_SOURCES,
             timeout_s: float = 90, days: int = 30) -> ToolRun:
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="l30_") as home:
        cmd = [sys.executable, str(SCRIPT), *args, "--emit=json", "--json-profile=raw",
               "--search", ",".join(sources), "--days", str(days),
               "--no-browser-cookies", "--research-only", "--no-research-persistence"]
        if plan:
            cmd += ["--plan", plan]
        # Own process group, so a timeout also stops anything the tool started.
        proc = subprocess.Popen(cmd, env=child_env(home), cwd=home, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        try:
            stdout, _ = proc.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            return ToolRun(kind, False, time.monotonic() - t0, error="timeout")
        secs = time.monotonic() - t0
        try:
            report = json.loads(stdout.decode("utf-8", "replace"))
        except json.JSONDecodeError:
            return ToolRun(kind, False, secs, error=f"exit {proc.returncode}, no JSON")
        return ToolRun(kind, proc.returncode == 0, secs, report,
                       None if proc.returncode == 0 else f"exit {proc.returncode}")
