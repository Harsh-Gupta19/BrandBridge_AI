"""Export dataset_v1 from the LOCAL database (read-only) into a git-ignored folder.

    python -m app.ml.training.content_understanding.export --out ../data/content_understanding/dataset_v1

Reads the current annotation rows (which carry field_state_v1), the posts, the platform,
the creator profile split and the prose-group view. Never writes to the database; refuses
any host that is not local. Prints counts only (no captions, no test labels).
"""

import argparse
import json
import subprocess
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pandas as pd
from sqlalchemy import Connection, create_engine, text

from app.ml.training.content_understanding import ENCODER_NAME, ENCODER_REVISION
from app.ml.training.content_understanding.dataset_io import (
    MANIFEST_FILE,
    exported_at_now,
    frame_sha256,
    read_manifest,
    split_parts,
    write_dataset,
)
from app.ml.training.content_understanding.dataset_rows import DATASET_VERSION, build_rows
from app.ml.training.content_understanding.field_state import VERSION as FIELD_STATE_VERSION
from app.ml.training.content_understanding.pseudonym import load_or_create_salt
from app.ml.training.content_understanding.taxonomy import TAXONOMY_FILE, TAXONOMY_SHA256

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
FIELD_STATE_RUN = "freeze_prep_2026-11-26_field_state"

EXPORT_SQL = text("""
SELECT a.post_id, p.creator_id, s.platform, p.data_provenance, cp.ml_split, p.caption,
       p.published_at, p.metrics_json, m.prose_group_id, m.crosses_profile_splits,
       a.status, pre.status AS pre_freeze_status, a.run_id, a.category_id, a.subcategory_id, a.subject_tag_ids,
       a.editorial_format_ids, a.intent_id, a.commercial_intent_id, a.language_id,
       jsonb_build_object('field_review', a.field_metadata->'field_review',
                          'field_state', a.field_metadata->'field_state') AS field_metadata
FROM annotation.content_post_annotations a
JOIN public.creator_content_items p ON p.id = a.post_id
JOIN public.creator_profiles cp ON cp.id = p.creator_id
LEFT JOIN public.social_accounts s ON s.id = p.social_account_id
LEFT JOIN public.content_item_prose_metadata m ON m.post_id = a.post_id
LEFT JOIN LATERAL (
    SELECT h.status FROM annotation.content_post_annotations h
    WHERE h.post_id = a.post_id AND h.run_id NOT LIKE 'freeze_prep_2026-11-26%'
    ORDER BY h.id DESC LIMIT 1
) pre ON true
WHERE a.is_current
ORDER BY a.post_id
""")


def read_records(conn: Connection) -> list[dict[str, Any]]:
    conn.execute(text("SET TRANSACTION READ ONLY"))
    return [dict(r) for r in conn.execute(EXPORT_SQL).mappings()]


def git_state(repo: Path) -> dict[str, Any]:
    def run(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=repo, capture_output=True, text=True, check=True
        ).stdout.strip()

    return {"git_sha": run("rev-parse", "HEAD"), "git_dirty": bool(run("status", "--porcelain"))}


def verify_unchanged_labels(
    rows: list[dict[str, Any]], old: dict[str, Any]
) -> dict[str, dict[str, str]]:
    """Rows without the columns added since `old` must serialise to the old files' bytes.

    This proves every label, field-state and mask column is unchanged (and that the database
    still holds the exported state) without opening the sealed test file.
    """
    frame = pd.DataFrame(rows)
    added = [c for c in frame.columns if c not in old["columns"]]
    previous = frame[old["columns"]]
    for name, part in split_parts(previous).items():
        if frame_sha256(part) != old["files"][name]["sha256"]:
            raise SystemExit(f"{name}: rebuilt rows differ from the current dataset; not replaced")
    return {
        "added_columns": added,
        "files": {n: {"sha256": f["sha256"], "rows": f["rows"]} for n, f in old["files"].items()},
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument(
        "--replace-verified",
        action="store_true",
        help="re-export an existing dataset with added columns only; refuses if any existing "
        "column (labels, states, masks included) would change; old files go to superseded/",
    )
    args = parser.parse_args(argv)

    from app.core.config import settings

    url = settings.database_url
    if urlsplit(url.replace("+psycopg", "")).hostname not in LOCAL_HOSTS:
        raise SystemExit("Only a local database can be exported")
    old = read_manifest(args.out) if args.replace_verified else None
    exported_at = (
        datetime.fromisoformat(old["exported_at"]).astimezone(UTC) if old else exported_at_now()
    )
    with create_engine(url).connect() as conn:
        records = read_records(conn)
    not_on_run = sum(r["field_metadata"]["field_state"] is None for r in records)
    if not_on_run:
        raise SystemExit(f"{not_on_run} current rows have no field_state; run the freeze prep")
    rows = build_rows(records, load_or_create_salt(), exported_at)
    extra: dict[str, Any] = {}
    if old:
        extra["supersedes"] = verify_unchanged_labels(rows, old)
        extra["supersedes"]["exported_at"] = old["exported_at"]
        extra["re_exported_at"] = exported_at_now().isoformat()
        archive = args.out / "superseded" / old["exported_at"].replace(":", "")
        archive.mkdir(parents=True)
        for name in [*old["files"], MANIFEST_FILE]:
            (args.out / name).rename(archive / name)
    repo = Path(__file__).resolve().parents[5]
    manifest = write_dataset(
        rows,
        args.out,
        {
            "dataset_version": DATASET_VERSION,
            "exported_at": exported_at.isoformat(),
            **extra,
            "source": "local PostgreSQL: annotation.content_post_annotations (current rows)",
            "field_state_version": FIELD_STATE_VERSION,
            "field_state_run_id": FIELD_STATE_RUN,
            "split_source": "creator_profiles.ml_split",
            "taxonomy_file": TAXONOMY_FILE.name,
            "taxonomy_sha256": TAXONOMY_SHA256,
            "encoder": f"{ENCODER_NAME}@{ENCODER_REVISION}",
            "creator_ids": "pseudonymised (HMAC-SHA256, local salt not exported)",
            **git_state(repo),
        },
    )
    print(
        json.dumps(
            {
                "out": str(args.out),
                "rows": len(rows),
                "by_split": dict(Counter(r["split"] for r in rows)),
                "files": {k: v["rows"] for k, v in manifest["files"].items()},
                "replaced_with_added_columns": extra.get("supersedes", {}).get("added_columns"),
                "git_dirty": manifest["git_dirty"],
            },
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
