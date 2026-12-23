"""Pitch guard, angle choice, per-line checks, and the whole job against a real (embedded) Postgres."""
from __future__ import annotations

import copy
import json
import logging
from datetime import date, timedelta

import psycopg
import pytest

import uuid

from pipeline.db.store import Store, connect, migrate
from pipeline.drafting import checks as ck
from pipeline.drafting.angle import Source, contact_level, decide
from pipeline.drafting.generate import build_prompt
from pipeline.drafting.job import cleanup, run_draft_job
from pipeline.drafting.pitch import blocking_fields, load_pitch
from pipeline.log import JsonFormatter
from pipeline.research.collect import Collected, Item

from .conftest import CONFIG
from .test_runner_db import pg, store  # noqa: F401  (fixtures)

EMAIL = "ada.private@beta.io"


@pytest.fixture
def pitch():
    p, _ = load_pitch(CONFIG)
    p.sender_name_and_title = "Test Sender, Test Title"
    return p


def ev(field, value, quote="q"):
    return Source("evidence", f"ev-{field}", f"{field} is {value}", quote, "https://beta.io", field_name=field, value=value)


def rf(id_="rf-1", signals=(), about="company", rel=2, text="Beta Ops opened a London office"):
    return Source("research_fact", id_, text, text, "https://n.example", "2026-12-15", about, list(signals), rel)


def choose(pitch, evidence=(), research=(), **kw):
    return decide(pitch, list(evidence), list(research), **{"stage": "series_a", "tier": "CTO", "position": "CTO", **kw})


# ── pitch guard ─────────────────────────────────────────────────────────────

def test_todo_blocks_but_unconfirmed_proof_points_do_not():
    raw = {"sender": "TODO, name", "tone": "fine", "value_points": [{"point": "CONFIRM this"}],
           "proof_points": [{"claim": "x", "status": "CONFIRM rating"}]}
    assert blocking_fields(raw) == ["sender", "value_points[0].point"]


def test_only_an_explicit_confirmation_makes_a_proof_point_usable(pitch):
    assert pitch.proof is None
    pitch.proof_points[1].status = "looks fine"
    assert pitch.proof is None
    pitch.proof_points[1].status = "confirmed 21 Dec 2026"
    assert pitch.proof[0] == "proof_2"


# ── angle ───────────────────────────────────────────────────────────────────

def test_enterprise_tier_gets_unblock_deals(pitch):
    d = choose(pitch, [ev("enterprise_tier", True)], [rf(signals=["ai_product"])])
    assert (d.signal_id, d.angle) == ("enterprise_push", "unblock_deals")
    assert [s["id"] for s in d.signals if s["matched"]] == ["enterprise_push", "ai_product"]
    assert len(d.signals) == len(pitch.signals)


def test_hiring_grc_gets_automated_evidence(pitch):
    d = choose(pitch, [], [rf(signals=["hiring_security_or_compliance"], text="Hiring a GRC lead")])
    assert d.angle == "automated_evidence"
    assert d.signals[1]["triggers"][0]["quote"] == "Hiring a GRC lead"


def test_no_signal_gets_the_fallback(pitch):
    d = choose(pitch, [ev("open_roles_count", 7)], stage=None)
    assert d.signal_id is None and d.angle == pitch.fallback_angle and d.stage == "unknown_stage"


def test_only_one_personal_fact_ever_reaches_the_prompt(pitch):
    me = [rf(f"p{i}", about="person_professional", rel=i, text=f"idea {i}") for i in (1, 3)]
    d = choose(pitch, [], [rf(), *me])
    assert [s.id for s in d.facts if s.personal] == ["p3"] and d.opener_pool[0].id == "p3"


@pytest.mark.parametrize("tier,title,want", [
    ("Compliance / Security lead", "Head of Compliance", "compliance_lead"),
    ("Compliance / Security lead", "CISO", "security_lead"), ("CTO", "CTO", "cto"), (None, "Co-Founder", None)])
def test_contact_level(tier, title, want):
    assert contact_level(tier, title) == want


# ── checks ──────────────────────────────────────────────────────────────────

def answer(angle="unblock_deals", ref="R1", **over):
    rows = {"opener": ("Saw that Beta Ops opened a London office.", [ref]),
            "bridge": ("A new market often brings new security questions from buyers.", [ref]),
            "value": ("Sprinto gets you to SOC 2 without a dedicated compliance team.", [angle])}
    rows.update(over)
    return {"subject": "The London office", "sentences": [
        {"text": t, "role": r, "sources": s, "why": "because"} for r, (t, s) in rows.items() if t]}


def failed(pitch, settings, data, d=None):
    d = d or choose(pitch, [ev("open_roles_count", 7)], [rf()])
    return {c["id"] for c in ck.run_checks(ck.assemble(data, pitch, d, "Ada"), pitch, d, settings.pipeline.drafting, "Ada")
            if not c["ok"]}


def test_good_email_passes_and_reads_in_order(pitch, settings):
    assert failed(pitch, settings, answer()) == set()
    d = choose(pitch, [], [rf()])
    body = ck.assemble(answer(), pitch, d, "Ada").body
    assert body.startswith("Hi Ada,\n\n") and body.endswith(pitch.opt_out_line.strip())
    assert pitch.stage_framing["series_a"].ask in body


def test_ai_companies_get_the_ai_question(pitch, settings):
    d = choose(pitch, [], [rf(signals=["ai_product"])])
    e = ck.assemble(answer(angle="ai_governance", value=("Sprinto covers AI governance, such as ISO 42001.",
                                                         ["ai_governance"])), pitch, d, "Ada")
    assert "Are buyers asking how you handle AI yet?" in e.body and "SOC 2 on your roadmap" not in e.body
    assert all(c["ok"] for c in ck.run_checks(e, pitch, d, settings.pipeline.drafting, "Ada"))


@pytest.mark.parametrize("data,check", [
    (answer(opener=("Saw the London office.", [])), "sourced"),
    (answer(bridge=("Buyers ask more questions.", ["R9"])), "sources_exist"),
    (answer(value=("Sprinto gets you to SOC 2 in 14 days.", ["unblock_deals"])), "figures"),
    (answer(value=("Sprinto gets you FedRAMP too.", ["unblock_deals"])), "figures"),
    (answer(value=("Sprinto is a game-changer.", ["unblock_deals"])), "banned"),
    (answer(proof=("Sprinto is trusted by 4,000+ companies.", ["proof_1"])), "proof"),
    (answer(opener=("Saw you list 7 roles.", ["E1"])), "opener"),
    (answer(value=("Sprinto helps " + "a lot " * 80, ["unblock_deals"])), "length"),
    (answer(bridge=("", [])), "structure"),
    (answer(opener=("Saw this: https://x.example", ["R1"])), "style"),
])
def test_bad_email_fails(pitch, settings, data, check):
    assert check in failed(pitch, settings, data)


def test_personal_opener_leaves_room_for_one_company_fact(pitch, settings):
    d = choose(pitch, [ev("open_roles_count", 7)], [rf("c1"), rf("p1", about="person_professional", text="An idea")])
    two = answer(ref="R1", bridge=("Buyers ask more questions.", ["R2", "E1"]))
    assert "fact_limits" in failed(pitch, settings, two, d)


def test_unsupported_wording_fails_the_second_check(pitch):
    e = ck.assemble(answer(), pitch, choose(pitch, [], [rf()]), "Ada")
    ok = [{"line": i, "supported": True, "problem": ""} for i in range(4)]
    assert ck.verify_result(e, {"lines": ok})["ok"]
    assert not ck.verify_result(e, {"lines": ok[:3]})["ok"]       # a line it skipped counts as a failure


# ── the whole job ───────────────────────────────────────────────────────────

class LLM:
    model = "fake-model"

    def __init__(self, facts=(), drafts=None):
        self.facts, self.drafts, self.prompts = list(facts), list(drafts or [answer()]), []

    def generate_traced(self, prompt, schema, *, system=None, temperature=None):
        self.prompts.append(prompt)
        kind = next(iter(schema["properties"]))
        if kind == "facts":
            data = {"facts": self.facts}
        elif kind == "lines":
            data = {"lines": [{"line": i, "supported": True, "problem": ""} for i in range(9)]}
        else:
            data = self.drafts.pop(0) if len(self.drafts) > 1 else copy.deepcopy(self.drafts[0])
        return {"data": data, "raw": json.dumps(data), "tokens_in": 10, "tokens_out": 5, "seconds": 0.1}


FACT = dict(item=1, text="Beta Ops opened a London office", quote="opened a London office", about="company",
            is_match=True, authored_by_person=False, sensitive_topic=False, relevance=2, signals=[])
SECRET = dict(FACT, item=0, about="person_professional", text="Ada wrote about her divorce", quote="my divorce",
              authored_by_person=True, sensitive_topic=True)


def found(*_a, **_k):
    when = date.today() - timedelta(days=2)
    return Collected([Item("company", "news", "Beta Ops opened a London office", "", "https://n.example", None, when),
                      Item("person", "web", "Ada Example on X: my divorce", "Beta Ops", "https://x.com/a", None, when)],
                     [{"source": "news", "search": "company", "state": "ok", "results": 1}], {"news": [1]})


def crash(*_a, **_k):
    raise RuntimeError("Ada Example lookup failed")


@pytest.fixture
def job(store):  # noqa: F811
    return seed_job(store)


def seed_job(store):  # noqa: F811
    c = store.c
    run = c.execute("insert into runs (run_date, trigger) values (current_date, 'local') returning id").fetchone()["id"]
    cid = c.execute("insert into companies (name, domain, status, funding_stage) "
                    "values ('Beta Ops', 'beta.io', 'qualified', 'series_a') returning id").fetchone()["id"]
    e = c.execute("insert into evidence (company_id, run_id, question_id, question, result) "
                  "values (%s, %s, 'stage', 'Right stage?', 'answered') returning id", (cid, run)).fetchone()["id"]
    c.execute("insert into evidence_facts (evidence_id, field, value, quote, source_url, provenance) "
              "values (%s, 'open_roles_count', '7', '7 open roles', 'https://beta.io/careers', 'page')", (e,))
    k = c.execute("insert into contacts (company_id, first_name, last_name, position, email, match_type, matched_tier) "
                  "values (%s, 'Ada', 'Example', 'CTO', %s, 'hierarchy', 'CTO') returning id", (cid, EMAIL)).fetchone()["id"]

    def new():
        return str(c.execute("insert into draft_jobs (contact_id, company_id, requested_by) values (%s, %s, 'me') "
                             "returning id", (k, cid)).fetchone()["id"])
    return new


def go(store, settings, pitch, job_id, llm, collector=found, blockers=()):  # noqa: F811
    return run_draft_job(job_id, settings, store, llm, pitch, list(blockers), collector=collector, works=lambda u: True)


def one(store, table):  # noqa: F811
    return store.c.execute(f"select * from {table}").fetchone()


def test_job_saves_draft_sentences_and_full_trace(store, settings, pitch, job):  # noqa: F811
    llm = LLM([FACT, SECRET])
    assert go(store, settings, pitch, job(), llm)
    d, t = one(store, "drafts"), one(store, "draft_traces")
    assert (d["status"], d["personalisation"], d["stage"], d["contact_level"]) == ("pending", "company", "series_a", "cto")
    assert one(store, "draft_jobs")["state"] == "pending"
    roles = [r["role"] for r in store.c.execute("select role from draft_sentences order by position").fetchall()]
    assert roles == ["opener", "bridge", "value", "ask", "opt_out"]
    assert t["draft_id"] == d["id"] and len(t["decision"]["signals"]) == len(pitch.signals)
    a = t["generation"]["attempts"][0]
    assert a["prompt"] and a["raw"] and a["tokens_in"] and all(c["ok"] for c in a["checks"])
    assert t["research"]["status"] == "ok" and t["timings"]["total_s"] >= 0
    assert d["research_fact_ids"] and d["prompt_version"] and d["model"] == "fake-model"


def test_sensitive_text_is_never_stored_and_email_never_sent_to_gemini(store, settings, pitch, job):  # noqa: F811
    llm = LLM([FACT, SECRET])
    go(store, settings, pitch, job(), llm)
    everything = json.dumps([store.c.execute(f"select * from {t}").fetchall() for t in
                             ("research_facts", "drafts", "draft_sentences", "draft_traces", "draft_jobs")], default=str)
    assert "divorce" not in everything
    assert store.c.execute("select count(*) as n from research_facts where sensitive_topic").fetchone()["n"] == 1
    assert EMAIL not in "".join(llm.prompts)


def test_research_failure_still_drafts_from_evidence(store, settings, pitch, job):  # noqa: F811
    llm = LLM(drafts=[answer(ref="E1", opener=("Saw 7 open roles on your careers page.", ["E1"]))])
    assert go(store, settings, pitch, job(), llm, collector=crash)
    assert one(store, "drafts")["personalisation"] == "evidence_only"
    assert one(store, "research_runs")["research_status"] == "failed"
    assert one(store, "draft_traces")["research"]["status"] == "failed"


def test_one_retry_then_failure_with_a_trace(store, settings, pitch, job):  # noqa: F811
    bad = answer(value=("Sprinto is guaranteed.", ["unblock_deals"]))
    llm = LLM([FACT], [bad])
    assert not go(store, settings, pitch, job(), llm)
    j, t = one(store, "draft_jobs"), one(store, "draft_traces")
    assert j["state"] == "draft_failed" and "guaranteed" in j["error_detail"] and "guaranteed" not in j["error"]
    assert len(t["generation"]["attempts"]) == 2 and t["draft_id"] is None
    assert "Your last version was rejected" in t["generation"]["attempts"][1]["prompt"]
    assert one(store, "drafts") is None
    # Trying again reuses the research and can succeed.
    assert go(store, settings, pitch, job(), LLM([FACT]), collector=crash)
    assert store.c.execute("select count(*) as n from research_runs").fetchone()["n"] == 1


def test_placeholders_block_before_any_search(store, settings, pitch, job):  # noqa: F811
    llm = LLM()
    assert not go(store, settings, pitch, job(), llm, collector=crash, blockers=["sender_name_and_title"])
    assert llm.prompts == [] and one(store, "research_runs") is None
    assert "sender_name_and_title" in one(store, "draft_jobs")["error_detail"]


def test_a_job_runs_once_and_one_at_a_time(store, settings, pitch, job):  # noqa: F811
    jid = job()
    with pytest.raises(psycopg.errors.UniqueViolation):
        job()
    assert go(store, settings, pitch, jid, LLM([FACT]))
    assert not go(store, settings, pitch, jid, LLM([FACT]))


def test_saved_drafts_are_locked(store, settings, pitch, job):  # noqa: F811
    go(store, settings, pitch, job(), LLM([FACT]))
    for sql in ("update drafts set body = 'x'", "update draft_sentences set text = 'x'"):
        with pytest.raises(psycopg.errors.RaiseException):
            store.c.execute(sql)
    store.c.execute("update drafts set status = 'sent_approved'")      # Phase 3 may move the status on


def test_database_refuses_sensitive_text(store, settings, pitch, job):  # noqa: F811
    go(store, settings, pitch, job(), LLM([FACT]))
    with pytest.raises(psycopg.errors.CheckViolation):
        store.c.execute("update research_facts set sensitive_topic = true")


def test_unused_person_facts_and_raw_files_go_after_30_days(store, settings, pitch, job):  # noqa: F811
    class Raw:
        gone: list = []

        def delete(self, paths):
            self.gone += paths
    go(store, settings, pitch, job(), LLM([FACT, SECRET]))
    store.c.execute("update research_facts set created_at = now() - interval '31 days'")
    store.c.execute("update research_runs set started_at = now() - interval '31 days', raw_path = 'a.json.gz'")
    cleanup(store, Raw(), 30)
    assert [r["about"] for r in store.c.execute("select about from research_facts").fetchall()] == ["company"]
    assert Raw.gone == ["a.json.gz"] and one(store, "research_runs")["raw_path"] is None


def test_logs_name_nobody(store, settings, pitch, job):  # noqa: F811
    lines = []

    class Grab(logging.Handler):
        def emit(self, record):
            lines.append(JsonFormatter().format(record))
    h, lg = Grab(), logging.getLogger("pipeline")
    lg.addHandler(h)
    lg.setLevel(logging.INFO)
    try:
        go(store, settings, pitch, job(), LLM([FACT]), collector=crash)
    finally:
        lg.removeHandler(h)
    assert lines and not any(w in "\n".join(lines) for w in ("Ada", "Example", "Beta", "beta.io"))


def test_prompt_never_offers_an_unconfirmed_proof_point(pitch):
    d = choose(pitch, [], [rf()])
    p = build_prompt(pitch, d, first_name="Ada", position="CTO", company="Beta Ops", max_words=150, max_company_facts=2)
    assert "4,000" not in p and "G2" not in p and "HackerRank" not in p


@pytest.fixture
def phase2_store(pg):  # noqa: F811
    """A database as it is live today: migrations 001 and 002 only."""
    admin = connect(pg.get_uri())
    name = "t_" + uuid.uuid4().hex[:10]
    admin.execute(f"create database {name}")
    conn = connect(pg.get_uri().replace("/postgres?", f"/{name}?"))
    assert migrate(conn, upto="002") == ["001_init.sql", "002_drafting.sql"]
    yield Store(conn)
    conn.close()


def test_drafting_still_works_before_migration_003(phase2_store, settings, pitch):  # noqa: F811
    s = phase2_store
    assert not s.phase3
    assert go(s, settings, pitch, seed_job(s)(), LLM([FACT, SECRET]))
    assert one(s, "drafts")["status"] == "pending"
    # Applying the rest later works, and 003 can be applied without 004.
    assert migrate(s.c, upto="003") == ["003_review.sql"]
    assert Store(s.c).phase3


# ── D104: draft jobs on the worker ──────────────────────────────────────────

def test_worker_runs_a_queued_job_and_github_finds_nothing_left(store, settings, pitch, job):  # noqa: F811
    from pipeline.agent.drafts import DraftPoller
    job_id = job()
    poller = DraftPoller(store, lambda jid: go(store, settings, pitch, jid, LLM([FACT])))
    assert poller.queued() == [job_id]
    assert poller.once() == 1
    assert one(store, "draft_jobs")["state"] == "pending"
    assert go(store, settings, pitch, job_id, LLM([FACT])) is False     # the fallback runner: already claimed
    assert store.c.execute("select count(*) as n from drafts").fetchone()["n"] == 1
    assert poller.queued() == []


def test_one_failing_job_does_not_stop_the_poller(store, settings, pitch, job):  # noqa: F811
    from pipeline.agent.drafts import DraftPoller
    job()
    calls = []

    def boom(jid):
        calls.append(jid)
        raise RuntimeError("Ada Example")      # never logged: only the error type is
    assert DraftPoller(store, boom).once() == 0 and len(calls) == 1
