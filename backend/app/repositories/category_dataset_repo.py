"""Explicitly configured read-only frozen-database queries for offline ML only."""

from __future__ import annotations

import os
from typing import Any

import pandas as pd
import psycopg
from psycopg.rows import dict_row

from app.ml.training.category_classification.config import SourceConfig

FIELDS = {
    "public.creator_content_items": {
        "id",
        "creator_id",
        "caption",
        "metrics_json",
        "data_provenance",
    },
    "splits.creator_role": {"creator_id", "role"},
    "public.creator_profiles": {"id", "user_id"},
}
POOL_QUERY = """
SELECT p.id::text AS post_id, p.creator_id::text AS creator_id, p.caption,
       p.metrics_json->>'content_category' AS category, r.role AS creator_role,
       p.data_provenance::text AS data_provenance,
       p.metrics_json->>'label_provenance' AS label_provenance,
       c.user_id::text AS identity_group
FROM public.creator_content_items p
JOIN splits.creator_role r ON r.creator_id = p.creator_id
JOIN public.creator_profiles c ON c.id = p.creator_id
WHERE r.role = 'pool'
ORDER BY p.id
"""


def read_frozen_pool(source: SourceConfig) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Read pool captions only; protected data is counted in aggregate, never exported.

    No application settings, .env auto-loading, URL credentials or SQL writes. The
    transaction is explicitly READ ONLY even when the account already enforces it.
    """
    password = os.environ.get(source.password_env)
    if not password:
        raise ValueError(f"Set {source.password_env} privately; no application DB fallback")
    try:
        with psycopg.connect(
            host=source.host,
            port=source.port,
            dbname=source.database,
            user=source.user,
            password=password,
            connect_timeout=8,
            row_factory=dict_row,
            options="-c default_transaction_read_only=on -c statement_timeout=60000",
            application_name="brandbridge_offline_category_classification",
        ) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.execute("SHOW transaction_read_only")
                if cursor.fetchone()["transaction_read_only"] != "on":
                    raise ValueError("Read-only transaction required")
                cursor.execute("""SELECT table_schema, table_name, column_name
                    FROM information_schema.columns
                    WHERE (table_schema='public' AND table_name IN
                    ('creator_content_items','creator_profiles'))
                    OR (table_schema='splits' AND table_name='creator_role')""")
                columns: dict[str, set[str]] = {}
                for row in cursor.fetchall():
                    key = f"{row['table_schema']}.{row['table_name']}"
                    columns.setdefault(key, set()).add(row["column_name"])
                if any(not needed <= columns.get(table, set()) for table, needed in FIELDS.items()):
                    raise ValueError("Frozen ML schema does not match required fields")
                cursor.execute("SELECT DISTINCT role FROM splits.creator_role")
                roles = {row["role"] for row in cursor.fetchall()}
                if not roles <= {"pool", "test_only"} or "pool" not in roles:
                    raise ValueError("Unknown or missing frozen creator role; refusing extraction")
                cursor.execute("""SELECT count(*) AS protected_identity_links
                    FROM public.creator_profiles a
                    JOIN splits.creator_role ar ON ar.creator_id=a.id AND ar.role='pool'
                    JOIN public.creator_profiles b ON b.user_id=a.user_id
                    JOIN splits.creator_role br ON br.creator_id=b.id AND br.role='test_only'""")
                if cursor.fetchone()["protected_identity_links"]:
                    raise ValueError(
                        "Pool identity linked to test_only creator; resolve protection before extraction"
                    )
                cursor.execute("""SELECT r.role, count(*) AS labelled_posts
                    FROM public.creator_content_items p
                    JOIN splits.creator_role r ON r.creator_id=p.creator_id
                    WHERE NULLIF(trim(p.metrics_json->>'content_category'),'') IS NOT NULL
                    GROUP BY r.role""")
                # Aggregate membership counts only; no protected caption or label distribution.
                counts = {r["role"]: r["labelled_posts"] for r in cursor.fetchall()}
                cursor.execute("""SELECT count(*) AS orphan_posts
                    FROM public.creator_content_items p
                    LEFT JOIN splits.creator_role r ON r.creator_id=p.creator_id
                    LEFT JOIN public.creator_profiles c ON c.id=p.creator_id
                    WHERE r.creator_id IS NULL OR c.id IS NULL""")
                orphan_count = cursor.fetchone()["orphan_posts"]
                if orphan_count:
                    raise ValueError(
                        "Orphan post membership detected; audit source before extraction"
                    )
                cursor.execute("SELECT version() AS server_version")
                version = cursor.fetchone()["server_version"]
                cursor.execute(POOL_QUERY)
                frame = pd.DataFrame(cursor.fetchall())
    except psycopg.Error:
        # Driver messages can include connection details. Never echo a DSN or password.
        raise ValueError(
            "Frozen ML read failed; verify local trainer credentials and endpoint"
        ) from None
    metadata = {
        "snapshot": source.snapshot,
        "snapshot_identity": "configured image tag; not independently image-verified",
        "endpoint": f"{source.host}:{source.port}",
        "database": source.database,
        "user": source.user,
        "transaction_read_only": True,
        "server_version": version,
        "roles": sorted(roles),
        "labelled_post_counts": counts,
        "orphan_posts": orphan_count,
        "selection_sql": POOL_QUERY,
        "schema_fields": {k: sorted(v) for k, v in columns.items()},
        "identity_policy": "creator_id plus shared creator_profiles.user_id; no inferred identities",
    }
    return frame, metadata
