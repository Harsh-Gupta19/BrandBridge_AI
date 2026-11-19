"""Build only an explicitly named local training database, never the frozen source."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path

import models
import psycopg
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from psycopg import sql
from psycopg.types.json import Jsonb

from data import SPLIT, TAXONOMY, file_hash, script_of

REPO = Path(__file__).resolve().parents[2]
CONTAINER = "brandbridge_taxonomy_training_v1"
PORT = 5436
DATABASE = "brandbridge_annotation_training"
DESTINATION = Path(
    "/Users/mohitgupta1989/Documents/00. ePGD AI and DS/06. AI in Practise/BrandBridge_Taxonomy_Database_v1_Final_Holder"
)
SOURCE_ENV = Path(
    "/Users/mohitgupta1989/local_projects/Docker_Data_Final_01/Docker_Image_Data/brandbridge_share_v2/.env.freeze"
)


def run(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def env_values(path):
    values = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("\"'")
    return values


def migration_config(connection):
    cfg = Config()
    cfg.set_main_option("path_separator", "os")
    cfg.set_main_option(
        "script_location", str(REPO / "experiments/taxonomy_database/migration_env")
    )
    cfg.set_main_option(
        "version_locations", str(REPO / "backend/alembic/versions/annotation_training")
    )
    cfg.attributes["connection"] = connection
    return cfg


def migrate(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS annotation")
        command.upgrade(migration_config(conn), "head")


def validate_migration(engine):
    """Real PostgreSQL upgrade/down/upgrade and schema/model drift check."""
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS annotation")
        cfg = migration_config(conn)
        command.upgrade(cfg, "head")
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")

        def include(obj, name, type_, reflected, compare_to):
            if type_ == "table":
                return obj.schema == "annotation" and name != "alembic_version"
            return True

        conn.exec_driver_sql("SET LOCAL search_path = pg_catalog")
        ctx = MigrationContext.configure(
            conn,
            opts={
                "include_schemas": True,
                "include_object": include,
                "include_name": lambda name, type_, parents: (
                    type_ != "schema" or name == "annotation"
                ),
                "compare_type": True,
                "compare_server_default": True,
            },
        )
        changes = compare_metadata(ctx, models.metadata)
        if changes:
            raise ValueError(f"Training models/migration drift: {changes}")
    return {"upgrade_downgrade_upgrade": True, "autogenerate_differences": 0}


def copy_table(src, dst, name, where, args, staged=None):
    schema = "splits" if name == "creator_role" else "public"
    columns = src.execute(
        "SELECT column_name,udt_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position",
        (schema, name),
    ).fetchall()
    names = [c[0] for c in columns]
    json_indexes = [i for i, (_, t) in enumerate(columns) if t == "jsonb"]
    query = sql.SQL("SELECT {} FROM {}.{} WHERE ").format(
        sql.SQL(",").join(map(sql.Identifier, names)),
        sql.Identifier(schema),
        sql.Identifier(name),
    ) + sql.SQL(where)
    scripts = {}
    expected = staged or {}
    count = 0
    with src.cursor(name="pool_copy_" + name) as reader:
        reader.execute(query, args)
        statement = sql.SQL("COPY {}.{} ({}) FROM STDIN").format(
            sql.Identifier(schema),
            sql.Identifier(name),
            sql.SQL(",").join(map(sql.Identifier, names)),
        )
        with dst.cursor().copy(statement) as copy:
            for record in reader:
                values = list(record)
                row = dict(zip(names, record))
                if name == "creator_content_items":
                    i = str(row["id"])
                    x = expected[i]
                    import hashlib

                    if (
                        hashlib.sha256(row["caption"].encode()).hexdigest()
                        != x["caption_sha256"]
                    ):
                        raise ValueError(
                            "Live v2 caption differs from frozen annotation snapshot"
                        )
                    assert str(row["creator_id"]) == x["creator_id"]
                    assert row["metrics_json"].get("content_category") == x[
                        "original_features"
                    ].get("category")
                    scripts[i] = script_of(row["caption"])
                if name == "social_accounts":
                    assert (
                        row["profile_kind"] == "CREATOR"
                        and row["token_ciphertext"] is None
                    ), "Refuse tokens or brand accounts"
                if name == "users":
                    assert (
                        row["email"].endswith("@frozen.local")
                        and row["hashed_password"] == "FROZEN"
                    ), "Refuse non-frozen identity data"
                for i in json_indexes:
                    if values[i] is not None:
                        values[i] = Jsonb(values[i])
                copy.write_row(values)
                count += 1
    return count, scripts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--staging", required=True, type=Path)
    ap.add_argument("--destination", required=True, type=Path)
    args = ap.parse_args()
    dest = args.destination.resolve()
    if dest != DESTINATION.resolve():
        raise ValueError("Explicit destination mismatch")
    prep = json.loads((args.staging / "preparation_report.json").read_text())
    assert prep["selected_posts"] == 95877
    dest.mkdir(parents=True, exist_ok=True)
    if (dest / "database_complete.json").exists():
        raise ValueError("Completed database exists; refusing overwrite")
    for name in ["inputs", "backups", "reports", "init-empty", "postgres-data", "code"]:
        (dest / name).mkdir(exist_ok=True)
    secrets_file = dest / ".env.training"
    if not secrets_file.exists():
        with secrets_file.open("x") as f:
            f.write(
                "POSTGRES_PASSWORD="
                + secrets.token_urlsafe(32)
                + "\nTRAINING_READER_PASSWORD="
                + secrets.token_urlsafe(32)
                + "\n"
            )
        os.chmod(secrets_file, 0o600)
    secret = env_values(secrets_file)
    state_path = dest / "reports/build_state.json"
    state = (
        json.loads(state_path.read_text())
        if state_path.exists()
        else {"preparation_sha256": file_hash(args.staging / "preparation_report.json")}
    )
    assert state["preparation_sha256"] == file_hash(
        args.staging / "preparation_report.json"
    )

    def checkpoint(key, value):
        state[key] = value
        state_path.write_text(json.dumps(state, indent=2) + "\n")
        print("Completed stage: " + key, flush=True)

    checkpoint("initialized", True)
    compose = """name: brandbridge-taxonomy-training-v1
services:
  training:
    image: brandbridge-freeze:v2
    pull_policy: never
    container_name: brandbridge_taxonomy_training_v1
    env_file: .env.training
    environment:
      POSTGRES_DB: brandbridge_annotation_training
    ports:
      - "127.0.0.1:5436:5432"
    volumes:
      - ./postgres-data:/var/lib/postgresql/data
      - ./init-empty:/docker-entrypoint-initdb.d:ro
    command: ["postgres", "-c", "shared_buffers=64MB", "-c", "max_wal_size=128MB", "-c", "min_wal_size=32MB", "-c", "wal_level=minimal", "-c", "max_wal_senders=0"]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres -d brandbridge_annotation_training"]
      interval: 5s
      timeout: 5s
      retries: 20
    restart: unless-stopped
"""
    (dest / "compose.yaml").write_text(compose)
    (dest / ".gitignore").write_text(
        ".env.training\npostgres-data/\nbackups/\ninputs/\n"
    )
    # Save exact preparation artifacts and code, but no source credentials.
    for name in [
        "taxonomy.json",
        "preparation_report.json",
        "mapped_selection.jsonl.gz",
    ]:
        shutil.copy2(args.staging / name, dest / "inputs" / name)
    for name in ["data.py", "models.py", "prepare.py", "database.py"]:
        shutil.copy2(Path(__file__).parent / name, dest / "code" / name)
    shutil.copytree(
        REPO / "experiments/taxonomy_database/migration_env",
        dest / "code/migration_env",
        dirs_exist_ok=True,
    )
    shutil.copytree(
        REPO / "backend/alembic/versions/annotation_training",
        dest / "code/migrations",
        dirs_exist_ok=True,
    )
    run(
        ["docker", "compose", "-f", str(dest / "compose.yaml"), "up", "-d"],
        stdout=subprocess.DEVNULL,
    )
    connect_args = {
        "host": "127.0.0.1",
        "port": PORT,
        "user": "postgres",
        "password": secret["POSTGRES_PASSWORD"],
        "dbname": DATABASE,
    }
    for attempt in range(40):
        try:
            dst = psycopg.connect(**connect_args)
            break
        except psycopg.OperationalError:
            if attempt == 39:
                raise
            time.sleep(1)
    assert dst.execute("SELECT current_database()").fetchone()[0] == DATABASE
    if not state.get("schema_restored"):
        assert (
            dst.execute(
                "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'"
            ).fetchone()[0]
            == 0
        ), "Refuse nonempty destination; no destructive reset"
        schema = dest / "inputs/v2_source_schema.sql"
        with schema.open("wb") as f:
            run(
                [
                    "docker",
                    "exec",
                    "freeze_v2",
                    "pg_dump",
                    "-U",
                    "postgres",
                    "-d",
                    "brandbridge",
                    "--schema-only",
                    "--no-owner",
                    "--no-privileges",
                    "--schema=public",
                    "--schema=splits",
                ],
                stdout=f,
            )
        # pg_dump schema selection excludes extension creation; vector is required by source DDL.
        dst.execute("CREATE EXTENSION IF NOT EXISTS vector")
        dst.commit()
        run(
            [
                "docker",
                "exec",
                "-i",
                CONTAINER,
                "psql",
                "--single-transaction",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                "postgres",
                "-d",
                DATABASE,
            ],
            input=schema.read_bytes().replace(
                b"CREATE SCHEMA public;", b"CREATE SCHEMA IF NOT EXISTS public;"
            ),
            stdout=subprocess.DEVNULL,
        )
        checkpoint("schema_restored", file_hash(dest / "inputs/v2_source_schema.sql"))
    source_secret = env_values(SOURCE_ENV)
    src = psycopg.connect(
        host="127.0.0.1",
        port=5435,
        user="trainer",
        password=source_secret["TRAINER_PASSWORD"],
        dbname="brandbridge",
    )
    src.execute("BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    assert src.execute("SHOW transaction_read_only").fetchone()[0] == "on"
    frozen_meta = src.execute(
        "SELECT current_user, current_database(), (SELECT version_num FROM public.alembic_version)"
    ).fetchone()
    assert frozen_meta[0] == "trainer"
    staging = sqlite3.connect(args.staging / "staging.sqlite")
    records = {}
    for i, e in staging.execute("SELECT id,effective FROM posts"):
        value = json.loads(e)
        records[i] = {
            k: value[k] for k in ["creator_id", "caption_sha256", "original_features"]
        }
    ids = list(records)
    creators = sorted({x["creator_id"] for x in records.values()})
    assert len(creators) == 1437 and len(ids) == 95877
    # Positive role proof plus linked-user exclusion, without reading protected captions.
    safe = src.execute(
        """SELECT c.id::text,c.user_id::text FROM public.creator_profiles c
+ JOIN splits.creator_role r ON r.creator_id=c.id WHERE c.id=ANY(%s::uuid[]) AND r.role='pool'
+ AND NOT EXISTS (SELECT 1 FROM public.creator_profiles other_c JOIN splits.creator_role other_r ON other_r.creator_id=other_c.id WHERE other_c.user_id=c.user_id AND other_r.role='test_only')""".replace(
            "\n+", "\n"
        ),
        (creators,),
    ).fetchall()
    assert {x[0] for x in safe} == set(creators)
    users = sorted({x[1] for x in safe})
    accounts = [
        str(x[0])
        for x in src.execute(
            "SELECT DISTINCT social_account_id FROM public.creator_content_items WHERE id=ANY(%s::uuid[]) AND social_account_id IS NOT NULL",
            (ids,),
        )
    ]
    if not state.get("source_loaded"):
        copied = {}
        for name, where, params in [
            ("users", "id=ANY(%s::uuid[])", (users,)),
            ("creator_profiles", "id=ANY(%s::uuid[])", (creators,)),
            (
                "social_accounts",
                "id=ANY(%s::uuid[]) AND profile_id=ANY(%s::uuid[]) AND profile_kind='CREATOR'",
                (accounts, creators),
            ),
            ("creator_content_items", "id=ANY(%s::uuid[])", (ids,)),
            ("creator_role", "creator_id=ANY(%s::uuid[]) AND role='pool'", (creators,)),
        ]:
            copied[name], scripts = copy_table(src, dst, name, where, params, records)
            if name == "creator_content_items":
                script_values = scripts
        assert (
            copied["creator_content_items"] == 95877
            and copied["creator_profiles"] == 1437
            and copied["social_accounts"] == len(accounts)
        )
        dst.commit()
        checkpoint("source_loaded", copied)
    else:
        copied = state["source_loaded"]
        script_values = {}
        import hashlib

        with dst.cursor(name="verify_resume_source") as reader:
            reader.execute(
                "SELECT id,creator_id,caption FROM public.creator_content_items"
            )
            for pid, cid, caption in reader:
                x = records[str(pid)]
                assert (
                    str(cid) == x["creator_id"]
                    and hashlib.sha256(caption.encode()).hexdigest()
                    == x["caption_sha256"]
                )
                script_values[str(pid)] = script_of(caption)
        assert len(script_values) == 95877
    dst.commit()  # Release verification read locks before migration round-trip.
    src.rollback()
    src.close()
    url = sa.URL.create(
        "postgresql+psycopg",
        username="postgres",
        password=secret["POSTGRES_PASSWORD"],
        host="127.0.0.1",
        port=PORT,
        database=DATABASE,
    )
    engine = sa.create_engine(url)
    migration_proof = validate_migration(engine)
    checkpoint("migration_validated", migration_proof)
    taxonomy = json.loads((dest / "inputs/taxonomy.json").read_text())
    import_id = "workbook_import_20261118_v1"
    with engine.begin() as conn:
        conn.execute(
            models.taxonomy_versions.insert(),
            {
                "id": TAXONOMY,
                "display_version": "v1.0",
                "source_sha256": taxonomy["source_sha256"],
                "definition": {k: v for k, v in taxonomy.items() if k != "terms"},
            },
        )
        conn.execute(models.terms.insert(), taxonomy["terms"])
        conn.execute(
            models.runs.insert(),
            {
                "id": import_id,
                "taxonomy_id": TAXONOMY,
                "source": "WORKBOOK_MAPPING",
                "config": {
                    "source_hashes": prep["source_sha256"],
                    "assumed_correct_not_verified_human": True,
                    "language_policy": "imported workbook hi-latn to Hinglish retained as mapping, not independent language verification",
                    "source_frozen_schema": frozen_meta[2],
                    "no_model_training": True,
                },
            },
        )
        batch = []
        members = []
        for i, mapped, labels, effective, part in staging.execute(
            "SELECT id,mapped,labels,effective,partition FROM posts ORDER BY id"
        ):
            m = json.loads(mapped)
            labels = json.loads(labels)
            x = json.loads(effective)
            fieldmeta = {
                k: {"source": v, "human_verified": False}
                for k, v in x["field_sources"].items()
            }
            fieldmeta.update(
                {
                    "category": {
                        "source": m["category_source"],
                        "human_verified": False,
                    },
                    "subcategory": {
                        "source": m["subcategory_method"],
                        "human_verified": False,
                    },
                    "subject_tags": {"source": "WEAK_RULE", "human_verified": False},
                    "editorial_formats": {
                        "source": "WEAK_RULE",
                        "human_verified": False,
                    },
                    "commercial_intent": {
                        "source": "WEAK_RULE",
                        "human_verified": False,
                    },
                    "language_group": {
                        "source": "WORKBOOK_MAPPING",
                        "human_verified": False,
                    },
                    "script": {"source": "UNICODE_RULE", "human_verified": False},
                }
            )
            batch.append(
                dict(
                    post_id=i,
                    run_id=import_id,
                    taxonomy_id=TAXONOMY,
                    caption_sha256=x["caption_sha256"],
                    **labels,
                    topics=x["features"].get("topics"),
                    hashtags=x["hashtags"],
                    language_detail=m["language_detail"] or None,
                    script=script_values[i],
                    original_style=x["features"].get("style"),
                    original_purpose=x["features"].get("purpose"),
                    intended_audience=x["features"].get("intended_audience"),
                    status="imported_finalized"
                    if x["finalized"]
                    else "imported_partial",
                    is_current=True,
                    field_metadata=fieldmeta,
                    original_labels={
                        "v1_category": x["v1_category"],
                        "v2_features": x["original_features"],
                        "effective_features": x["features"],
                        "v1_ai_annotation": x["v1_ai_annotation"],
                        "ai_annotation_metadata": x["ai_annotation_metadata"],
                        "field_sources": x["field_sources"],
                    },
                    mapping_metadata=m,
                )
            )
            members.append(
                {
                    "post_id": i,
                    "creator_id": x["creator_id"],
                    "identity_group": x["identity_group"],
                    "partition": part,
                    "inclusion_source": "inferred_from_subcategory"
                    if m["category_source"] == "inferred_from_subcategory"
                    else "v2_category",
                    "data_provenance": x["data_provenance"],
                    "explored": True,
                    "split_version": SPLIT,
                }
            )
            if len(batch) == 500:
                conn.execute(models.annotations.insert(), batch)
                conn.execute(models.membership.insert(), members)
                batch = []
                members = []
        if batch:
            conn.execute(models.annotations.insert(), batch)
            conn.execute(models.membership.insert(), members)
    staging.close()
    # Terms and hierarchy are validated in SQL too; this also verifies all current imported values.
    invalid = dst.execute(
        """SELECT count(*) FROM annotation.content_post_annotations a
+ LEFT JOIN annotation.content_taxonomy_terms c ON c.taxonomy_id=a.taxonomy_id AND c.kind='category' AND c.id=a.category_id
+ LEFT JOIN annotation.content_taxonomy_terms s ON s.taxonomy_id=a.taxonomy_id AND s.kind='subcategory' AND s.id=a.subcategory_id
+ WHERE c.id IS NULL OR (a.subcategory_id IS NOT NULL AND (s.id IS NULL OR s.parent_id<>a.category_id))""".replace(
            "\n+", "\n"
        )
    ).fetchone()[0]
    assert invalid == 0
    leakage = dst.execute(
        "SELECT count(*) FROM (SELECT p.caption FROM public.creator_content_items p JOIN annotation.dataset_membership d ON d.post_id=p.id GROUP BY p.caption HAVING count(DISTINCT d.partition)>1) x"
    ).fetchone()[0]
    assert leakage == 0
    identity_leak = dst.execute(
        "SELECT count(*) FROM (SELECT identity_group FROM annotation.dataset_membership GROUP BY identity_group HAVING count(DISTINCT partition)>1) x"
    ).fetchone()[0]
    assert identity_leak == 0
    # Views keep one simple read interface without putting AI writes in adapter-owned tables.
    dst.execute(
        "CREATE VIEW annotation.current_post_annotations AS SELECT * FROM annotation.content_post_annotations WHERE is_current"
    )
    dst.execute(
        """CREATE VIEW annotation.training_examples AS SELECT p.id AS post_id,p.creator_id,p.caption,p.transcript,a.category_id,a.subcategory_id,a.secondary_category_id,a.secondary_subcategory_id,a.subject_tag_ids,a.editorial_format_ids,a.topics,a.hashtags,a.intent_id,a.commercial_intent_id,a.language_id,a.language_detail,a.script,a.original_style,a.original_purpose,a.intended_audience,a.status,a.field_metadata,a.original_labels,a.mapping_metadata,a.caption_sha256,a.taxonomy_id,d.partition,d.inclusion_source,d.data_provenance,d.explored FROM public.creator_content_items p JOIN annotation.current_post_annotations a ON a.post_id=p.id JOIN annotation.dataset_membership d ON d.post_id=p.id"""
    )
    # A read-only account for inspection/training; administrative credentials stay local.
    dst.execute(
        sql.SQL("CREATE ROLE training_reader LOGIN PASSWORD {}").format(
            sql.Literal(secret["TRAINING_READER_PASSWORD"])
        )
    )
    dst.execute(
        "GRANT CONNECT ON DATABASE brandbridge_annotation_training TO training_reader"
    )
    dst.execute("GRANT USAGE ON SCHEMA public,splits,annotation TO training_reader")
    dst.execute(
        "GRANT SELECT ON ALL TABLES IN SCHEMA public,splits,annotation TO training_reader"
    )
    dst.execute("ALTER ROLE training_reader SET default_transaction_read_only=on")
    dst.commit()
    actual = dst.execute(
        "SELECT count(*),count(DISTINCT creator_id) FROM annotation.training_examples"
    ).fetchone()
    assert actual == (95877, 1437)
    assert (
        dst.execute(
            "SELECT count(*) FROM splits.creator_role WHERE role<>'pool'"
        ).fetchone()[0]
        == 0
    )
    assert (
        dst.execute(
            "SELECT count(*) FROM public.creator_content_items WHERE id NOT IN (SELECT post_id FROM annotation.dataset_membership)"
        ).fetchone()[0]
        == 0
    )
    kinds = dict(
        dst.execute(
            "SELECT kind,count(*) FROM annotation.content_taxonomy_terms GROUP BY kind"
        ).fetchall()
    )
    output = dict(
        prep,
        migration=migration_proof,
        copied_source_tables=copied,
        taxonomy_terms=kinds,
        source_access="trainer repeatable-read READ ONLY; source data never changed",
        target_database=DATABASE,
        target_port=PORT,
        validation={
            "posts": actual[0],
            "creators": actual[1],
            "invalid_category_hierarchies": invalid,
            "duplicate_caption_partition_leaks": leakage,
            "identity_partition_leaks": identity_leak,
            "protected_posts": 0,
        },
        preserved_source_organic_or_sponsored=True,
        production_database_changed=False,
        model_training_performed=False,
    )
    (dest / "reports/validation.json").write_text(json.dumps(output, indent=2) + "\n")
    dst.execute("CHECKPOINT")
    dst.commit()
    backup = dest / "backups/brandbridge_annotation_training_v1.dump"
    with backup.open("wb") as f:
        run(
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
        )
    with backup.open("rb") as f:
        run(
            ["docker", "exec", "-i", CONTAINER, "pg_restore", "--list"],
            stdin=f,
            stdout=subprocess.DEVNULL,
        )
    output["backup"] = {
        "path": str(backup),
        "sha256": file_hash(backup),
        "bytes": backup.stat().st_size,
        "archive_toc_verified": True,
    }
    (dest / "reports/validation.json").write_text(json.dumps(output, indent=2) + "\n")
    (dest / "database_complete.json").write_text(
        json.dumps(
            {
                "status": "complete",
                "database": DATABASE,
                "posts": 95877,
                "creators": 1437,
                "backup_sha256": file_hash(backup),
                "validation_sha256": file_hash(dest / "reports/validation.json"),
            },
            indent=2,
        )
        + "\n"
    )
    dst.close()
    engine.dispose()
    print(json.dumps(output), flush=True)


if __name__ == "__main__":
    main()
