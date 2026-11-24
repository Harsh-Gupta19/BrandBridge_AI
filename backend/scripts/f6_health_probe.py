"""Provider health probe before an F6 test run (docs/rag/README.md §17). Dev items only.

    python -m scripts.f6_health_probe --db rag-work [--calls 6]

Asks ``--calls`` answered-group questions of the F4 answer smoke set
(<BB_DATA>/rag_eval/answer_smoke_dev.jsonl; never the test split) through the interactive
answer service, with a fresh cache, through the F6 model-call budget. Healthy when every
answer came from the model (no fallback) and the slowest model call took < 3 s
(``verdict``). Exit code 0 when healthy, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

from scripts._db import DATABASES, use_database

MAX_MODEL_MS = 3000


def verdict(rows: list[dict[str, Any]], *, calls: int, max_model_ms: float = MAX_MODEL_MS
            ) -> tuple[bool, str]:
    """(healthy, reason): all ``calls`` answered by the model, the slowest < max_model_ms."""
    if len(rows) < calls:
        return False, f"only {len(rows)} of {calls} questions were asked"
    failed = [r for r in rows if r["fallback"] != "none" or not r["llm_calls"]]
    if failed:
        return False, f"{len(failed)} of {len(rows)} fell back " + str(
            sorted({r["error_category"] or r["fallback"] for r in failed}))
    slowest = max(r["llm_ms"] for r in rows)
    if slowest >= max_model_ms:
        return False, f"slowest model call {slowest:.0f} ms (limit {max_model_ms:.0f} ms)"
    return True, f"{len(rows)}/{calls} answered by the model; slowest {slowest:.0f} ms"


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="F6 provider health probe (dev items).")
    parser.add_argument("--db", required=True, choices=sorted(DATABASES))
    parser.add_argument("--calls", type=int, default=6)
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("app.ai.llm.structured").setLevel(logging.INFO)
    target = use_database(args.db)

    from uuid import UUID

    from app.ai.llm.provider import get_chat_model
    from app.ai.rag.scope import BrandScope
    from app.core.config import settings
    from app.database.session import SessionLocal
    from app.services.knowledge import default_encoder
    from app.services.knowledge_answer import KnowledgeAnswerService, TTLCache
    from scripts._llm_budget import LLMBudget
    from scripts.eval_guidelines import F6_LLM_LIMIT

    base = Path(settings.bb_data) / "rag_eval"
    items = [json.loads(x) for x in (base / "answer_smoke_dev.jsonl").read_text(
        encoding="utf-8").splitlines() if x.strip()]
    items = [i for i in items if i.get("group") == "answered" and i.get("role") != "CREATOR"
             and i.get("brand_profile_id")][: args.calls]
    budget = LLMBudget(base / "llm_calls_f6.json", limit=F6_LLM_LIMIT, per_minute=12)
    start = budget.used
    model = get_chat_model(settings.model_copy(update={
        "llm_timeout_seconds": settings.rag_llm_timeout_seconds,
        "llm_max_retries": settings.rag_llm_max_retries}), http_client=budget.http_client())
    encoder = default_encoder()
    if encoder is not None:
        encoder.query("warm up")
    db = SessionLocal()
    service = KnowledgeAnswerService(db, encoder, chat_model=model,
                                     cache=TTLCache(settings.rag_cache_ttl_seconds),
                                     before_llm_call=budget.before_call, interactive=True)
    print(f"database={target} probe items={len(items)} (F4 smoke dev set)")
    rows = []
    try:
        for item in items:
            t = time.perf_counter()
            result = service.answer(item["question"], BrandScope(UUID(item["brand_profile_id"])))
            rows.append({"fallback": result.fallback, "error_category": result.error_category,
                         "llm_calls": result.llm_attempts,
                         "llm_ms": result.latency_ms.get("llm", 0.0),
                         "wall_ms": round((time.perf_counter() - t) * 1000)})
            r = rows[-1]
            print(f"  {len(rows)}: fallback={r['fallback']} category={r['error_category']} "
                  f"model_ms={r['llm_ms']:.0f} requests={r['llm_calls']}")
    finally:
        db.close()
    healthy, reason = verdict(rows, calls=args.calls)
    print(f"{'HEALTHY' if healthy else 'NOT HEALTHY'}: {reason}; model requests "
          f"{budget.used - start}; F6 total {budget.used}/{budget.limit}")
    return 0 if healthy else 1


if __name__ == "__main__":
    sys.exit(main())
