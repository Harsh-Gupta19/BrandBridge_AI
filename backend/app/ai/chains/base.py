"""Run one chain: build the chat model for chains, call ``extract_with_stats`` and return either a
validated output or the failure category, with the call's stats for logging.

Every chain's caller has a plain-code fallback, so a missing key, a timeout, a block or invalid
output never reaches the user as an error (docs/ai/langchain-chains.md).

Layer rule (Build Manual §3.1): never owns a transaction, decides eligibility or invents a metric.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from langchain_core.messages import BaseMessage
from pydantic import BaseModel

from app.ai.llm.provider import get_chat_model, model_info
from app.ai.llm.structured import CallStats, FailureCategory, ParseFailed, extract_with_stats
from app.core.config import Settings, settings

# Pass ``model=DEFAULT_MODEL`` (the default) to build the configured model; ``None`` means "no
# model" (the chain is reported as unconfigured); anything else is used as the model (tests).
DEFAULT_MODEL: Any = object()


@dataclass
class ChainRun[T: BaseModel]:
    output: T | None
    failure: FailureCategory | None
    stats: CallStats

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


def run_chain[T: BaseModel](schema: type[T], messages: list[BaseMessage], *,
                            model: Any = DEFAULT_MODEL) -> ChainRun[T]:
    if model is DEFAULT_MODEL:
        model = chain_model()
    if model is None:
        info = model_info()
        return ChainRun(None, "unconfigured", CallStats(info["provider"], info["model"],
                                                        info["base_url_host"]))
    extraction = extract_with_stats(schema, messages, model=model)
    if isinstance(extraction.result, ParseFailed):
        return ChainRun(None, extraction.result.category, extraction.stats)
    return ChainRun(extraction.result, None, extraction.stats)
