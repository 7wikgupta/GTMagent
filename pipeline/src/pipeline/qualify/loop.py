"""Stage 2 per-company loop (BetterFetch-driven; shadow follows the same path).

1. Fetch the homepage (primary), shadow fetches the same URL in parallel.
2. Gemini extracts facts for every still-open question; the guard drops
   anything not on the page.
3. Rules check each question: short-circuit → dropped (stop); unanswered → next
   page in that question's list, within its own fetch limit and the global cap.
4. Unanswered at the end → that question's "if unanswered" rule.

CreditsExhausted is NOT caught here: the runner turns it into waiting_for_credits.
"""
from __future__ import annotations

import re
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

from ..config import EvidenceMap, PageRef, Question
from ..extract.gemini import GeminiError, PageExtractor
from ..extract.guard import filter_facts
from ..fetchers.base import Fetcher, reason
from ..log import log
from ..models import CompanyVerdict, Fact, FetchResult, PageAttempt, QuestionOutcome
from ..rules import engine
from ..signals.job_boards import JobBoards


class ExtractionFailed(Exception):
    """Gemini could not extract a page after retries. The company is retried next run."""


def norm_url(u: str) -> str:
    p = urlsplit(u.strip())
    path = p.path.rstrip("/") or "/"
    return urlunsplit((p.scheme.lower() or "https", p.netloc.lower(), path, p.query, ""))


def same_site(host: str, domain: str) -> bool:
    host = host.lower().removeprefix("www.")
    domain = domain.lower().removeprefix("www.")
    return host == domain or host.endswith("." + domain)


@dataclass
class PrimaryPage:
    url: str
    label: str
    result: FetchResult
    questions: list[str]                      # questions extracted on this page
    facts: list[Fact] = field(default_factory=list)       # kept (guarded) facts
    discarded: list[Fact] = field(default_factory=list)   # failed the guard


@dataclass
class ShadowPage:
    url: str
    label: str
    result: FetchResult | None
    facts: list[Fact] = field(default_factory=list)
    discarded: list[Fact] = field(default_factory=list)
    error: str | None = None


@dataclass
class ShadowTask:
    url: str
    label: str
    questions: list[str]
    future: Future


@dataclass
class QualifyResult:
    verdict: CompanyVerdict
    pages: list[PrimaryPage]
    shadow_tasks: list[ShadowTask]


class ShadowRunner:
    """Runs the shadow fetch + the same extraction + guard in a background thread.
    Never raises into the caller, never blocks it."""

    def __init__(self, fetcher: Fetcher, extractor: PageExtractor, executor: ThreadPoolExecutor):
        self.fetcher = fetcher
        self.extractor = extractor
        self.executor = executor

    def submit(self, company: str, url: str, label: str, questions: list[Question]) -> ShadowTask | None:
        try:
            fut = self.executor.submit(self._work, company, url, label, questions)
            return ShadowTask(url, label, [q.id for q in questions], fut)
        except Exception as e:  # executor shut down etc. – shadow must never break production
            log.warn("shadow_submit_failed", url=url, error=str(e))
            return None

    def _work(self, company: str, url: str, label: str, questions: list[Question]) -> ShadowPage:
        try:
            res = self.fetcher.fetch(url)
        except Exception as e:
            return ShadowPage(url, label, None, error=f"fetch raised: {e}")
        if not res.ok:
            return ShadowPage(url, label, res)
        try:
            raw = self.extractor.extract(company=company, url=url, text=res.text, footer=res.footer,
                                         questions=questions)
            kept, dropped = filter_facts(raw, res.text, res.footer)
            return ShadowPage(url, label, res, kept, dropped)
        except Exception as e:
            return ShadowPage(url, label, res, error=f"extraction failed: {e}")


class Qualifier:
    def __init__(self, emap: EvidenceMap, primary: Fetcher, extractor: PageExtractor,
                 job_boards: JobBoards | None = None, shadow: ShadowRunner | None = None,
                 confirm: Fetcher | None = None, confirm_questions: list[str] | tuple[str, ...] = ()):
        self.emap = emap
        self.primary = primary
        self.extractor = extractor
        self.job_boards = job_boards
        self.shadow = shadow
        # D102: before qualifying, re-check these questions with `confirm` (BetterFetch) on the pages
        # the free scraper answered them from.
        self.confirm = confirm
        self.confirm_questions = set(confirm_questions)

    # ── public ─────────────────────────────────────────────────────────────
    def run(self, company: str, domain: str, seeded: list[Fact] | None = None) -> QualifyResult:
        qs = self.emap.questions
        facts: dict[str, list[Fact]] = {q.id: [] for q in qs}
        q_fetches: dict[str, int] = {q.id: 0 for q in qs}
        q_pages: dict[str, list[PageAttempt]] = {q.id: [] for q in qs}
        footers: dict[str, bool] = {}
        unclear: set[str] = set()   # questions where absence can't count as "no" (D47)
        attempts: list[PageAttempt] = []
        pages: list[PrimaryPage] = []
        shadow_tasks: list[ShadowTask] = []
        tried: set[str] = set()
        board_checked = False
        extra_ok = 0
        failed = 0

        for f in seeded or []:
            q = self._q(f.question_id)
            if q and q.seed_from_discovery:
                facts[q.id].append(f)

        def is_open(q: Question) -> bool:
            return engine.assess(q, facts[q.id]) == "not_answered"

        def short_circuited() -> Question | None:
            return next((q for q in qs if engine.assess(q, facts[q.id]) == "short_circuit"), None)

        def lists_page(q: Question, url: str, home: bool) -> bool:
            for ref in q.where_it_lives:
                if home and ref.page == "homepage":
                    return True
                if not home and norm_url(self._resolve(ref, domain, home_links)) == norm_url(url):
                    return True
            return False

        def do_fetch(url: str, label: str, home: bool) -> FetchResult:
            nonlocal extra_ok, failed
            open_qs = [q for q in qs if is_open(q)]
            if self.shadow:
                t = self.shadow.submit(company, url, label, open_qs)
                if t:
                    shadow_tasks.append(t)
            res = self.primary.fetch(url)  # may raise CreditsExhausted → propagates
            tried.add(norm_url(url))
            owners = [q.id for q in qs if lists_page(q, url, home)]
            att = PageAttempt(url, label, owners, res.ok, res.error, reason(res.error, res.status) if not res.ok else None,
                              res.credits, res.status)
            attempts.append(att)
            for qid in owners:
                q_pages[qid].append(att)
            log.info("page_fetched", url=url, label=label, ok=res.ok, status=res.status, ms=res.ms,
                     chars=res.chars, credits=res.credits, error=res.error)
            if not res.ok:
                if not home:
                    failed += 1
                return res
            if not home:
                extra_ok += 1
            footers[url] = res.footer_present
            for qid in owners:
                q_fetches[qid] += 1
                rx = self._q(qid).absence_is_answer.unless_text
                if rx and re.search(rx, f"{res.text}\n{res.footer}"):
                    unclear.add(qid)
            page = PrimaryPage(url, label, res, [q.id for q in open_qs])
            if open_qs:
                try:
                    raw = self.extractor.extract(company=company, url=url, text=res.text, footer=res.footer,
                                                 questions=open_qs)
                except GeminiError as e:
                    raise ExtractionFailed(str(e)) from e
                kept, dropped = filter_facts(raw, res.text, res.footer)
                page.facts, page.discarded = kept, dropped
                for fct in kept:
                    facts[fct.question_id].append(fct)
                if dropped:
                    log.info("facts_discarded_by_guard", url=url, count=len(dropped),
                             fields=[d.field for d in dropped])
            pages.append(page)
            return res

        def check_boards(links: list[dict[str, str]]) -> None:
            nonlocal board_checked
            if board_checked or not self.job_boards:
                return
            q = next((q for q in qs if q.use_job_board_apis and is_open(q)), None)
            if not q:
                return
            hit = self.job_boards.lookup(links)
            if hit:
                board_checked = True
                n = hit.open_roles or 0
                facts[q.id].append(Fact(q.id, "open_roles_count", n,
                                        f"{n} open roles listed on {hit.board_url}",
                                        hit.board_url or hit.api_url or "", "api"))
                att = PageAttempt(hit.api_url or "", f"{hit.source.title()} job board API", [q.id], True)
                attempts.append(att)
                q_pages[q.id].append(att)
                log.info("job_board_api", source=hit.source, open_roles=n)

        # 1. homepage
        home_url = f"https://{domain}/"
        home_links: list[dict[str, str]] = []
        home = do_fetch(home_url, "homepage", home=True)
        if home.ok:
            home_links = home.links
            check_boards(home_links)

        # 2–3. loop
        while True:
            sc = short_circuited()
            if sc:
                log.info("short_circuit", question=sc.id)
                break
            nxt = self._next_page(qs, is_open, q_fetches, tried, domain, home_links)
            if nxt is None:
                break
            q, ref, url = nxt
            label = urlsplit(url).path or ref.page
            # A careers link that points at a public job board: use its API (free).
            if q.use_job_board_apis and self.job_boards and self.job_boards.is_board_url(url):
                tried.add(norm_url(url))
                check_boards([{"url": url}])
                continue
            if extra_ok >= self.emap.global_.extra_page_cap:
                log.info("extra_page_cap_reached", cap=self.emap.global_.extra_page_cap)
                break
            if failed >= self.emap.global_.max_failed_fetches_per_company:
                log.info("failed_fetch_cap_reached")
                break
            res = do_fetch(url, label, home=False)
            if res.ok:
                check_boards(res.links)

        # 4. finalize
        def finalize() -> CompanyVerdict:
            outcomes: dict[str, QuestionOutcome] = {}
            for q in qs:
                outcomes[q.id] = engine.finalize_question(q, facts[q.id], q_pages[q.id], footers, q_fetches[q.id],
                                                          q.id in unclear)
            return engine.verdict(self.emap, outcomes, attempts)

        v = finalize()

        # 5. confirm (D102): a free page can miss what BetterFetch sees (badges, script-built footers).
        if v.status == "qualified" and self.confirm and self.confirm_questions:
            to_check = [q for q in qs if q.id in self.confirm_questions]
            rechecked = False
            for page in list(pages):
                qids = [q.id for q in to_check if q.id in page.questions]
                if page.result.fetcher != "ours" or not qids:
                    continue
                res = self.confirm.fetch(page.url)        # may raise CreditsExhausted → propagates
                att = PageAttempt(page.url, f"{page.label} (checked with BetterFetch)", qids, res.ok, res.error,
                                  reason(res.error, res.status) if not res.ok else None, res.credits, res.status)
                attempts.append(att)
                for qid in qids:
                    q_pages[qid].append(att)
                log.info("page_confirmed", url=page.url, ok=res.ok, credits=res.credits, chars=res.chars)
                if not res.ok:
                    continue
                footers[page.url] = footers.get(page.url, False) or res.footer_present
                for qid in qids:
                    rx = self._q(qid).absence_is_answer.unless_text
                    if rx and re.search(rx, f"{res.text}\n{res.footer}"):
                        unclear.add(qid)
                try:
                    raw = self.extractor.extract(company=company, url=page.url, text=res.text, footer=res.footer,
                                                 questions=[q for q in to_check if q.id in qids])
                except GeminiError as e:
                    raise ExtractionFailed(str(e)) from e
                kept, dropped = filter_facts(raw, res.text, res.footer)
                cp = PrimaryPage(page.url, att.path_label, res, qids, kept, dropped)
                pages.append(cp)
                for fct in kept:
                    facts[fct.question_id].append(fct)
                rechecked = True
            if rechecked:
                v = finalize()
                log.info("confirm_done", status=v.status)
        return QualifyResult(v, pages, shadow_tasks)

    # ── helpers ────────────────────────────────────────────────────────────
    def _q(self, qid: str) -> Question | None:
        return next((q for q in self.emap.questions if q.id == qid), None)

    def _next_page(self, qs, is_open, q_fetches, tried, domain, home_links):
        for q in qs:
            if not is_open(q):
                continue
            if q_fetches[q.id] >= q.fetch_limit:
                continue
            for ref in q.where_it_lives:
                if ref.page == "homepage":
                    continue
                url = self._resolve(ref, domain, home_links)
                if norm_url(url) in tried:
                    continue
                return q, ref, url
        return None

    def _resolve(self, ref: PageRef, domain: str, home_links: list[dict[str, str]]) -> str:
        """Prefer a real link from the homepage that matches the page; else the path."""
        if ref.page == "homepage":
            return f"https://{domain}/"
        if ref.link_match and home_links:
            rx = re.compile(ref.link_match)
            best: tuple[int, str] | None = None
            for l in home_links:
                u = l.get("url", "")
                parts = urlsplit(u)
                if parts.scheme not in ("http", "https"):
                    continue
                board = bool(self.job_boards and self.job_boards.is_board_url(u))
                if not (same_site(parts.netloc, domain) or board):
                    continue
                path = parts.path or "/"
                host = parts.netloc.lower().removeprefix("www.")
                if path == "/" and host == domain.lower().removeprefix("www."):
                    continue  # the homepage itself (subdomain roots like careers.acme.com are fine)
                if rx.search(path) or rx.search(parts.netloc) or rx.search(l.get("text", "")):
                    score = len(path) + (0 if rx.search(path) else 50)
                    if best is None or score < best[0]:
                        best = (score, u)
            if best:
                return best[1]
        return f"https://{domain}{ref.page}"
