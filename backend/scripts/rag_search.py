"""Search RAG chunks as a brand or a creator (hybrid retrieval, no LLM).

    python -m scripts.rag_search --db rag-work --brand <brand_profile_id> "How do I use it?"
    python -m scripts.rag_search --db rag-work --creator <creator_id> "Which hashtag?" --mode vector
    python -m scripts.rag_search --db rag-work --global "warranty"   # every READY document

Prints the ranked chunks: title, section, pages, fused/vector/keyword scores and a
200-character preview. A local database only; never Supabase.
"""

from __future__ import annotations

import argparse
import sys
from uuid import UUID

from scripts._db import DATABASES, use_database


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Search RAG chunks.")
    parser.add_argument("--db", required=True, choices=sorted(DATABASES))
    who = parser.add_mutually_exclusive_group(required=True)
    who.add_argument("--brand", type=UUID, help="brand_profile_id (brand scope)")
    who.add_argument("--creator", type=UUID, help="creator_profiles.id (creator scope)")
    who.add_argument("--global", dest="everything", action="store_true",
                     help="every READY document (evaluation only)")
    parser.add_argument("question")
    parser.add_argument("--mode", choices=["hybrid", "vector", "keyword"], default="hybrid")
    parser.add_argument("--k", type=int)
    args = parser.parse_args()
    target = use_database(args.db)

    from app.ai.rag.retrieve import keyword_query
    from app.ai.rag.scope import BrandScope, CreatorScope, GlobalScope
    from app.database.session import SessionLocal
    from app.services.knowledge import default_encoder
    from app.services.retrieval import Retriever

    scope = (BrandScope(args.brand) if args.brand else CreatorScope(args.creator)
             if args.creator else GlobalScope())
    db = SessionLocal()
    try:
        result = Retriever(db, default_encoder()).search(args.question, scope, args.k, args.mode)
    finally:
        db.rollback()
        db.close()
    print(f"database={target} scope={type(scope).__name__} mode={result.mode}"
          f"{' (encoder unavailable: keyword only)' if result.fallback_keyword_only else ''}")
    print(f"keyword query: {keyword_query(args.question)!r}")
    print(f"timings ms: {result.timings_ms}")
    if not result.chunks:
        print("no chunks in scope matched")
    for rank, c in enumerate(result.chunks, start=1):
        pages = f"p{c.page_from}" + (f"-{c.page_to}" if c.page_to != c.page_from else "")
        vec = f"{c.vector_score:.3f}@{c.vector_rank}" if c.vector_rank else "-"
        kw = f"@{c.keyword_rank}" if c.keyword_rank else "-"
        print(f"\n#{rank} {c.title} — {c.section_title or '(no section)'}  {pages}  "
              f"fused={c.fused_score:.4f} vector={vec} keyword={kw}")
        print("   " + c.text[:200].replace("\n", " / "))
    return 0


if __name__ == "__main__":
    sys.exit(main())
