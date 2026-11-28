"""P1 workload sizes of a T5 database: counts only, never rows, ids or emails.

    DATABASE_URL=... backend/.venv/Scripts/python hpc/t5/db/workload_counts.py [--out FILE]

Runs in a READ ONLY transaction after guard.py. The filters mirror the code on main (a9f14a0):
  pool            creator_profiles.is_discoverable                (creator_repo.list_discoverable)
  live campaigns  PUBLISHED + campaign and brand discoverable + requirements confirmed + not ended
                                                       (campaign_repo.list_opportunity_candidates)
  product docs    documents.document_type = 'PRODUCT_SHEET'
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from guard import assert_safe_db, describe

QUERIES: dict[str, str] = {
    "creators_total": "SELECT count(*) FROM creator_profiles",
    "creators_in_pool": "SELECT count(*) FROM creator_profiles WHERE is_discoverable IS TRUE",
    "campaigns_total": "SELECT count(*) FROM campaigns",
    "campaigns_published": "SELECT count(*) FROM campaigns WHERE status = 'PUBLISHED'",
    "campaigns_confirmed": "SELECT count(*) FROM campaign_requirements "
                           "WHERE confirmed_at IS NOT NULL",
    "campaigns_live": """
        SELECT count(*) FROM campaigns c
        JOIN brand_profiles b ON b.id = c.brand_profile_id
        JOIN campaign_requirements r ON r.campaign_id = c.id
        WHERE c.status = 'PUBLISHED' AND c.is_discoverable IS TRUE AND b.is_discoverable IS TRUE
          AND r.confirmed_at IS NOT NULL AND (c.ends_on IS NULL OR c.ends_on >= current_date)""",
    "brands_total": "SELECT count(*) FROM brand_profiles",
    "brands_discoverable": "SELECT count(*) FROM brand_profiles WHERE is_discoverable IS TRUE",
    "documents_product_sheet": "SELECT count(*) FROM documents "
                               "WHERE document_type = 'PRODUCT_SHEET'",
    "documents_guideline": "SELECT count(*) FROM documents WHERE document_type = 'GUIDELINE'",
    "documents_other": "SELECT count(*) FROM documents WHERE document_type = 'OTHER'",
    "document_chunks": "SELECT count(*) FROM document_chunks",
    "document_chunks_null_embedding": "SELECT count(*) FROM document_chunks "
                                      "WHERE embedding IS NULL",
    "creators_with_content_items": "SELECT count(DISTINCT creator_id) FROM creator_content_items",
    "content_items": "SELECT count(*) FROM creator_content_items",
    "pool_creators_with_content_items": """
        SELECT count(DISTINCT i.creator_id) FROM creator_content_items i
        JOIN creator_profiles p ON p.id = i.creator_id WHERE p.is_discoverable IS TRUE""",
    "social_accounts": "SELECT count(*) FROM social_accounts",
    "creator_representations": "SELECT count(*) FROM creator_representations",
    "campaign_representations": "SELECT count(*) FROM campaign_representations",
    "brand_representations": "SELECT count(*) FROM brand_representations",
    "match_scores": "SELECT count(*) FROM match_scores",
}


def collect(url: str) -> dict[str, int | None]:
    import sqlalchemy as sa

    engine = sa.create_engine(url)
    out: dict[str, int | None] = {}
    with engine.connect() as conn:
        conn.execute(sa.text("SET TRANSACTION READ ONLY"))
        existing = set(sa.inspect(conn).get_table_names(schema="public"))
        for key, sql in QUERIES.items():
            tables = {w for w in sql.replace(",", " ").split() if w in existing}
            if not tables:
                out[key] = None
                continue
            try:
                out[key] = int(conn.execute(sa.text(sql)).scalar_one())
            except sa.exc.ProgrammingError:
                conn.rollback()
                conn.execute(sa.text("SET TRANSACTION READ ONLY"))
                out[key] = None
        conn.rollback()
    engine.dispose()
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, help="counts JSON (safe to commit: counts only)")
    args = p.parse_args(argv)
    url = os.environ.get("DATABASE_URL")
    target = assert_safe_db(url)
    result = {"target": describe(target), "counts": collect(url)}
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
