"""Transient Groq generation failures (HTTP 400, code json_validate_failed / tool_use_failed): the
model's own output was refused, not the request format. extract_with_stats alternates the two
structured-output modes (json_schema, function_calling) for up to 3 requests while enough of the
deadline is left, and remembers a mode only when it worked without a transient failure.
No network: a fake chat model replays scripted results and real ``openai`` errors."""

from __future__ import annotations

import time
from typing import Any, Literal

import httpx
import openai
import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import BaseModel

from app.ai.llm import structured
from app.ai.llm.structured import ParseFailed, extract_with_stats

REQUEST = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
INFO = {"provider": "openai_compatible", "model": "qwen/qwen3.8-27b",
        "base_url_host": "api.groq.com"}
KEY = ("openai_compatible", "qwen/qwen3.8-27b", "api.groq.com")
MESSAGES = [SystemMessage(content="Answer only from the excerpt."), HumanMessage(content="Q?")]


class Answer(BaseModel):
    status: Literal["ANSWERED", "NOT_COVERED"]
    answer: str


GOOD = Answer(status="ANSWERED", answer="45 rupees.")


def ok() -> dict[str, Any]:
    raw = AIMessage(content="{}", response_metadata={"finish_reason": "stop"},
                    usage_metadata={"input_tokens": 30, "output_tokens": 10, "total_tokens": 40})
    return {"raw": raw, "parsed": GOOD, "parsing_error": None}


def groq_400(code: str, failed_generation: str = "x" * 19) -> openai.BadRequestError:
    body = {"error": {"message": "Failed to generate JSON", "type": "invalid_request_error",
                      "code": code, "failed_generation": failed_generation}}
    response = httpx.Response(400, request=REQUEST, json=body)
    return openai.BadRequestError(f"Error code: 400 - {body}", response=response, body=body)


def unsupported_schema_400() -> openai.BadRequestError:
    body = {"error": {"message": "response_format json_schema is not supported",
                      "type": "invalid_request_error"}}
    response = httpx.Response(400, request=REQUEST, json=body)
    return openai.BadRequestError(f"Error code: 400 - {body}", response=response, body=body)


class FakeChatModel:
    def __init__(self, *script: Any):
        self.script, self.methods = list(script), []

    def with_structured_output(self, schema, *, method, include_raw):
        fake = self

        class Runnable:
            def invoke(self, messages):
                fake.methods.append(method)
                step = fake.script.pop(0)
                if isinstance(step, BaseException):
                    raise step
                return step

        return Runnable()


@pytest.fixture(autouse=True)
def clean_method_memory():
    structured._working_method.clear()
    yield
    structured._working_method.clear()


def run(model: FakeChatModel, **kwargs):
    return extract_with_stats(Answer, MESSAGES, model=model, info=INFO, **kwargs)


# ---- a transient failure is retried in the other mode ------------------------------------


def test_json_validate_failed_once_then_success_is_answered_in_two_attempts():
    model = FakeChatModel(groq_400("json_validate_failed"), ok())
    outcome = run(model)
    assert outcome.result == GOOD
    assert outcome.stats.attempts == 2
    assert model.methods == ["json_schema", "function_calling"]
    assert outcome.stats.mode_used == "function_calling"
    assert outcome.stats.error_codes == ["json_validate_failed"]


def test_a_transient_failure_does_not_lock_the_remembered_method():
    run(FakeChatModel(groq_400("json_validate_failed"), ok()))
    assert structured._working_method.get(KEY) != "function_calling"
    assert KEY not in structured._working_method
    next_call = FakeChatModel(ok())
    run(next_call)
    assert next_call.methods == ["json_schema"]  # the next call starts in json_schema again
    assert structured._working_method[KEY] == "json_schema"  # remembered after a clean success


def test_tool_use_failed_after_json_validate_failed_then_success_on_the_third_attempt():
    model = FakeChatModel(groq_400("json_validate_failed"),
                          groq_400("tool_use_failed", "y" * 484), ok())
    outcome = run(model)
    assert outcome.result == GOOD
    assert outcome.stats.attempts == 3
    assert model.methods == ["json_schema", "function_calling", "json_schema"]
    assert outcome.stats.error_codes == ["json_validate_failed", "tool_use_failed"]
    assert KEY not in structured._working_method


def test_always_failing_gives_up_after_three_attempts():
    model = FakeChatModel(groq_400("json_validate_failed"), groq_400("tool_use_failed"),
                          groq_400("json_validate_failed"), ok())
    outcome = run(model)
    assert isinstance(outcome.result, ParseFailed) and outcome.result.category == "error"
    assert outcome.stats.attempts == 3 and len(model.methods) == 3
    assert len(model.script) == 1  # the fourth scripted step was never requested
    assert outcome.stats.error_codes == [
        "json_validate_failed", "tool_use_failed", "json_validate_failed"]
    assert KEY not in structured._working_method


# ---- other failures behave as before -----------------------------------------------------


def test_an_unsupported_schema_400_still_switches_once_and_remembers_function_calling():
    model = FakeChatModel(unsupported_schema_400(), ok())
    outcome = run(model)
    assert model.methods == ["json_schema", "function_calling"]
    assert outcome.stats.attempts == 1 and outcome.stats.error_codes == []
    assert outcome.stats.mode_used == "function_calling"
    assert structured._working_method[KEY] == "function_calling"


def test_an_unsupported_schema_400_in_function_calling_is_an_error_not_a_loop():
    model = FakeChatModel(unsupported_schema_400(), unsupported_schema_400(), ok())
    outcome = run(model)
    assert isinstance(outcome.result, ParseFailed) and outcome.result.category == "error"
    assert model.methods == ["json_schema", "function_calling"]


def test_a_429_is_never_retried():
    body = {"error": {"message": "rate", "code": "rate_limit_exceeded"}}
    err = openai.RateLimitError(
        "rate", response=httpx.Response(429, request=REQUEST, json=body), body=body)
    model = FakeChatModel(err, ok())
    outcome = run(model)
    assert outcome.result.category == "rate_limited" and model.methods == ["json_schema"]


# ---- the deadline ---------------------------------------------------------------------------


def test_with_too_little_deadline_left_no_extra_attempt_is_made():
    model = FakeChatModel(groq_400("json_validate_failed"), ok())
    outcome = run(model, deadline=time.monotonic() + 1.0)  # less than 1.5 s left
    assert isinstance(outcome.result, ParseFailed)
    assert outcome.stats.attempts == 1 and model.methods == ["json_schema"]
    assert outcome.stats.error_codes == ["json_validate_failed"]


def test_with_enough_deadline_left_the_retry_is_made():
    model = FakeChatModel(groq_400("json_validate_failed"), ok())
    outcome = run(model, deadline=time.monotonic() + 4.0)
    assert outcome.result == GOOD and outcome.stats.attempts == 2


def test_the_deadline_is_checked_before_every_extra_attempt(monkeypatch):
    now = {"t": 100.0}
    monkeypatch.setattr(structured.time, "monotonic", lambda: now["t"])
    monkeypatch.setattr(structured.time, "perf_counter", lambda: now["t"])

    class SlowFailures(FakeChatModel):
        def with_structured_output(self, schema, *, method, include_raw):
            inner = super().with_structured_output(schema, method=method,
                                                   include_raw=include_raw)

            class Runnable:
                def invoke(self, messages):
                    now["t"] += 1.6  # every request takes 1.6 s
                    return inner.invoke(messages)

            return Runnable()

    model = SlowFailures(groq_400("json_validate_failed"), groq_400("tool_use_failed"), ok())
    # 4 s of deadline: 2.4 s are left after the first request, 0.8 s after the second
    outcome = run(model, deadline=100.0 + 4.0)
    assert isinstance(outcome.result, ParseFailed)
    assert outcome.stats.attempts == 2 and len(model.methods) == 2
