"""The one chat model the backend uses, built from the LLM_* settings.

Default route: Gemini through its OpenAI-compatible endpoint (``LLM_PROVIDER=
openai_compatible``, ``langchain-openai``). Any other ``LLM_PROVIDER`` value is passed to
LangChain's ``init_chat_model`` as is (e.g. ``ollama`` or ``groq`` later).

``get_chat_model()`` returns ``None`` when the provider, model or key is missing, or when
the provider can't be built, so callers fall back (docs/rag/README.md §7) and the app never
crashes on LLM configuration.

Layer rule (Build Manual §3.1): never owns a transaction, decides eligibility or invents a
metric. The API key is passed to the client here and is never logged or returned.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from app.core.config import Settings, settings

if TYPE_CHECKING:
    from langchain_core.language_models.chat_models import BaseChatModel

logger = logging.getLogger(__name__)

OPENAI_COMPATIBLE = "openai_compatible"


def is_configured(config: Settings | None = None) -> bool:
    config = config or settings
    return bool(
        (config.llm_provider or "").strip()
        and (config.llm_model or "").strip()
        and config.llm_api_key is not None
        and config.llm_api_key.get_secret_value().strip()
    )


def model_kwargs(config: Settings) -> dict[str, Any]:
    """``init_chat_model`` arguments, without the key (safe to log or assert on)."""
    common: dict[str, Any] = {
        "temperature": config.llm_temperature,
        "timeout": config.llm_timeout_seconds,
        "max_tokens": config.llm_max_tokens,
        "max_retries": config.llm_max_retries,
    }
    if config.llm_provider == OPENAI_COMPATIBLE:
        # reasoning_effort only: never together with a thinking_level / thinking_budget.
        kwargs: dict[str, Any] = {
            "model": config.llm_model,
            "model_provider": "openai",
            "base_url": config.llm_base_url,
            **common,
        }
        # "none" = send no reasoning_effort at all (models that reject the parameter, e.g. a
        # Groq Qwen model used by the project assistant).
        if config.llm_reasoning_effort != "none":
            kwargs["reasoning_effort"] = config.llm_reasoning_effort
        return kwargs
    return {"model": config.llm_model, "model_provider": config.llm_provider, **common}


def model_info(config: Settings | None = None) -> dict[str, str | None]:
    """Provider, model and endpoint host for logs. Never the key."""
    config = config or settings
    host = urlparse(config.llm_base_url).hostname if config.llm_base_url else None
    return {
        "provider": config.llm_provider,
        "model": config.llm_model,
        "base_url_host": host if config.llm_provider == OPENAI_COMPATIBLE else None,
    }


def get_chat_model(config: Settings | None = None, **extra: Any) -> BaseChatModel | None:
    """The configured chat model, or ``None`` (missing settings or an unusable provider).
    ``extra`` is passed to the client as is (e.g. an ``http_client`` with a request hook)."""
    config = config or settings
    if not is_configured(config):
        return None
    from langchain.chat_models import init_chat_model

    try:
        return init_chat_model(
            api_key=config.llm_api_key.get_secret_value(), **{**model_kwargs(config), **extra}
        )
    except (ValueError, ImportError) as exc:  # unsupported provider or missing package
        logger.warning(
            "llm.provider %s could not be used (%s); the LLM is off",
            config.llm_provider, type(exc).__name__,
        )
        return None


# ---- fallback provider (LLM_FALLBACK_*), used by the LangChain chains only -------------------

def fallback_configured(config: Settings | None = None) -> bool:
    config = config or settings
    return bool(config.llm_fallback_provider and config.llm_fallback_model
                and config.llm_fallback_api_key is not None
                and config.llm_fallback_api_key.get_secret_value().strip())


def fallback_info(config: Settings | None = None) -> dict[str, str | None]:
    """Provider, model and endpoint host of the fallback, for logs. Never the key."""
    config = config or settings
    base = config.llm_fallback_base_url
    host = urlparse(base).hostname if base else None
    return {"provider": config.llm_fallback_provider, "model": config.llm_fallback_model,
            "base_url_host": host if config.llm_fallback_provider == OPENAI_COMPATIBLE
            else None}


GROQ_HOST = "api.groq.com"
_QWEN3 = re.compile(r"^qwen/qwen3([.\-].*)?$", re.IGNORECASE)
GROQ_NO_THINKING = {"reasoning_effort": "none", "reasoning_format": "hidden"}


def disable_thinking_applies(config: Settings) -> bool:
    """LLM_FALLBACK_DISABLE_THINKING is on AND the client is Groq AND the model is a Qwen 3.x one
    (qwen/qwen3...). Groq documents reasoning_effort "none" and reasoning_format "hidden" for these;
    any other host or model could reject them, so it gets nothing extra."""
    base = config.llm_fallback_base_url
    host = (urlparse(base).hostname or "").lower() if base else ""
    return bool(config.llm_fallback_disable_thinking and host == GROQ_HOST
                and _QWEN3.match((config.llm_fallback_model or "").strip()))


def get_fallback_chat_model(config: Settings | None = None) -> BaseChatModel | None:
    """The fallback chat model with the same temperature, timeout, retries and token budget as
    ``config`` (no reasoning_effort: other providers reject it), or ``None``."""
    config = config or settings
    if not fallback_configured(config):
        return None
    from langchain.chat_models import init_chat_model

    common: dict[str, Any] = {
        "temperature": config.llm_temperature, "timeout": config.llm_timeout_seconds,
        "max_tokens": config.llm_max_tokens, "max_retries": config.llm_max_retries,
    }
    if config.llm_fallback_provider == OPENAI_COMPATIBLE:
        kwargs = {"model": config.llm_fallback_model, "model_provider": "openai",
                  "base_url": config.llm_fallback_base_url, **common}
        if disable_thinking_applies(config):
            kwargs["extra_body"] = dict(GROQ_NO_THINKING)
    else:
        kwargs = {"model": config.llm_fallback_model,
                  "model_provider": config.llm_fallback_provider, **common}
    try:
        return init_chat_model(api_key=config.llm_fallback_api_key.get_secret_value(), **kwargs)
    except (ValueError, ImportError) as exc:
        logger.warning("llm.provider fallback %s could not be used (%s)",
                       config.llm_fallback_provider, type(exc).__name__)
        return None


# ---- second fallback (LLM_FALLBACK2_*), chains only, AI_PROVIDER_ORDER=groq_first (Task C) ----

def fallback2_configured(config: Settings | None = None) -> bool:
    config = config or settings
    return bool(config.llm_fallback2_provider and config.llm_fallback2_model
                and config.llm_fallback2_api_key is not None
                and config.llm_fallback2_api_key.get_secret_value().strip())


def fallback2_info(config: Settings | None = None) -> dict[str, str | None]:
    """Provider, model and endpoint host of the second fallback, for logs. Never the key."""
    config = config or settings
    base = config.llm_fallback2_base_url
    host = urlparse(base).hostname if base else None
    return {"provider": config.llm_fallback2_provider, "model": config.llm_fallback2_model,
            "base_url_host": host if config.llm_fallback2_provider == OPENAI_COMPATIBLE
            else None}


def get_fallback2_chat_model(config: Settings | None = None) -> BaseChatModel | None:
    """The second fallback chat model (same temperature, timeout, retries and token budget as
    ``config``; no reasoning_effort), or ``None``."""
    config = config or settings
    if not fallback2_configured(config):
        return None
    from langchain.chat_models import init_chat_model

    common: dict[str, Any] = {
        "temperature": config.llm_temperature, "timeout": config.llm_timeout_seconds,
        "max_tokens": config.llm_max_tokens, "max_retries": config.llm_max_retries,
    }
    if config.llm_fallback2_provider == OPENAI_COMPATIBLE:
        kwargs = {"model": config.llm_fallback2_model, "model_provider": "openai",
                  "base_url": config.llm_fallback2_base_url, **common}
    else:
        kwargs = {"model": config.llm_fallback2_model,
                  "model_provider": config.llm_fallback2_provider, **common}
    try:
        return init_chat_model(api_key=config.llm_fallback2_api_key.get_secret_value(), **kwargs)
    except (ValueError, ImportError) as exc:
        logger.warning("llm.provider fallback2 %s could not be used (%s)",
                       config.llm_fallback2_provider, type(exc).__name__)
        return None
