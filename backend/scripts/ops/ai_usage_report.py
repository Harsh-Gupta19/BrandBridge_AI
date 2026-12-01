"""Task C: read-only AI usage report from ai_execution_logs.

    cd backend
    python -m scripts.ops.ai_usage_report            # last 7 days
    python -m scripts.ops.ai_usage_report --days 2

Per day and model: answers, model calls, tokens and templates, against the free-tier limits
(Groq 200k tokens and 1k requests per model per day; Gemini ~500 requests per day); per feature
(workflow); and the projected load on the first Groq model once the chains go Groq-first (RAG
unchanged). Every transaction is READ ONLY. Uses DATABASE_URL (never printed).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import app.models  # noqa: F401  (registers every mapper)
from scripts.content_intelligence import connection_session
from scripts.discovery import database_target


@dataclass
class Deps:
    session: Callable[..., Any] = connection_session
    out: Callable[[str], None] = print
    target: Callable[[], tuple] = database_target
    now: Callable[[], datetime] = lambda: datetime.now(UTC)


def run(days: int, deps: Deps) -> int:
    from sqlalchemy import text

    from app.core.config import get_settings
    from app.repositories.ai_log_repo import AILogRepository
    from app.services import ai_usage

    host, port, path = deps.target()
    deps.out(f"target: {host}:{port}{path} (read only)")
    since = deps.now() - timedelta(days=days)
    with deps.session() as session:
        if session.bind.dialect.name == "postgresql":
            session.execute(text("SET TRANSACTION READ ONLY"))
        rows = AILogRepository(session).usage_by_day(since)
        session.rollback()
    report = ai_usage.build(rows)
    cfg = get_settings()
    gemini = [cfg.llm_model] if cfg.llm_model else []
    groq = [m for m in (cfg.llm_fallback_model, cfg.llm_fallback2_model) if m]
    deps.out(f"\nAI usage since {since:%Y-%m-%d %H:%M} UTC ({len(report.days)} day(s) with rows)")
    deps.out("\n-- per day and model --")
    for line in ai_usage.limit_lines(report, gemini_models=gemini, groq_models=groq):
        deps.out(line)
    deps.out("\n-- per feature (all days) --")
    for workflow, u in sorted(report.by_workflow.items()):
        deps.out(f"{workflow:<16} answers {u.calls:>5}  model calls {u.model_calls:>5}  "
                 f"tokens {u.tokens:>9,}  templates {u.templates:>4}")
    p = ai_usage.projection(report)
    deps.out("\n-- groq_first projection (chains only, onto the first Groq model) --")
    deps.out(f"per day: avg {p['avg_requests']} requests / {p['avg_tokens']:,} tokens; busiest "
             f"{p['max_requests']} requests / {p['max_tokens']:,} tokens = "
             f"{p['max_request_share']:.0%} of 1k requests, {p['max_token_share']:.0%} of 200k "
             "tokens")
    return 0


def main(argv: list[str] | None = None, deps: Deps | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m scripts.ops.ai_usage_report",
                                description=__doc__.split("\n\n")[0])
    p.add_argument("--days", type=int, default=7)
    args = p.parse_args(argv)
    return run(max(1, args.days), deps or Deps())


if __name__ == "__main__":
    sys.exit(main())
