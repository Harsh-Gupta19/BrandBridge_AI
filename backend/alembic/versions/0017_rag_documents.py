"""RAG v1 documents and chunks (docs/rag/README.md).

- documents: brand_profile_id (FK, CASCADE, backfilled from owner_id), product_id and
  campaign_id (SET NULL), visibility, title (backfilled from filename), language,
  ingest_error, updated_at; checks on document_type / visibility / ingest_status; one copy
  of a file per brand (duplicates removed first, oldest kept); owner indexes.
  document_type CREATOR_GUIDELINES becomes GUIDELINE.
- document_chunks: page_from / page_to (backfilled from page_number), section_title,
  text_sha256, a generated full-text column (tsv, 'simple', GIN), encoder_revision,
  embedding_role, created_at; embedding becomes nullable (full-text fallback).
- ai_execution_logs: cache_hit BOOLEAN NULL (whether an answer came from the answer cache;
  NULL for workflows without a cache) and details JSONB NOT NULL DEFAULT '{}' (only the keys
  the application whitelists: route, fallback, question_len, chunks [{id, score}],
  violations, timings_ms; never question or chunk text, enforced in
  app/repositories/ai_log_repo.py). Folded in from the former 0018_ai_log_rag_fields (F7),
  so RAG ships as one revision.

Kept for compatibility: owner_type / owner_id, storage_uri, chunk_text, page_number.
Numbered 0017 to follow main's 0015_content_intelligence and 0016_creator_ml_split.
No row-level security: no earlier migration (0001-0016) enables it.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0017_rag_documents"
down_revision = "0016_creator_ml_split"
branch_labels = None
depends_on = None

DOC_TYPE_CHECK = "document_type IN ('PRODUCT_SHEET', 'GUIDELINE', 'OTHER')"
VISIBILITY_CHECK = "visibility IN ('INTERNAL', 'SHARED_WITH_CREATORS')"
STATUS_CHECK = "ingest_status IN ('PENDING', 'PROCESSING', 'READY', 'FAILED')"
ROLE_CHECK = "embedding_role IN ('passage')"
PAGES_CHECK = "page_to IS NULL OR page_from IS NULL OR page_to >= page_from"
CHUNK_TSV = "to_tsvector('simple', coalesce(chunk_text, ''))"

# Keep the oldest copy of each file per owner; chunks of the others go with them (CASCADE).
REMOVE_DUPLICATES = """
DO $$
DECLARE removed integer;
BEGIN
  WITH ranked AS (
    SELECT id, row_number() OVER (
      PARTITION BY owner_type, owner_id, checksum ORDER BY created_at, id
    ) AS n
    FROM documents
    WHERE checksum IS NOT NULL
  )
  DELETE FROM documents d USING ranked r WHERE d.id = r.id AND r.n > 1;
  GET DIAGNOSTICS removed = ROW_COUNT;
  RAISE NOTICE '0017_rag_documents: removed % duplicate document(s)', removed;
END $$;
"""


def upgrade() -> None:
    # documents
    op.add_column("documents", sa.Column("brand_profile_id", sa.UUID(), nullable=True))
    op.add_column("documents", sa.Column("product_id", sa.UUID(), nullable=True))
    op.add_column("documents", sa.Column("campaign_id", sa.UUID(), nullable=True))
    op.add_column(
        "documents",
        sa.Column("visibility", sa.String(24), nullable=False,
                  server_default=sa.text("'INTERNAL'")),
    )
    op.add_column("documents", sa.Column("title", sa.String(255), nullable=True))
    op.add_column("documents", sa.Column("language", sa.String(8), nullable=True))
    op.add_column("documents", sa.Column("ingest_error", sa.Text(), nullable=True))
    op.add_column(
        "documents",
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
    )
    op.create_foreign_key("fk_documents_brand_profile", "documents", "brand_profiles",
                          ["brand_profile_id"], ["id"], ondelete="CASCADE")
    op.create_foreign_key("fk_documents_product", "documents", "brand_products",
                          ["product_id"], ["id"], ondelete="SET NULL")
    op.create_foreign_key("fk_documents_campaign", "documents", "campaigns",
                          ["campaign_id"], ["id"], ondelete="SET NULL")

    op.execute(
        """
        UPDATE documents d SET brand_profile_id = d.owner_id
        FROM brand_profiles b
        WHERE d.owner_type = 'BRAND' AND b.id = d.owner_id
        """
    )
    op.execute("UPDATE documents SET title = filename WHERE title IS NULL")
    op.alter_column("documents", "title", existing_type=sa.String(255), nullable=False)
    op.execute(
        "UPDATE documents SET document_type = 'GUIDELINE' "
        "WHERE document_type = 'CREATOR_GUIDELINES'"
    )
    op.execute(REMOVE_DUPLICATES)

    op.create_check_constraint("ck_document_type", "documents", DOC_TYPE_CHECK)
    op.create_check_constraint("ck_document_visibility", "documents", VISIBILITY_CHECK)
    op.create_check_constraint("ck_document_ingest_status", "documents", STATUS_CHECK)
    op.create_unique_constraint("uq_document_brand_sha256", "documents",
                                ["brand_profile_id", "checksum"])
    op.create_index("ix_documents_brand_status", "documents",
                    ["brand_profile_id", "ingest_status"])
    op.create_index("ix_documents_campaign", "documents", ["campaign_id"])
    op.create_index("ix_documents_product", "documents", ["product_id"])

    # document_chunks
    op.add_column("document_chunks", sa.Column("page_from", sa.SmallInteger(), nullable=True))
    op.add_column("document_chunks", sa.Column("page_to", sa.SmallInteger(), nullable=True))
    op.add_column("document_chunks", sa.Column("section_title", sa.String(255), nullable=True))
    op.add_column("document_chunks", sa.Column("text_sha256", sa.String(64), nullable=True))
    op.add_column(
        "document_chunks",
        sa.Column("tsv", postgresql.TSVECTOR(), sa.Computed(CHUNK_TSV, persisted=True),
                  nullable=True),
    )
    op.add_column("document_chunks",
                  sa.Column("encoder_revision", sa.String(64), nullable=True))
    op.add_column(
        "document_chunks",
        sa.Column("embedding_role", sa.String(8), nullable=False,
                  server_default=sa.text("'passage'")),
    )
    op.add_column(
        "document_chunks",
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
    )
    op.execute("UPDATE document_chunks SET page_from = page_number, page_to = page_number")
    # A chunk can be stored before (or without) its vector: full-text fallback (README §7).
    op.alter_column("document_chunks", "embedding", nullable=True)
    op.create_check_constraint("ck_chunk_embedding_role", "document_chunks", ROLE_CHECK)
    op.create_check_constraint("ck_chunk_pages", "document_chunks", PAGES_CHECK)
    op.create_index("ix_chunk_tsv", "document_chunks", ["tsv"], postgresql_using="gin")

    # ai_execution_logs (RAG answers)
    op.add_column("ai_execution_logs", sa.Column("cache_hit", sa.Boolean(), nullable=True))
    op.add_column(
        "ai_execution_logs",
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  server_default=sa.text("'{}'::jsonb")),
    )


def downgrade() -> None:
    op.drop_column("ai_execution_logs", "details")
    op.drop_column("ai_execution_logs", "cache_hit")

    op.drop_index("ix_chunk_tsv", table_name="document_chunks")
    op.drop_constraint("ck_chunk_pages", "document_chunks", type_="check")
    op.drop_constraint("ck_chunk_embedding_role", "document_chunks", type_="check")
    # Chunks without a vector can't satisfy the old NOT NULL.
    op.execute("DELETE FROM document_chunks WHERE embedding IS NULL")
    op.alter_column("document_chunks", "embedding", nullable=False)
    for column in ("created_at", "embedding_role", "encoder_revision", "tsv",
                   "text_sha256", "section_title", "page_to", "page_from"):
        op.drop_column("document_chunks", column)

    op.drop_index("ix_documents_product", table_name="documents")
    op.drop_index("ix_documents_campaign", table_name="documents")
    op.drop_index("ix_documents_brand_status", table_name="documents")
    op.drop_constraint("uq_document_brand_sha256", "documents", type_="unique")
    op.drop_constraint("ck_document_ingest_status", "documents", type_="check")
    op.drop_constraint("ck_document_visibility", "documents", type_="check")
    op.drop_constraint("ck_document_type", "documents", type_="check")
    op.execute(
        "UPDATE documents SET document_type = 'CREATOR_GUIDELINES' "
        "WHERE document_type = 'GUIDELINE'"
    )
    op.drop_constraint("fk_documents_campaign", "documents", type_="foreignkey")
    op.drop_constraint("fk_documents_product", "documents", type_="foreignkey")
    op.drop_constraint("fk_documents_brand_profile", "documents", type_="foreignkey")
    for column in ("updated_at", "ingest_error", "language", "title", "visibility",
                   "campaign_id", "product_id", "brand_profile_id"):
        op.drop_column("documents", column)
