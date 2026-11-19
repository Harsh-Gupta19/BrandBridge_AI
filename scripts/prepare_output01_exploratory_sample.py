"""Read-only v2 sample outside frozen Output01 membership; never access reserved captions."""

from __future__ import annotations

import csv
import hashlib
import json
import sys
import zipfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pyarrow.parquet as pq
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments.output_01.portable.brandbridge_output01.inference_schema import (
    InputRecord,
)
from experiments.output_01.portable.brandbridge_output01.preprocessing import (
    prepare,
    sha,
)
from experiments.output_01.portable.brandbridge_output01.val_io import csv_file, seal

SNAPSHOT = ROOT / ".local/output_01/step2/snapshot_20261118T131611050618Z"
EXPORT = ROOT / ".local/output_01/step3/export_20261118T133211499071Z"
SOURCE_ENV = Path(
    "/Users/mohitgupta1989/local_projects/Docker_Data_Final_01/Docker_Image_Data/brandbridge_share_v2/.env.freeze"
)
SEED = "output01_exploratory_uncategorized_ig25_yt25_20261119_v1"


def select_samples(candidates, forbidden_inputs, asset, per_platform=25):
    selected = []
    used_creators = set()
    used_hashes = set()
    skipped = Counter()
    for platform in ("INSTAGRAM", "YOUTUBE"):
        choices = sorted(
            (r for r in candidates if r["platform"] == platform),
            key=lambda r: hashlib.sha256((SEED + r["post_id"]).encode()).hexdigest(),
        )
        count = 0
        for allow_repeat in (False, True):
            for row in choices:
                if count == per_platform:
                    break
                if row["post_id"] in {r["post_id"] for r in selected}:
                    continue
                if not allow_repeat and row["creator_id"] in used_creators:
                    continue
                tags = row["stored_hashtags"]
                try:
                    InputRecord.model_validate(
                        {
                            k: row[k]
                            for k in (
                                "post_id",
                                "creator_id",
                                "caption",
                                "stored_hashtags",
                            )
                        }
                    )
                    prep = prepare(row["caption"], tags, asset)
                except (ValueError, TypeError):
                    skipped["invalid_caption_or_hashtag_contract"] += 1
                    continue
                fingerprint = sha(prep["model_text"])
                if fingerprint in forbidden_inputs:
                    skipped["model_input_already_in_snapshot"] += 1
                    continue
                if fingerprint in used_hashes:
                    skipped["duplicate_sample_model_input"] += 1
                    continue
                used_hashes.add(fingerprint)
                used_creators.add(row["creator_id"])
                selected.append(
                    {
                        **row,
                        "input_hash": fingerprint,
                        "gate_unclear": prep["gate_unclear"],
                    }
                )
                count += 1
    return selected, dict(skipped)


def main():
    with (SNAPSHOT / "membership.csv").open(newline="") as f:
        membership = list(csv.DictReader(f))
    if len(membership) != 95877 or len({r["post_id"] for r in membership}) != 95877:
        raise ValueError("snapshot membership mismatch")
    ids = [r["post_id"] for r in membership]
    with (SNAPSHOT / "creator_component_assignments.csv").open(newline="") as f:
        reserved = [r["creator_id"] for r in csv.DictReader(f) if r["split"] == "test"]
    forbidden = set()
    for path in (
        EXPORT / "training_upload/train.parquet",
        EXPORT / "training_upload/validation.parquet",
        EXPORT / "protected_internal_test/internal_test.parquet",
    ):
        # Input hashes only; no old captions or labels are fetched.
        forbidden.update(
            pq.read_table(path, columns=["input_hash"])["input_hash"].to_pylist()
        )
    asset = json.loads((SNAPSHOT / "preprocessing.json").read_text())
    secret = {}
    for line in SOURCE_ENV.read_text().splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            secret[k.strip()] = v.strip().strip("\"'")
    with psycopg.connect(
        host="127.0.0.1",
        port=5435,
        user="trainer",
        password=secret["TRAINER_PASSWORD"],
        dbname="brandbridge",
        row_factory=dict_row,
        connect_timeout=5,
    ) as conn:
        conn.execute("BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        if (
            conn.execute("SHOW transaction_read_only").fetchone()[
                "transaction_read_only"
            ]
            != "on"
        ):
            raise ValueError("read-only guard failed")
        sql = r"""WITH allowed AS (
          SELECT p.id::text AS post_id,p.creator_id::text AS creator_id,a.platform::text AS platform,
            p.caption,p.data_provenance::text AS data_provenance,
            p.metrics_json->'hashtags' AS stored_hashtags,p.metrics_json->>'content_category' AS category,
            md5(lower(regexp_replace(normalize(p.caption,NFC),'\s+',' ','g'))) AS normalized_caption_hash
          FROM public.creator_content_items p
          JOIN public.creator_profiles c ON c.id=p.creator_id
          JOIN public.social_accounts a ON a.id=p.social_account_id
          JOIN splits.creator_role r ON r.creator_id=c.id
          WHERE r.role='pool' AND p.caption IS NOT NULL AND btrim(p.caption)<>''
          AND a.platform::text IN ('INSTAGRAM','YOUTUBE')
          AND NOT EXISTS (SELECT 1 FROM public.creator_profiles other_c JOIN splits.creator_role other_r ON other_r.creator_id=other_c.id
                          WHERE other_c.user_id=c.user_id AND other_r.role='test_only')
          AND NOT EXISTS (SELECT 1 FROM public.creator_profiles held WHERE held.user_id=c.user_id AND held.id=ANY(%s::uuid[]))
        ), outside AS (SELECT * FROM allowed WHERE NOT post_id=ANY(%s::text[])),
        missing AS (SELECT * FROM outside WHERE NULLIF(btrim(category),'') IS NULL)
        """
        params = (reserved, ids)
        counts = conn.execute(
            sql
            + """SELECT platform,count(*) AS captions,count(DISTINCT creator_id) AS creators,
            count(*) FILTER (WHERE data_provenance='PUBLIC_OBSERVABLE') AS public_observable,
            count(*) FILTER (WHERE data_provenance='SYNTHETIC') AS synthetic FROM missing GROUP BY platform ORDER BY platform""",
            params,
        ).fetchall()
        print(
            json.dumps(
                {
                    "eligible_uncategorized_outside_snapshot": counts,
                    "protected_and_internal_test_creators_excluded": True,
                }
            )
        )
        if any(
            next((r["captions"] for r in counts if r["platform"] == p), 0) < 25
            for p in ("INSTAGRAM", "YOUTUBE")
        ):
            raise ValueError(
                "fewer than25 eligible posts on a requested platform; no protected fallback"
            )
        query = (
            sql
            + r""", classified_text AS (
            SELECT DISTINCT md5(lower(regexp_replace(normalize(caption,NFC),'\s+',' ','g'))) AS h
            FROM public.creator_content_items WHERE id=ANY(%s::uuid[]) AND caption IS NOT NULL
        ), ranked AS (
            SELECT m.*,row_number() OVER(PARTITION BY platform ORDER BY md5(%s||post_id)) AS rn
            FROM missing m WHERE NOT EXISTS (SELECT 1 FROM classified_text t WHERE t.h=m.normalized_caption_hash)
        ) SELECT post_id,creator_id,platform,caption,data_provenance,stored_hashtags,normalized_caption_hash
          FROM ranked WHERE rn<=1000 ORDER BY platform,rn"""
        )
        candidates = conn.execute(query, (*params, ids, SEED)).fetchall()
        chosen, skipped = select_samples(candidates, forbidden, asset)
        if Counter(r["platform"] for r in chosen) != Counter(
            {"INSTAGRAM": 25, "YOUTUBE": 25}
        ):
            raise ValueError(
                "not enough distinct eligible model inputs; sample not exported"
            )
        if set(ids) & {r["post_id"] for r in chosen} or set(reserved) & {
            r["creator_id"] for r in chosen
        }:
            raise ValueError("membership isolation failure")
        # Recheck all final IDs' missing category and pool proof in the same snapshot.
        final_ids = [r["post_id"] for r in chosen]
        proof = conn.execute(
            sql + """SELECT post_id FROM missing WHERE post_id=ANY(%s::text[])""",
            (*params, final_ids),
        ).fetchall()
        if {r["post_id"] for r in proof} != set(final_ids):
            raise ValueError("final source recheck failed")
        conn.rollback()
    output = (
        ROOT
        / ".local/output_01/exploratory_samples"
        / ("sample_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ"))
    )
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    records = [
        {k: r[k] for k in ("post_id", "creator_id", "caption", "stored_hashtags")}
        for r in chosen
    ]
    (output / "captions_25_instagram_25_youtube.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
    )
    csv_file(
        output / "captions_review.csv",
        [
            {
                **r,
                "stored_hashtags": json.dumps(r["stored_hashtags"], ensure_ascii=False),
            }
            for r in chosen
        ],
        [
            "post_id",
            "creator_id",
            "platform",
            "data_provenance",
            "caption",
            "stored_hashtags",
            "input_hash",
            "gate_unclear",
        ],
    )
    report = {
        "source": "frozen v2; localhost5435; trainer; repeatable-read READ ONLY",
        "seed": SEED,
        "membership_rows_excluded": len(ids),
        "eligible_counts": counts,
        "selected": len(chosen),
        "platform_counts": dict(Counter(r["platform"] for r in chosen)),
        "creators": len({r["creator_id"] for r in chosen}),
        "provenance_counts": dict(Counter(r["data_provenance"] for r in chosen)),
        "creators_also_in_development": len(
            {r["creator_id"] for r in chosen}
            & {r["creator_id"] for r in membership if r["split"] != "test"}
        ),
        "gate_rows": sum(r["gate_unclear"] for r in chosen),
        "skipped_candidate_checks": skipped,
        "category_missing_checked": True,
        "post_id_overlap_with_95877": 0,
        "snapshot_model_input_overlap": 0,
        "original_protected_and_internal_test_creators_excluded": True,
        "near_duplicate_template_overlap_not_independently_audited": True,
        "exploratory_not_independent_accuracy_evaluation": True,
        "new_labels_added": False,
        "DB_writes": False,
        "inference_run": False,
    }
    (output / "selection_audit.json").write_text(json.dumps(report, indent=2) + "\n")
    (output / "UPLOAD.txt").write_text(
        "Upload only captions_25_instagram_25_youtube.jsonl to your chosen Drive inference/inputs/ folder. Set INPUT_JSONL explicitly to that file. Platform and source provenance are in the private review CSV/audit, not extra inference input fields. Source v2 category is absent; no model/true label was added. Selection is exploratory; familiar creators and synthetic provenance are disclosed. CSV formula-prefix cells are escaped for review. JSONL preserves exact source caption and optional stored hashtags.\n"
    )
    seal(output, report)
    archive = output.with_suffix(".zip")
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as z:
        for p in sorted(output.iterdir()):
            z.write(p, p.name)
    print(
        json.dumps(
            {
                "output": str(output),
                "zip": str(archive),
                "selected_counts": report["platform_counts"],
                "creators": report["creators"],
                "provenance": report["provenance_counts"],
                "DB_writes": False,
                "inference_run": False,
            }
        )
    )


if __name__ == "__main__":
    main()
