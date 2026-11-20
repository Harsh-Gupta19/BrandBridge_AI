"""Immutable input revisions; preserves already-published0014 and unscoped legacy labels."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0015_output01_input_revisions"
down_revision = "0014_output01_storage"
branch_labels = None
depends_on = None

OLD_SUPERSEDES = """CREATE OR REPLACE FUNCTION output01_check_supersedes() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE previous uuid;
BEGIN
 PERFORM pg_advisory_xact_lock(hashtextextended(NEW.content_item_id::text || ':' || NEW.head,0));
 SELECT h.id INTO previous FROM content_item_human_labels h WHERE h.content_item_id=NEW.content_item_id AND h.head=NEW.head
 AND NOT EXISTS(SELECT1 FROM content_item_human_labels n WHERE n.supersedes_id=h.id)
 ORDER BY h.labelled_at DESC,h.id DESC LIMIT1;
 IF NEW.supersedes_id IS DISTINCT FROM previous THEN RAISE EXCEPTION 'Supersedes must link the latest label for the same item and head'; END IF;
 RETURN NEW;
END $$;""".replace("SELECT1", "SELECT 1").replace("LIMIT1", "LIMIT 1")
NEW_SUPERSEDES = """CREATE OR REPLACE FUNCTION output01_check_supersedes() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE previous uuid; reviewed content_item_predictions%ROWTYPE;
BEGIN
 IF NEW.prediction_id IS NULL OR NEW.input_hash IS NULL THEN RAISE EXCEPTION 'New human labels require a reviewed input revision'; END IF;
 SELECT * INTO reviewed FROM content_item_predictions WHERE id=NEW.prediction_id;
 IF NOT FOUND OR reviewed.content_item_id<>NEW.content_item_id OR reviewed.input_hash IS DISTINCT FROM NEW.input_hash
 OR (NEW.model_version IS NOT NULL AND NEW.model_version<>reviewed.model_version) THEN RAISE EXCEPTION 'Human review revision mismatch'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(NEW.content_item_id::text || ':' || NEW.head || ':' || NEW.input_hash,0));
 SELECT h.id INTO previous FROM content_item_human_labels h WHERE h.content_item_id=NEW.content_item_id AND h.head=NEW.head AND h.input_hash=NEW.input_hash
 AND NOT EXISTS(SELECT 1 FROM content_item_human_labels n WHERE n.supersedes_id=h.id)
 ORDER BY h.labelled_at DESC,h.id DESC LIMIT 1;
 IF NEW.supersedes_id IS DISTINCT FROM previous THEN RAISE EXCEPTION 'Supersedes must link the latest label for the same item, head and input revision'; END IF;
 RETURN NEW;
END $$;"""


def upgrade():
    op.drop_constraint("uq_content_prediction_version", "content_item_predictions", type_="unique")
    op.create_unique_constraint(
        "uq_content_prediction_input",
        "content_item_predictions",
        ["content_item_id", "model_version", "input_hash"],
        postgresql_nulls_not_distinct=True,
    )
    op.add_column(
        "content_item_human_labels",
        sa.Column("prediction_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "content_item_human_labels", sa.Column("input_hash", sa.String(64), nullable=True)
    )
    op.create_foreign_key(
        "fk_human_prediction_revision",
        "content_item_human_labels",
        "content_item_predictions",
        ["prediction_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_human_revision_hash",
        "content_item_human_labels",
        "input_hash IS NULL OR input_hash ~ '^[0-9a-f]{64}$'",
    )
    op.create_index(
        "ix_human_item_head_input",
        "content_item_human_labels",
        ["content_item_id", "head", "input_hash", "labelled_at"],
    )
    op.execute(NEW_SUPERSEDES)


def downgrade():
    op.execute("""DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM content_item_predictions GROUP BY content_item_id,model_version HAVING count(*)>1)
 OR EXISTS(SELECT 1 FROM content_item_human_labels h WHERE NOT EXISTS(SELECT 1 FROM content_item_human_labels n WHERE n.supersedes_id=h.id) GROUP BY h.content_item_id,h.head HAVING count(*)>1)
 THEN RAISE EXCEPTION 'Cannot downgrade input-revision history to0014without losing or conflating revisions'; END IF;
 END $$;""")
    op.execute(OLD_SUPERSEDES)
    op.drop_index("ix_human_item_head_input", table_name="content_item_human_labels")
    op.drop_constraint("ck_human_revision_hash", "content_item_human_labels", type_="check")
    op.drop_constraint(
        "fk_human_prediction_revision", "content_item_human_labels", type_="foreignkey"
    )
    op.drop_column("content_item_human_labels", "input_hash")
    op.drop_column("content_item_human_labels", "prediction_id")
    op.drop_constraint("uq_content_prediction_input", "content_item_predictions", type_="unique")
    op.create_unique_constraint(
        "uq_content_prediction_version",
        "content_item_predictions",
        ["content_item_id", "model_version"],
    )
