"""Schema-constrained output from the chat model, with one repair retry.

``extract(schema, messages)`` returns a validated ``schema`` instance or ``ParseFailed``.
Provider failures become ``ParseFailed`` categories so callers can fall back
(docs/rag/README.md §7) instead of handling SDK exceptions:

    rate_limited  429 / quota            timeout   the request timed out
    blocked       content filter, safety finish reason, refusal or an empty reply
    auth          401 / 403, or a 400 "API key not valid"
    unavailable   the project can't use the API (403 "free tier is not available")
    unconfigured  no model, or provider unusable
    invalid_output  still invalid after the repair retry
    error         anything else

Structured output is requested with ``method="json_schema"``. If the endpoint rejects it
(400 / 422, but not a key or project error), the call is repeated once with ``method="function_calling"``, and the method
that worked is remembered for the rest of the process.

A 400 whose provider code is ``json_validate_failed`` or ``tool_use_failed`` (Groq refusing the
model's own output) is different: the request format was fine, the generation was not. It is a
transient failure, so the two methods are alternated for up to ``MAX_ATTEMPTS`` requests while
``deadline`` (a ``time.monotonic()`` value) leaves at least ``MIN_SECONDS_TO_RETRY``. A method is
remembered only after a call that had no transient failure, so a bad moment never locks the
process into ``function_calling``.

Logged per call: provider, model, endpoint host, method, outcome, attempts, latency and
token counts. Never the prompt, the document text, the answer or the key.

Layer rule (Build Manual §3.1): never owns a transaction, decides eligibility or invents a
metric.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from pydantic import BaseModel

from app.ai.llm.provider import get_chat_model, model_info

logger = logging.getLogger(__name__)

FailureCategory = Literal[
    "unconfigured", "timeout", "rate_limited", "blocked", "auth", "unavailable",
    "invalid_output", "error",
    "not_routed",  # app/ai/routing.py chose no LLM for this data (nothing was sent)
]
StructuredMethod = Literal["json_schema", "function_calling"]

BLOCK_FINISH_REASONS = {"content_filter", "safety", "prohibited_content", "blocklist", "spii"}
TIMEOUT_ERROR_NAMES = {"APITimeoutError", "ReadTimeout", "ConnectTimeout", "TimeoutException",
                       "DeadlineExceeded", "Timeout"}
RATE_LIMIT_ERROR_NAMES = {"RateLimitError", "ResourceExhausted", "TooManyRequests"}
AUTH_ERROR_NAMES = {"AuthenticationError", "PermissionDeniedError"}
SCHEMA_REJECTED_ERROR_NAMES = {"BadRequestError", "UnprocessableEntityError"}
# Groq's 400 codes for "the model produced output the schema / tool call does not accept".
TRANSIENT_GENERATION_CODES = frozenset({"json_validate_failed", "tool_use_failed"})
MAX_ATTEMPTS = 3  # model requests for one call when generations keep failing
MIN_SECONDS_TO_RETRY = 1.5  # the least deadline left for one more request
# Gemini answers a bad key with 400 (not 401) and a project without API access with 403.
INVALID_KEY_MARKERS = ("api key not valid", "valid api key", "api_key_invalid")
UNAVAILABLE_MARKERS = ("free tier is not available",)
# F6.1: the connection dropped or couldn't be made (a reset, "server disconnected", DNS):
# the provider is unreachable, so "unavailable" rather than a generic "error". Timeouts are
# checked first (openai's APITimeoutError subclasses APIConnectionError).
# F6.2: transient server errors (the provider answered 500 / 502 / 503 / 504, "UNAVAILABLE",
# "overloaded") are "unavailable" too, and flagged on CallStats.server_error so an
# interactive caller may retry once (app/services/knowledge_answer.py).
SERVER_ERROR_STATUSES = {500, 502, 503, 504}
SERVER_ERROR_NAMES = {"InternalServerError", "ServiceUnavailable", "BadGateway",
                      "GatewayTimeout"}
SERVER_ERROR_PROVIDER_STATUSES = {"UNAVAILABLE", "INTERNAL"}
CONNECTION_ERROR_NAMES = {"APIConnectionError", "ConnectError", "RemoteProtocolError",
                          "ReadError", "WriteError", "NetworkError", "ConnectionError",
                          "ConnectionResetError", "ConnectionAbortedError",
                          "ConnectionRefusedError", "BrokenPipeError"}

REPAIR_PROMPT = (
    "Your previous reply did not match the required JSON schema ({error}). "
    "Reply again with only a JSON object that matches the schema."
)

MESSAGES: dict[FailureCategory, str] = {
    "unconfigured": "The assistant isn't set up yet.",
    "timeout": "The assistant took too long to answer.",
    "rate_limited": "The assistant is busy right now. Try again in a minute.",
    "blocked": "The assistant couldn't answer this question.",
    "auth": "The assistant isn't available: its access key was refused.",
    "unavailable": "The assistant isn't available right now.",
    "invalid_output": "The assistant's answer couldn't be read.",
    "error": "The assistant is unavailable right now.",
}

# The structured-output method that worked, per (provider, model, endpoint host).
_working_method: dict[tuple[Any, ...], StructuredMethod] = {}


@dataclass(frozen=True)
class ParseFailed:
    """Why no validated object came back. ``message`` is safe to show to users."""

    category: FailureCategory
    message: str


@dataclass
class CallStats:
    provider: str | None
    model: str | None
    base_url_host: str | None = None
    method: StructuredMethod | None = None
    attempts: int = 0
    latency_ms: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    server_error: bool = False  # the last failure was a transient server error (F6.2)
    finish_reason: str | None = None
    model_version: str | None = None  # as reported by the endpoint, when it reports one
    retry_after_s: float | None = None  # a rate-limited call's Retry-After header (Task C)
    mode_used: StructuredMethod | None = None  # the method of the request that returned
    error_codes: list[str] = field(default_factory=list)  # provider codes of failed attempts


@dataclass
class Extraction:
    result: Any  # a schema instance or ParseFailed
    stats: CallStats


def _failed(category: FailureCategory) -> ParseFailed:
    return ParseFailed(category=category, message=MESSAGES[category])


def _status(exc: BaseException) -> int | None:
    code = getattr(exc, "status_code", None)
    if code is None:
        code = getattr(getattr(exc, "response", None), "status_code", None)
    if code is None and isinstance(getattr(exc, "code", None), int):
        code = exc.code
    return code if isinstance(code, int) else None


def _provider_error(exc: BaseException) -> dict[str, Any]:
    """The provider's error code and status from an SDK error body (Gemini's OpenAI-compatible
    endpoint sends {"error": {"code": 503, "status": "UNAVAILABLE", "message": ...}}, sometimes
    inside a list). The message itself is not returned."""
    body = getattr(exc, "body", None)
    if isinstance(body, list) and body:
        body = body[0]
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        body = body["error"]
    if not isinstance(body, dict):
        return {}
    message = str(body.get("message") or "").lower()
    return {"provider_code": body.get("code"), "provider_status": body.get("status")
            or body.get("type"), "overloaded": "overload" in message}


def is_server_error(exc: BaseException) -> bool:
    """A transient provider-side failure: HTTP 500 / 502 / 503 / 504, an SDK server-error
    class, provider status UNAVAILABLE / INTERNAL, or "overloaded"."""
    for current in _chain(exc):
        if _status(current) in SERVER_ERROR_STATUSES or \
                type(current).__name__ in SERVER_ERROR_NAMES:
            return True
        provider = _provider_error(current)
        if str(provider.get("provider_status") or "").upper() in \
                SERVER_ERROR_PROVIDER_STATUSES or provider.get("overloaded"):
            return True
        if "overloaded" in str(current).lower():
            return True
    return False


def describe_failure(exc: BaseException) -> dict[str, Any]:
    """What failed, for logs: exception classes (outermost first), HTTP status, the
    provider's error code / status. No message text, prompt or key."""
    chain = _chain(exc)
    info: dict[str, Any] = {"exceptions": [type(e).__name__ for e in chain[:3]],
                            "http_status": next((s for s in map(_status, chain) if s), None)}
    for e in chain:
        found = _provider_error(e)
        if found:
            info.update(found)
            break
    return info


def retry_after(exc: BaseException) -> float | None:
    """Seconds from a Retry-After header in the error's HTTP response (cause chain included),
    or None. Only the delay-seconds form; an HTTP date is ignored."""
    for current in _chain(exc):
        headers = getattr(getattr(current, "response", None), "headers", None)
        if headers is None:
            continue
        try:
            value = headers.get("retry-after") or headers.get("Retry-After")
        except AttributeError:
            continue
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            continue
        if seconds >= 0:
            return seconds
    return None


def _chain(exc: BaseException) -> list[BaseException]:
    seen: list[BaseException] = []
    current: BaseException | None = exc
    while current is not None and all(current is not e for e in seen):
        seen.append(current)
        current = current.__cause__ or current.__context__
    return seen


def classify_error(exc: BaseException) -> FailureCategory:
    """Map a provider exception (or anything in its cause chain) to a failure category."""
    for current in _chain(exc):
        name, status = type(current).__name__, _status(current)
        text = str(current).lower()
        if any(marker in text for marker in UNAVAILABLE_MARKERS):
            return "unavailable"
        if any(marker in text for marker in INVALID_KEY_MARKERS):
            return "auth"
        if isinstance(current, TimeoutError) or name in TIMEOUT_ERROR_NAMES or "timed out" in text:
            return "timeout"
        if name in CONNECTION_ERROR_NAMES or isinstance(current, ConnectionError):
            return "unavailable"
        if is_server_error(current):
            return "unavailable"
        if name in RATE_LIMIT_ERROR_NAMES or status == 429 or "resource_exhausted" in text:
            return "rate_limited"
        if name in AUTH_ERROR_NAMES or status in (401, 403):
            return "auth"
        if "content_filter" in text or "safety" in text:
            return "blocked"
    return "error"


def transient_generation_code(exc: BaseException) -> str | None:
    """The provider code (json_validate_failed / tool_use_failed) of a 400 that refused the
    model's own output, else None. The failed generation itself is never read."""
    for current in _chain(exc):
        if _status(current) == 400:
            code = _provider_error(current).get("provider_code")
            if code in TRANSIENT_GENERATION_CODES:
                return code
    return None


def _time_left(deadline: float | None) -> float:
    return float("inf") if deadline is None else deadline - time.monotonic()


def _schema_rejected(exc: BaseException) -> bool:
    if classify_error(exc) in ("auth", "unavailable"):
        return False  # a key or project problem, not the request format
    return any(
        type(e).__name__ in SCHEMA_REJECTED_ERROR_NAMES or _status(e) in (400, 422)
        for e in _chain(exc)
    )


def _blocked(raw: AIMessage | None) -> bool:
    if raw is None:
        return True  # no reply at all
    metadata = raw.response_metadata or {}
    if str(metadata.get("finish_reason") or "").lower() in BLOCK_FINISH_REASONS:
        return True
    if (raw.additional_kwargs or {}).get("refusal"):
        return True
    empty = not (raw.content or "").strip() if isinstance(raw.content, str) else not raw.content
    return empty and not raw.tool_calls


def _record(stats: CallStats, raw: AIMessage | None) -> None:
    if raw is None:
        return
    usage = raw.usage_metadata or {}
    stats.input_tokens += int(usage.get("input_tokens") or 0)
    stats.output_tokens += int(usage.get("output_tokens") or 0)
    metadata = raw.response_metadata or {}
    stats.finish_reason = metadata.get("finish_reason") or stats.finish_reason
    stats.model_version = metadata.get("model_name") or stats.model_version


def _invoke(model: Any, schema: type[BaseModel], method: StructuredMethod, messages: list) -> Any:
    runnable = model.with_structured_output(schema, method=method, include_raw=True)
    return runnable.invoke(messages)


def extract_with_stats[T: BaseModel](
    schema: type[T], messages: list[BaseMessage], *, model: Any = None,
    info: dict[str, str | None] | None = None, deadline: float | None = None,
) -> Extraction:
    """Like ``extract`` but also returns provider, model, method, attempts, latency, tokens.
    ``info`` names another provider's model (the chains' fallback, app/ai/llm/provider.py):
    stats and the structured-output method cache then belong to that model."""
    info = info or model_info()
    stats = CallStats(info["provider"], info["model"], info["base_url_host"])
    if model is None:
        model = get_chat_model()
    if model is None:
        _log(stats, "unconfigured")
        return Extraction(_failed("unconfigured"), stats)

    key = (info["provider"], info["model"], info["base_url_host"])
    method: StructuredMethod = _working_method.get(key, "json_schema")
    conversation = list(messages)
    started = time.perf_counter()
    result: Any = _failed("invalid_output")
    attempt = 0  # the first call plus one repair retry
    transient = 0  # requests whose generation the provider refused (json_validate_failed ...)
    while attempt < 2:
        attempt += 1
        stats.attempts, stats.method = attempt + transient, method
        try:
            output = _invoke(model, schema, method, conversation)
        except Exception as exc:  # SDKs raise many types; classify, never leak details
            code = transient_generation_code(exc)
            if code is not None:
                stats.error_codes.append(code)
                if stats.attempts < MAX_ATTEMPTS and _time_left(deadline) >= MIN_SECONDS_TO_RETRY:
                    logger.info("llm.structured generation refused (%s); retrying in the other "
                                "method", code)
                    method = "function_calling" if method == "json_schema" else "json_schema"
                    attempt -= 1  # not a repair retry
                    transient += 1
                    continue
            elif method == "json_schema" and not stats.error_codes and _schema_rejected(exc):
                logger.info("llm.structured json_schema rejected (%s); using function_calling",
                            type(exc).__name__)
                method = "function_calling"
                attempt -= 1  # a method switch isn't a repair retry
                continue
            result = _failed(classify_error(exc))
            stats.server_error = is_server_error(exc)
            if result.category == "rate_limited":
                stats.retry_after_s = retry_after(exc)
            logger.info("llm.structured call failed category=%s %s", result.category,
                        describe_failure(exc))
            break
        if not stats.error_codes:  # a call with a transient failure proves nothing about a method
            _working_method[key] = method
        stats.mode_used = method
        raw = output.get("raw")
        _record(stats, raw)
        parsed = output.get("parsed")
        if isinstance(parsed, schema):
            result = parsed
            break
        if _blocked(raw):
            result = _failed("blocked")
            break
        if attempt == 2:
            result = _failed("invalid_output")
            break
        error = output.get("parsing_error")
        reason = type(error).__name__ if error is not None else "no structured output"
        previous = raw.content if isinstance(raw, AIMessage) and isinstance(raw.content, str) else ""
        conversation = [
            *conversation,
            AIMessage(content=previous),
            HumanMessage(content=REPAIR_PROMPT.format(error=reason)),
        ]
    stats.latency_ms = round((time.perf_counter() - started) * 1000)
    _log(stats, "ok" if not isinstance(result, ParseFailed) else result.category)
    return Extraction(result, stats)


def _log(stats: CallStats, outcome: str) -> None:
    logger.info(
        "llm.extract provider=%s model=%s host=%s method=%s outcome=%s attempts=%d "
        "latency_ms=%d input_tokens=%d output_tokens=%d finish_reason=%s error_codes=%s",
        stats.provider, stats.model, stats.base_url_host, stats.method, outcome, stats.attempts,
        stats.latency_ms, stats.input_tokens, stats.output_tokens, stats.finish_reason,
        ",".join(stats.error_codes) or "-",
    )


def extract[T: BaseModel](
    schema: type[T], messages: list[BaseMessage], *, model: Any = None
) -> T | ParseFailed:
    """A validated ``schema`` instance, or ``ParseFailed`` with a category and a plain message."""
    return extract_with_stats(schema, messages, model=model).result
