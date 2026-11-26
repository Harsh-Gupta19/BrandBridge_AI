"""Run one chain: build the chat model for chains, call ``extract_with_stats`` and return either a
validated output or the failure category, with the call's stats for logging.

If the first provider (LLM_*, e.g. Gemini) fails for a reason another provider can help with
(unavailable or overloaded, rate-limited, timed out, refused key, unusable output, any other
error, or not configured), the same messages go to the fallback provider (LLM_FALLBACK_*, e.g.
Groq) once. A content block is not retried elsewhere. ``ChainRun.fell_back_from`` says why the
fallback answered; ``stats`` then describe the fallback call.

Every chain's caller still has a plain-code fallback, so when both providers fail, nothing
reaches the user as an error (docs/ai/langchain-chains.md).

Layer rule (Build Manual §3.1): never owns a transaction, decides eligibility or invents a metric.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from langchain_core.messages import BaseMessage
from pydantic import BaseModel

from app.ai.llm.provider import fallback_info, get_chat_model, get_fallback_chat_model, model_info
from app.ai.llm.structured import CallStats, FailureCategory, ParseFailed, extract_with_stats
from app.core.config import Settings, settings

# Pass ``model=DEFAULT_MODEL`` (the default) to build the configured model; ``None`` means "no
# model" (the chain is reported as unconfigured); anything else is used as the model (tests).
# ``fallback`` works the same way, except that its default is "none" whenever ``model`` is given,
# so a test with a fake model never reaches a real provider.
DEFAULT_MODEL: Any = object()
NOT_RETRIED_ELSEWHERE = frozenset({"blocked"})


@dataclass
class ChainRun[T: BaseModel]:
    output: T | None
    failure: FailureCategory | None
    stats: CallStats
    fell_back_from: FailureCategory | None = None  # the first provider's failure, if any

    @property
    def ok(self) -> bool:
        return self.output is not None


def chain_settings(config: Settings | None = None) -> Settings:
    """The LLM settings with the chains' own timeout, retries and token budget."""
    config = config or settings
    return config.model_copy(update={
        "llm_timeout_seconds": config.ai_chain_timeout_seconds,
        "llm_max_retries": config.ai_chain_max_retries,
        "llm_max_tokens": config.ai_chain_max_tokens,
    })


def chain_model() -> Any:
    return get_chat_model(chain_settings())


def chain_fallback_model() -> Any:
    return get_fallback_chat_model(chain_settings())


def _stats(info: dict[str, str | None]) -> CallStats:
    return CallStats(info["provider"], info["model"], info["base_url_host"])


def _once(schema, messages, model, info) -> ChainRun:
    if model is None:
        return ChainRun(None, "unconfigured", _stats(info))
    extraction = extract_with_stats(schema, messages, model=model, info=info)
    if isinstance(extraction.result, ParseFailed):
        return ChainRun(None, extraction.result.category, extraction.stats)
    return ChainRun(extraction.result, None, extraction.stats)


def run_chain[T: BaseModel](schema: type[T], messages: list[BaseMessage], *,
                            model: Any = DEFAULT_MODEL,
                            fallback: Any = DEFAULT_MODEL) -> ChainRun[T]:
    if fallback is DEFAULT_MODEL:
        fallback = chain_fallback_model() if model is DEFAULT_MODEL else None
    if model is DEFAULT_MODEL:
        model = chain_model()
    first = _once(schema, messages, model, model_info())
    if first.ok or fallback is None or first.failure in NOT_RETRIED_ELSEWHERE:
        return first
    second = _once(schema, messages, fallback, fallback_info())
    second.fell_back_from = first.failure
    if not second.ok and first.failure != "unconfigured":
        second.failure = first.failure  # the user-facing reason stays the first provider's
    return second
