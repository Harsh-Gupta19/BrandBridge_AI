"""HPC Topic 2 P9 · O4 (AI_STRUCTURED_MODE): the structured-output method fixed per endpoint
instead of discovered. "auto" (the default) keeps today's behaviour; a fixed method gives the
same answers without the probe call, and never switches silently."""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage
from pydantic import ValidationError
from test_ai_chains import good_explanation
from test_hpc_p9_optimisations import _validation_error

from app.ai.llm import structured
from app.ai.prompts.explain_match_v1 import ExplanationOutput
from app.core.config import Settings, parse_structured_mode, settings

VLLM = {"provider": "openai_compatible", "model": "local", "base_url_host": "127.0.0.1"}
GROQ = {"provider": "openai_compatible", "model": "llama", "base_url_host": "api.groq.com"}


class BadRequestError(Exception):
    """What the OpenAI SDK raises when an endpoint rejects ``response_format: json_schema``."""

    status_code = 400


class Endpoint:
    """A fake chat model: records the method of every call; rejects json_schema when told to
    (like Groq's older models); otherwise replays ``outputs`` (a schema instance or an
    exception)."""

    def __init__(self, *outputs, rejects_json_schema: bool = False):
        self.outputs = list(outputs)
        self.rejects = rejects_json_schema
        self.methods: list[str] = []

    def with_structured_output(self, schema, *, method, include_raw):
        fake = self

        class Runnable:
            def invoke(self, messages):
                fake.methods.append(method)
                if method == "json_schema" and fake.rejects:
                    raise BadRequestError("response_format json_schema is not supported")
                out = fake.outputs.pop(0) if fake.outputs else good_explanation()
                if isinstance(out, BaseException):
                    raise out
                return {"raw": AIMessage(content=out.model_dump_json(),
                                         response_metadata={"finish_reason": "stop"}),
                        "parsed": out, "parsing_error": None}

        return Runnable()


@pytest.fixture(autouse=True)
def auto_mode(monkeypatch):
    monkeypatch.setattr(settings, "ai_structured_mode", "auto")
    monkeypatch.setattr(settings, "ai_repair_invalid_json", False)
    structured._working_method.clear()
    yield
    structured._working_method.clear()


def _extract(llm, info):
    return structured.extract_with_stats(ExplanationOutput, [], model=llm, info=info)


# ---- the setting -----------------------------------------------------------------------------

def test_default_is_auto():
    assert Settings.model_fields["ai_structured_mode"].default == "auto"
    assert parse_structured_mode("auto") == (None, {})


@pytest.mark.parametrize("value, expected", [
    ("", (None, {})),
    ("json_schema", ("json_schema", {})),
    (" Function_Calling ", ("function_calling", {})),
    ("127.0.0.1=json_schema, api.groq.com=function_calling",
     (None, {"127.0.0.1": "json_schema", "api.groq.com": "function_calling"})),
    ("json_schema,api.groq.com=auto", ("json_schema", {"api.groq.com": None})),
])
def test_parse(value, expected):
    assert parse_structured_mode(value) == expected


def test_an_unknown_method_fails_at_startup():
    with pytest.raises(ValidationError, match="unknown method 'xml'"):
        Settings(ai_structured_mode="api.groq.com=xml")


@pytest.mark.parametrize("mode, vllm, groq", [
    ("auto", None, None),
    ("json_schema", "json_schema", "json_schema"),
    ("127.0.0.1=json_schema", "json_schema", None),
    ("api.groq.com=function_calling,openai_compatible=json_schema", "json_schema",
     "function_calling"),  # the host wins over the provider
    ("json_schema,api.groq.com=auto", "json_schema", None),
])
def test_fixed_method_per_endpoint(monkeypatch, mode, vllm, groq):
    monkeypatch.setattr(settings, "ai_structured_mode", mode)
    assert structured.fixed_method(VLLM) == vllm
    assert structured.fixed_method(GROQ) == groq


# ---- what changes ----------------------------------------------------------------------------

def test_auto_pays_one_rejected_call_per_process_on_an_endpoint_without_json_schema():
    llm = Endpoint(rejects_json_schema=True)
    first, second = _extract(llm, GROQ), _extract(llm, GROQ)
    assert first.result == second.result == good_explanation()
    assert llm.methods == ["json_schema", "function_calling", "function_calling"]
    assert (first.stats.calls, second.stats.calls) == (2, 1)


def test_a_fixed_function_calling_skips_the_probe(monkeypatch):
    monkeypatch.setattr(settings, "ai_structured_mode", "api.groq.com=function_calling")
    llm = Endpoint(rejects_json_schema=True)
    first = _extract(llm, GROQ)
    assert first.result == good_explanation()  # the same answer, one call fewer
    assert llm.methods == ["function_calling"] and first.stats.calls == 1
    assert structured._working_method == {}  # nothing learnt, nothing to forget


@pytest.mark.parametrize("mode", ["auto", "json_schema", "127.0.0.1=json_schema"])
def test_json_schema_on_a_guided_endpoint_is_identical(monkeypatch, mode):
    """vLLM supports json_schema (P8 A7: 29 / 30 valid on the first try), so fixing it changes
    neither the answer nor the number of calls."""
    monkeypatch.setattr(settings, "ai_structured_mode", mode)
    llm = Endpoint()
    out = _extract(llm, VLLM)
    assert out.result == good_explanation()
    assert llm.methods == ["json_schema"] and out.stats.method == "json_schema"


def test_a_fixed_json_schema_never_switches_silently(monkeypatch, caplog):
    monkeypatch.setattr(settings, "ai_structured_mode", "json_schema")
    llm = Endpoint(rejects_json_schema=True)
    out = _extract(llm, GROQ)
    assert out.result.category == "error" and llm.methods == ["json_schema"]
    assert "no fallback" in caplog.text
    assert structured._working_method == {}


def test_the_chain_fallback_uses_its_own_endpoint_setting(monkeypatch):
    """The chains call the fallback provider with its own ``info`` (provider.fallback_info),
    so a per-host setting reaches it: vLLM first, Groq second."""
    monkeypatch.setattr(settings, "ai_structured_mode",
                        "127.0.0.1=json_schema,api.groq.com=function_calling")
    primary, fallback = Endpoint(), Endpoint(rejects_json_schema=True)
    _extract(primary, VLLM)
    _extract(fallback, GROQ)
    assert (primary.methods, fallback.methods) == (["json_schema"], ["function_calling"])


@pytest.mark.parametrize("mode", ["auto", "json_schema"])
def test_o7_repair_still_runs_with_a_fixed_method(monkeypatch, mode):
    monkeypatch.setattr(settings, "ai_structured_mode", mode)
    monkeypatch.setattr(settings, "ai_repair_invalid_json", True)
    llm = Endpoint(_validation_error('{"summary": "A 72'), good_explanation())
    out = _extract(llm, VLLM)
    assert out.result == good_explanation() and out.stats.attempts == 2
    assert llm.methods == ["json_schema", "json_schema"]
