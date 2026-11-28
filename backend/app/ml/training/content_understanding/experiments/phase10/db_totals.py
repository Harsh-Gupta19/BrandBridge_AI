"""Database-wide totals for the Monastery data overview (read-only, local database only).

    python -m app.ml.training.content_understanding.experiments.phase10.db_totals

Counts posts and creators by platform and provenance, and profile creators by split, from the
local reference database (DATABASE_URL must point at localhost). One READ ONLY transaction;
writes data/content_understanding/db_totals.json (counts only). Snapshot v7 uses it when present.
"""

import json
import os
from datetime import UTC, datetime
from urllib.parse import urlparse

from sqlalchemy import create_engine, text

from app.ml.training.content_understanding.experiments.phase3 import ROOT

OUT = ROOT / "data/content_understanding/db_totals.json"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}

POSTS_SQL = text("""
SELECT COALESCE(s.platform, 'UNKNOWN') AS platform, p.data_provenance AS provenance,
       COUNT(*) AS posts, COUNT(DISTINCT p.creator_id) AS creators
FROM public.creator_content_items p
LEFT JOIN public.social_accounts s ON s.id = p.social_account_id
GROUP BY 1, 2 ORDER BY 1, 2
""")
CREATORS_SQL = text("""
SELECT COALESCE(cp.ml_split, 'none') AS split, COUNT(*) AS creators
FROM public.creator_profiles cp GROUP BY 1 ORDER BY 1
""")


def totals(conn) -> dict:
    conn.execute(text("SET TRANSACTION READ ONLY"))
    rows = [dict(r) for r in conn.execute(POSTS_SQL).mappings()]
    splits = {r["split"]: int(r["creators"]) for r in conn.execute(CREATORS_SQL).mappings()}
    return {
        "posts": sum(int(r["posts"]) for r in rows),
        "by_platform_provenance": [
            {k: (int(v) if k in ("posts", "creators") else v) for k, v in r.items()} for r in rows
        ],
        "profile_creators_by_split": splits,
        "profile_creators": sum(splits.values()),
    }


def main() -> None:
    url = os.environ["DATABASE_URL"]
    if urlparse(url.replace("+psycopg", "")).hostname not in LOCAL_HOSTS:
        raise SystemExit("db_totals reads the local reference database only")
    with create_engine(url).connect() as conn, conn.begin():
        res = totals(conn)
    res["read_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    OUT.write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps({"written": str(OUT), "posts": res["posts"]}))


if __name__ == "__main__":
    main()
