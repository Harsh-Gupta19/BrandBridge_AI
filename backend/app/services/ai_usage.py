"""Task C usage report: calls and tokens per day per provider / model / feature from
ai_execution_logs, against the free-tier limits, and the Groq load once the chains go Groq-first.

Limits (30 Nov 2026, free tiers): Groq 200,000 tokens/day and 1,000 requests/day per model;
Gemini ~500 requests/day. Pure: rows in (AILogRepository.usage_by_day), numbers out.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date

GROQ_TOKENS_PER_DAY = 200_000
GROQ_REQUESTS_PER_DAY = 1_000
GEMINI_REQUESTS_PER_DAY = 500
RAG_WORKFLOWS = frozenset({"RAG_ASK"})  # Manjusha's track: its provider order is not changed


@dataclass
class Usage:
    calls: int = 0  # rows (answers), with or without a model call
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    templates: int = 0  # answered by the plain-code template (status FALLBACK)

    @property
    def tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def add(self, other: Usage) -> None:
        self.calls += other.calls
        self.model_calls += other.model_calls
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.templates += other.templates


@dataclass
class Report:
    days: list[date] = field(default_factory=list)
    by_day_model: dict[tuple[date, str], Usage] = field(default_factory=dict)
    by_workflow: dict[str, Usage] = field(default_factory=dict)
    chains_per_day: dict[date, Usage] = field(default_factory=dict)


def provider_of(model: str | None, *, gemini_models: Iterable[str] = (),
                groq_models: Iterable[str] = ()) -> str:
    """"gemini", "groq" or "none" (no model called)."""
    if not model:
        return "none"
    if model in set(gemini_models):
        return "gemini"
    if model in set(groq_models):
        return "groq"
    return "gemini" if "gemini" in model.lower() else "groq"


def build(rows: Sequence[tuple]) -> Report:
    report = Report()
    days: set[date] = set()
    for day, workflow, model, calls, model_calls, tin, tout, templates in rows:
        day = day if isinstance(day, date) else date.fromisoformat(str(day)[:10])
        days.add(day)
        usage = Usage(int(calls), int(model_calls), int(tin or 0), int(tout or 0),
                      int(templates or 0))
        report.by_day_model.setdefault((day, model or "(none)"), Usage()).add(usage)
        report.by_workflow.setdefault(workflow, Usage()).add(usage)
        if workflow not in RAG_WORKFLOWS:
            report.chains_per_day.setdefault(day, Usage()).add(usage)
    report.days = sorted(days)
    return report


def limit_lines(report: Report, *, gemini_models: Iterable[str] = (),
                groq_models: Iterable[str] = ()) -> list[str]:
    """Per day and model: requests and tokens against that provider's daily limits."""
    lines = []
    for (day, model), usage in sorted(report.by_day_model.items()):
        kind = provider_of(None if model == "(none)" else model, gemini_models=gemini_models,
                           groq_models=groq_models)
        if kind == "groq":
            share = (f"{usage.tokens / GROQ_TOKENS_PER_DAY:.0%} of 200k tokens, "
                     f"{usage.model_calls / GROQ_REQUESTS_PER_DAY:.0%} of 1k requests")
        elif kind == "gemini":
            share = f"{usage.model_calls / GEMINI_REQUESTS_PER_DAY:.0%} of ~500 requests"
        else:
            share = "no model called"
        lines.append(f"{day}  {model:<28} {kind:<6} calls {usage.calls:>5}  model calls "
                     f"{usage.model_calls:>5}  tokens {usage.tokens:>8,}  templates "
                     f"{usage.templates:>4}  | {share}")
    return lines


def projection(report: Report) -> dict[str, float]:
    """Groq-first load: every chain answer that called a model goes to the first Groq model
    (RAG unchanged). Average and busiest day, against one model's limits."""
    per_day = list(report.chains_per_day.values())
    if not per_day:
        return {"avg_requests": 0, "avg_tokens": 0, "max_requests": 0, "max_tokens": 0,
                "max_token_share": 0.0, "max_request_share": 0.0}
    avg_r = sum(u.model_calls for u in per_day) / len(per_day)
    avg_t = sum(u.tokens for u in per_day) / len(per_day)
    max_r = max(u.model_calls for u in per_day)
    max_t = max(u.tokens for u in per_day)
    return {"avg_requests": round(avg_r, 1), "avg_tokens": round(avg_t),
            "max_requests": max_r, "max_tokens": max_t,
            "max_token_share": round(max_t / GROQ_TOKENS_PER_DAY, 3),
            "max_request_share": round(max_r / GROQ_REQUESTS_PER_DAY, 3)}
