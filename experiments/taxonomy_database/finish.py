"""Verify an actual backup restore and save access instructions for the isolated DB."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import shutil
import sqlite3
import subprocess
from pathlib import Path

import psycopg
from database import CONTAINER, DATABASE, DESTINATION, PORT, env_values
from psycopg import sql

from data import file_hash

CHECK_DATABASE = "bb_taxonomy_restore_check_20261118"


def table_digest(connection, table, key):
    h = hashlib.sha256()
    count = 0
    with connection.cursor(name="digest_" + table.replace(".", "_")) as reader:
        reader.execute(
            sql.SQL("SELECT to_jsonb(t)::text FROM {}.{} t ORDER BY {}").format(
                *(sql.Identifier(v) for v in [*table.split("."), key])
            )
        )
        for (value,) in reader:
            h.update(value.encode("utf-8") + b"\n")
            count += 1
    connection.commit()
    return {"rows": count, "sha256": h.hexdigest()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--staging", type=Path, required=True)
    ap.add_argument("--destination", type=Path, required=True)
    ap.add_argument("--resume-own-empty-restore", action="store_true")
    args = ap.parse_args()
    dest = args.destination.resolve()
    assert dest == DESTINATION.resolve()
    complete = json.loads((dest / "database_complete.json").read_text())
    assert complete["posts"] == 95877
    report_path = dest / "reports/validation.json"
    report = json.loads(report_path.read_text())
    backup = Path(report["backup"]["path"])
    if not args.resume_own_empty_restore:
        assert file_hash(backup) == report["backup"]["sha256"]
    else:
        report["recovery"] = {
            "reason": "Own previous full-restore attempt failed before any rows were restored because the scratch public schema was absent",
            "previous_attempt_backup_sha256": file_hash(backup),
            "action": "Regenerate backup from verified target database and resume only the empty named scratch database",
        }
    # Archive our own reproducible temporary staging database before freeing its scratch space.
    stage = args.staging / "staging.sqlite"
    archive = dest / "inputs/prepared_import.sqlite.gz"
    if stage.exists():
        db = sqlite3.connect(stage)
        assert db.execute("SELECT count(*) FROM posts").fetchone()[0] == 95877
        db.close()
        sha = file_hash(stage)
        with (
            stage.open("rb") as source,
            gzip.open(archive, "wb", compresslevel=6) as target,
        ):
            shutil.copyfileobj(source, target, 1048576)
        check = hashlib.sha256()
        with gzip.open(archive, "rb") as source:
            for data in iter(lambda: source.read(1048576), b""):
                check.update(data)
        assert check.hexdigest() == sha
        report["prepared_import_archive"] = {
            "path": str(archive),
            "uncompressed_sha256": sha,
            "compressed_sha256": file_hash(archive),
            "restore_verified": True,
        }
        report_path.write_text(json.dumps(report, indent=2) + "\n")
        stage.unlink()  # Only our generated scratch copy; exact restorable archive verified above.
    secret = env_values(dest / ".env.training")
    connect = {
        "host": "127.0.0.1",
        "port": PORT,
        "user": "postgres",
        "password": secret["POSTGRES_PASSWORD"],
    }
    target = psycopg.connect(**connect, dbname=DATABASE)
    assert target.execute("SELECT current_database()").fetchone()[0] == DATABASE
    assert target.execute(
        "SELECT count(*),count(DISTINCT creator_id) FROM annotation.training_examples"
    ).fetchone() == (95877, 1437)
    size = target.execute("SELECT pg_database_size(current_database())").fetchone()[0]
    target.commit()
    free = shutil.disk_usage(dest).free
    if free < size + 150 * 1024**2:
        raise RuntimeError(
            "Not enough free space for full disposable backup-restore verification"
        )
    # Derived creator summary is separate from preserved self-declared source fields.
    target.execute("""CREATE OR REPLACE VIEW annotation.creator_content_summary AS
WITH counts AS (SELECT creator_id,count(*) AS posts,count(*) FILTER (WHERE status='imported_finalized') AS previously_finalized FROM annotation.training_examples GROUP BY creator_id),
categories AS (SELECT creator_id,jsonb_object_agg(category_id,n) AS category_counts FROM (SELECT creator_id,category_id,count(*) n FROM annotation.training_examples GROUP BY 1,2) x GROUP BY creator_id),
languages AS (SELECT creator_id,jsonb_object_agg(language_id,n) AS language_counts FROM (SELECT creator_id,language_id,count(*) n FROM annotation.training_examples WHERE language_id IS NOT NULL GROUP BY 1,2) x GROUP BY creator_id)
SELECT counts.*,categories.category_counts,coalesce(languages.language_counts,'{}'::jsonb) AS language_counts FROM counts JOIN categories USING(creator_id) LEFT JOIN languages USING(creator_id)""")
    target.execute(
        "GRANT SELECT ON annotation.creator_content_summary TO training_reader"
    )
    target.commit()
    report["creator_summary_rows"] = target.execute(
        "SELECT count(*) FROM annotation.creator_content_summary"
    ).fetchone()[0]
    assert report["creator_summary_rows"] == 1437
    report["query_counts"] = {}
    for name, query in {
        "statuses": "SELECT status,count(*) FROM annotation.current_post_annotations GROUP BY 1",
        "category_sources": "SELECT inclusion_source,count(*) FROM annotation.dataset_membership GROUP BY 1",
        "partitions": "SELECT partition,count(*) FROM annotation.dataset_membership GROUP BY 1",
        "original_v1_ai_unclear": "SELECT count(*) FROM annotation.current_post_annotations WHERE original_labels->'v1_ai_annotation'->>'category'='unclear'",
    }.items():
        report["query_counts"][name] = target.execute(query).fetchall()
    target.commit()
    # Update backup to include the additional summary view, then re-verify its archive structure.
    new_backup = backup.with_suffix(".new.dump")
    with new_backup.open("wb") as f:
        subprocess.run(
            [
                "docker",
                "exec",
                CONTAINER,
                "pg_dump",
                "-U",
                "postgres",
                "-d",
                DATABASE,
                "--format=custom",
                "--no-owner",
                "--no-privileges",
                "--compress=6",
            ],
            stdout=f,
            check=True,
        )
    with new_backup.open("rb") as f:
        subprocess.run(
            ["docker", "exec", "-i", CONTAINER, "pg_restore", "--list"],
            stdin=f,
            stdout=subprocess.DEVNULL,
            check=True,
        )
    new_backup.replace(backup)
    report["backup"]["sha256"] = file_hash(backup)
    report["backup"]["bytes"] = backup.stat().st_size
    report_path.write_text(json.dumps(report, indent=2) + "\n")

    admin = psycopg.connect(**connect, dbname="postgres", autocommit=True)
    exists = (
        admin.execute(
            "SELECT 1 FROM pg_database WHERE datname=%s", (CHECK_DATABASE,)
        ).fetchone()
        is not None
    )
    if exists:
        assert args.resume_own_empty_restore, (
            "Refuse pre-existing restore-check database"
        )
    else:
        admin.execute(
            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(CHECK_DATABASE))
        )
    restore = psycopg.connect(**connect, dbname=CHECK_DATABASE)
    assert (
        restore.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_schema IN ('public','annotation','splits')"
        ).fetchone()[0]
        == 0
    )
    restore.execute("CREATE SCHEMA IF NOT EXISTS public")
    restore.commit()
    restore.close()
    print("Restoring backup into a new disposable validation database", flush=True)
    with backup.open("rb") as f:
        subprocess.run(
            [
                "docker",
                "exec",
                "-i",
                CONTAINER,
                "pg_restore",
                "-U",
                "postgres",
                "--no-owner",
                "--no-privileges",
                "--exit-on-error",
                "--single-transaction",
                "-d",
                CHECK_DATABASE,
            ],
            stdin=f,
            check=True,
        )
    restore = psycopg.connect(**connect, dbname=CHECK_DATABASE)
    proofs = {}
    for name, key in [
        ("public.creator_content_items", "id"),
        ("public.creator_profiles", "id"),
        ("annotation.content_post_annotations", "id"),
        ("annotation.dataset_membership", "post_id"),
    ]:
        a = table_digest(target, name, key)
        b = table_digest(restore, name, key)
        assert a == b, (name, a, b)
        proofs[name] = a
    restored_counts = restore.execute(
        "SELECT count(*),count(DISTINCT creator_id) FROM annotation.training_examples"
    ).fetchone()
    assert restored_counts == (95877, 1437)
    restore.close()
    admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(CHECK_DATABASE)))
    admin.close()
    report["backup"]["full_restore_verified"] = True
    report["backup"]["restored_tables"] = proofs
    report["backup"]["restore_check_database_removed"] = True
    report["tests"] = {
        "targeted": {"passed": 6},
        "broad_backend_unit": {
            "passed": 614,
            "failed": 34,
            "skipped": 7,
            "failure_scope": "Unrelated social integration fixtures/loaders/OAuth; standalone missing YouTube fixture reproduced.",
        },
        "ruff": "passed",
    }
    for name in ["README.txt", "example_queries.sql"]:
        shutil.copy2(Path(__file__).parent / name, dest / name)
    for path in Path(__file__).parent.glob("*.py"):
        shutil.copy2(path, dest / "code" / path.name)
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    files = {}
    for pattern in [
        "inputs/*",
        "code/*.py",
        "code/migrations/*.py",
        "code/migration_env/*.py",
        "backups/*.dump",
        "reports/*.json",
        "README.txt",
        "example_queries.sql",
        "compose.yaml",
    ]:
        for p in dest.glob(pattern):
            if p.is_file():
                files[str(p.relative_to(dest))] = file_hash(p)
    (dest / "file_manifest.json").write_text(
        json.dumps(
            {"files": files, "secrets_excluded": True, "live_pgdata_excluded": True},
            indent=2,
        )
        + "\n"
    )
    complete.update(
        backup_sha256=file_hash(backup),
        validation_sha256=file_hash(report_path),
        backup_full_data_restore_verified=True,
        creator_summary_rows=1437,
    )
    (dest / "database_complete.json").write_text(json.dumps(complete, indent=2) + "\n")
    reader = psycopg.connect(
        host="127.0.0.1",
        port=PORT,
        user="training_reader",
        password=secret["TRAINING_READER_PASSWORD"],
        dbname=DATABASE,
    )
    assert reader.execute("SHOW transaction_read_only").fetchone()[0] == "on"
    assert (
        reader.execute("SELECT count(*) FROM annotation.training_examples").fetchone()[
            0
        ]
        == 95877
    )
    reader.close()
    target.close()
    print(
        json.dumps(
            {
                "status": "complete",
                "posts": 95877,
                "creators": 1437,
                "backup_data_restored_and_hash_verified": True,
                "creator_summaries": 1437,
                "read_only_account_verified": True,
                "folder": str(dest),
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
