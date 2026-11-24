"""Ask a question as a brand or a creator: route → retrieve → answer (RAG F4).

    python -m scripts.rag_ask --db rag-work --brand <brand_profile_id> "How do I use it?"
    python -m scripts.rag_ask --db rag-work --creator <creator_id> --product <id> "Price?"
    python -m scripts.rag_ask --db rag-work --brand <id> "Price?" --no-llm   # search_only

Prints route, status, answer, citations, fallback and timings. Model calls go through the
shared budget (≤ 12 a minute, counted in <BB_DATA>/rag_eval/llm_calls.json) and the file
answer cache. A local database only; never Supabase.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from uuid import UUID

from scripts._db import DATABASES, use_database
from scripts._llm_budget import FileAnswerCache, LLMBudget


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Ask a question about your documents.")
    parser.add_argument("--db", required=True, choices=sorted(DATABASES))
    who = parser.add_mutually_exclusive_group(required=True)
    who.add_argument("--brand", type=UUID)
    who.add_argument("--creator", type=UUID)
    parser.add_argument("--product", type=UUID)
    parser.add_argument("--campaign", type=UUID)
    parser.add_argument("--no-llm", action="store_true", help="search_only: no model call")
    parser.add_argument("question")
    args = parser.parse_args()
    target = use_database(args.db)

    from app.ai.llm.provider import get_chat_model
    from app.ai.rag.scope import BrandScope, CreatorScope
    from app.core.config import settings
    from app.database.session import SessionLocal
    from app.services.knowledge import default_encoder
    from app.services.knowledge_answer import KnowledgeAnswerService

    if args.no_llm:
        settings.rag_llm_enabled = False
    out = Path(settings.bb_data) / "rag_eval"
    budget = LLMBudget(out / "llm_calls.json", initial=2)
    scope = BrandScope(args.brand) if args.brand else CreatorScope(args.creator)
    db = SessionLocal()
    try:
        service = KnowledgeAnswerService(
            db, default_encoder(), chat_model=get_chat_model(http_client=budget.http_client()),
            cache=FileAnswerCache(out / "answer_cache.json"), before_llm_call=budget.before_call, interactive=False)
        result = service.answer(args.question, scope, args.product, args.campaign)
    finally:
        db.close()
    print(f"database={target} scope={type(scope).__name__}")
    print(f"route={result.route or 'DOCUMENT/none'} status={result.status} "
          f"fallback={result.fallback} language={result.language} cache_hit={result.cache_hit}")
    if result.violations or result.error_category:
        print(f"violations={result.violations} error_category={result.error_category}")
    print(f"\n{result.answer}\n")
    for i, c in enumerate(result.citations, start=1):
        pages = f"p{c['page_from']}" + (f"-{c['page_to']}" if c["page_to"] != c["page_from"]
                                        else "")
        print(f"  [{i}] {c['title']} — {c['section_title'] or '(no section)'} {pages}")
    print(f"\ntimings ms {result.latency_ms}  model={result.model} "
          f"llm calls={result.llm_attempts} (budget {budget.used}/{budget.limit})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
