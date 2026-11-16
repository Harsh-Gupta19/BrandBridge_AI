"""The LLM adapter (Build Manual F9 / track 5a): one interface, two cloud paths, no provider
configured means the callers use their deterministic fallbacks.

    get_provider()  -> AnthropicProvider | OpenAICompatibleProvider | None

Settings: LLM_PROVIDER (anthropic | openai_compatible), LLM_MODEL, LLM_API_KEY, LLM_BASE_URL
(Groq, OpenRouter, Ollama and any other OpenAI-style endpoint), LLM_TIMEOUT_SECONDS,
LLM_MAX_RETRIES, LLM_COST_PER_MTOK_IN / _OUT (rupees per million tokens, 0 for a free tier).

LangChain is imported lazily inside the providers: on some machines its transitive
dependencies cannot load, and nothing else in the backend must break because of it.

Layer rule: never owns a transaction, decides eligibility or invents a metric. The provider
returns text and usage; the service around it validates, logs and stores.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from app.core.config import settings

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """The provider was called and failed (timeout, auth, rate limit, bad response)."""

    def __init__(self, message: str, category: str = "provider_error") -> None:
        super().__init__(message)
        self.category = category


@dataclass(frozen=True)
class LLMResult:
    text: str
    provider: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int

    @property
    def estimated_cost(self) -> float:
        """Rupees, from the configured per-million-token prices (0 on a free tier)."""
        cost_in = (self.input_tokens or 0) / 1_000_000 * settings.llm_cost_per_mtok_in
        cost_out = (self.output_tokens or 0) / 1_000_000 * settings.llm_cost_per_mtok_out
        return round(cost_in + cost_out, 5)


class LLMProvider(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def model(self) -> str: ...

    def complete(self, system: str, user: str, *, max_tokens: int = 400) -> LLMResult: ...


def _usage(message: Any) -> tuple[int | None, int | None]:
    usage = getattr(message, "usage_metadata", None) or {}
    meta = getattr(message, "response_metadata", None) or {}
    raw = meta.get("usage") or meta.get("token_usage") or {}
    tokens_in = usage.get("input_tokens") or raw.get("input_tokens") or raw.get("prompt_tokens")
    tokens_out = (
        usage.get("output_tokens") or raw.get("output_tokens") or raw.get("completion_tokens")
    )
    return (int(tokens_in) if tokens_in else None, int(tokens_out) if tokens_out else None)


def _text(message: Any) -> str:
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    if isinstance(content, Sequence):
        return "".join(
            part.get("text", "") if isinstance(part, dict) else str(part) for part in content
        )
    return str(content)


class _ChatProvider:
    """Shared call path over a LangChain chat model."""

    name = "chat"

    def __init__(self, model_name: str) -> None:
        self._model_name = model_name
        self._chat: Any = None

    @property
    def model(self) -> str:
        return self._model_name

    def _build(self) -> Any:  # pragma: no cover - replaced in subclasses
        raise NotImplementedError

    def complete(self, system: str, user: str, *, max_tokens: int = 400) -> LLMResult:
        if self._chat is None:
            try:
                self._chat = self._build()
            except Exception as exc:  # noqa: BLE001 - import or config failure
                raise LLMError(f"LLM client could not start: {exc}", "client_unavailable") from exc
        from langchain_core.messages import HumanMessage, SystemMessage

        started = time.perf_counter()
        try:
            message = self._chat.invoke(
                [SystemMessage(content=system), HumanMessage(content=user)],
                max_tokens=max_tokens,
            )
        except Exception as exc:  # noqa: BLE001 - the category is what the log keeps
            category = "timeout" if "timeout" in str(exc).lower() else "provider_error"
            if "401" in str(exc) or "api key" in str(exc).lower() or "auth" in str(exc).lower():
                category = "auth"
            if "429" in str(exc) or "rate" in str(exc).lower():
                category = "rate_limit"
            raise LLMError(str(exc)[:200], category) from exc
        tokens_in, tokens_out = _usage(message)
        return LLMResult(
            text=_text(message).strip(),
            provider=self.name,
            model=self._model_name,
            input_tokens=tokens_in,
            output_tokens=tokens_out,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )


class AnthropicProvider(_ChatProvider):
    name = "anthropic"

    def _build(self) -> Any:
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model=self._model_name,
            api_key=settings.llm_api_key.get_secret_value() if settings.llm_api_key else None,
            timeout=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
            temperature=0.2,
        )


class OpenAICompatibleProvider(_ChatProvider):
    """Groq, OpenRouter, Ollama (http://localhost:11434/v1), or any OpenAI-style endpoint."""

    name = "openai_compatible"

    def _build(self) -> Any:
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=self._model_name,
            api_key=settings.llm_api_key.get_secret_value() if settings.llm_api_key else "none",
            base_url=settings.llm_base_url,
            timeout=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
            temperature=0.2,
        )


def get_provider() -> LLMProvider | None:
    """The configured provider, or None when there is nothing to call (no key for a cloud
    provider, no base URL for an OpenAI-compatible one). Callers then use their fallback."""
    kind = (settings.llm_provider or "").strip().lower()
    if kind == "anthropic":
        return AnthropicProvider(settings.llm_model) if settings.llm_api_key else None
    if kind in {"openai_compatible", "openai", "groq", "openrouter", "ollama"}:
        base = (settings.llm_base_url or "").strip()
        local = "localhost" in base or "127.0.0.1" in base  # Ollama needs no key
        if base and (settings.llm_api_key or local):
            return OpenAICompatibleProvider(settings.llm_model)
        return None
    return None
