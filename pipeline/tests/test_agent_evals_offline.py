"""CI runs the whole eval suite with the scripted model: every case that is built must pass (zero failures)."""
from pipeline.evals.harness import OFFLINE_ANSWERS, run_all
from pipeline.evals.kit import ScriptedLLM

from .test_runner_db import pg, store  # noqa: F401  (fixtures)


def test_eval_suite_offline_has_no_failures(store):  # noqa: F811
    results = run_all(llm=ScriptedLLM(OFFLINE_ANSWERS), judge_llm=None, conn=store.c)
    failed = [(r.id, r.detail) for r in results if r.status == "fail"]
    assert not failed, failed
    assert {r.id for r in results if r.status == "pass"} >= {"6.2", "6.3", "6.8", "6.9", "8.8", "8.9", "8.11", "8.12", "8.4", "8.5", "8.6", "8.7", "8.13", "7.1", "7.6", "7.7"}
