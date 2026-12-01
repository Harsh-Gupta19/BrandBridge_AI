"""HPC Topic 2 P5: the mock LLM answers BrandBridge's real client code like a provider would."""

from __future__ import annotations

import time

import httpx
import pytest
import server as mock
from pydantic import SecretStr

from app.ai.chains.grounding_numbers import ungrounded_numbers
from app.ai.llm import structured
from app.ai.llm.provider import get_chat_model
from app.ai.llm.structured import ParseFailed, extract_with_stats
from app.ai.prompts import (
    agreement_draft_v1,
    campaign_parser_v1,
    explain_match_v1,
    knowledge_answer_v1,
    proposal_draft_v1,
)
from app.ai.rag import grounding
from app.core.config import settings

FAST = {"MOCK_LLM_TTFT_MS": "20", "MOCK_LLM_TOKEN_MS": "1"}


@pytest.fixture(autouse=True)
def fast_mock(monkeypatch):
    for key in [k for k in __import__("os").environ if k.startswith("MOCK_LLM_")]:
        monkeypatch.delenv(key)
    for key, value in FAST.items():
        monkeypatch.setenv(key, value)
    structured._working_method.clear()
    yield
    structured._working_method.clear()


def model_for(base_url: str, *, timeout: float = 10, retries: int = 0, max_tokens: int = 1200,
              **extra):
    config = settings.model_copy(update={
        "llm_provider": "openai_compatible", "llm_base_url": base_url, "llm_model": "mock-llm",
        "llm_api_key": SecretStr("mock-key"), "llm_timeout_seconds": timeout,
        "llm_max_retries": retries, "llm_max_tokens": max_tokens})
    model = get_chat_model(config, **extra)
    assert model is not None
    return model


INFO = {"provider": "openai_compatible", "model": "mock-llm", "base_url_host": "127.0.0.1"}


def rag_messages():
    excerpts = [("c1", "Care guide", "Washing", 2, 2,
                 "Wash the jacket at 30 degrees. Do not tumble dry."),
                ("c2", "Price list", None, 4, 4, "The jacket costs ₹4,999 in India.")]
    return knowledge_answer_v1.build_messages("How should I wash the jacket?", excerpts), \
        {cid: text for cid, *_rest, text in excerpts}


# ---- every chain schema comes back valid, through our real extract_with_stats ----------------


def test_rag_answer_is_valid_and_grounded(base_url):
    messages, chunks = rag_messages()
    out = extract_with_stats(knowledge_answer_v1.AnswerOutput, messages,
                             model=model_for(base_url), info=INFO)
    answer = out.result
    assert not isinstance(answer, ParseFailed), answer
    assert out.stats.method == "json_schema" and out.stats.attempts == 1
    assert out.stats.input_tokens > 0 and out.stats.output_tokens > 0
    assert answer.status == "ANSWERED" and answer.citations
    assert grounding.check(answer.answer, answer.citations, chunks, answer.status) == []


@pytest.mark.parametrize("schema, messages", [
    (agreement_draft_v1.AgreementDraftOutput,
     agreement_draft_v1.build_messages(["1. Parties. Brand and creator agree.",
                                        "2. Payment. Paid within the agreed days."], [])),
    (campaign_parser_v1.BriefDraftOutput,
     campaign_parser_v1.build_messages("Launch our summer drink on Instagram reels.",
                                       platforms=["INSTAGRAM"], deliverables=["REEL"],
                                       category_ids=[])),
])
def test_other_chain_schemas_are_valid(base_url, schema, messages):
    out = extract_with_stats(schema, messages, model=model_for(base_url), info=INFO)
    assert isinstance(out.result, schema), out.result


def test_agreement_echoes_the_clauses(base_url):
    clauses = ["1. Parties. Brand and creator agree.", "2. Payment. Paid within the days."]
    out = extract_with_stats(agreement_draft_v1.AgreementDraftOutput,
                             agreement_draft_v1.build_messages(clauses, []),
                             model=model_for(base_url), info=INFO)
    assert out.result.clauses == clauses


def test_free_text_has_no_invented_numbers(base_url):
    facts = '{"overall_pct": 82, "price": "₹25,000", "followers": 120000}'
    from langchain_core.messages import HumanMessage, SystemMessage
    messages = [SystemMessage(content="Explain the match in one sentence."),
                HumanMessage(content=f"<facts>{facts}</facts> Strong audience overlap 82 percent")]
    out = extract_with_stats(explain_match_v1.ExplanationOutput, messages,
                             model=model_for(base_url), info=INFO)
    assert isinstance(out.result, explain_match_v1.ExplanationOutput)
    assert ungrounded_numbers(out.result.summary, facts) == []
    assert len(out.result.summary) <= 400


def test_proposal_schema_respects_max_lengths(base_url, monkeypatch):
    monkeypatch.setenv("MOCK_LLM_OUTPUT_TOKENS", "2000")  # asks for far more than allowed
    from langchain_core.messages import HumanMessage
    out = extract_with_stats(proposal_draft_v1.ProposalDraftOutput,
                             [HumanMessage(content="Write an invitation for the reel campaign")],
                             model=model_for(base_url, max_tokens=4000), info=INFO)
    assert isinstance(out.result, proposal_draft_v1.ProposalDraftOutput)
    assert len(out.result.subject) <= 120 and len(out.result.message) <= 2000


# ---- error injection -> the categories our code expects -----------------------------------------


def test_rejected_json_schema_falls_back_to_function_calling(base_url, monkeypatch):
    monkeypatch.setenv("MOCK_LLM_ERROR", "reject_json_schema")
    messages, _ = rag_messages()
    out = extract_with_stats(knowledge_answer_v1.AnswerOutput, messages,
                             model=model_for(base_url), info=INFO)
    assert not isinstance(out.result, ParseFailed), out.result
    assert out.stats.method == "function_calling"


@pytest.mark.parametrize("mode, methods, category", [
    ("auto", ["json_schema", "function_calling"], None),
    ("127.0.0.1=function_calling", ["function_calling"], None),
    ("json_schema", ["json_schema"], "error"),
])
def test_o4_structured_mode_through_the_real_sdk(base_url, monkeypatch, mode, methods, category):
    """O4 with the real OpenAI client: a rejection that takes 200 ms (a provider's round trip)
    costs "auto" one extra call on a fresh process; a fixed method skips it, and a fixed
    json_schema reports the rejection instead of switching."""
    monkeypatch.setenv("MOCK_LLM_ERROR", "reject_json_schema")
    monkeypatch.setenv("MOCK_LLM_ERROR_LATENCY_MS", "200")
    monkeypatch.setenv("MOCK_LLM_TTFT_MS", "0")
    monkeypatch.setenv("MOCK_LLM_TOKEN_MS", "0")
    monkeypatch.setattr(settings, "ai_structured_mode", mode)
    structured._working_method.clear()
    messages, _ = rag_messages()
    out = extract_with_stats(knowledge_answer_v1.AnswerOutput, messages,
                             model=model_for(base_url), info=INFO)
    assert out.stats.calls == len(methods) and out.stats.method == methods[-1]
    if category:
        assert isinstance(out.result, ParseFailed) and out.result.category == category
    else:
        assert not isinstance(out.result, ParseFailed), out.result
    assert (out.stats.latency_ms >= 200) == (methods[0] == "json_schema")


@pytest.mark.parametrize("error, category", [("429", "rate_limited"), ("503", "unavailable"),
                                             ("500", "unavailable")])
def test_http_errors_map_to_categories(base_url, monkeypatch, error, category):
    monkeypatch.setenv("MOCK_LLM_ERROR", error)
    messages, _ = rag_messages()
    out = extract_with_stats(knowledge_answer_v1.AnswerOutput, messages,
                             model=model_for(base_url), info=INFO)
    assert isinstance(out.result, ParseFailed) and out.result.category == category


def test_invalid_json_with_json_schema_skips_the_repair_retry(base_url, monkeypatch):
    """Finding (P5, 27 Nov): with method=json_schema the OpenAI SDK parses the reply itself and
    raises ValidationError, so extract_with_stats sees an exception, not a parsing_error. The
    repair retry never runs, the category is the generic "error" (run_chain then calls the
    fallback provider) and the tokens are lost. Kept as is during measurement; see P9."""
    monkeypatch.setenv("MOCK_LLM_ERROR", "invalid_json")
    messages, _ = rag_messages()
    out = extract_with_stats(knowledge_answer_v1.AnswerOutput, messages,
                             model=model_for(base_url), info=INFO)
    assert isinstance(out.result, ParseFailed) and out.result.category == "error"
    assert out.stats.attempts == 1 and out.stats.output_tokens == 0


def test_invalid_json_with_function_calling_is_reported_as_blocked(base_url, monkeypatch):
    """Finding (P5, 27 Nov): with method=function_calling, LangChain moves broken tool arguments
    to ``invalid_tool_calls``; the reply then has no content and no tool_calls, which
    ``_blocked`` reads as a content block. So the repair retry is skipped here too, and
    run_chain does not try the fallback provider for "blocked" (straight to the template).
    Kept as is during measurement; see P9."""
    monkeypatch.setenv("MOCK_LLM_ERROR", "invalid_json")
    structured._working_method[("openai_compatible", "mock-llm", "127.0.0.1")] = \
        "function_calling"
    messages, _ = rag_messages()
    out = extract_with_stats(knowledge_answer_v1.AnswerOutput, messages,
                             model=model_for(base_url), info=INFO)
    assert isinstance(out.result, ParseFailed) and out.result.category == "blocked"
    assert out.stats.attempts == 1 and out.stats.output_tokens > 0


def _first_reply_broken(monkeypatch):
    """Only the next request gets broken JSON; the repair retry after it is answered well."""
    monkeypatch.setenv("MOCK_LLM_ERROR", "invalid_json")
    monkeypatch.setenv("MOCK_LLM_ERROR_EVERY", "2")
    mock.stats["eligible"] = 1  # the next eligible request is the 2nd: broken; the 3rd: fine


@pytest.mark.parametrize("method", ["json_schema", "function_calling"])
def test_o7_broken_json_is_repaired_on_the_mock(base_url, monkeypatch, method):
    """P9 O7 (AI_REPAIR_INVALID_JSON=1) fixes G1 and G2 with real ChatOpenAI clients: the repair
    retry runs and the answer is the same shape as a normal one."""
    monkeypatch.setattr(settings, "ai_repair_invalid_json", True)
    structured._working_method[("openai_compatible", "mock-llm", "127.0.0.1")] = method
    _first_reply_broken(monkeypatch)
    messages, _ = rag_messages()
    out = extract_with_stats(knowledge_answer_v1.AnswerOutput, messages,
                             model=model_for(base_url), info=INFO)
    assert isinstance(out.result, knowledge_answer_v1.AnswerOutput)
    assert out.stats.attempts == 2 and out.stats.method == method


def test_timeout(base_url, monkeypatch):
    monkeypatch.setenv("MOCK_LLM_ERROR", "timeout")
    monkeypatch.setenv("MOCK_LLM_TIMEOUT_SLEEP_S", "2")
    messages, _ = rag_messages()
    out = extract_with_stats(knowledge_answer_v1.AnswerOutput, messages,
                             model=model_for(base_url, timeout=0.3), info=INFO)
    assert isinstance(out.result, ParseFailed) and out.result.category == "timeout"


def test_error_rate_zero_never_fails(base_url, monkeypatch):
    monkeypatch.setenv("MOCK_LLM_ERROR", "429")
    monkeypatch.setenv("MOCK_LLM_ERROR_RATE", "0")
    messages, _ = rag_messages()
    out = extract_with_stats(knowledge_answer_v1.AnswerOutput, messages,
                             model=model_for(base_url), info=INFO)
    assert not isinstance(out.result, ParseFailed)


# ---- timing ---------------------------------------------------------------------------------


def test_streaming_ttft_and_decode_follow_the_settings(base_url, monkeypatch):
    monkeypatch.setenv("MOCK_LLM_TTFT_MS", "200")
    monkeypatch.setenv("MOCK_LLM_TOKEN_MS", "10")
    monkeypatch.setenv("MOCK_LLM_OUTPUT_TOKENS", "40")
    model = model_for(base_url, stream_usage=True)
    started = time.perf_counter()
    first = None
    usage = None
    for chunk in model.stream("Say something about the campaign"):
        if first is None and chunk.content:
            first = time.perf_counter() - started
        usage = chunk.usage_metadata or usage
    total = time.perf_counter() - started
    assert 0.18 <= first <= 0.45, first
    assert total - first >= 0.3  # ~39 more tokens at 10 ms
    assert usage and usage["output_tokens"] >= 35


def test_header_overrides_and_groq_style_usage(base_url):
    body = {"model": "mock-llm", "messages": [{"role": "user", "content": "hello there"}]}
    started = time.perf_counter()
    response = httpx.post(f"{base_url}/chat/completions", json=body, timeout=10,
                          headers={"X-Mock-Ttft-Ms": "0", "X-Mock-Token-Ms": "0",
                                   "X-Mock-Output-Tokens": "10"})
    assert time.perf_counter() - started < 0.5
    usage = response.json()["usage"]
    assert usage["completion_tokens"] >= 8
    assert {"queue_time", "prompt_time", "completion_time"} <= usage.keys()


def test_max_tokens_cuts_the_answer(base_url):
    body = {"model": "mock-llm", "max_tokens": 5,
            "messages": [{"role": "user", "content": "tell me a long story"}]}
    response = httpx.post(f"{base_url}/chat/completions", json=body, timeout=10,
                          headers={"X-Mock-Output-Tokens": "50", "X-Mock-Token-Ms": "0"})
    choice = response.json()["choices"][0]
    assert choice["finish_reason"] == "length" and len(choice["message"]["content"]) <= 20


@pytest.mark.parametrize("cap", [64, 512])
def test_a_runaway_reply_runs_to_max_tokens(base_url, cap):
    """O5: MOCK_LLM_ERROR=runaway writes until max_tokens, so the cap decides how long a
    looping reply costs (Kaggle run 4: one brief prompt hit 1,200 tokens 23 times)."""
    body = {"model": "mock-llm", "max_tokens": cap, "messages": [
        {"role": "user", "content": "draft the brief"}],
        "response_format": {"type": "json_schema", "json_schema": {
            "name": "BriefDraftOutput", "schema": {"type": "object", "properties": {
                "key_messages": {"type": "array", "items": {"type": "string"}}}}}}}
    response = httpx.post(f"{base_url}/chat/completions", json=body, timeout=10,
                          headers={"X-Mock-Error": "runaway", "X-Mock-Token-Ms": "0",
                                   "X-Mock-Ttft-Ms": "0"})
    data = response.json()
    assert data["choices"][0]["finish_reason"] == "length"
    assert cap - 2 <= data["usage"]["completion_tokens"] <= cap


def test_refuses_non_loopback_host(monkeypatch):
    monkeypatch.setattr("sys.argv", ["server.py", "--host", "0.0.0.0"])
    with pytest.raises(SystemExit):
        mock.main()


def test_error_every_n_is_an_exact_share(base_url, monkeypatch):
    monkeypatch.setenv("MOCK_LLM_ERROR", "429")
    monkeypatch.setenv("MOCK_LLM_ERROR_EVERY", "4")
    body = {"model": "m", "messages": [{"role": "user", "content": "hi"}]}
    codes = [httpx.post(f"{base_url}/chat/completions", json=body, timeout=10,
                        headers={"X-Mock-Ttft-Ms": "0", "X-Mock-Token-Ms": "0"}).status_code
             for _ in range(12)]
    assert codes.count(429) == 3
