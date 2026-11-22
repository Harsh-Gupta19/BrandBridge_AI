"""Content intelligence (Output01/02/03) storage, lean, after Mayank's search vectors (v2).

One linear revision after 0014_search_representations. Three new tables; everything else goes
into existing tables:

* content_item_predictions   one table for Output01 (topic), Output02 (commercial intent) and
                             Output03 (language), keyed by output_type; one current row per post,
                             output type AND model version (a candidate model can run in shadow
                             beside the active one); Output02 rows point at the Output01 row whose
                             caption vector they used (dependency_prediction_id).
* content_item_embeddings    post vectors with their E5 role (query / passage).
* content_item_human_labels  a person's correction of one field for one caption revision.
* model_versions (main)      extended into the single model registry: task, status, approval gate,
                             encoder and taxonomy provenance; model_version widened to 512.
* creator_content_clusters   (main) extended: one row per Output01 category a creator posts in.
* creator_content_items      (main) gains UNIQUE (id, creator_id) only; nothing is written to it
                             (repository rule 5: adapters only).

Foreign keys: posts and creators CASCADE; model versions RESTRICT; people SET NULL; the Output02
dependency is NO ACTION (checked at the end of the statement, so a post delete removes both rows,
while pruning an Output01 row that a kept Output02 row still uses is refused).
History: a trigger rejects every UPDATE except is_current true -> false (and, on human labels,
labelled_by / prediction_id becoming NULL through SET NULL). DELETE is allowed: cascades and the
retention prune need it.
"""

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0015_content_intelligence"
down_revision = "0014_search_representations"
branch_labels = None
depends_on = None

EMBED_DIM = 384
TASKS = ("match_ranker", "output01_caption", "output02_commercial_intent", "output03_language")
STATUSES = ("candidate", "active", "retired")
OUTPUT_TYPES = ("OUTPUT01", "COMMERCIAL_INTENT", "LANGUAGE")
LABEL_FIELDS = (
    "CATEGORY", "SUBCATEGORY", "SUBJECT_TAGS", "EDITORIAL_FORMAT", "INTENT",
    "COMMERCIAL_INTENT", "LANGUAGE_GROUP", "SCRIPT",
)
HISTORY_TABLES = ("content_item_predictions", "content_item_embeddings",
                  "content_item_human_labels")

HISTORY_FUNCTION = """
CREATE OR REPLACE FUNCTION content_history_guard() RETURNS trigger
LANGUAGE plpgsql AS $fn$
DECLARE
    o jsonb := to_jsonb(OLD);
    n jsonb := to_jsonb(NEW);
BEGIN
    -- Retiring a row: only is_current changes, and only from true to false.
    IF (n - 'is_current') = (o - 'is_current')
       AND (o ->> 'is_current')::boolean AND NOT (n ->> 'is_current')::boolean THEN
        RETURN NEW;
    END IF;
    -- ON DELETE SET NULL of the reviewer or of the prediction a label pointed at.
    IF TG_TABLE_NAME = 'content_item_human_labels'
       AND (n - 'labelled_by' - 'prediction_id') = (o - 'labelled_by' - 'prediction_id')
       AND (n -> 'labelled_by' = o -> 'labelled_by' OR jsonb_typeof(n -> 'labelled_by') = 'null')
       AND (n -> 'prediction_id' = o -> 'prediction_id'
            OR jsonb_typeof(n -> 'prediction_id') = 'null') THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION '% is append-only: only is_current may change from true to false',
        TG_TABLE_NAME;
END
$fn$;
"""


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _item_fk(name: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["content_item_id", "creator_id"],
        ["creator_content_items.id", "creator_content_items.creator_id"],
        ondelete="CASCADE", name=name,
    )


def _model_fk(name: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(["model_version_id"], ["model_versions.id"],
                                   ondelete="RESTRICT", name=name)


def _common() -> list[sa.Column]:
    return [
        sa.Column("id", sa.UUID(), primary_key=True, nullable=False),
        sa.Column("content_item_id", sa.UUID(), nullable=False),
        sa.Column("creator_id", sa.UUID(), nullable=False),
    ]


def _guard(sql: str, message: str) -> None:
    op.execute(f"""
        DO $guard$
        BEGIN
            IF ({sql}) THEN RAISE EXCEPTION '{message}'; END IF;
        END
        $guard$;
    """)


def upgrade() -> None:
    # ---- model_versions: the single registry for the ranker and the content models -------
    _guard("(SELECT count(*) FROM model_versions WHERE is_active) > 1",
           "More than one active model_versions row: keep one active match ranker and retry")
    op.alter_column("model_versions", "model_version", type_=sa.String(512),
                    existing_type=sa.String(32), existing_nullable=False)
    op.alter_column("model_versions", "feature_version", type_=sa.String(64),
                    existing_type=sa.String(32), existing_nullable=False)
    op.alter_column("model_versions", "artifact_path", type_=sa.String(1024),
                    existing_type=sa.String(300), existing_nullable=True)
    for column in (
        sa.Column("task", sa.String(40), nullable=False,
                  server_default=sa.text("'match_ranker'")),
        sa.Column("status", sa.String(16), nullable=False,
                  server_default=sa.text("'candidate'")),
        sa.Column("taxonomy_version", sa.String(32)),
        sa.Column("output_schema_version", sa.String(32)),
        sa.Column("encoder_name", sa.String(120)),
        sa.Column("encoder_revision", sa.String(64)),
        sa.Column("manifest_sha256", sa.String(64)),
        sa.Column("unavailable_label_ids", postgresql.JSONB(astext_type=sa.Text()),
                  nullable=False, server_default=sa.text("'[]'")),
        sa.Column("approved_by", sa.UUID()),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("validation_report_uri", sa.String(1024)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("activated_at", sa.DateTime(timezone=True)),
        sa.Column("retired_at", sa.DateTime(timezone=True)),
    ):
        op.add_column("model_versions", column)
    op.execute("UPDATE model_versions SET status = 'active' WHERE is_active")
    op.create_foreign_key("fk_model_approved_by", "model_versions", "users", ["approved_by"],
                          ["id"], ondelete="SET NULL")
    op.create_check_constraint("ck_model_task", "model_versions", _in("task", TASKS))
    op.create_check_constraint("ck_model_status", "model_versions", _in("status", STATUSES))
    op.create_check_constraint("ck_model_active_status", "model_versions",
                               "is_active = (status = 'active')")
    op.create_check_constraint(
        "ck_model_activation_approved", "model_versions",
        "task = 'match_ranker' OR status <> 'active' "
        "OR (approved_at IS NOT NULL AND validation_report_uri IS NOT NULL)")
    op.create_check_constraint(
        "ck_model_output02_reviewed", "model_versions",
        "task <> 'output02_commercial_intent' OR status <> 'active' "
        "OR coalesce(metrics ->> 'validation_status', '') <> 'not_human_reviewed'")
    op.create_check_constraint("ck_model_retired_at", "model_versions",
                               "status <> 'retired' OR retired_at IS NOT NULL")
    op.create_index("uq_model_active_task", "model_versions", ["task"], unique=True,
                    postgresql_where=sa.text("is_active = true"))

    # ---- creator_content_items: target of the composite foreign keys (no data written) ----
    op.create_unique_constraint("uq_content_item_creator", "creator_content_items",
                                ["id", "creator_id"])

    # ---- content_item_predictions (Output01 + Output02 + Output03) -------------------------
    op.create_table(
        "content_item_predictions",
        *_common(),
        sa.Column("model_version_id", sa.UUID(), nullable=False),
        sa.Column("output_type", sa.String(24), nullable=False),
        sa.Column("taxonomy_version", sa.String(32)),
        sa.Column("input_hash", sa.String(64)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("label", sa.String(80)),
        sa.Column("label_score", sa.Numeric(5, 4)),
        sa.Column("sublabel", sa.String(80)),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  server_default=sa.text("'{}'")),
        sa.Column("decided_by", sa.String(16), nullable=False,
                  server_default=sa.text("'MODEL'")),
        sa.Column("rule_name", sa.String(80)),
        sa.Column("error_code", sa.String(80)),
        sa.Column("dependency_prediction_id", sa.UUID()),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("predicted_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.CheckConstraint(_in("output_type", OUTPUT_TYPES), name="ck_item_pred_output_type"),
        sa.CheckConstraint("status IN ('COMPLETED', 'GATED', 'FAILED')",
                           name="ck_item_pred_status"),
        sa.CheckConstraint("decided_by IN ('MODEL', 'RULE', 'MODEL_RULE', 'GATE_DEFAULT')",
                           name="ck_item_pred_decided_by"),
        sa.CheckConstraint("label_score IS NULL OR (label_score >= 0 AND label_score <= 1)",
                           name="ck_item_pred_score"),
        sa.CheckConstraint("status <> 'COMPLETED' OR label IS NOT NULL",
                           name="ck_item_pred_completed_label"),
        sa.CheckConstraint("status = 'FAILED' OR input_hash IS NOT NULL",
                           name="ck_item_pred_input_hash"),
        sa.CheckConstraint("status <> 'GATED' OR output_type <> 'OUTPUT01' OR label = 'unclear'",
                           name="ck_item_pred_gated_unclear"),
        sa.CheckConstraint(
            "output_type <> 'COMMERCIAL_INTENT' OR status <> 'COMPLETED' "
            "OR dependency_prediction_id IS NOT NULL", name="ck_item_pred_dependency"),
        _item_fk("fk_item_pred_item"),
        _model_fk("fk_item_pred_model"),
        sa.ForeignKeyConstraint(["dependency_prediction_id"], ["content_item_predictions.id"],
                                name="fk_item_pred_dependency"),
    )
    op.create_index("uq_item_pred_current", "content_item_predictions",
                    ["content_item_id", "output_type", "model_version_id"], unique=True,
                    postgresql_where=sa.text("is_current = true"))
    op.create_index("ix_item_pred_creator", "content_item_predictions",
                    ["creator_id", "output_type", "model_version_id"],
                    postgresql_where=sa.text("is_current = true"))
    op.create_index("ix_item_pred_review", "content_item_predictions",
                    ["output_type", "label_score"],
                    postgresql_where=sa.text("is_current = true AND status = 'COMPLETED'"))
    op.create_index("ix_item_pred_model", "content_item_predictions", ["model_version_id"])
    op.create_index("ix_item_pred_dependency", "content_item_predictions",
                    ["dependency_prediction_id"])

    # ---- content_item_embeddings ------------------------------------------------------------
    op.create_table(
        "content_item_embeddings",
        *_common(),
        sa.Column("model_version_id", sa.UUID(), nullable=False),
        sa.Column("embedding_role", sa.String(16), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("embedding", Vector(EMBED_DIM), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.CheckConstraint("embedding_role IN ('query', 'passage')", name="ck_item_emb_role"),
        _item_fk("fk_item_emb_item"),
        _model_fk("fk_item_emb_model"),
    )
    op.create_index("uq_item_emb_current", "content_item_embeddings",
                    ["content_item_id", "model_version_id", "embedding_role"], unique=True,
                    postgresql_where=sa.text("is_current = true"))
    op.create_index("ix_item_emb_creator", "content_item_embeddings",
                    ["creator_id", "model_version_id", "embedding_role"],
                    postgresql_where=sa.text("is_current = true"))
    op.create_index("ix_item_emb_model", "content_item_embeddings", ["model_version_id"])
    op.create_index("ix_item_emb_vec", "content_item_embeddings", ["embedding"],
                    postgresql_using="hnsw",
                    postgresql_ops={"embedding": "vector_cosine_ops"})

    # ---- content_item_human_labels ----------------------------------------------------------
    op.create_table(
        "content_item_human_labels",
        *_common(),
        sa.Column("prediction_id", sa.UUID()),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("field", sa.String(24), nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("taxonomy_version", sa.String(32)),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("labelled_by", sa.UUID()),
        sa.Column("note", sa.String(300)),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.CheckConstraint(_in("field", LABEL_FIELDS), name="ck_item_label_field"),
        sa.CheckConstraint("source IN ('CREATOR', 'REVIEWER')", name="ck_item_label_source"),
        _item_fk("fk_item_label_item"),
        sa.ForeignKeyConstraint(["prediction_id"], ["content_item_predictions.id"],
                                ondelete="SET NULL", name="fk_item_label_prediction"),
        sa.ForeignKeyConstraint(["labelled_by"], ["users.id"], ondelete="SET NULL",
                                name="fk_item_label_user"),
    )
    op.create_index("uq_item_label_current", "content_item_human_labels",
                    ["content_item_id", "field", "input_hash"], unique=True,
                    postgresql_where=sa.text("is_current = true"))
    op.create_index("ix_item_label_creator", "content_item_human_labels", ["creator_id"],
                    postgresql_where=sa.text("is_current = true"))
    op.create_index("ix_item_label_prediction", "content_item_human_labels", ["prediction_id"])

    # ---- history guard ------------------------------------------------------------------------
    op.execute(HISTORY_FUNCTION)
    for table in HISTORY_TABLES:
        op.execute(f"CREATE TRIGGER trg_{table}_history BEFORE UPDATE ON {table} "
                   "FOR EACH ROW EXECUTE FUNCTION content_history_guard()")

    # ---- creator_content_clusters: one row per Output01 category a creator posts in --------
    op.add_column("creator_content_clusters", sa.Column("creator_id", sa.UUID()))
    op.execute(
        "UPDATE creator_content_clusters c SET creator_id = r.creator_id "
        "FROM creator_representations r WHERE r.id = c.representation_id"
    )
    op.alter_column("creator_content_clusters", "creator_id", nullable=False)
    op.create_foreign_key("fk_cluster_creator", "creator_content_clusters", "creator_profiles",
                          ["creator_id"], ["id"], ondelete="CASCADE")
    op.drop_constraint("creator_content_clusters_representation_id_fkey",
                       "creator_content_clusters", type_="foreignkey")
    op.alter_column("creator_content_clusters", "representation_id", nullable=True)
    op.create_foreign_key("fk_cluster_representation", "creator_content_clusters",
                          "creator_representations", ["representation_id"], ["id"],
                          ondelete="SET NULL")
    for column in (
        sa.Column("category_id", sa.String(80)),
        sa.Column("subcategory_id", sa.String(120)),
        sa.Column("taxonomy_version", sa.String(32)),
        sa.Column("label_source", sa.String(16), nullable=False,
                  server_default=sa.text("'LEGACY'")),
        sa.Column("model_version_id", sa.UUID()),
        sa.Column("embedding_role", sa.String(16)),
        sa.Column("encoder_name", sa.String(80)),
        sa.Column("encoder_revision", sa.String(64)),
        sa.Column("recipe_version", sa.String(80)),
        sa.Column("source_hash", sa.String(64)),
        sa.Column("mean_confidence", sa.Numeric(5, 4)),
        sa.Column("top_tag_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  server_default=sa.text("'[]'")),
        sa.Column("exemplar_item_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  server_default=sa.text("'[]'")),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("built_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
    ):
        op.add_column("creator_content_clusters", column)
    op.create_foreign_key("fk_cluster_model_version", "creator_content_clusters",
                          "model_versions", ["model_version_id"], ["id"], ondelete="RESTRICT")
    op.create_check_constraint("ck_cluster_label_source", "creator_content_clusters",
                               "label_source IN ('LEGACY', 'OUTPUT01')")
    op.create_check_constraint("ck_cluster_role", "creator_content_clusters",
                               "embedding_role IS NULL OR embedding_role IN ('query', 'passage')")
    op.create_index("uq_cluster_current", "creator_content_clusters", ["creator_id", "label"],
                    unique=True, postgresql_where=sa.text("is_current = true"))
    op.create_index("ix_cluster_creator", "creator_content_clusters", ["creator_id"],
                    postgresql_where=sa.text("is_current = true"))


def downgrade() -> None:
    _guard("EXISTS (SELECT 1 FROM content_item_predictions) "
           "OR EXISTS (SELECT 1 FROM content_item_embeddings) "
           "OR EXISTS (SELECT 1 FROM content_item_human_labels) "
           "OR EXISTS (SELECT 1 FROM creator_content_clusters WHERE label_source = 'OUTPUT01')",
           "Content data exists: export or prune it before downgrading 0015")
    op.drop_index("ix_cluster_creator", table_name="creator_content_clusters")
    op.drop_index("uq_cluster_current", table_name="creator_content_clusters")
    op.drop_constraint("ck_cluster_role", "creator_content_clusters", type_="check")
    op.drop_constraint("ck_cluster_label_source", "creator_content_clusters", type_="check")
    op.drop_constraint("fk_cluster_model_version", "creator_content_clusters",
                       type_="foreignkey")
    for name in (
        "built_at", "is_current", "exemplar_item_ids", "top_tag_ids", "mean_confidence",
        "source_hash", "recipe_version", "encoder_revision", "encoder_name", "embedding_role",
        "model_version_id", "label_source", "taxonomy_version", "subcategory_id", "category_id",
    ):
        op.drop_column("creator_content_clusters", name)
    op.drop_constraint("fk_cluster_representation", "creator_content_clusters",
                       type_="foreignkey")
    op.execute("DELETE FROM creator_content_clusters WHERE representation_id IS NULL")
    op.alter_column("creator_content_clusters", "representation_id", nullable=False)
    op.create_foreign_key("creator_content_clusters_representation_id_fkey",
                          "creator_content_clusters", "creator_representations",
                          ["representation_id"], ["id"], ondelete="CASCADE")
    op.drop_constraint("fk_cluster_creator", "creator_content_clusters", type_="foreignkey")
    op.drop_column("creator_content_clusters", "creator_id")

    for table in HISTORY_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_history ON {table}")
    op.drop_table("content_item_human_labels")
    op.drop_table("content_item_embeddings")
    op.drop_table("content_item_predictions")
    op.execute("DROP FUNCTION IF EXISTS content_history_guard()")

    op.drop_constraint("uq_content_item_creator", "creator_content_items", type_="unique")

    # Content-model rows describe outputs whose tables are gone; the old schema cannot hold them.
    op.execute("DELETE FROM model_versions WHERE task <> 'match_ranker'")
    op.drop_index("uq_model_active_task", table_name="model_versions")
    for name in ("ck_model_retired_at", "ck_model_output02_reviewed",
                 "ck_model_activation_approved", "ck_model_active_status", "ck_model_status",
                 "ck_model_task"):
        op.drop_constraint(name, "model_versions", type_="check")
    op.drop_constraint("fk_model_approved_by", "model_versions", type_="foreignkey")
    for name in (
        "retired_at", "activated_at", "created_at", "validation_report_uri", "approved_at",
        "approved_by", "unavailable_label_ids", "manifest_sha256", "encoder_revision",
        "encoder_name", "output_schema_version", "taxonomy_version", "status", "task",
    ):
        op.drop_column("model_versions", name)
    op.alter_column("model_versions", "artifact_path", type_=sa.String(300),
                    existing_type=sa.String(1024), existing_nullable=True)
    op.alter_column("model_versions", "feature_version", type_=sa.String(32),
                    existing_type=sa.String(64), existing_nullable=False)
    op.alter_column("model_versions", "model_version", type_=sa.String(32),
                    existing_type=sa.String(512), existing_nullable=False)
