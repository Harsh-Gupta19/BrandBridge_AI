"""HPC Topic 2 P3: run_chain against the mock LLM with real ChatOpenAI clients for the primary
(Gemini's role) and the fallback (Groq's role). Asserts the attempt tree of the three paths the
plan asks for: happy (1 call), 422 (method fallback), timeout (provider fallback); and shows the
SDK's hidden retries inside one attempt."""

from __future__ import annotations

import json
import os

import pytest
from pydantic import SecretStr

from app.ai.chains.agreement_draft import draft_agreement
from app.ai.llm import structured
from app.ai.routing import Route
from app.core.config import settings
from app.observability import steps

CLAUSES = ["1. Parties. Brand and creator agree.", "2. Payment. Paid within the agreed days."]


@pytest.fixture(autouse=True)
def providers(base_url, monkeypatch, tmp_path):
    for key in [k for k in os.environ if k.startswith("MOCK_LLM_")]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("MOCK_LLM_TTFT_MS", "50")
    monkeypatch.setenv("MOCK_LLM_TOKEN_MS", "1")
    for name, value in {
        "llm_provider": "openai_compatible", "llm_base_url": base_url,
        "llm_model": "mock-primary", "llm_api_key": SecretStr("mock-key"),
        "llm_fallback_provider": "openai_compatible", "llm_fallback_base_url": base_url,
        "llm_fallback_model": "mock-fallback", "llm_fallback_api_key": SecretStr("mock-key"),
        "ai_chain_timeout_seconds": 5, "ai_chain_max_retries": 0,
    }.items():
        monkeypatch.setattr(settings, name, value)
    structured._working_method.clear()
    before = steps.enabled(), steps.trace_dir()
    steps.configure(enabled=True, trace_dir=tmp_path)
    yield
    steps.configure(enabled=before[0], trace_dir=before[1])
    structured._working_method.clear()


SYNTHETIC = Route("main", "all_synthetic")  # test clauses only: the router's route


def run() -> tuple[object, dict, list[dict]]:
    with steps.trace("chain.agreement_draft_v1"):
        result = draft_agreement(CLAUSES, [], route=SYNTHETIC)
    record = json.loads(steps.trace_file().read_text().splitlines()[-1])
    attempts = [s for s in record["steps"] if s["name"].startswith("chain.attempt")]
    return result, record, attempts


def test_happy_path_is_one_call(monkeypatch):
    result, record, attempts = run()
    assert result.ok and result.output.clauses == CLAUSES
    names = [s["name"] for s in record["steps"]]
    assert names.count("chain.client_init") == 2  # primary AND fallback, every call (P0 #1)
    assert "chain.render_prompt" in names
    [a] = attempts
    assert a["name"] == "chain.attempt[1]"
    assert (a["attrs"]["model"], a["attrs"]["method"], a["attrs"]["kind"],
            a["attrs"]["outcome"]) == ("mock-primary", "json_schema", "first", "ok")
    assert a["attrs"]["streamed"] is True and a["attrs"]["ttft_ms"] >= 40
    totals = record["totals"]
    assert (totals["llm_calls"], totals["attempts"], totals["providers_tried"]) == (1, 1, 1)
    assert totals["non_llm_ms"] >= 0


def test_422_switches_method_on_the_same_provider(monkeypatch):
    monkeypatch.setenv("MOCK_LLM_ERROR", "reject_json_schema")
    monkeypatch.setenv("MOCK_LLM_REJECT_STATUS", "422")
    result, record, attempts = run()
    assert result.ok and result.stats.method == "function_calling"
    first, second = attempts
    assert (first["name"], first["attrs"]["method"], first["attrs"]["outcome"]) == \
        ("chain.attempt[1]", "json_schema", "schema_rejected")
    assert (second["name"], second["attrs"]["method"], second["attrs"]["kind"],
            second["attrs"]["outcome"]) == ("chain.attempt[2]", "function_calling",
                                            "method_switch", "ok")
    assert second["attrs"]["model"] == "mock-primary"
    totals = record["totals"]
    # two provider calls, but only one "attempt" (a method switch is not a repair retry)
    assert (totals["llm_calls"], totals["attempts"], totals["providers_tried"]) == (2, 1, 1)


def test_timeout_falls_back_to_the_other_provider(monkeypatch):
    monkeypatch.setenv("MOCK_LLM_ERROR", "timeout")
    monkeypatch.setenv("MOCK_LLM_ERROR_MODELS", "mock-primary")
    monkeypatch.setenv("MOCK_LLM_TIMEOUT_SLEEP_S", "3")
    monkeypatch.setattr(settings, "ai_chain_timeout_seconds", 0.5)
    result, record, attempts = run()
    assert result.ok and result.fell_back_from == "timeout"
    first, second = attempts
    assert (first["attrs"]["model"], first["attrs"]["outcome"]) == ("mock-primary", "timeout")
    assert first["wall_ms"] >= 450  # the whole timeout is spent waiting
    assert (second["name"], second["attrs"]["model"], second["attrs"]["outcome"]) == \
        ("chain.attempt[2]", "mock-fallback", "ok")
    assert record["totals"]["providers_tried"] == 2 and record["totals"]["llm_calls"] == 2


def test_sdk_retries_hide_inside_one_attempt(base_url, monkeypatch):
    """AI_CHAIN_MAX_RETRIES (default 2) is passed to the OpenAI SDK, which retries a timeout by
    itself: our code sees ONE attempt, but the provider got 3 requests and the attempt took
    3 timeouts plus back-off. The mock's request counter proves it."""
    import httpx

    monkeypatch.setenv("MOCK_LLM_ERROR", "timeout")
    monkeypatch.setenv("MOCK_LLM_ERROR_MODELS", "mock-primary")
    monkeypatch.setenv("MOCK_LLM_TIMEOUT_SLEEP_S", "3")
    monkeypatch.setattr(settings, "ai_chain_timeout_seconds", 0.3)
    monkeypatch.setattr(settings, "ai_chain_max_retries", 2)
    monkeypatch.setattr(settings, "llm_fallback_model", None)  # no fallback: one provider
    health = base_url.removesuffix("/v1") + "/health"
    before = httpx.get(health).json()["requests"]
    result, record, attempts = run()
    sent = httpx.get(health).json()["requests"] - before
    assert not result.ok and result.failure == "timeout"
    [a] = attempts
    assert sent == 3  # 1 call + 2 hidden SDK retries
    assert a["wall_ms"] >= 3 * 300  # three timeouts inside one step
    assert record["totals"]["llm_calls"] == 1  # what our code can count


def test_profiling_does_not_change_the_result():
    steps.configure(enabled=False)
    off = draft_agreement(CLAUSES, [], route=SYNTHETIC)
    steps.configure(enabled=True)
    on = draft_agreement(CLAUSES, [], route=SYNTHETIC)
    assert (on.output, on.failure, on.stats.method, on.stats.attempts) == \
        (off.output, off.failure, off.stats.method, off.stats.attempts)
