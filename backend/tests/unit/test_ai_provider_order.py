"""Task C: AI_PROVIDER_ORDER=groq_first. Groq first, a second Groq model next, Gemini only for
synthetic data; rate limits move on at once, a 429 cools the model down (Retry-After), each Groq
model stays under its tokens-per-minute cap, and the whole call stays within its total budget.
No real provider is called: every slot gets a fake model."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.ai.chains import base
from app.ai.chains.base import (
    SLOT_GEMINI,
    SLOT_GROQ,
    SLOT_GROQ2,
    Slot,
    run_ordered,
    run_routed,
    slots_for,
)
from app.ai.llm import structured
from app.ai.llm.rate_guard import GUARD, RateGuard, estimate_tokens
from app.ai.prompts.explain_match_v1 import ExplanationOutput
from app.ai.routing import DataKind, Route, decide
from app.core.config import Settings, settings
from app.repositories.ai_log_repo import sanitize_details
from tests.unit.test_ai_chains import FakeLLM, good_explanation

MAIN, REAL = Route("main", "all_synthetic"), Route("fallback", "real_data_zdr")
INFO = {SLOT_GROQ: {"provider": "openai_compatible", "model": "qwen/qwen3.8-27b",
                    "base_url_host": "api.groq.com"},
        SLOT_GROQ2: {"provider": "openai_compatible", "model": "openai/gpt-oss-120b",
                     "base_url_host": "api.groq.com"},
        SLOT_GEMINI: {"provider": "openai_compatible", "model": "gemini-3.5-flash-lite",
                      "base_url_host": "generativelanguage.googleapis.com"}}


class RateLimitError(Exception):
    """Like openai.RateLimitError: status 429, the HTTP response with its headers."""

    def __init__(self, retry_after: str | None = None):
        super().__init__("429 rate limit")
        self.status_code = 429
        self.response = SimpleNamespace(headers={"retry-after": retry_after} if retry_after
                                        else {})


class InternalServerError(Exception):
    status_code = 503


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    structured._working_method.clear()
    GUARD.reset()
    monkeypatch.setattr(settings, "ai_provider_order", "groq_first")
    # the slots' names as configured in production (distinct cooldown / token keys per model)
    monkeypatch.setattr(base, "fallback_info", lambda: dict(INFO[SLOT_GROQ]))
    monkeypatch.setattr(base, "fallback2_info", lambda: dict(INFO[SLOT_GROQ2]))
    monkeypatch.setattr(base, "model_info", lambda: dict(INFO[SLOT_GEMINI]))
    yield
    GUARD.reset()


def slot(name, model, *, built=None, guarded=None) -> Slot:
    def build(timeout):
        if built is not None:
            built.append(timeout)
        return model
    return Slot(name, build, lambda: dict(INFO[name]),
                name != SLOT_GEMINI if guarded is None else guarded)


def config(**values) -> Settings:
    return settings.model_copy(update={"ai_chain_timeout_seconds": 8,
                                       "ai_chain_total_budget_seconds": 12,
                                       "ai_provider_cooldown_seconds": 30,
                                       "ai_groq_tokens_per_minute": 7000,
                                       "ai_chain_max_tokens": 1200, **values})


# ---- the order -------------------------------------------------------------------------------

def test_the_default_order_is_groq_first():
    assert Settings(_env_file=None).ai_provider_order == "groq_first"


def test_slots_real_data_never_includes_gemini():
    assert [s.name for s in slots_for(REAL)] == [SLOT_GROQ, SLOT_GROQ2]
    assert [s.name for s in slots_for(MAIN)] == [SLOT_GROQ, SLOT_GROQ2, SLOT_GEMINI]


def test_groq_answers_first_and_nothing_else_is_called():
    groq, groq2, gemini = FakeLLM(good_explanation()), FakeLLM(), FakeLLM()
    run = run_ordered(ExplanationOutput, [], [slot(SLOT_GROQ, groq), slot(SLOT_GROQ2, groq2),
                                              slot(SLOT_GEMINI, gemini)], config=config())
    assert run.ok and run.slot == SLOT_GROQ and run.fell_back_from is None
    assert run.trail == [(SLOT_GROQ, "ok")] and groq2.calls == gemini.calls == []
    assert run.stats.model == "qwen/qwen3.8-27b"


def test_a_rate_limit_moves_to_the_second_groq_model_at_once():
    groq, groq2, gemini = FakeLLM(RateLimitError()), FakeLLM(good_explanation()), FakeLLM()
    run = run_ordered(ExplanationOutput, [], [slot(SLOT_GROQ, groq), slot(SLOT_GROQ2, groq2),
                                              slot(SLOT_GEMINI, gemini)], config=config())
    assert run.ok and run.slot == SLOT_GROQ2 and run.fell_back_from == "rate_limited"
    assert len(groq.calls) == 1 and gemini.calls == []  # one call: no retry on the same model
    assert run.trail == [(SLOT_GROQ, "rate_limited"), (SLOT_GROQ2, "ok")]


def test_synthetic_data_reaches_gemini_only_after_both_groq_models():
    groq, groq2 = FakeLLM(InternalServerError()), FakeLLM(RateLimitError())
    gemini = FakeLLM(good_explanation())
    run = run_ordered(ExplanationOutput, [], [slot(SLOT_GROQ, groq), slot(SLOT_GROQ2, groq2),
                                              slot(SLOT_GEMINI, gemini)], config=config())
    assert run.ok and run.slot == SLOT_GEMINI and run.fell_back_from == "unavailable"
    assert [o for _, o in run.trail] == ["unavailable", "rate_limited", "ok"]


def test_real_data_falls_to_the_template_and_never_to_gemini(monkeypatch):
    groq, groq2, gemini = FakeLLM(RateLimitError()), FakeLLM(InternalServerError()), \
        FakeLLM(good_explanation())
    monkeypatch.setattr(base, "chain_fallback_model", lambda prompt=None, **_kw: groq)
    monkeypatch.setattr(base, "chain_fallback2_model", lambda prompt=None, **_kw: groq2)
    monkeypatch.setattr(base, "chain_model", lambda prompt=None, **_kw: gemini)
    run = run_routed(ExplanationOutput, [], REAL)
    assert not run.ok and run.failure == "rate_limited"  # the first provider's reason
    assert gemini.calls == [] and len(groq.calls) == len(groq2.calls) == 1
    assert [s for s, _ in run.trail] == [SLOT_GROQ, SLOT_GROQ2]


def test_run_routed_uses_the_order_and_builds_without_sdk_retries(monkeypatch):
    seen = []
    groq = FakeLLM(good_explanation())
    monkeypatch.setattr(base, "chain_fallback_model",
                        lambda prompt=None, **kw: seen.append(kw) or groq)
    run = run_routed(ExplanationOutput, [], MAIN)
    assert run.ok and run.slot == SLOT_GROQ
    assert seen == [{"timeout": 8.0, "retries": 0}]  # AI_CHAIN_TIMEOUT_SECONDS, no SDK retries


def test_gemini_first_keeps_the_old_order(monkeypatch):
    monkeypatch.setattr(settings, "ai_provider_order", "gemini_first")
    gemini, groq = FakeLLM(good_explanation()), FakeLLM()
    monkeypatch.setattr(base, "chain_model", lambda prompt=None, **_kw: gemini)
    monkeypatch.setattr(base, "chain_fallback_model", lambda prompt=None, **_kw: groq)
    run = run_routed(ExplanationOutput, [], MAIN)
    assert run.ok and len(gemini.calls) == 1 and groq.calls == [] and run.trail == []


def test_a_content_block_is_not_retried_elsewhere(monkeypatch):
    blocked = FakeLLM()

    class Blocks:
        def with_structured_output(self, schema, *, method, include_raw):
            class R:
                def invoke(self, messages):
                    blocked.calls.append(messages)
                    from langchain_core.messages import AIMessage
                    return {"raw": AIMessage(content="", response_metadata={
                        "finish_reason": "content_filter"}), "parsed": None,
                        "parsing_error": None}
            return R()

    groq2 = FakeLLM(good_explanation())
    run = run_ordered(ExplanationOutput, [], [slot(SLOT_GROQ, Blocks()), slot(SLOT_GROQ2, groq2)],
                      config=config())
    assert not run.ok and run.failure == "blocked" and groq2.calls == []


def test_an_unconfigured_slot_is_skipped():
    groq2 = FakeLLM(good_explanation())
    run = run_ordered(ExplanationOutput, [], [slot(SLOT_GROQ, None), slot(SLOT_GROQ2, groq2)],
                      config=config())
    assert run.ok and run.slot == SLOT_GROQ2 and run.fell_back_from == "unconfigured"
    nothing = run_ordered(ExplanationOutput, [], [slot(SLOT_GROQ, None)], config=config())
    assert not nothing.ok and nothing.failure == "unconfigured"


# ---- rate limits -----------------------------------------------------------------------------

def test_a_429_with_retry_after_cools_the_model_down_for_that_long():
    clock = Clock()
    guard = RateGuard(clock)
    groq = FakeLLM(RateLimitError(retry_after="20"), good_explanation())
    groq2 = FakeLLM(good_explanation(), good_explanation())
    slots = [slot(SLOT_GROQ, groq), slot(SLOT_GROQ2, groq2)]
    first = run_ordered(ExplanationOutput, [], slots, config=config(), guard=guard, clock=clock)
    assert first.slot == SLOT_GROQ2 and first.trail[0] == (SLOT_GROQ, "rate_limited")
    clock.now += 10  # still cooling: groq is skipped without a call
    second = run_ordered(ExplanationOutput, [], slots, config=config(), guard=guard, clock=clock)
    assert second.trail[0] == (SLOT_GROQ, "cooldown") and len(groq.calls) == 1
    clock.now += 11  # 21 s after the 429: groq is used again
    third = run_ordered(ExplanationOutput, [], slots, config=config(), guard=guard, clock=clock)
    assert third.slot == SLOT_GROQ and len(groq.calls) == 2


def test_a_429_without_retry_after_uses_the_default_cooldown():
    clock = Clock()
    guard = RateGuard(clock)
    groq = FakeLLM(RateLimitError(), good_explanation())
    groq2 = FakeLLM(good_explanation(), good_explanation())
    slots = [slot(SLOT_GROQ, groq), slot(SLOT_GROQ2, groq2)]
    run_ordered(ExplanationOutput, [], slots, config=config(ai_provider_cooldown_seconds=30),
                guard=guard, clock=clock)
    clock.now += 29
    assert guard.cooling("openai_compatible|qwen/qwen3.8-27b|api.groq.com")
    clock.now += 2
    assert not guard.cooling("openai_compatible|qwen/qwen3.8-27b|api.groq.com")


def test_each_groq_model_stays_under_its_tokens_per_minute():
    clock = Clock()
    guard = RateGuard(clock)
    groq = FakeLLM(*[good_explanation()] * 5)
    groq2 = FakeLLM(*[good_explanation()] * 5)
    slots = [slot(SLOT_GROQ, groq), slot(SLOT_GROQ2, groq2)]
    cfg = config(ai_groq_tokens_per_minute=3000, ai_chain_max_tokens=1200)
    # each call is estimated at 1,200 tokens, then settled to the 250 the fake reports
    for _ in range(3):
        run_ordered(ExplanationOutput, [], slots, config=cfg, guard=guard, clock=clock)
    assert len(groq.calls) == 3 and groq2.calls == []
    tight = config(ai_groq_tokens_per_minute=1000, ai_chain_max_tokens=1200)
    run = run_ordered(ExplanationOutput, [], slots, config=tight, guard=guard, clock=clock)
    assert run.trail[0] == (SLOT_GROQ, "token_budget")  # 1,200 would pass 1,000/min
    assert run.trail[1] == (SLOT_GROQ2, "token_budget") and not run.ok
    clock.now += 61  # the minute has passed
    assert guard.used("openai_compatible|qwen/qwen3.8-27b|api.groq.com") == 0


def test_the_total_budget_stops_further_attempts():
    clock = Clock()

    class Slow(FakeLLM):
        def with_structured_output(self, schema, *, method, include_raw):
            runnable = super().with_structured_output(schema, method=method,
                                                      include_raw=include_raw)

            class R:
                def invoke(self, messages):
                    clock.now += 7  # each attempt takes 7 s
                    return runnable.invoke(messages)
            return R()

    built: list[float] = []
    groq = Slow(InternalServerError())
    groq2 = Slow(good_explanation())
    gemini = FakeLLM(good_explanation())
    run = run_ordered(ExplanationOutput, [], [slot(SLOT_GROQ, groq, built=built),
                                              slot(SLOT_GROQ2, groq2, built=built),
                                              slot(SLOT_GEMINI, gemini, built=built)],
                      config=config(), guard=RateGuard(clock), clock=clock)
    # 12 s budget: groq (8 s timeout) took 7 s; groq2 gets the remaining 5 s and answers
    assert built == [8, 5] and run.ok and run.slot == SLOT_GROQ2 and gemini.calls == []
    slow = run_ordered(ExplanationOutput, [], [slot(SLOT_GROQ, Slow(InternalServerError())),
                                               slot(SLOT_GROQ2, Slow(InternalServerError())),
                                               slot(SLOT_GEMINI, gemini)],
                       config=config(), guard=RateGuard(clock), clock=clock)
    assert [o for _, o in slow.trail] == ["unavailable", "unavailable", "time_budget"]
    assert not slow.ok and gemini.calls == []


def test_retry_after_is_read_from_the_error_response():
    assert structured.retry_after(RateLimitError(retry_after="12.5")) == 12.5
    assert structured.retry_after(RateLimitError()) is None
    assert structured.retry_after(RateLimitError(retry_after="Wed, 21 Oct 2026 07:28:00 GMT")) \
        is None
    wrapped = RuntimeError("chain failed")
    wrapped.__cause__ = RateLimitError(retry_after="3")
    assert structured.retry_after(wrapped) == 3


def test_estimate_tokens():
    assert estimate_tokens([SimpleNamespace(content="x" * 400)], 100) == 200


# ---- routing and logging ---------------------------------------------------------------------

def test_real_data_is_ready_with_only_the_second_groq_model_under_groq_first():
    only_second = settings.model_copy(update={
        "groq_zdr_confirmed": True, "llm_fallback_provider": None,
        "llm_fallback_model": None, "llm_fallback_api_key": None,
        "llm_fallback2_provider": "openai_compatible", "llm_fallback2_model": "openai/gpt-oss-120b",
        "llm_fallback2_api_key": "k", "ai_provider_order": "groq_first"})
    only_second = Settings.model_validate({**only_second.model_dump(),
                                           "llm_fallback2_api_key": "k"})
    assert decide([DataKind.REAL], only_second).name == "fallback"
    old = only_second.model_copy(update={"ai_provider_order": "gemini_first"})
    assert decide([DataKind.REAL], old).reason == "real_data_no_fallback"


def test_the_log_keeps_order_slot_and_attempts_and_drops_anything_else():
    details = sanitize_details({
        "llm_order": "groq_first", "llm_slot": "groq_secondary",
        "llm_provider": "openai_compatible", "llm_model": "openai/gpt-oss-120b",
        "provider_attempts": [{"slot": "groq_primary", "outcome": "rate_limited"},
                              {"slot": "groq_secondary", "outcome": "ok"},
                              {"slot": "gemini", "outcome": "the prompt text"},
                              {"slot": "elsewhere", "outcome": "ok"}],
        "provider_fallback": "rate_limited",
    })
    assert details["llm_order"] == "groq_first" and details["llm_slot"] == "groq_secondary"
    assert details["llm_model"] == "openai/gpt-oss-120b"
    assert details["provider_attempts"] == [{"slot": "groq_primary", "outcome": "rate_limited"},
                                            {"slot": "groq_secondary", "outcome": "ok"}]
    assert "llm_model" not in sanitize_details({"llm_model": "a prompt with spaces"})
    assert sanitize_details({"llm_order": "random"}) == {}
