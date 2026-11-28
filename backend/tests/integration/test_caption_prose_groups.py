"""Isolated PostgreSQL tests; no production data is modified."""

import importlib.util
import os
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.ml.training.prose_groups import caption_training_statement, load_caption_training_rows


@pytest.fixture()
def db():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    engine = sa.create_engine(url)
    with engine.connect() as conn, conn.begin():
        schema = "test_prose_" + uuid4().hex
        conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
        conn.execute(sa.text(f'SET LOCAL search_path TO "{schema}", public'))
        conn.execute(sa.text("CREATE TABLE creator_profiles (id int PRIMARY KEY, ml_split text)"))
        conn.execute(sa.text("CREATE TABLE social_accounts (id int PRIMARY KEY, platform text)"))
        conn.execute(
            sa.text("""CREATE TABLE creator_content_items (
            id int PRIMARY KEY, creator_id int, caption text,
            social_account_id int, data_provenance text DEFAULT 'SYNTHETIC')""")
        )
        conn.execute(sa.text("CREATE TABLE dataset_membership (post_id int, partition text)"))
        conn.execute(sa.text("INSERT INTO creator_profiles VALUES (1,'train'),(2,'validation')"))
        conn.execute(sa.text("INSERT INTO social_accounts VALUES (1,'INSTAGRAM')"))
        conn.execute(
            sa.text("""INSERT INTO creator_content_items
            (id,creator_id,caption,social_account_id) VALUES
            (1,1,'Same prose #food',1),(2,1,'Same prose #ad',1),
            (3,2,'Same prose #travel',1),(4,1,'Unique prose',1),
            (5,1,'#onlytag',1),(6,2,NULL,1)""")
        )
        # Annotation split deliberately differs from the creator split.
        conn.execute(
            sa.text(
                "INSERT INTO dataset_membership VALUES "
                "(1,'train'),(2,'validation'),(3,'train'),(4,'train'),"
                "(5,'train'),(6,'validation')"
            )
        )
        path = Path(__file__).resolve().parents[2] / "alembic/versions/0022_caption_prose_groups.py"
        spec = importlib.util.spec_from_file_location("prose_migration", path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
        yield conn, schema, migration
        # Explicit rollback includes schema, fixtures, views and DDL.
        conn.rollback()
    engine.dispose()


def read_rows(conn, schema, source):
    query = str(caption_training_statement(source)).replace(
        "annotation.dataset_membership", f'"{schema}".dataset_membership'
    )
    return {r["post_id"]: dict(r) for r in conn.execute(sa.text(query)).mappings()}


def test_profile_weights_overlap_and_missing_prose(db):
    conn, schema, _ = db
    rows = {r["post_id"]: r for r in load_caption_training_rows(conn, "profile")}
    assert len(rows) == 6
    assert rows[1]["sample_weight"] == rows[2]["sample_weight"] == 0.5
    assert rows[3]["sample_weight"] == rows[4]["sample_weight"] == 1.0
    assert rows[1]["training_overlap_risk"]
    assert not rows[3]["training_overlap_risk"]
    assert rows[3]["crosses_splits"]
    assert rows[1]["prose_creator_count"] == 2
    assert rows[1]["prose_group_id"] == rows[2]["prose_group_id"]
    for i in (5, 6):
        assert rows[i]["missing_prose"]
        assert rows[i]["sample_weight"] == 0
        assert not rows[i]["crosses_splits"]


def test_default_reader_uses_the_creator_profile_split(db):
    conn, _, _ = db
    default = load_caption_training_rows(conn)
    assert default == load_caption_training_rows(conn, "profile")
    assert {r["post_id"]: r["split"] for r in default}[3] == "validation"


def test_annotation_weights_use_annotation_membership(db):
    conn, schema, _ = db
    rows = read_rows(conn, schema, "annotation")
    assert rows[1]["sample_weight"] == rows[3]["sample_weight"] == 0.5
    assert rows[2]["sample_weight"] == 1
    assert rows[1]["split"] == rows[3]["split"] == "train"
    assert rows[2]["split"] == "validation"


def test_view_updates_after_caption_changes_and_migration_roundtrip(db):
    conn, schema, migration = db
    conn.execute(sa.text("UPDATE creator_content_items SET caption='Changed' WHERE id=2"))
    assert (
        conn.execute(
            sa.text("SELECT prose_group_size FROM content_item_prose_metadata WHERE post_id=1")
        ).scalar_one()
        == 2
    )
    with Operations.context(MigrationContext.configure(conn)):
        migration.downgrade()
        assert (
            conn.execute(
                sa.text(f"SELECT to_regclass('{schema}.content_item_prose_metadata')")
            ).scalar()
            is None
        )
        migration.upgrade()
    assert conn.execute(sa.text("SELECT count(*) FROM content_item_prose_metadata")).scalar() == 6
    assert (
        conn.execute(sa.text("SELECT caption FROM creator_content_items WHERE id=2")).scalar()
        == "Changed"
    )


def test_normalization_keeps_wording_case_and_internal_whitespace(db):
    conn, _, _ = db
    conn.execute(
        sa.text("""INSERT INTO creator_content_items
        (id,creator_id,caption,social_account_id) VALUES
        (7,1,E'  Same prose #नमस्ते  ',1),
        (8,1,'same prose #food',1),(9,1,'Same  prose #food',1),
        (10,1,E'\\nSame prose #food\\t',1)""")
    )
    rows = {
        r.post_id: r.prose_group_id
        for r in conn.execute(
            sa.text("SELECT post_id,prose_group_id FROM content_item_prose_metadata")
        )
    }
    assert rows[1] == rows[10]
    assert rows[1] != rows[8] != rows[9]
    # Indic combining marks remain, matching the conservative token-removal rule.
    assert rows[7] != rows[1]


def test_invalid_split_source_is_rejected():
    with pytest.raises(ValueError):
        caption_training_statement("unknown")
