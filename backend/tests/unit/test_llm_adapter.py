"""LLM adapter (app/ai/llm), OpenAI-compatible route: configuration, structured output,
repair retry, json_schema fallback and failure categories.

No network: a fake chat model returns scripted structured-output results, and provider
errors are real ``openai`` exceptions built around fake HTTP responses.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

import httpx
import openai
import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, SecretStr, ValidationError

from app.ai.llm import provider, structured
from app.ai.llm.structured import ParseFailed, classify_error, extract, extract_with_stats
from app.core.config import settings

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
FAKE_KEY = "test-key-not-real-0000"
EXCERPT = "[c1] Aurum Millet Bar: 40 g pack, ₹45. Contains oats and jaggery."
REQUEST = httpx.Request("POST", f"{GEMINI_URL}chat/completions")


class Answer(BaseModel):
    status: Literal["ANSWERED", "NOT_COVERED"]
    answer: str
    citations: list[str]


GOOD = Answer(status="ANSWERED", answer="A 40 g pack costs ₹45.", citations=["c1"])
MESSAGES = [SystemMessage(content="Answer only from the excerpt."), HumanMessage(content=EXCERPT)]


def _raw(content: str = '{"status": "ANSWERED"}', **metadata: Any) -> AIMessage:
    return AIMessage(
        content=content,
        response_metadata={"finish_reason": "stop", "model_name": "gemini-3.5-flash-lite",
                           **metadata},
        usage_metadata={"input_tokens": 30, "output_tokens": 10, "total_tokens": 40},
    )


def _ok() -> dict[str, Any]:
    return {"raw": _raw(), "parsed": GOOD, "parsing_error": None}


def _invalid() -> dict[str, Any]:
    try:
        Answer.model_validate({"status": "ANSWERED"})
    except ValidationError as exc:
        return {"raw": _raw(), "parsed": None, "parsing_error": exc}
    raise AssertionError("expected a validation error")


def _http_error(
    cls: type[openai.APIStatusError], status: int, message: str = "x"
) -> openai.APIStatusError:
    body = {"error": {"message": message}}
    response = httpx.Response(status, request=REQUEST, json=body)
    return cls(f"Error code: {status} - {body}", response=response, body=body)


INVALID_KEY = "API key not valid. Please pass a valid API key."
FREE_TIER_OFF = ("The Gemini API free tier is not available for this project. To use the "
                 "Gemini API, please set up billing to upgrade to the paid tier.")


class FakeChatModel:
    """Records the structured-output method of each call and replays a script."""

    def __init__(self, *script: Any):
        self.script = list(script)
        self.methods: list[str] = []
        self.calls: list[list[Any]] = []

    def with_structured_output(self, schema, *, method, include_raw):
        assert include_raw is True
        fake = self

        class Runnable:
            def invoke(self, messages):
                fake.methods.append(method)
                fake.calls.append(list(messages))
                step = fake.script.pop(0)
                if isinstance(step, BaseException):
                    raise step
                return step

        return Runnable()


@pytest.fixture(autouse=True)
def openai_compatible_settings(monkeypatch):
    for name, value in {
        "llm_provider": "openai_compatible", "llm_base_url": GEMINI_URL,
        "llm_model": "gemini-3.5-flash-lite", "llm_reasoning_effort": "low",
        "llm_temperature": 0, "llm_timeout_seconds": 8, "llm_max_tokens": 400,
        "llm_max_retries": 1, "llm_api_key": SecretStr(FAKE_KEY),
    }.items():
        monkeypatch.setattr(settings, name, value)
    structured._working_method.clear()
    yield
    structured._working_method.clear()


# ---- provider ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "update",
    [{"llm_api_key": None}, {"llm_api_key": SecretStr("  ")}, {"llm_provider": ""},
     {"llm_model": ""}],
)
def test_no_chat_model_when_provider_model_or_key_is_missing(update):
    config = settings.model_copy(update=update)
    assert provider.get_chat_model(config) is None
    assert not provider.is_configured(config)


def test_init_chat_model_gets_the_openai_compatible_arguments(monkeypatch, caplog):
    import langchain.chat_models as chat_models

    captured: dict[str, Any] = {}
    monkeypatch.setattr(chat_models, "init_chat_model",
                        lambda **kwargs: captured.update(kwargs) or "model")
    caplog.set_level(logging.DEBUG)
    assert provider.get_chat_model() == "model"
    assert captured == {
        "api_key": FAKE_KEY, "model": "gemini-3.5-flash-lite", "model_provider": "openai",
        "base_url": GEMINI_URL, "reasoning_effort": "low", "temperature": 0, "timeout": 8,
        "max_tokens": 400, "max_retries": 1,
    }
    assert not any(k in captured for k in ("thinking_level", "thinking_budget"))
    assert "api_key" not in provider.model_kwargs(settings)
    assert FAKE_KEY not in caplog.text
    assert provider.model_info() == {
        "provider": "openai_compatible", "model": "gemini-3.5-flash-lite",
        "base_url_host": "generativelanguage.googleapis.com",
    }


def test_other_providers_pass_straight_to_init_chat_model(monkeypatch):
    config = settings.model_copy(update={"llm_provider": "groq"})
    kwargs = provider.model_kwargs(config)
    assert kwargs["model_provider"] == "groq"
    assert "base_url" not in kwargs and "reasoning_effort" not in kwargs


def test_reasoning_effort_none_sends_no_reasoning_effort():
    config = settings.model_copy(update={"llm_provider": "openai_compatible",
                                         "llm_reasoning_effort": "none"})
    kwargs = provider.model_kwargs(config)
    assert "reasoning_effort" not in kwargs and kwargs["model_provider"] == "openai"
    low = settings.model_copy(update={"llm_provider": "openai_compatible",
                                      "llm_reasoning_effort": "low"})
    assert provider.model_kwargs(low)["reasoning_effort"] == "low"


def test_unsupported_provider_is_none_with_a_warning(caplog):
    config = settings.model_copy(update={"llm_provider": "not_a_provider"})
    with caplog.at_level(logging.WARNING, logger="app.ai.llm.provider"):
        assert provider.get_chat_model(config) is None
    assert "not_a_provider could not be used" in caplog.text
    assert FAKE_KEY not in caplog.text


def test_request_body_has_only_the_fields_gemini_accepted():
    """llm_diag (23 Nov 2026) accepted each of these on the OpenAI-compatible endpoint."""
    model = provider.get_chat_model()
    payload = model._get_request_payload([HumanMessage(content="hi")])
    assert set(payload) == {"model", "messages", "stream", "temperature", "reasoning_effort",
                            "max_completion_tokens"}
    assert payload["reasoning_effort"] == "low" and payload["max_completion_tokens"] == 400
    assert not any(k in payload for k in ("thinking_level", "thinking_budget", "max_tokens"))


def test_real_client_is_built_for_gemini_without_a_network_call():
    model = provider.get_chat_model()
    assert type(model).__name__ == "ChatOpenAI"
    assert model.openai_api_base == GEMINI_URL
    assert model.model_name == "gemini-3.5-flash-lite"
    assert model.reasoning_effort == "low"
    assert model.max_tokens == 400 and model.temperature == 0


# ---- structured output ---------------------------------------------------------------


def test_unconfigured_returns_parse_failed(monkeypatch):
    monkeypatch.setattr(settings, "llm_api_key", None)
    assert extract(Answer, MESSAGES).category == "unconfigured"
    monkeypatch.setattr(settings, "llm_api_key", SecretStr(FAKE_KEY))
    monkeypatch.setattr(settings, "llm_provider", "not_a_provider")
    assert extract(Answer, MESSAGES).category == "unconfigured"


def test_first_call_uses_json_schema_and_reports_stats():
    model = FakeChatModel(_ok())
    outcome = extract_with_stats(Answer, MESSAGES, model=model)
    assert outcome.result == GOOD
    assert model.methods == ["json_schema"]
    stats = outcome.stats
    assert (stats.attempts, stats.method, stats.input_tokens, stats.output_tokens) == (
        1, "json_schema", 30, 10)
    assert stats.model_version == "gemini-3.5-flash-lite"


def test_one_repair_retry_after_invalid_output():
    model = FakeChatModel(_invalid(), _ok())
    outcome = extract_with_stats(Answer, MESSAGES, model=model)
    assert outcome.result == GOOD
    assert outcome.stats.attempts == 2 and outcome.stats.input_tokens == 60
    retry = model.calls[1]
    assert retry[: len(MESSAGES)] == MESSAGES
    assert isinstance(retry[-2], AIMessage)
    assert "did not match the required JSON schema (ValidationError)" in retry[-1].content


def test_still_invalid_after_the_retry_gives_up():
    model = FakeChatModel(_invalid(), _invalid(), _ok())
    assert extract(Answer, MESSAGES, model=model).category == "invalid_output"
    assert len(model.calls) == 2


def test_json_schema_rejected_falls_back_to_function_calling_once_and_remembers():
    model = FakeChatModel(_http_error(openai.BadRequestError, 400), _ok(), _ok())
    outcome = extract_with_stats(Answer, MESSAGES, model=model)
    assert outcome.result == GOOD
    assert model.methods == ["json_schema", "function_calling"]
    assert outcome.stats.method == "function_calling" and outcome.stats.attempts == 1
    extract(Answer, MESSAGES, model=model)  # next call goes straight to the working method
    assert model.methods[-1] == "function_calling"


def test_a_400_with_function_calling_is_an_error_not_a_loop():
    model = FakeChatModel(_http_error(openai.BadRequestError, 400),
                          _http_error(openai.BadRequestError, 400))
    assert extract(Answer, MESSAGES, model=model).category == "error"
    assert model.methods == ["json_schema", "function_calling"]


def test_429_is_rate_limited():
    model = FakeChatModel(_http_error(openai.RateLimitError, 429))
    result = extract(Answer, MESSAGES, model=model)
    assert result == ParseFailed("rate_limited", structured.MESSAGES["rate_limited"])


def test_timeout_is_timeout():
    model = FakeChatModel(openai.APITimeoutError(request=REQUEST))
    assert extract(Answer, MESSAGES, model=model).category == "timeout"
    assert classify_error(TimeoutError()) == "timeout"


def test_401_and_403_are_auth():
    assert classify_error(_http_error(openai.AuthenticationError, 401)) == "auth"
    assert classify_error(_http_error(openai.PermissionDeniedError, 403)) == "auth"


def test_gemini_invalid_key_400_is_auth_without_the_schema_fallback():
    model = FakeChatModel(_http_error(openai.BadRequestError, 400, INVALID_KEY), _ok())
    result = extract(Answer, MESSAGES, model=model)
    assert result == ParseFailed("auth", structured.MESSAGES["auth"])
    assert model.methods == ["json_schema"]  # no function_calling retry for a key error


def test_gemini_free_tier_unavailable_403_is_unavailable():
    error = _http_error(openai.PermissionDeniedError, 403, FREE_TIER_OFF)
    assert classify_error(error) == "unavailable"
    model = FakeChatModel(error, _ok())
    result = extract(Answer, MESSAGES, model=model)
    assert result == ParseFailed("unavailable", structured.MESSAGES["unavailable"])
    assert model.methods == ["json_schema"]


def test_wrapped_errors_are_classified_by_their_cause():
    wrapped = RuntimeError("call failed")
    wrapped.__cause__ = _http_error(openai.RateLimitError, 429)
    assert classify_error(wrapped) == "rate_limited"
    assert classify_error(ValueError("something else")) == "error"


@pytest.mark.parametrize(
    "raw",
    [_raw(finish_reason="content_filter"), _raw(finish_reason="SAFETY"), _raw(content="")],
    ids=["content_filter", "safety", "empty"],
)
def test_content_filter_safety_or_empty_reply_is_blocked_without_a_retry(raw):
    model = FakeChatModel({"raw": raw, "parsed": None, "parsing_error": None}, _ok())
    assert extract(Answer, MESSAGES, model=model).category == "blocked"
    assert len(model.calls) == 1


def test_log_has_provider_model_latency_and_tokens_but_no_text_or_key(caplog):
    caplog.set_level(logging.INFO, logger="app.ai.llm.structured")
    extract(Answer, MESSAGES, model=FakeChatModel(_ok()))
    for part in ("provider=openai_compatible", "model=gemini-3.5-flash-lite",
                 "host=generativelanguage.googleapis.com", "method=json_schema", "outcome=ok",
                 "latency_ms=", "input_tokens=30", "output_tokens=10"):
        assert part in caplog.text
    for secret in ("Aurum", "₹45", "40 g", GOOD.answer, FAKE_KEY):
        assert secret not in caplog.text


def test_connection_drops_are_unavailable_not_error():
    # F6.1: a reset or "server disconnected" means the provider is unreachable.
    import httpx

    dropped = openai.APIConnectionError(request=REQUEST)
    assert classify_error(dropped) == "unavailable"
    try:
        raise openai.APIConnectionError(request=REQUEST) from httpx.RemoteProtocolError(
            "Server disconnected without sending a response.")
    except openai.APIConnectionError as chained:
        assert classify_error(chained) == "unavailable"
    assert classify_error(ConnectionResetError(10054, "reset by peer")) == "unavailable"
    # Timeouts stay timeouts (APITimeoutError subclasses APIConnectionError).
    assert classify_error(openai.APITimeoutError(request=REQUEST)) == "timeout"
    model = FakeChatModel(dropped, _ok())
    result = extract(Answer, MESSAGES, model=model)
    assert result == ParseFailed("unavailable", structured.MESSAGES["unavailable"])
    assert model.methods == ["json_schema"]  # not mistaken for a schema rejection


def test_server_errors_are_unavailable_and_flagged_for_one_retry():
    from app.ai.llm.structured import describe_failure, extract_with_stats, is_server_error

    for status in (500, 502, 503, 504):
        error = _http_error(openai.InternalServerError, status)
        assert classify_error(error) == "unavailable" and is_server_error(error), status
    overloaded = _http_error(openai.InternalServerError, 503)
    overloaded.body = [{"error": {"code": 503, "status": "UNAVAILABLE",
                                  "message": "The model is overloaded."}}]
    assert describe_failure(overloaded) == {
        "exceptions": ["InternalServerError"], "http_status": 503, "provider_code": 503,
        "provider_status": "UNAVAILABLE", "overloaded": True}
    for other in (_http_error(openai.RateLimitError, 429), openai.APITimeoutError(
            request=REQUEST), openai.APIConnectionError(request=REQUEST)):
        assert not is_server_error(other)
    out = extract_with_stats(Answer, MESSAGES, model=FakeChatModel(overloaded))
    assert out.result.category == "unavailable" and out.stats.server_error is True
    assert out.stats.attempts == 1  # the adapter itself never retries a server error
