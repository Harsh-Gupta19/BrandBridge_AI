"""Run one chain: build the chat model for chains, call ``extract_with_stats`` and return either a
validated output or the failure category, with the call's stats for logging.

If the first provider (LLM_*, e.g. Gemini) fails for a reason another provider can help with
(unavailable or overloaded, rate-limited, timed out, refused key, unusable output, any other
error, or not configured), the same messages go to the fallback provider (LLM_FALLBACK_*, e.g.
Groq) once. A content block is not retried elsewhere. ``ChainRun.fell_back_from`` says why the
fallback answered; ``stats`` then describe the fallback call.

Every chain's caller still has a plain-code fallback, so when both providers fail, nothing
reaches the user as an error (docs/ai/langchain-chains.md).

Which providers a call may use depends on its data (``run_routed``, app/ai/routing.py): only
all-synthetic data takes the path above; real or gold data goes to LLM_FALLBACK_* alone (Groq,
Zero Data Retention confirmed) or to no model at all.

Task C (30 Nov 2026), AI_PROVIDER_ORDER=groq_first (the default): ``run_routed`` tries the
providers in order instead (``run_ordered``): real data -> Groq (LLM_FALLBACK_*) -> second Groq
(LLM_FALLBACK2_*) -> template, never Gemini; synthetic data -> Groq -> second Groq -> Gemini
(LLM_*) -> template. Every attempt has no SDK retries (the next provider is the retry), its own
AI_CHAIN_TIMEOUT_SECONDS and the rest of AI_CHAIN_TOTAL_BUDGET_SECONDS; a 429 cools that model
down (Retry-After) and each Groq model stays under AI_GROQ_TOKENS_PER_MINUTE (app/ai/llm/
rate_guard.py). ``ChainRun.slot`` names the provider that answered and ``ChainRun.trail`` each
attempt's outcome (logged, no text). AI_PROVIDER_ORDER=gemini_first keeps the order above.

Layer rule (Build Manual §3.1): never owns a transaction, decides eligibility or invents a metric.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import BaseMessage
from pydantic import BaseModel

from app.ai.llm.provider import (
    fallback2_info,
    fallback_configured,
    fallback_info,
    get_chat_model,
    get_fallback2_chat_model,
    get_fallback_chat_model,
    model_info,
)
from app.ai.llm.rate_guard import GUARD, RateGuard, estimate_tokens
from app.ai.llm.structured import CallStats, FailureCategory, ParseFailed, extract_with_stats
from app.ai.routing import Route
from app.core.config import Settings, settings
from app.observability import steps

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
    slot: str | None = None  # groq_first: the provider slot that answered (SLOTS)
    trail: list[tuple[str, str]] = field(default_factory=list)  # (slot, outcome) per attempt

    @property
    def ok(self) -> bool:
        return self.output is not None


def chain_settings(config: Settings | None = None, prompt: str | None = None, *,
                   timeout: float | None = None, retries: int | None = None) -> Settings:
    """The LLM settings with the chains' own timeout, retries and token budget. ``prompt``: the
    prompt's own token cap when AI_MAX_TOKENS_BY_PROMPT sets one (O5); ``timeout`` /
    ``retries`` override the chain values for one groq_first attempt."""
    config = config or settings
    return config.model_copy(update={
        "llm_timeout_seconds": config.ai_chain_timeout_seconds if timeout is None else timeout,
        "llm_max_retries": config.ai_chain_max_retries if retries is None else retries,
        "llm_max_tokens": config.max_tokens_for(prompt, config.ai_chain_max_tokens),
    })


def chain_model(prompt: str | None = None, **overrides: Any) -> Any:
    return get_chat_model(chain_settings(prompt=prompt, **overrides))

def chain_fallback_model(prompt: str | None = None, **overrides: Any) -> Any:
    return get_fallback_chat_model(chain_settings(prompt=prompt, **overrides))



def chain_fallback2_model(prompt: str | None = None, **overrides: Any) -> Any:
    return get_fallback2_chat_model(chain_settings(prompt=prompt, **overrides))


def warm_up() -> None:
    """O1 (AI_CLIENT_CACHE): build the chains' primary and fallback clients once, in a
    background thread at startup, so the first chain call doesn't pay the 3 s of LangChain /
    OpenAI imports (HPC P7). Makes no model call; with the cache on, requests reuse them."""
    import logging

    started = time.perf_counter()
    for build in (chain_model, chain_fallback_model):
        try:
            build()
        except Exception as exc:  # the chains fall back to their templates
            logging.getLogger(__name__).warning("chain.warm_up %s failed: %s",
                                                build.__name__, type(exc).__name__)
    logging.getLogger(__name__).info("chain.warm_up done in %.1fs",
                                     time.perf_counter() - started)


def _stats(info: dict[str, str | None]) -> CallStats:
    return CallStats(info.get("provider"), info.get("model"), info.get("base_url_host"))


def _once(schema, messages, model, info, first_call: int = 1) -> ChainRun:
    if model is None:
        return ChainRun(None, "unconfigured", _stats(info))
    steps.count("providers_tried")
    extraction = extract_with_stats(schema, messages, model=model, info=info,
                                    step_prefix="chain", first_call=first_call)
    steps.count("attempts", extraction.stats.attempts)
    if isinstance(extraction.result, ParseFailed):
        return ChainRun(None, extraction.result.category, extraction.stats)
    return ChainRun(extraction.result, None, extraction.stats)


def not_routed() -> ChainRun:
    return ChainRun(None, "not_routed", CallStats(None, None))


def run_routed[T: BaseModel](schema: type[T], messages: list[BaseMessage],
                             route: Route | None, *, model: Any = DEFAULT_MODEL,
                             prompt: str | None = None) -> ChainRun[T]:
    """Run a chain on the provider ``route`` allows (app/ai/routing.py).

    - ``main`` (all synthetic): LLM_*, then LLM_FALLBACK_* once if it fails (``run_chain``).
    - ``fallback`` (real or gold data, ZDR confirmed): LLM_FALLBACK_* only. The main provider is
      never tried, not even when the fallback fails.
    - ``none``: no call.
    A production call without a route sends nothing; only a test that injects its own model may
    leave the route out. ``prompt``: the prompt version, for its max_tokens cap (O5)."""
    if route is None:
        return (not_routed() if model is DEFAULT_MODEL
                else run_chain(schema, messages, model=model, prompt=prompt))
    if not route.calls_llm:
        return not_routed()
    if model is DEFAULT_MODEL and settings.ai_provider_order == "groq_first":
        return run_ordered(schema, messages, slots_for(route, prompt))
    if route.name == "main":
        return run_chain(schema, messages, model=model, prompt=prompt)
    chosen = chain_fallback_model(prompt) if model is DEFAULT_MODEL else model
    return _once(schema, messages, chosen, fallback_info())


def run_chain[T: BaseModel](schema: type[T], messages: list[BaseMessage], *,
                            model: Any = DEFAULT_MODEL,
                            fallback: Any = DEFAULT_MODEL,
                            prompt: str | None = None) -> ChainRun[T]:
    """``prompt``: the prompt version, for its max_tokens cap (O5)."""
    config = settings
    budget = Budget(config.ai_chain_total_budget_seconds)
    lazy_fallback = config.ai_client_cache and fallback is DEFAULT_MODEL  # O1
    if fallback is DEFAULT_MODEL and not lazy_fallback:
        # built before the first call, even when it is never used (HPC P0 finding)
        with steps.step("chain.client_init", role="fallback"):
            fallback = chain_fallback_model(prompt) if model is DEFAULT_MODEL else None
    uses_default = model is DEFAULT_MODEL
    if uses_default:
        with steps.step("chain.client_init", role="primary"):
            model = chain_model(prompt)
    # O3: with a fallback to go to, the first provider may use half the budget at most
    if lazy_fallback:
        has_fallback = uses_default and fallback_configured(chain_settings(prompt=prompt))
    else:
        has_fallback = fallback is not None
    first = budget.run(_once, schema, messages, model, model_info(), _stats(model_info()),
                       share=FIRST_PROVIDER_SHARE if has_fallback else 1.0)
    if lazy_fallback:
        if first.ok or first.failure in NOT_RETRIED_ELSEWHERE or not uses_default:
            return first
        with steps.step("chain.client_init", role="fallback"):
            fallback = chain_fallback_model(prompt)
    if first.ok or fallback is None or first.failure in NOT_RETRIED_ELSEWHERE:
        return first
    if budget.spent():  # O3: no time left for the other provider
        return first
    second = budget.run(_once, schema, messages, fallback, fallback_info(),
                        _stats(fallback_info()), first_call=first.stats.calls + 1)
    second.fell_back_from = first.failure
    if not second.ok and first.failure != "unconfigured":
        second.failure = first.failure  # the user-facing reason stays the first provider's
    return second


# ---- Task C: groq_first ------------------------------------------------------------------------

SLOT_GROQ, SLOT_GROQ2, SLOT_GEMINI = "groq_primary", "groq_secondary", "gemini"
SLOTS = frozenset({SLOT_GROQ, SLOT_GROQ2, SLOT_GEMINI})
MIN_ATTEMPT_SECONDS = 1.0  # less left of the total budget: no further attempt


@dataclass(frozen=True)
class Slot:
    name: str
    build: Callable[..., Any]  # build(timeout=seconds) -> chat model, or None (not configured)
    info: Callable[[], dict[str, str | None]]
    guarded: bool  # the tokens-per-minute window applies (the Groq models)


def slots_for(route: Route, prompt: str | None = None) -> list[Slot]:
    """The providers a groq_first call tries, in order. Real data (route "fallback") never
    reaches Gemini. ``prompt``: the prompt version, for its max_tokens cap (O5)."""
    groq = Slot(SLOT_GROQ, lambda timeout: chain_fallback_model(prompt, timeout=timeout,
                                                                retries=0),
                fallback_info, True)
    groq2 = Slot(SLOT_GROQ2, lambda timeout: chain_fallback2_model(prompt, timeout=timeout,
                                                                   retries=0),
                 fallback2_info, True)
    if route.name != "main":
        return [groq, groq2]
    gemini = Slot(SLOT_GEMINI, lambda timeout: chain_model(prompt, timeout=timeout, retries=0),
                  model_info, False)
    return [groq, groq2, gemini]


def _guard_key(info: dict[str, str | None]) -> str:
    return f"{info.get('provider')}|{info.get('model')}|{info.get('base_url_host')}"


def run_ordered[T: BaseModel](schema: type[T], messages: list[BaseMessage], slots: list[Slot], *,
                              config: Settings | None = None, guard: RateGuard = GUARD,
                              clock: Callable[[], float] = time.monotonic) -> ChainRun[T]:
    """Try ``slots`` in order until one answers. A failure (rate limit, 5xx, timeout, refused
    key, unusable output, not configured) moves on at once; a content block stops. The
    user-facing failure is the first real provider failure, as in ``run_chain``."""
    config = config or settings
    started = clock()
    estimate = estimate_tokens(messages, config.ai_chain_max_tokens)
    trail: list[tuple[str, str]] = []
    failures: list[FailureCategory] = []
    last: ChainRun | None = None
    for slot in slots:
        remaining = config.ai_chain_total_budget_seconds - (clock() - started)
        if remaining < MIN_ATTEMPT_SECONDS:
            trail.append((slot.name, "time_budget"))
            failures.append("timeout")
            break
        info = slot.info()
        key = _guard_key(info)
        if guard.cooling(key):
            trail.append((slot.name, "cooldown"))
            failures.append("rate_limited")
            continue
        model = slot.build(timeout=min(config.ai_chain_timeout_seconds, remaining))
        if model is None:
            trail.append((slot.name, "unconfigured"))
            failures.append("unconfigured")
            continue
        if slot.guarded and not guard.reserve(key, estimate, config.ai_groq_tokens_per_minute):
            trail.append((slot.name, "token_budget"))
            failures.append("rate_limited")
            continue
        run = _once(schema, messages, model, info)
        if slot.guarded:
            guard.settle(key, estimate, run.stats.input_tokens + run.stats.output_tokens)
        trail.append((slot.name, "ok" if run.ok else str(run.failure)))
        if run.ok:
            run.slot, run.trail = slot.name, trail
            if failures:  # why an earlier provider did not answer (a real failure first)
                real = [f for f in failures if f != "unconfigured"]
                run.fell_back_from = real[0] if real else failures[0]
            return run
        if run.failure == "rate_limited":
            wait = run.stats.retry_after_s
            guard.cool(key, config.ai_provider_cooldown_seconds if wait is None else wait)
        failures.append(run.failure)
        last = run
        if run.failure in NOT_RETRIED_ELSEWHERE:
            break
    final = last or ChainRun(None, "unconfigured", CallStats(None, None))
    real = [f for f in failures if f != "unconfigured"]
    final.failure = real[0] if real else (final.failure or "unconfigured")
    final.fell_back_from = failures[0] if len(trail) > 1 and failures else None
    final.trail = trail
    return final


# ---- O3: one deadline for the whole chain run (AI_CHAIN_TOTAL_BUDGET_SECONDS) ---------------

# Provider calls under a budget run here, so the caller can stop waiting at the deadline; a call
# that overruns is abandoned (its thread finishes in the background, its result is ignored),
# like the RAG path's ``_llm_pool``.
_budget_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="chain-budget")


FIRST_PROVIDER_SHARE = 0.5


class Budget:
    """The time left for one chain run. ``seconds <= 0``: no deadline (calls run inline)."""

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self.deadline = time.monotonic() + seconds if seconds > 0 else None

    def remaining(self) -> float | None:
        return None if self.deadline is None else self.deadline - time.monotonic()

    def spent(self) -> bool:
        left = self.remaining()
        return left is not None and left <= 0

    def run(self, once, schema, messages, model, info, empty: CallStats, *,
            share: float = 1.0, **kwargs) -> ChainRun:
        """``once(schema, messages, model, info, **kwargs)`` within ``share`` of the time left;
        past it, a ``timeout`` run (with ``empty`` stats: the abandoned call's are unknown)."""
        left = self.remaining()
        if left is None:
            return once(schema, messages, model, info, **kwargs)
        if left <= 0 or model is None:
            return ChainRun(None, "timeout" if model is not None else "unconfigured", empty)
        future = _budget_pool.submit(steps.in_context(once), schema, messages, model, info,
                                     **kwargs)
        try:
            return future.result(timeout=left * share)
        except FutureTimeout:
            steps.annotate(budget_exceeded=True)
            empty.latency_ms = round(left * share * 1000)
            return ChainRun(None, "timeout", empty)
