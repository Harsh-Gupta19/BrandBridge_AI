"""HPC Topic 2 P3: a chain service writes a step tree and per-request totals; its log row carries
the trace id while profiling (and nothing new when profiling is off)."""

from __future__ import annotations

import json

import pytest
from test_ai_chains import (  # the existing chain fakes and fixtures
    ACTOR,
    CAMPAIGN,
    CREATOR,
    FakeLLM,
    clean,  # noqa: F401  (autouse fixture)
    db,  # noqa: F401  (fixture)
    explainer,
    good_explanation,
    logs,
)

from app.ai.prompts.explain_match_v1 import ExplanationOutput
from app.observability import steps
from app.repositories.ai_log_repo import sanitize_details
from app.services.knowledge_answer import TTLCache


@pytest.fixture()
def profiling(tmp_path):
    before = steps.enabled(), steps.trace_dir()
    steps.configure(enabled=True, trace_dir=tmp_path)
    yield tmp_path
    steps.configure(enabled=before[0], trace_dir=before[1])


def traces() -> list[dict]:
    path = steps.trace_file()
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def test_explain_writes_the_chain_tree_and_totals(db, profiling):  # noqa: F811
    out = explainer(db, FakeLLM(good_explanation())).explain(CAMPAIGN, CREATOR, ACTOR)
    assert out.source == "ai"
    [record] = traces()
    assert record["path"] == "chain.explain_match_v1"  # no HTTP around it: its own trace
    s = {x["name"]: x for x in record["steps"]}
    root = s["chain.explain_match_v1"]
    for name in ("chain.build_facts", "chain.cache_lookup", "chain.facts_payload",
                 "chain.render_prompt", "chain.attempt[1]", "chain.parse_validate",
                 "chain.log_write", "chain.commit"):
        assert name in s, name
    for name in ("chain.build_facts", "chain.cache_lookup", "chain.parse_validate",
                 "chain.log_write"):
        assert s[name]["parent"] == root["id"], name
    attempt = s["chain.attempt[1]"]["attrs"]
    assert (attempt["kind"], attempt["method"], attempt["outcome"]) == ("first", "json_schema",
                                                                        "ok")
    assert attempt["tokens_in"] == 200 and attempt["tokens_out"] == 50
    assert "chain.fallback_template" not in s
    totals = record["totals"]
    assert (totals["llm_calls"], totals["attempts"], totals["providers_tried"]) == (1, 1, 1)
    assert totals["total_llm_ms"] >= 0 and "non_llm_ms" in totals
    [row] = logs(db)
    assert row.details["trace_id"] == record["trace_id"]  # join the log row to its trace


def test_made_up_number_shows_the_template_step(db, profiling):  # noqa: F811
    llm = FakeLLM(ExplanationOutput(summary="A 99 % match."))
    assert explainer(db, llm).explain(CAMPAIGN, CREATOR, ACTOR).source == "template"
    s = {x["name"]: x for x in traces()[0]["steps"]}
    assert s["chain.fallback_template"]["attrs"]["reason"] == "numeric_validator_rejected"


def test_cache_hit_has_no_llm_steps(db, profiling):  # noqa: F811
    cache = TTLCache(3600)
    explainer(db, FakeLLM(good_explanation()), cache=cache).explain(CAMPAIGN, CREATOR, ACTOR)
    explainer(db, FakeLLM(), cache=cache).explain(CAMPAIGN, CREATOR, ACTOR)
    hit = {x["name"]: x for x in traces()[1]["steps"]}
    assert hit["chain.cache_lookup"]["attrs"]["cache_hit"] is True
    assert "chain.attempt[1]" not in hit and "chain.log_write" in hit


def test_profiling_off_logs_no_trace_id(db):  # noqa: F811
    steps.configure(enabled=False)
    explainer(db, FakeLLM(good_explanation())).explain(CAMPAIGN, CREATOR, ACTOR)
    [row] = logs(db)
    assert "trace_id" not in row.details


@pytest.mark.parametrize("value, kept", [("0" * 32, True), ("ab12" * 8, True),
                                         ("not-a-trace", False), ("A" * 32, False),
                                         (None, False), (123, False)])
def test_sanitizer_keeps_only_a_real_trace_id(value, kept):
    assert ("trace_id" in sanitize_details({"trace_id": value})) is kept
