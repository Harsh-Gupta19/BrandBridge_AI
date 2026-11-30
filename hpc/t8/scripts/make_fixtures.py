"""Pick the accounts and ids the Topic 8 load test acts with, from the local template database.

Deterministic (fixed seed, sorted ids), so every run and every repeat uses the same people:

- brands: up to 50 brand users whose campaigns have stored match scores, with those campaigns,
  a few matched creators per campaign, and their proposal / collaboration ids;
- creators: up to 200 creator users with a profile and a connected account, preferring ones
  that appear in stored scores, with their proposal / collaboration ids;
- searches: 200 fixed queries (English and Hinglish) built from the catalogue's own
  categories and topics, plus questions for /knowledge/ask.

    python hpc/t8/scripts/make_fixtures.py --db bb_t8

Only ids go into fixtures.json, no emails or names. Tokens are minted at load time with the
test bed's own JWT secret, so no password is needed or stored.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "hpc" / "t8" / "fixtures.json"
SEED = 20261129

HINGLISH = [
    "{t} wale creators", "{t} ke liye influencer", "best {t} creator india",
    "{t} video banane wale", "{t} reels creator", "sasta {t} influencer",
]
QUESTIONS = [
    "What are the brand's do's and don'ts for this campaign?",
    "Which hashtags must the post include?",
    "What is the product's key ingredient or feature?",
    "Can I mention competitor brands?",
    "What is the deadline for the first draft?",
    "How should the product be shown on camera?",
]


def _rows(conn: psycopg.Connection, sql: str, *params) -> list[tuple]:
    return conn.execute(sql, params).fetchall()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", default="bb_t8")
    parser.add_argument("--host", default="/tmp")
    parser.add_argument("--brands", type=int, default=50)
    parser.add_argument("--creators", type=int, default=200)
    args = parser.parse_args()
    rng = random.Random(SEED)

    with psycopg.connect(dbname=args.db, host=args.host) as conn:
        conn.execute("set transaction read only")
        roles = {}
        for user_id, role in _rows(conn, "select user_id, role from user_roles"):
            roles.setdefault(str(user_id), []).append(role)

        brand_rows = _rows(
            conn,
            """
            select bp.user_id, bp.id, c.id
            from brand_profiles bp
            join campaigns c on c.brand_profile_id = bp.id
            where exists (select 1 from match_scores m where m.campaign_id = c.id)
            order by bp.user_id, c.id
            """,
        )
        brands: dict[str, dict] = {}
        for user_id, brand_id, campaign_id in brand_rows:
            entry = brands.setdefault(
                str(user_id), {"user_id": str(user_id), "brand_id": str(brand_id), "campaigns": []}
            )
            entry["campaigns"].append(str(campaign_id))
        picked_brands = sorted(brands.values(), key=lambda b: b["user_id"])
        rng.shuffle(picked_brands)
        picked_brands = sorted(picked_brands[: args.brands], key=lambda b: b["user_id"])

        matched: dict[str, list[str]] = {}
        for campaign_id, creator_id in _rows(
            conn,
            "select campaign_id, creator_id from match_scores "
            "order by campaign_id, final_rank nulls last, creator_id",
        ):
            bucket = matched.setdefault(str(campaign_id), [])
            if len(bucket) < 10 and str(creator_id) not in bucket:
                bucket.append(str(creator_id))

        brands_with_documents = {
            str(r[0]) for r in _rows(
                conn, "select distinct brand_profile_id from documents "
                "where brand_profile_id is not null and ingest_status = 'READY'",
            )
        }
        scored_creators = {str(r[0]) for r in _rows(conn, "select distinct creator_id from match_scores")}
        creator_rows = _rows(
            conn,
            """
            select cp.user_id, cp.id
            from creator_profiles cp
            where exists (
                select 1 from social_accounts sa
                where sa.profile_kind = 'CREATOR' and sa.profile_id = cp.id
                  and sa.sync_status <> 'DISCONNECTED'
            )
            order by cp.user_id
            """,
        )
        preferred = [r for r in creator_rows if str(r[1]) in scored_creators]
        others = [r for r in creator_rows if str(r[1]) not in scored_creators]
        rng.shuffle(preferred)
        rng.shuffle(others)
        picked_creators = sorted(
            (preferred + others)[: args.creators], key=lambda r: str(r[0])
        )

        proposals_by_creator: dict[str, list[str]] = {}
        proposals_by_campaign: dict[str, list[str]] = {}
        for pid, campaign_id, creator_id in _rows(
            conn, "select id, campaign_id, creator_profile_id from proposals order by id"
        ):
            proposals_by_creator.setdefault(str(creator_id), []).append(str(pid))
            proposals_by_campaign.setdefault(str(campaign_id), []).append(str(pid))
        collabs_by_creator: dict[str, list[str]] = {}
        collabs_by_brand: dict[str, list[str]] = {}
        for cid, creator_id, brand_id in _rows(
            conn, "select id, creator_id, brand_id from collaborations order by id"
        ):
            collabs_by_creator.setdefault(str(creator_id), []).append(str(cid))
            collabs_by_brand.setdefault(str(brand_id), []).append(str(cid))

        terms = [
            t for (t,) in _rows(
                conn,
                """
                select term from (
                    select jsonb_array_elements_text(categories) as term from creator_profiles
                    where jsonb_typeof(categories) = 'array'
                    union all
                    select jsonb_array_elements_text(content_topics) from creator_profiles
                    where jsonb_typeof(content_topics) = 'array'
                ) x where term is not null and length(term) between 3 and 30
                group by term order by count(*) desc, term limit 150
                """,
            )
        ]

    searches = terms[:140]
    for i, term in enumerate(terms[:60]):
        searches.append(HINGLISH[i % len(HINGLISH)].format(t=term.lower()))
    searches = searches[:200]

    fixtures = {
        "seed": SEED,
        "source_db": args.db,
        "brands": [
            {
                **b,
                "roles": sorted(roles.get(b["user_id"], ["BRAND"])),
                "has_documents": b["brand_id"] in brands_with_documents,
                "matched": {c: matched.get(c, []) for c in b["campaigns"]},
                "proposals": sorted(
                    p for c in b["campaigns"] for p in proposals_by_campaign.get(c, [])
                ),
                "collaborations": collabs_by_brand.get(b["brand_id"], []),
            }
            for b in picked_brands
        ],
        "creators": [
            {
                "user_id": str(user_id),
                "creator_id": str(creator_id),
                "roles": sorted(roles.get(str(user_id), ["CREATOR"])),
                "proposals": proposals_by_creator.get(str(creator_id), []),
                "collaborations": collabs_by_creator.get(str(creator_id), []),
            }
            for user_id, creator_id in picked_creators
        ],
        "searches": searches,
        "questions": QUESTIONS,
    }
    OUT.write_text(json.dumps(fixtures, indent=1) + "\n")
    print(
        f"{len(fixtures['brands'])} brands "
        f"({sum(len(b['campaigns']) for b in fixtures['brands'])} campaigns), "
        f"{len(fixtures['creators'])} creators, {len(searches)} searches -> "
        f"{OUT.relative_to(ROOT)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
