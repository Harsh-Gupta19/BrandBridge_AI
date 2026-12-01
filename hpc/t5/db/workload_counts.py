"""P1 workload sizes of a T5 database: counts only, never rows, names or emails.

    DATABASE_URL=... backend/.venv/Scripts/python hpc/t5/db/workload_counts.py [--out FILE]
        [--as-of YYYY-MM-DD | --pin hpc/t5/flows/workload_pin.json]
    ... workload_counts.py --write-pin hpc/t5/flows/workload_pin.json --as-of 2026-11-28

--write-pin stores the workload every later run must use: the as_of date, the IDs of the campaigns
live on that date (campaign IDs only), the pool size and a sha256 of the sorted pool IDs (the pool
IDs themselves are not written). --pin counts with the pin's as_of date and checks the pin still
holds (same campaigns live, same pool). Without either, as_of is today (UTC).

Runs in a READ ONLY transaction after guard.py. The filters mirror the code on main (a9f14a0):
  pool            creator_profiles.is_discoverable                (creator_repo.list_discoverable)
  live campaigns  PUBLISHED + campaign and brand discoverable + requirements confirmed + not ended
                                                       (campaign_repo.list_opportunity_candidates)
  product docs    documents.document_type = 'PRODUCT_SHEET'
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import UTC, date, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from guard import assert_safe_db, describe  # noqa: E402  (after sys.path insert)

LIVE_WHERE = """
    c.status = 'PUBLISHED' AND c.is_discoverable IS TRUE AND b.is_discoverable IS TRUE
    AND r.confirmed_at IS NOT NULL AND (c.ends_on IS NULL OR c.ends_on >= :as_of)"""
LIVE_FROM = """
    FROM campaigns c
    JOIN brand_profiles b ON b.id = c.brand_profile_id
    JOIN campaign_requirements r ON r.campaign_id = c.id"""

QUERIES: dict[str, str] = {
    "creators_total": "SELECT count(*) FROM creator_profiles",
    "creators_in_pool": "SELECT count(*) FROM creator_profiles WHERE is_discoverable IS TRUE",
    "campaigns_total": "SELECT count(*) FROM campaigns",
    "campaigns_published": "SELECT count(*) FROM campaigns WHERE status = 'PUBLISHED'",
    "campaigns_confirmed": "SELECT count(*) FROM campaign_requirements "
                           "WHERE confirmed_at IS NOT NULL",
    "campaigns_live": f"SELECT count(*) {LIVE_FROM} WHERE {LIVE_WHERE}",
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
    "match_runs": "SELECT count(*) FROM match_runs",
    "match_campaign_summaries": "SELECT count(*) FROM match_campaign_summaries",
}
LIVE_IDS_SQL = f"SELECT c.id::text {LIVE_FROM} WHERE {LIVE_WHERE} ORDER BY 1"
POOL_IDS_SQL = "SELECT id::text FROM creator_profiles WHERE is_discoverable IS TRUE ORDER BY 1"


def ids_sha256(ids: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()


def _read_only(conn) -> None:
    import sqlalchemy as sa

    conn.execute(sa.text("SET TRANSACTION READ ONLY"))


def collect(url: str, as_of: date) -> dict[str, int | None]:
    import sqlalchemy as sa

    engine = sa.create_engine(url)
    out: dict[str, int | None] = {}
    with engine.connect() as conn:
        _read_only(conn)
        existing = set(sa.inspect(conn).get_table_names(schema="public"))
        for key, sql in QUERIES.items():
            tables = {w for w in sql.replace(",", " ").split() if w in existing}
            if not tables:
                out[key] = None
                continue
            params = {"as_of": as_of} if ":as_of" in sql else {}
            try:
                out[key] = int(conn.execute(sa.text(sql), params).scalar_one())
            except sa.exc.ProgrammingError:
                conn.rollback()
                _read_only(conn)
                out[key] = None
        conn.rollback()
    engine.dispose()
    return out


def live_and_pool(url: str, as_of: date) -> tuple[list[str], list[str]]:
    """(live campaign IDs on as_of, pool creator IDs), both sorted; READ ONLY."""
    import sqlalchemy as sa

    engine = sa.create_engine(url)
    with engine.connect() as conn:
        _read_only(conn)
        live = list(conn.execute(sa.text(LIVE_IDS_SQL), {"as_of": as_of}).scalars())
        pool = list(conn.execute(sa.text(POOL_IDS_SQL)).scalars())
        conn.rollback()
    engine.dispose()
    return live, pool


def make_pin(url: str, as_of: date, source: dict[str, str]) -> dict:
    live, pool = live_and_pool(url, as_of)
    return {
        "as_of_date": as_of.isoformat(),
        "created_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rule": "Every T5 run after P1b uses this workload, not 'live today': pass these campaign "
                "IDs (scripts.discovery generate-all --campaign ID ...) and record as_of_date.",
        "live_filter": "campaign_repo.list_opportunity_candidates(as_of_date): PUBLISHED, campaign "
                       "and brand discoverable, requirements confirmed, ends_on NULL or >= as_of",
        **source,
        "campaign_count": len(live), "campaign_ids_sha256": ids_sha256(live),
        "creator_pool_size": len(pool), "creator_pool_ids_sha256": ids_sha256(pool),
        "pairs": len(live) * len(pool),
        "campaign_ids": live,
    }


def load_pin(path: Path) -> dict:
    """Read a pin and check its campaign list against its own sha256 and count."""
    pin = json.loads(Path(path).read_text(encoding="utf-8"))
    if (ids_sha256(pin["campaign_ids"]) != pin["campaign_ids_sha256"]
            or len(pin["campaign_ids"]) != pin["campaign_count"]):
        raise SystemExit(f"{path}: campaign_ids do not match campaign_ids_sha256 / campaign_count")
    return pin


def check_pin(url: str, pin: dict) -> dict[str, object]:
    """Does the database still give the pinned workload? Counts and booleans only."""
    live, pool = live_and_pool(url, date.fromisoformat(pin["as_of_date"]))
    pinned = set(pin["campaign_ids"])
    return {
        "pin_as_of_date": pin["as_of_date"],
        "pin_campaigns": len(pinned),
        "pin_campaigns_live_as_of_pin": len(pinned & set(live)),
        "live_as_of_pin_not_in_pin": len(set(live) - pinned),
        "pin_campaign_set_matches": ids_sha256(live) == pin["campaign_ids_sha256"],
        "pool_size_now": len(pool),
        "pool_matches_pin": ids_sha256(pool) == pin["creator_pool_ids_sha256"],
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, help="counts JSON (safe to commit: counts only)")
    p.add_argument("--as-of", type=date.fromisoformat, help="as_of date for live campaigns")
    p.add_argument("--pin", type=Path, help="count with this pin's as_of date and check it holds")
    p.add_argument("--write-pin", type=Path, help="write a workload pin for --as-of")
    p.add_argument("--manifest-sha", default="", help="recorded in the pin")
    p.add_argument("--code", default="", help="code the pin was made for, recorded in the pin")
    args = p.parse_args(argv)
    url = os.environ.get("DATABASE_URL")
    target = assert_safe_db(url)
    if args.write_pin:
        if not args.as_of:
            p.error("--write-pin needs --as-of")
        pin = make_pin(url, args.as_of, {"database": describe(target),
                                         "manifest_sha256": args.manifest_sha,
                                         "code": args.code})
        args.write_pin.parent.mkdir(parents=True, exist_ok=True)
        args.write_pin.write_text(json.dumps(pin, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({k: v for k, v in pin.items() if k != "campaign_ids"}, indent=2))
        return 0
    pin = load_pin(args.pin) if args.pin else None
    as_of = (date.fromisoformat(pin["as_of_date"]) if pin
             else (args.as_of or datetime.now(UTC).date()))
    result: dict[str, object] = {"target": describe(target), "as_of_date": as_of.isoformat(),
                                 "counts": collect(url, as_of)}
    if pin:
        result["pin_check"] = check_pin(url, pin)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
