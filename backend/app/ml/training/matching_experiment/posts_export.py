"""Posts export for the Colab OLD Output01 run (M29: private Drive only, never committed).

One row per `creator_content_items` row: post id (as in dataset_v1), pseudonymised creator id,
platform, caption, the stored hashtags (exact JSON) and the worker's `source_input_hash`. Rows
are sorted by (creator_pid, post_id), so per-creator batches follow the worker's post order
(`ContentWorkerRepository.items_with_platform` orders by post id). No handle, name, email or
creator id is exported.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.output01_inputs import asset, source_input_hash
from app.ml.training.content_understanding.pseudonym import pseudonymise
from app.ml.training.matching_experiment.config import PostsExportConfig, RebuildConfig
from app.ml.training.matching_experiment.runs import sha256_file, start_run
from app.ml.training.matching_experiment.timing import require_free_disk, stage

COLUMNS = ("post_id", "creator_pid", "platform", "caption", "stored_hashtags_json", "input_hash")
SCHEMA = pa.schema([(name, pa.string()) for name in COLUMNS])
MANIFEST_FILE = "manifest.json"
SUMS_FILE = "SHA256SUMS"

POSTS_SQL = text("""
SELECT p.id AS post_id, p.creator_id, s.platform, p.caption, p.metrics_json -> 'hashtags' AS hashtags
FROM public.creator_content_items p
LEFT JOIN public.social_accounts s ON s.id = p.social_account_id
ORDER BY p.creator_id, p.id
""")


class ReadOnlyError(RuntimeError):
    """The session could not be made read-only."""


@dataclass(frozen=True)
class PostRow:
    """One exported post."""

    post_id: str
    creator_pid: str
    platform: str | None
    caption: str | None
    stored_hashtags_json: str
    input_hash: str


def read_posts(db: Session) -> list[dict[str, Any]]:
    """All posts from the local database, in a read-only transaction (host checked first)."""
    from app.ml.training.matching_experiment.db_guard import require_local

    require_local(db.get_bind().engine.url.render_as_string(hide_password=True))
    db.execute(text("SET TRANSACTION READ ONLY"))
    if db.execute(text("SHOW transaction_read_only")).scalar() != "on":
        raise ReadOnlyError("the session is not read-only")
    return [dict(r) for r in db.execute(POSTS_SQL).mappings()]


def hashtags_json(value: Any) -> str:
    """The stored hashtags as canonical JSON, so Colab gets the exact value back."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def build_rows(records: Iterable[Mapping[str, Any]], salt: bytes) -> list[PostRow]:
    """Export rows from database records, sorted by (creator_pid, post_id)."""
    rows = [PostRow(post_id=str(r["post_id"]),
                    creator_pid=pseudonymise(r["creator_id"], salt),
                    platform=None if r["platform"] is None else str(r["platform"]),
                    caption=r["caption"],
                    stored_hashtags_json=hashtags_json(r["hashtags"]),
                    input_hash=source_input_hash(r["caption"], {"hashtags": r["hashtags"]}))
            for r in records]
    return sorted(rows, key=lambda row: (row.creator_pid, row.post_id))


def summarise(rows: Sequence[PostRow]) -> dict[str, Any]:
    """Counts for the manifest: posts, creators, platforms, empty captions, hashtags present."""
    platforms = Counter(row.platform or "none" for row in rows)
    return {
        "posts": len(rows),
        "creators": len({row.creator_pid for row in rows}),
        "posts_by_platform": dict(sorted(platforms.items())),
        "caption_null": sum(row.caption is None for row in rows),
        "caption_empty": sum(row.caption is not None and not row.caption.strip() for row in rows),
        "stored_hashtags_present": sum(row.stored_hashtags_json != "null" for row in rows),
        "duplicate_post_ids": len(rows) - len({row.post_id for row in rows}),
    }


def to_table(rows: Sequence[PostRow]) -> pa.Table:
    """Rows as an Arrow table with the fixed string schema (no pandas metadata)."""
    return pa.table({name: [getattr(row, name) for row in rows] for name in COLUMNS}, schema=SCHEMA)


def write_export(rows: Sequence[PostRow], out_dir: Path, config: PostsExportConfig,
                 extra: Mapping[str, Any]) -> dict[str, Any]:
    """Write the parquet, its manifest and SHA256SUMS to `out_dir`; return the manifest."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / config.file_name
    pq.write_table(to_table(rows), path, compression=config.compression,
                   compression_level=config.compression_level, row_group_size=config.row_group_size)
    digest = sha256_file(path)
    manifest = {
        "kind": "matching_experiment_posts_export",
        "version": config.version,
        "columns": list(COLUMNS),
        "sorted_by": ["creator_pid", "post_id"],
        "preprocessing_version": asset()["version"],
        "creator_ids": "pseudonymised (HMAC-SHA256 with the content-understanding salt, not exported)",
        "counts": summarise(rows),
        "files": {config.file_name: {"sha256": digest, "bytes": path.stat().st_size}},
        **dict(extra),
    }
    (out_dir / MANIFEST_FILE).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    sums = {config.file_name: digest, MANIFEST_FILE: sha256_file(out_dir / MANIFEST_FILE)}
    (out_dir / SUMS_FILE).write_text("".join(f"{d}  {n}\n" for n, d in sorted(sums.items())), encoding="utf-8")
    return manifest


def alembic_revision(db: Session) -> str | None:
    """The database's Alembic revision (read-only)."""
    return db.execute(text("SELECT version_num FROM alembic_version")).scalar()


def run_export(session: Callable[[], AbstractContextManager[Session]], runs_root: Path,
               config: RebuildConfig, salt: bytes) -> tuple[Path, dict[str, Any]]:
    """Export all posts into a new run folder under `runs_root`; return (folder, manifest)."""
    with start_run(runs_root, "posts_export", config) as run:
        with stage("read", run.timings) as t, session() as db:
            records = read_posts(db)
            revision = alembic_revision(db)
            db.rollback()
            t.items = len(records)
        with stage("build_rows", run.timings) as t:
            rows = build_rows(records, salt)
            t.items = len(rows)
        del records
        require_free_disk(runs_root, config.disk.min_free_gb)
        with stage("write", run.timings, disk_path=runs_root) as t:
            manifest = write_export(rows, run.folder, config.posts_export,
                                    {"source": "local database (read-only)", "alembic_revision": revision})
            t.items = len(rows)
        run.metrics = {"counts": manifest["counts"], "files": manifest["files"]}
        run.outputs = [run.folder / config.posts_export.file_name]
    return run.folder, manifest


def read_export(path: Path) -> list[PostRow]:
    """Rows of an export file, in file order."""
    table = pq.read_table(Path(path), schema=SCHEMA)
    columns = {name: table.column(name).to_pylist() for name in COLUMNS}
    return [PostRow(**{name: columns[name][i] for name in COLUMNS}) for i in range(table.num_rows)]
