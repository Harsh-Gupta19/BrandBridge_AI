"""LLM_FALLBACK_DISABLE_THINKING: the Groq qwen3 client sends reasoning_effort="none" and
reasoning_format="hidden"; every other client (other host, other model, setting off) sends nothing
extra. No network: the client is built for real and only its request payload is inspected."""

from __future__ import annotations

import pytest
from langchain_core.messages import HumanMessage

from app.ai.llm.provider import get_fallback_chat_model
from app.core.config import Settings

GROQ = "https://api.groq.com/openai/v1"
GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai/"
PARAMS = ("reasoning_effort", "reasoning_format")


def cfg(model: str, base: str = GROQ, **extra) -> Settings:
    return Settings(_env_file=None, llm_fallback_provider="openai_compatible",
                    llm_fallback_base_url=base, llm_fallback_model=model,
                    llm_fallback_api_key="test-key", **extra)


def sent(config: Settings) -> dict:
    """Everything the client would add to the request body, besides the standard fields."""
    model = get_fallback_chat_model(config)
    assert model is not None
    payload = model._get_request_payload([HumanMessage(content="x")])
    return {**payload, **(payload.get("extra_body") or {})}


def test_the_setting_defaults_to_off():
    assert Settings(_env_file=None).llm_fallback_disable_thinking is False


def test_groq_qwen_with_the_setting_on_sends_both_parameters():
    body = sent(cfg("qwen/qwen3.8-27b", llm_fallback_disable_thinking=True))
    assert body["reasoning_effort"] == "none" and body["reasoning_format"] == "hidden"


@pytest.mark.parametrize("model", ["qwen/qwen3.8-27b", "qwen/qwen3-32b", "QWEN/Qwen3.8-27B"])
def test_qwen3_models_on_groq_are_switched(model):
    body = sent(cfg(model, llm_fallback_disable_thinking=True))
    assert body.get("reasoning_effort") == "none"


def test_setting_off_sends_neither():
    body = sent(cfg("qwen/qwen3.8-27b", llm_fallback_disable_thinking=False))
    assert not any(k in body for k in PARAMS)


def test_an_unset_setting_equals_off():
    body = sent(cfg("qwen/qwen3.8-27b"))
    assert not any(k in body for k in PARAMS)


def test_a_gemini_host_gets_neither_even_with_the_setting_on():
    body = sent(cfg("qwen/qwen3.8-27b", base=GEMINI, llm_fallback_disable_thinking=True))
    assert not any(k in body for k in PARAMS)


def test_groq_gpt_oss_gets_neither_even_with_the_setting_on():
    body = sent(cfg("openai/gpt-oss-120b", llm_fallback_disable_thinking=True))
    assert not any(k in body for k in PARAMS)


@pytest.mark.parametrize("model", ["qwen2.5-32b", "qwen/qwen2.5-32b", "qwen/qwen30-x",
                                   "qwen3.8-27b", "other/qwen/qwen3.8-27b"])
def test_lookalike_model_names_get_neither(model):
    body = sent(cfg(model, llm_fallback_disable_thinking=True))
    assert not any(k in body for k in PARAMS)


def test_no_base_url_means_no_parameters():
    config = Settings(_env_file=None, llm_fallback_provider="openai_compatible",
                      llm_fallback_model="qwen/qwen3.8-27b", llm_fallback_api_key="k",
                      llm_fallback_disable_thinking=True)
    assert not any(k in sent(config) for k in PARAMS)
