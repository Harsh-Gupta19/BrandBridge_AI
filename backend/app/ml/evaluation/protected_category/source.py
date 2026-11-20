"""Explicit trainer-only source export. No application fallback or Docker mutations."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path

from .common import digest, json_verified, now, write_verified

QUERY_VERSION = "caption_source_readonly_v1"
POOL_SELECT = """SELECT p.id::text AS post_id,p.creator_id::text AS creator_id,p.caption,
p.metrics_json->>'content_category' AS sampling_category,r.role AS creator_role,
p.data_provenance::text AS provenance,p.metrics_json->>'label_provenance' AS label_provenance,
c.user_id::text AS identity_group,c.languages AS language_metadata
FROM public.creator_content_items p JOIN splits.creator_role r ON r.creator_id=p.creator_id
JOIN public.creator_profiles c ON c.id=p.creator_id WHERE r.role IN ({roles}) ORDER BY p.id"""


def validate_source(config):
    allowed = {
        "transport",
        "database",
        "user",
        "source_name",
        "roles",
        "reserved_test_role",
        "host",
        "port",
        "container",
        "password_env",
        "snapshot",
    }
    if set(config) - allowed:
        raise ValueError(
            "Unknown source configuration fields; credentials must remain in environment variables"
        )
    if config.get("transport") not in {"docker_exec", "postgres"}:
        raise ValueError("Explicit docker_exec or postgres source required")
    if config.get("database") != "brandbridge" or config.get("user") != "trainer":
        raise ValueError("Only configured frozen brandbridge/trainer source supported")
    roles = config.get("roles", ["pool"])
    if not roles or not set(roles) <= {"pool", "test_only"}:
        raise ValueError("Invalid creator roles")
    if "test_only" in roles and config.get("reserved_test_role") not in {
        "held_out_selection",
        "untouched_confirmation",
    }:
        raise ValueError(
            "Protected test_only captions require an explicitly documented evaluation role before export"
        )
    if config["transport"] == "postgres" and (
        config.get("host") not in {"127.0.0.1", "localhost"} or config.get("port") != 5433
    ):
        raise ValueError("No application DB fallback; configure the frozen localhost:5433 source")
    if config["transport"] == "docker_exec" and not config.get("container"):
        raise ValueError("Explicit container name required")
    return roles


def export(config: dict, target: Path, *, pool_reader: Callable | None = None):
    """Export the explicit source. The postgres transport needs ``pool_reader`` (normally
    ``app.repositories.category_dataset_repo.read_frozen_pool``) supplied by the caller, so
    this ML module never imports the database layer."""
    roles = validate_source(config)
    metadata = {
        "query_version": QUERY_VERSION,
        "source_name": config.get("source_name"),
        "source_config": config,
        "extracted_at": now(),
        "status": "unavailable",
        "campaign_or_pair_data_read": False,
    }
    try:
        if config["transport"] == "postgres":
            if roles != ["pool"]:
                raise ValueError(
                    "Existing postgres reader supports pool only; use explicit protected Docker export after role decision"
                )
            if pool_reader is None:
                raise ValueError("The postgres transport needs a pool_reader from the caller")
            from app.ml.training.category_classification.config import SourceConfig

            frame, identity = pool_reader(
                SourceConfig(
                    host=config["host"],
                    port=config["port"],
                    database=config["database"],
                    user=config["user"],
                    password_env=config.get("password_env", "BB_CATEGORY_DB_PASSWORD"),
                )
            )
            records = frame.rename(
                columns={"category": "sampling_category", "data_provenance": "provenance"}
            ).to_dict("records")
            metadata.update(identity)
        else:
            base = [
                "docker",
                "exec",
                "-e",
                "PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=120000",
                config["container"],
                "psql",
                "-X",
                "-q",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                config["user"],
                "-d",
                config["database"],
                "-tA",
                "-c",
            ]

            def query(sql):
                result = subprocess.run(
                    base + ["BEGIN READ ONLY; " + sql + "; ROLLBACK;"],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                return [json.loads(line) for line in result.stdout.split("\n") if line.strip()]

            proof = query(
                "SELECT json_build_object('user',current_user,'database',current_database(),'transaction_read_only',current_setting('transaction_read_only'),'version',version())"
            )
            if proof[0]["transaction_read_only"] != "on" or proof[0]["user"] != "trainer":
                raise ValueError("Read-only trainer proof failed")
            metadata["read_only_proof"] = proof[0]
            metadata["transaction_read_only"] = True
            schema = query(
                "SELECT json_build_object('table',table_schema||'.'||table_name,'column',column_name) FROM information_schema.columns WHERE (table_schema='public' AND table_name IN ('creator_profiles','creator_content_items')) OR (table_schema='splits' AND table_name='creator_role')"
            )
            fields = {(r["table"], r["column"]) for r in schema}
            from app.ml.training.category_classification.source_schema import FIELDS

            if any((t, c) not in fields for t, cols in FIELDS.items() for c in cols):
                raise ValueError("Configured source schema differs")
            safety = query(
                "SELECT json_build_object('protected_links',(SELECT count(*) FROM public.creator_profiles a JOIN splits.creator_role ar ON ar.creator_id=a.id AND ar.role='pool' JOIN public.creator_profiles b ON b.user_id=a.user_id JOIN splits.creator_role br ON br.creator_id=b.id AND br.role='test_only'),'orphan_posts',(SELECT count(*) FROM public.creator_content_items p LEFT JOIN splits.creator_role r ON r.creator_id=p.creator_id LEFT JOIN public.creator_profiles c ON c.id=p.creator_id WHERE r.creator_id IS NULL OR c.id IS NULL))"
            )[0]
            if safety["protected_links"] or safety["orphan_posts"]:
                raise ValueError(
                    "Protected identity links or orphan membership require separate resolution"
                )
            metadata["membership_safety"] = safety
            counts = query(
                "SELECT json_build_object('role',r.role,'posts',count(p.id),'creators',count(DISTINCT r.creator_id)) FROM splits.creator_role r LEFT JOIN public.creator_content_items p ON p.creator_id=r.creator_id GROUP BY r.role"
            )
            select = POOL_SELECT.format(roles=",".join("'" + r + "'" for r in roles))
            if ("public.creator_profiles", "languages") not in fields:
                select = select.replace(
                    "c.languages AS language_metadata", "NULL AS language_metadata"
                )
            records = query("SELECT row_to_json(t) FROM (" + select + ") t")
            metadata.update(
                read_only_proof=proof[0],
                transaction_read_only=True,
                schema=schema,
                role_counts=counts,
                selection_sql=select,
            )
            inspected = subprocess.run(
                ["docker", "inspect", "--format", "{{.Image}}", config["container"]],
                capture_output=True,
                text=True,
                check=True,
            )
            image = inspected.stdout.strip()
            details = subprocess.run(
                ["docker", "image", "inspect", "--format", "{{json .RepoDigests}}", image],
                capture_output=True,
                text=True,
            )
            metadata.update(
                image_id=image,
                image_digests=json.loads(details.stdout.strip() or "null")
                if details.returncode == 0
                else None,
            )
        metadata.update(
            status="exported",
            records=len(records),
            query_sha256=digest(metadata.get("selection_sql", "existing_read_frozen_pool")),
            identity_policy="creator_profiles.user_id plus creator_id; same policy as frozen prepared data; no inferred identity",
        )
        write_verified(
            target / "source_records.jsonl",
            "\n".join(json.dumps(r, ensure_ascii=False, default=str) for r in records) + "\n",
        )
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        metadata.update(
            status="unavailable",
            error=f"{type(error).__name__}: source read failed; verify explicit configuration/access; no alternate source used",
        )
    json_verified(target / "source_inventory.json", metadata)
    return metadata
