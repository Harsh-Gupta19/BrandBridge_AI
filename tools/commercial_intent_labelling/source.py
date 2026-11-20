"""Two explicitly authorised local read-only sources; no application DB fallback."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

import sqlalchemy as sa
from app.core.output01_shadow_config import guard_database

from experiments.output_01.step1.sources import database


class TrainingSource:
    name = "annotation_training_5436"

    def __init__(self, connection):
        self.connection = connection

    def metadata(self):
        return self.connection.execute("""SELECT p.id::text AS post_id,p.creator_id::text,
            s.platform,r.role,p.metrics_json->>'output01_shadow_role' AS record_role
            FROM public.creator_content_items p
            LEFT JOIN public.social_accounts s ON s.id=p.social_account_id
            LEFT JOIN splits.creator_role r ON r.creator_id=p.creator_id ORDER BY p.id""").fetchall()

    def identity(self):
        row = self.connection.execute(
            "SELECT current_database() AS database,current_user AS reader,txid_current_snapshot()::text AS snapshot"
        ).fetchone()
        return dict(
            row,
            port=5436,
            read_only=self.connection.execute("SHOW transaction_read_only").fetchone()[
                "transaction_read_only"
            ],
        )

    def fetch(self, ids, approved):
        if not set(ids) <= set(approved):
            raise ValueError("Caption fetch includes a non-allowlisted post")
        result = []
        for offset in range(0, len(ids), 500):
            result.extend(
                self.connection.execute(
                    """SELECT p.id::text AS post_id,p.creator_id::text,p.caption,s.platform,
                COALESCE(a.hashtags,p.metrics_json->'hashtags','[]'::jsonb) AS hashtags
                FROM public.creator_content_items p LEFT JOIN public.social_accounts s ON s.id=p.social_account_id
                LEFT JOIN annotation.current_post_annotations a ON a.post_id=p.id
                WHERE p.id=ANY(%s::uuid[]) ORDER BY p.id""",
                    (ids[offset : offset + 500],),
                ).fetchall()
            )
        return result


class Phase3Source:
    name = "phase3_dev_55440"

    def __init__(self, connection):
        self.connection = connection

    def metadata(self):
        return [
            dict(r)
            for r in self.connection.execute(
                sa.text("""SELECT p.id::text AS post_id,p.creator_id::text,
            s.platform,'pool' AS role,p.metrics_json->>'output01_shadow_role' AS record_role
            FROM creator_content_items p LEFT JOIN social_accounts s ON s.id=p.social_account_id ORDER BY p.id""")
            ).mappings()
        ]

    def identity(self):
        row = (
            self.connection.execute(
                sa.text(
                    "SELECT current_database() AS database,current_user AS reader,txid_current_snapshot()::text AS snapshot"
                )
            )
            .mappings()
            .one()
        )
        return dict(
            row,
            port=55440,
            read_only=self.connection.scalar(sa.text("SHOW transaction_read_only")),
        )

    def fetch(self, ids, approved):
        if not set(ids) <= set(approved):
            raise ValueError("Caption fetch includes a non-allowlisted post")
        result = []
        for offset in range(0, len(ids), 500):
            result.extend(
                dict(r)
                for r in self.connection.execute(
                    sa.text("""SELECT p.id::text AS post_id,p.creator_id::text,p.caption,s.platform,
                COALESCE(p.metrics_json->'hashtags','[]'::jsonb) AS hashtags
                FROM creator_content_items p LEFT JOIN social_accounts s ON s.id=p.social_account_id
                WHERE p.id=ANY(CAST(:ids AS uuid[])) ORDER BY p.id"""),
                    {"ids": ids[offset : offset + 500]},
                ).mappings()
            )
        return result


@contextmanager
def training(holder: Path):
    settings = {
        "host": "127.0.0.1",
        "port": 5436,
        "database": "brandbridge_annotation_training",
        "user": "training_reader",
        "credential_file": ".env.training",
        "password_key": "TRAINING_READER_PASSWORD",
    }
    with database(settings, holder) as connection:
        yield TrainingSource(connection)


@contextmanager
def phase3(url: str):
    guard_database(url)
    engine = sa.create_engine(url, hide_parameters=True)
    try:
        with engine.connect() as c:
            c.exec_driver_sql(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
            )
            if c.scalar(sa.text("SHOW transaction_read_only")) != "on":
                raise ValueError("Phase3 read-only guard failed")
            try:
                yield Phase3Source(c)
            finally:
                c.rollback()
    finally:
        engine.dispose()
