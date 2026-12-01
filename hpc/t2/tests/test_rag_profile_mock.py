"""HPC Topic 2 P2: the RAG answer with a real ChatOpenAI client against the mock LLM.

Checks what the step profiler adds to the LLM call (TTFT, decode, TPOT, tokens, provider
timings, streamed only for json_schema) and that the answer is the same with profiling off.
"""

from __future__ import annotations

import json
import os
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr

from app.ai.llm import structured
from app.ai.llm.provider import get_chat_model
from app.ai.rag.retrieve import RetrievedChunk
from app.ai.rag.scope import BrandScope
from app.core.config import settings
from app.observability import steps
from app.services.knowledge_answer import KnowledgeAnswerService, TTLCache

DOC = UUID(int=7)
CHUNKS = [
    RetrievedChunk(UUID(int=1), DOC, "Care guide", "Washing", 2, 2,
                   "Wash the jacket at 30 degrees. Do not tumble dry.", 0.033, 1, 0.91, 1),
    RetrievedChunk(UUID(int=2), DOC, "Price list", None, 4, 4,
                   "The jacket costs ₹4,999 in India.", 0.031, 2, 0.88, 3),
]


class FakeRetriever:
    def search(self, question, scope, k=None, mode="hybrid"):
        return SimpleNamespace(chunks=list(CHUNKS), mode="hybrid")


class NoLogs:
    def add(self, row):
        pass


@pytest.fixture(autouse=True)
def mock_timing(monkeypatch, tmp_path):
    for key in [k for k in os.environ if k.startswith("MOCK_LLM_")]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("MOCK_LLM_TTFT_MS", "150")
    monkeypatch.setenv("MOCK_LLM_TOKEN_MS", "2")
    monkeypatch.setattr(settings, "rag_llm_enabled", True)
    monkeypatch.setattr(settings, "rag_llm_timeout_seconds", 10)
    monkeypatch.setattr(settings, "rag_answer_prompt", "v1")  # the prompt P1-P9 measured
    structured._working_method.clear()
    before = steps.enabled(), steps.trace_dir()
    steps.configure(trace_dir=tmp_path)
    yield
    steps.configure(enabled=before[0], trace_dir=before[1])
    structured._working_method.clear()


def answer_once(base_url: str, *, profiling: bool) -> tuple[dict, dict | None]:
    steps.configure(enabled=profiling)
    model = get_chat_model(settings.model_copy(update={
        "llm_provider": "openai_compatible", "llm_base_url": base_url, "llm_model": "mock-llm",
        "llm_api_key": SecretStr("mock-key"), "llm_timeout_seconds": 10,
        "llm_max_retries": 0}))
    db = SimpleNamespace(commit=lambda: None, rollback=lambda: None)
    service = KnowledgeAnswerService(db, encoder=None, chat_model=model,
                                     model_label="mock@low", cache=TTLCache(60),
                                     retriever=FakeRetriever())
    service._logs = NoLogs()
    with steps.trace("test.rag"):
        result = service.answer("How should I wash the jacket?", BrandScope(uuid4()))
    public = {"status": result.status, "answer": result.answer, "fallback": result.fallback,
              "citations": [c["chunk_id"] for c in result.citations],
              "tokens": (result.input_tokens, result.output_tokens)}
    if not profiling:
        return public, None
    path = steps.trace_file()
    record = json.loads(path.read_text().splitlines()[-1])
    return public, {s["name"]: s for s in record["steps"]}


def test_streamed_call_reports_ttft_decode_and_tokens(base_url):
    public, s = answer_once(base_url, profiling=True)
    assert public["status"] == "ANSWERED" and public["fallback"] == "none"
    attempt = s["llm.attempt[1]"]["attrs"]
    assert attempt["streamed"] is True and attempt["method"] == "json_schema"
    assert attempt["outcome"] == "ok"
    assert 140 <= attempt["ttft_ms"] <= 600, attempt
    assert attempt["decode_ms"] > 0 and attempt["tpot_ms"] > 0
    assert attempt["tokens_out"] > 50 and attempt["tokens_in"] > 50
    llm = s["rag.llm_call"]["attrs"]
    assert llm["ttft_ms"] == attempt["ttft_ms"] and llm["decode_ms"] == attempt["decode_ms"]
    # wall ≫ cpu: the request thread only waited for the model
    assert s["rag.llm_call"]["cpu_ms"] < s["rag.llm_call"]["wall_ms"] / 3


def test_profiling_does_not_change_the_answer(base_url):
    off, _ = answer_once(base_url, profiling=False)
    on, _ = answer_once(base_url, profiling=True)
    assert on == off


def test_function_calling_is_not_streamed(base_url):
    # the RAG service keys the method cache on model_info() (the app's configured model)
    from app.ai.llm.provider import model_info

    info = model_info()
    structured._working_method[(info["provider"], info["model"], info["base_url_host"])] = \
        "function_calling"
    public, s = answer_once(base_url, profiling=True)
    attempt = s["llm.attempt[1]"]["attrs"]
    assert attempt["method"] == "function_calling" and attempt["streamed"] is False
    assert "ttft_ms" not in attempt  # total time only
    assert public["status"] == "ANSWERED"
    # Groq-style server timings from the non-streamed usage
    assert attempt["provider_prompt_ms"] >= 140 and "provider_completion_ms" in attempt


def test_streaming_can_be_switched_off(base_url, monkeypatch):
    monkeypatch.setattr(settings, "hpc_llm_streaming", False)
    _, s = answer_once(base_url, profiling=True)
    assert s["llm.attempt[1]"]["attrs"]["streamed"] is False
