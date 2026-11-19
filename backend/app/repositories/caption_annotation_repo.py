"""Pool-only frozen Docker reads for direct-assistant taxonomy discovery."""

from __future__ import annotations

import json
import subprocess
from collections import Counter
from typing import Any

from app.ml.training.caption_annotation.contracts import (
    validate_source_metadata,
    validate_source_record,
)

POOL_QUERY = """
SELECT p.id::text AS caption_id,p.creator_id::text AS creator_id,
       c.user_id::text AS identity_group,p.caption,
       coalesce(a.platform,'UNKNOWN') AS platform,
       p.data_provenance::text AS data_provenance,r.role AS creator_role,
       p.metrics_json->>'content_category' AS existing_category,
       p.metrics_json->>'content_topic' AS existing_topic
FROM public.creator_content_items p
JOIN public.creator_profiles c ON c.id=p.creator_id
JOIN splits.creator_role r ON r.creator_id=p.creator_id
LEFT JOIN public.social_accounts a ON a.id=p.social_account_id
WHERE r.role='pool'
  AND NOT EXISTS (
    SELECT 1 FROM public.creator_profiles other_profile
    JOIN splits.creator_role protected ON protected.creator_id=other_profile.id
    WHERE other_profile.user_id=c.user_id AND protected.role='test_only'
  )
ORDER BY p.id
"""

PREFLIGHT_QUERY = """
SELECT json_build_object(
 'user',current_user,'database',current_database(),
 'transaction_read_only',current_setting('transaction_read_only')='on',
 'server_version',version(),
 'membership_safety',json_build_object(
   'protected_links',(SELECT count(*) FROM public.creator_profiles a
     JOIN splits.creator_role ar ON ar.creator_id=a.id AND ar.role='pool'
     JOIN public.creator_profiles b ON b.user_id=a.user_id
     JOIN splits.creator_role br ON br.creator_id=b.id AND br.role='test_only'),
   'orphan_posts',(SELECT count(*) FROM public.creator_content_items p
     LEFT JOIN splits.creator_role r ON r.creator_id=p.creator_id
     LEFT JOIN public.creator_profiles c ON c.id=p.creator_id
     WHERE r.creator_id IS NULL OR c.id IS NULL)),
 'unknown_creator_roles',(SELECT count(*) FROM splits.creator_role
     WHERE role IS NULL OR role NOT IN ('pool','test_only')),
 'pool_posts',(SELECT count(*) FROM public.creator_content_items p
     JOIN splits.creator_role r ON r.creator_id=p.creator_id WHERE r.role='pool'),
 'reserved_posts_counted_only',(SELECT count(*) FROM public.creator_content_items p
     JOIN splits.creator_role r ON r.creator_id=p.creator_id WHERE r.role='test_only'),
 'required_columns',(SELECT json_agg(table_schema||'.'||table_name||'.'||column_name)
   FROM information_schema.columns WHERE
    (table_schema='public' AND table_name='creator_content_items'
      AND column_name IN ('id','creator_id','social_account_id','caption','metrics_json','data_provenance'))
    OR (table_schema='public' AND table_name='creator_profiles' AND column_name IN ('id','user_id'))
    OR (table_schema='public' AND table_name='social_accounts' AND column_name IN ('id','platform'))
    OR (table_schema='splits' AND table_name='creator_role' AND column_name IN ('creator_id','role')))
)
"""
REQUIRED_COLUMNS = {
    "public.creator_content_items." + name
    for name in (
        "id",
        "creator_id",
        "social_account_id",
        "caption",
        "metrics_json",
        "data_provenance",
    )
} | {
    "public.creator_profiles.id",
    "public.creator_profiles.user_id",
    "public.social_accounts.id",
    "public.social_accounts.platform",
    "splits.creator_role.creator_id",
    "splits.creator_role.role",
}


def _query(sql: str) -> list[dict[str, Any]]:
    """Only internal SELECT/COPY-free SQL runs under explicit read-only transactions."""
    args = [
        "docker",
        "exec",
        "-e",
        "PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=120000",
        "freeze",
        "psql",
        "-X",
        "-q",
        "-tA",
        "-v",
        "ON_ERROR_STOP=1",
        "-U",
        "trainer",
        "-d",
        "brandbridge",
        "-c",
        "BEGIN READ ONLY; " + sql + "; ROLLBACK;",
    ]
    try:
        result = subprocess.run(
            args, capture_output=True, text=True, encoding="utf-8", timeout=180, check=True
        )
        # LF only: literal Unicode paragraph/line separators inside JSON are caption data.
        return [json.loads(line) for line in result.stdout.split("\n") if line.strip()]
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as error:
        raise ValueError("Frozen trainer read failed; no alternate source was used") from error


def read_pool_from_docker() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Check protection before reading text; never expose reserved caption contents."""
    preflight = _query(PREFLIGHT_QUERY)
    if len(preflight) != 1:
        raise ValueError("Source proof must contain exactly one record")
    metadata = {**preflight[0], "status": "exported"}
    validate_source_metadata(metadata)
    if set(metadata.get("required_columns") or []) != REQUIRED_COLUMNS:
        raise ValueError("Frozen source schema differs from the caption contract")
    try:
        image = subprocess.run(
            ["docker", "inspect", "--format", "{{.Image}}", "freeze"],
            capture_output=True,
            text=True,
            check=True,
            timeout=20,
        ).stdout.strip()
        image_name = subprocess.run(
            ["docker", "inspect", "--format", "{{.Config.Image}}", "freeze"],
            capture_output=True,
            text=True,
            check=True,
            timeout=20,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError("Frozen container identity could not be verified") from error
    if image_name != "brandbridge-freeze:v1" or not image.startswith("sha256:"):
        raise ValueError("Only the existing brandbridge-freeze:v1 container is allowed")
    records = _query("SELECT row_to_json(t) FROM (" + POOL_QUERY + ") t")
    if len(records) != metadata["pool_posts"]:
        raise ValueError("Frozen pool count changed or protected membership was excluded")
    if len({row.get("caption_id") for row in records}) != len(records):
        raise ValueError("Duplicate source caption IDs require source resolution")
    records = [validate_source_record(row) for row in records]
    metadata.update(
        source_name="brandbridge-freeze:v1",
        container="freeze",
        image_id=image,
        query_version="pool_caption_annotation_v1",
        selection_sql=POOL_QUERY,
        reserved_caption_contents_exported=False,
        api_calls=False,
        campaign_or_pair_labels_read=False,
        provenance_counts=dict(Counter(row["data_provenance"] for row in records)),
        platform_counts=dict(Counter(row["platform"] for row in records)),
    )
    return records, metadata
