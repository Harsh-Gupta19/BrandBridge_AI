"""A balanced 250 Instagram + 250 YouTube offline gallery; aggregate source counts only."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from database import DATABASE, DESTINATION, PORT, SOURCE_ENV, env_values
from post_preview import SEED, pick_posts, render
from psycopg.rows import dict_row

from data import file_hash


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--destination", type=Path, required=True)
    args = ap.parse_args()
    dest = args.destination.resolve()
    assert dest == DESTINATION.resolve()
    secret = env_values(dest / ".env.training")
    conn = psycopg.connect(
        host="127.0.0.1",
        port=PORT,
        user="training_reader",
        password=secret["TRAINING_READER_PASSWORD"],
        dbname=DATABASE,
        row_factory=dict_row,
    )
    assert (
        conn.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"]
        == "on"
    )
    training_counts = conn.execute("""SELECT s.platform,count(*) AS captions,count(DISTINCT p.creator_id) AS creators
        FROM public.creator_content_items p JOIN public.social_accounts s ON s.id=p.social_account_id GROUP BY s.platform ORDER BY s.platform""").fetchall()
    query = """WITH candidates AS (
 SELECT e.*,c.display_name,s.platform,p.media_type,p.organic_or_sponsored,
 row_number() OVER(PARTITION BY s.platform,e.creator_id,e.category_id,e.language_id ORDER BY md5(e.post_id::text || %s)) AS rank
 FROM annotation.training_examples e JOIN public.creator_profiles c ON c.id=e.creator_id
 JOIN public.creator_content_items p ON p.id=e.post_id
 JOIN public.social_accounts s ON s.id=p.social_account_id JOIN splits.creator_role r ON r.creator_id=e.creator_id
 WHERE e.status='imported_finalized' AND e.data_provenance='PUBLIC_OBSERVABLE' AND r.role='pool')
 SELECT * FROM candidates WHERE platform='INSTAGRAM' OR rank=1 ORDER BY platform,category_id,creator_id,language_id"""
    candidates = conn.execute(query, (SEED + "_platform_500",)).fetchall()
    terms = conn.execute(
        "SELECT kind,id,name FROM annotation.content_taxonomy_terms WHERE taxonomy_id=%s",
        ("user_taxonomy_zip_v1_0_20261118",),
    ).fetchall()
    eligible_counts = conn.execute(
        """SELECT s.platform,count(*) AS captions,count(DISTINCT e.creator_id) AS creators,count(DISTINCT e.caption_sha256) AS unique_captions FROM annotation.training_examples e JOIN public.creator_content_items p ON p.id=e.post_id JOIN public.social_accounts s ON s.id=p.social_account_id WHERE e.status='imported_finalized' AND e.data_provenance='PUBLIC_OBSERVABLE' GROUP BY s.platform"""
    ).fetchall()
    print(
        json.dumps(
            {
                "training_database_counts": training_counts,
                "eligible_preview_counts": eligible_counts,
            }
        ),
        flush=True,
    )
    instagram = pick_posts(
        [r for r in candidates if r["platform"] == "INSTAGRAM"],
        250,
        allow_creator_repeats=True,
    )
    used_creators = {str(r["creator_id"]) for r in instagram}
    used_hashes = {r["caption_sha256"] for r in instagram}
    youtube = pick_posts(
        [
            r
            for r in candidates
            if r["platform"] == "YOUTUBE"
            and str(r["creator_id"]) not in used_creators
            and r["caption_sha256"] not in used_hashes
        ],
        250,
    )
    rows = instagram + youtube
    distinct_creators = len({str(r["creator_id"]) for r in rows})
    assert len({r["caption_sha256"] for r in rows}) == 500
    assert dict(Counter(r["platform"] for r in rows)) == {
        "INSTAGRAM": 250,
        "YOUTUBE": 250,
    }
    assert all(
        r["status"] == "imported_finalized"
        and r["data_provenance"] == "PUBLIC_OBSERVABLE"
        for r in rows
    )
    conn.close()
    # Protected data contributes counts only: no test caption, ID, or label is selected/exported.
    source_secret = env_values(SOURCE_ENV)
    source = psycopg.connect(
        host="127.0.0.1",
        port=5435,
        user="trainer",
        password=source_secret["TRAINER_PASSWORD"],
        dbname="brandbridge",
        row_factory=dict_row,
    )
    source.execute("BEGIN TRANSACTION READ ONLY")
    assert (
        source.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"]
        == "on"
    )
    source_counts = source.execute("""SELECT a.platform,r.role,count(*) AS captions,count(DISTINCT p.creator_id) AS creators
      FROM public.creator_content_items p JOIN public.social_accounts a ON a.id=p.social_account_id
      JOIN splits.creator_role r ON r.creator_id=p.creator_id
      WHERE p.caption IS NOT NULL AND btrim(p.caption)<>'' GROUP BY a.platform,r.role ORDER BY a.platform,r.role""").fetchall()
    assert sum(x["captions"] for x in source_counts) == 155607
    assert sum(x["captions"] for x in source_counts if x["role"] == "pool") == 139416
    assert all(x["role"] in ["pool", "test_only"] for x in source_counts)
    source.rollback()
    source.close()
    out = dest / "preview"
    out.mkdir(exist_ok=True)
    page = out / "BrandBridge_500_Instagram_YouTube_annotated_posts.html"
    page.write_text(render(rows, terms), encoding="utf-8")
    proof = {
        "created_at": datetime.now(UTC).isoformat(),
        "posts": 500,
        "distinct_creators": distinct_creators,
        "platform_counts": {"INSTAGRAM": 250, "YOUTUBE": 250},
        "seed": SEED + "_platform_500",
        "selection": "250 per platform; creators spread with repeats only where needed; public-observable, earlier-finalized only; category/language diversity, not prevalence sampling",
        "category_counts": dict(Counter(r["category_id"] for r in rows)),
        "language_counts": dict(Counter(r["language_id"] for r in rows)),
        "category_source_counts": dict(Counter(r["inclusion_source"] for r in rows)),
        "synthetic_posts": 0,
        "protected_posts": 0,
        "database_writes": False,
        "new_annotations": False,
        "html_sha256": file_hash(page),
        "training_database_counts": training_counts,
        "eligible_preview_counts": eligible_counts,
        "preview_creators_by_platform": {
            platform: len(
                {str(r["creator_id"]) for r in rows if r["platform"] == platform}
            )
            for platform in ["INSTAGRAM", "YOUTUBE"]
        },
        "full_v2_counts_by_role": source_counts,
        "exposed_posts": [
            {
                "post_id": str(r["post_id"]),
                "creator_id": str(r["creator_id"]),
                "platform": r["platform"],
                "caption_sha256": r["caption_sha256"],
            }
            for r in rows
        ],
    }
    (out / "platform_500_manifest.json").write_text(json.dumps(proof, indent=2) + "\n")
    print(
        json.dumps({k: v for k, v in proof.items() if k != "exposed_posts"}, indent=2)
    )
    print(str(page))


if __name__ == "__main__":
    main()
