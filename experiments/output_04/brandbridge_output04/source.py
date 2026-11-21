"""Phase3-only, allowlisted, READ ONLY snapshot; captions and vectors never logged."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from uuid import UUID

import numpy as np
import pyarrow.parquet as pq
import sqlalchemy as sa
from app.core.output01_inputs import source_input_hash
from app.ml.inference.output01_ac_assets import verify_assets

from experiments.output_01.portable.brandbridge_output01.preprocessing import (
    prepare,
    sha,
)
from tools.output01_viewer.repository import ReadRepository

from .config import REVISION

TABLES = [
    "creator_content_items",
    "content_item_predictions",
    "research.content_item_embeddings",
    "content_item_human_labels",
    "research.content_item_review_queue",
    "content_model_versions",
]


def snapshot(config, url, bundle, encoder):
    """No training DB/workbook/Test package or source fallback exists in this adapter."""
    metadata = verify_assets(bundle, encoder)
    repository = ReadRepository(url)
    rows = []
    vectors = []
    fingerprint = hashlib.sha256()
    source_keys = Counter()
    try:
        repository.validate(metadata["model_version"])
        with repository.read() as c:
            before = {t: c.scalar(sa.text("SELECT count(*) FROM " + t)) for t in TABLES}
            policy = repository.policy()
            creators = repository._metadata(c, policy)
            allowed_creators = [UUID(str(r["id"])) for r in creators]
            original_policy = json.loads(repository.policy_path.read_text())
            allowed = [
                UUID(i)
                for i in original_policy["allowed_post_ids"]
                if i not in policy["excluded"]
            ]
            sql = sa.text("""SELECT i.id::text,i.creator_id::text,i.caption,i.metrics_json,
                i.data_provenance,s.platform,encode(p.input_sha256,'hex') AS input_hash,p.status,p.category_id,
                p.subcategory_id,p.subject_tags,p.gate_reason,p.error_code,p.truncated,p.original_token_count,
                CASE WHEN p.category_id=ANY(CAST(:categories AS text[])) THEN e.embedding::text END AS embedding,
                CASE WHEN e.id IS NOT NULL THEN m.encoder_id END AS encoder_id,
                CASE WHEN e.id IS NOT NULL THEN m.encoder_revision END AS encoder_revision
                FROM creator_content_items i
                LEFT JOIN social_accounts s ON s.id=i.social_account_id
                LEFT JOIN content_model_versions m ON m.model_version=:version AND m.encoder_revision=:revision
                LEFT JOIN content_item_predictions p ON p.content_item_id=i.id AND p.model_version_id=m.id
                LEFT JOIN research.content_item_embeddings e ON e.content_item_id=i.id AND e.input_sha256=p.input_sha256 AND e.model_version_id=m.id
                WHERE i.creator_id=ANY(CAST(:creators AS uuid[])) AND i.id=ANY(CAST(:ids AS uuid[]))
                ORDER BY i.id,p.id""")
            result = c.execution_options(stream_results=True).execute(
                sql,
                {
                    "version": metadata["model_version"],
                    "revision": REVISION,
                    "creators": allowed_creators,
                    "ids": allowed,
                    "categories": config["categories"],
                },
            )
            seen = set()
            for item in result.mappings():
                metrics = item["metrics_json"] or {}
                current_hash = source_input_hash(item["caption"], metrics)
                if item["input_hash"] != current_hash:
                    continue  # Historical revision; never a current vector substitute.
                identity = item["id"]
                if identity in seen:
                    raise ValueError("Duplicate matching current prediction/vector")
                seen.add(identity)
                provenance = str(item["data_provenance"]).lower()
                row = {
                    "post_id": identity,
                    "creator_id": item["creator_id"],
                    "caption": item["caption"],
                    "platform": item["platform"],
                    "provenance": provenance,
                    "category": item["category_id"],
                    "subcategory": item["subcategory_id"],
                    "subject_tags": [x["id"] for x in item["subject_tags"]],
                    "status": item["status"],
                    "truncated": item["truncated"],
                    "original_token_count": item["original_token_count"],
                    "source_category": metrics.get("content_category"),
                    "source_categories": metrics.get("content_categories"),
                    "source_tags": None,
                    "language": metrics.get("language_group")
                    or metrics.get("caption_language")
                    or "unknown",
                    "input_hash": current_hash,
                }
                # No inferred source tags from free-form topics; do not fabricate availability.
                for key in ["subject_tag_ids", "subject_tags"]:
                    if key in metrics:
                        source_keys[key] += 1
                if item["status"] == "completed":
                    pre = prepare(
                        item["caption"],
                        metrics.get("hashtags"),
                        metadata["preprocessing"],
                    )
                    row.update(
                        model_text_hash=sha(pre["model_text"]),
                        body=pre["body"],
                        hashtags=pre["hashtags"],
                    )
                    if item["embedding"] is None:
                        row.update(
                            vector_index=None,
                            reason="outside_pilot_category"
                            if row["category"] not in config["categories"]
                            else "missing_current_embedding",
                        )
                    else:
                        if (
                            item["encoder_revision"] != REVISION
                            or item["encoder_id"] != "intfloat/multilingual-e5-small"
                        ):
                            raise ValueError("Embedding model identity mismatch")
                        vector = np.asarray(
                            json.loads(item["embedding"]), dtype=np.float32
                        )
                        if (
                            vector.shape != (384,)
                            or not np.isfinite(vector).all()
                            or not np.isclose(np.linalg.norm(vector), 1, atol=1e-3)
                        ):
                            raise ValueError("Invalid stored embedding")
                        row.update(vector_index=len(vectors), reason="")
                        vectors.append(vector)
                else:
                    row.update(
                        vector_index=None,
                        reason=item["gate_reason"]
                        or item["error_code"]
                        or item["status"],
                        body="",
                        hashtags=[],
                        model_text_hash=None,
                    )
                fingerprint.update(
                    json.dumps(
                        [identity, current_hash, row["category"], row["status"]],
                        sort_keys=True,
                    ).encode()
                )
                rows.append(row)
            result.close()
            c.execution_options(stream_results=False)
            after = {t: c.scalar(sa.text("SELECT count(*) FROM " + t)) for t in TABLES}
            if before != after:
                raise ValueError(
                    "Database row counts changed during read-only snapshot; inspect concurrent activity"
                )
            database = {
                "database": c.scalar(sa.text("SELECT current_database()")),
                "port": 55440,
                "read_only": c.scalar(sa.text("SHOW transaction_read_only")),
                "migration": c.scalar(
                    sa.text("SELECT version_num FROM alembic_version")
                ),
                "before": before,
                "after": after,
            }
    finally:
        repository.close()
    # Optional local Output03 file; filter at Arrow read BEFORE reading any columns.
    language_path = (
        Path(config["language_file"]) if config.get("language_file") else None
    )
    language_matches = 0
    if language_path and language_path.is_file() and rows:
        table = pq.read_table(
            language_path,
            columns=["post_id", "raw_caption", "language_group", "model_version"],
            filters=[("post_id", "in", [r["post_id"] for r in rows])],
        )
        language = {r["post_id"]: r for r in table.to_pylist()}
        for row in rows:
            label = language.get(row["post_id"])
            if label and label["raw_caption"] == row["caption"]:
                row["language"] = label["language_group"]
                row["language_model_version"] = label["model_version"]
                language_matches += 1
    return (
        rows,
        np.stack(vectors) if vectors else np.empty((0, 384), dtype=np.float32),
        metadata,
        {
            "database": database,
            "posts": len(rows),
            "statuses": dict(Counter(r["status"] for r in rows)),
            "provenance": dict(Counter(r["provenance"] for r in rows)),
            "input_fingerprint": fingerprint.hexdigest(),
            "source_tag_fields": dict(source_keys),
            "source_tags": "Unavailable until an evidenced Train/Validation source field is identified in this same DB; no other DB/package read.",
            "output03_language_matches": language_matches,
            "post_reencoding": 0,
            "test_accessed": False,
            "external_unseen_accessed": False,
        },
    )
