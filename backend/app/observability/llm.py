"""LLM call timing for the step profiler (HPC Topic 2, P2): TTFT, decode time, tokens.

Used by ``app.ai.llm.structured`` only while ``HPC_STEP_PROFILING=1``; with profiling off none of
this runs.

- **TTFT and decode** need a streamed reply: ``ttft_ms`` = start of the call → first content (or
  tool-call) chunk, ``decode_ms`` = first chunk → end. ``streaming_variant`` returns a streaming
  copy of the chat model (same HTTP client) when that is safe: only ``ChatOpenAI`` (the
  OpenAI-compatible route: Gemini, Groq, vLLM, the mock) and only for ``method="json_schema"``.
  For json_schema, streamed and non-streamed calls give identical results, broken JSON included;
  for function_calling they differ on broken arguments (P2 experiment, 27 Nov), so those calls
  stay non-streamed and get total time only. ``HPC_LLM_STREAMING=false`` turns streaming off.
- **Tokens** come from ``usage_metadata``; Groq-style server timings (``queue_time``,
  ``prompt_time``, ``completion_time``, seconds) are copied from the raw usage when present.
"""

from __future__ import annotations

import time
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler

from app.core.config import settings


class LLMTiming(BaseCallbackHandler):
    """Callback that notes when a chat-model call starts, streams its first chunk and ends."""

    def __init__(self) -> None:
        self.started: float | None = None
        self.first: float | None = None
        self.ended: float | None = None
        self.chunks = 0

    def on_chat_model_start(self, *args: Any, **kwargs: Any) -> None:
        self.started = time.perf_counter()

    def on_llm_new_token(self, token: str, *, chunk: Any = None, **kwargs: Any) -> None:
        self.chunks += 1
        if self.first is None:
            message = getattr(chunk, "message", None)
            if token or getattr(message, "tool_call_chunks", None):
                self.first = time.perf_counter()

    def on_llm_end(self, *args: Any, **kwargs: Any) -> None:
        self.ended = time.perf_counter()

    def on_llm_error(self, *args: Any, **kwargs: Any) -> None:
        self.ended = time.perf_counter()

    def attrs(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.started is not None and self.first is not None:
            out["ttft_ms"] = round((self.first - self.started) * 1000, 1)
            if self.ended is not None:
                out["decode_ms"] = round((self.ended - self.first) * 1000, 1)
            out["chunks"] = self.chunks
        return out


def streaming_variant(model: Any, method: str) -> Any:
    """A streaming copy of ``model`` when streaming is safe for this call, else ``model``."""
    if method != "json_schema" or not settings.hpc_llm_streaming:
        return model
    try:
        from langchain_openai import ChatOpenAI
    except ImportError:  # pragma: no cover - langchain-openai is a dependency
        return model
    if not isinstance(model, ChatOpenAI) or getattr(model, "streaming", False):
        return model
    return model.model_copy(update={"streaming": True, "stream_usage": True})


def usage_attrs(raw: Any) -> dict[str, Any]:
    """Tokens of one reply, plus the provider's own timings when it reports them (Groq)."""
    if raw is None:
        return {}
    out: dict[str, Any] = {}
    usage = getattr(raw, "usage_metadata", None) or {}
    if usage:
        out["tokens_in"] = int(usage.get("input_tokens") or 0)
        out["tokens_out"] = int(usage.get("output_tokens") or 0)
    metadata = getattr(raw, "response_metadata", None) or {}
    token_usage = metadata.get("token_usage") or {}
    for source, name in (("queue_time", "provider_queue_ms"), ("prompt_time", "provider_prompt_ms"),
                         ("completion_time", "provider_completion_ms")):
        value = token_usage.get(source)
        if isinstance(value, int | float):
            out[name] = round(value * 1000, 1)
    if metadata.get("finish_reason"):
        out["finish_reason"] = metadata["finish_reason"]
    return out


def tpot_ms(attrs: dict[str, Any]) -> float | None:
    """Time per output token: decode ÷ (tokens − 1), when both are known."""
    decode, tokens = attrs.get("decode_ms"), attrs.get("tokens_out")
    if decode is None or not tokens or tokens < 2:
        return None
    return round(decode / (tokens - 1), 2)
