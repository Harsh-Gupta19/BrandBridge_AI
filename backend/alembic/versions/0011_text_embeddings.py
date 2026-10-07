# ruff: noqa: E501
# Embedded SQL/HTML retains natural line widths. Other lint rules still apply.
"""Versioned, dimension-flexible text embeddings; legacy vectors are unchanged."""

from alembic import op

revision = "0011_text_embeddings"
down_revision = "0010_bulk_ingestion"
branch_labels = None
depends_on = None


def upgrade():
    # This migration is independent of application mappings and model downloads.
    op.execute("""
    CREATE TABLE embedding_configurations (
        id UUID NOT NULL,
        fingerprint VARCHAR(64) NOT NULL,
        model_key VARCHAR(16) NOT NULL,
        model_id VARCHAR(160) NOT NULL,
        revision VARCHAR(40) NOT NULL,
        dimensions INTEGER NOT NULL,
        settings JSONB NOT NULL,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
        PRIMARY KEY (id),
        CONSTRAINT ck_embedding_config_dimensions CHECK (dimensions BETWEEN 1 AND 16000),
        CONSTRAINT uq_embedding_config_dimension UNIQUE (id, dimensions),
        UNIQUE (fingerprint)
    )
    """)
    op.execute("""
    CREATE TABLE embedding_runs (
        id UUID NOT NULL,
        configuration_id UUID NOT NULL,
        operator VARCHAR(160) NOT NULL,
        status VARCHAR(24) NOT NULL,
        runtime JSONB NOT NULL,
        counts JSONB NOT NULL,
        error TEXT,
        started_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
        finished_at TIMESTAMP WITH TIME ZONE,
        PRIMARY KEY (id),
        CONSTRAINT uq_embedding_run_configuration UNIQUE (id, configuration_id),
        CONSTRAINT ck_embedding_run_operator CHECK (length(trim(operator)) > 0),
        FOREIGN KEY(configuration_id) REFERENCES embedding_configurations (id)
    )
    """)
    op.execute("""
    CREATE TABLE embedding_jobs (
        id UUID NOT NULL,
        configuration_id UUID NOT NULL,
        run_id UUID NOT NULL,
        creator_id UUID NOT NULL,
        content_id UUID,
        source_key VARCHAR(80) NOT NULL,
        source_kind VARCHAR(16) NOT NULL,
        source_hash VARCHAR(64) NOT NULL,
        provenance VARCHAR(24) NOT NULL,
        status VARCHAR(16) NOT NULL,
        attempts INTEGER NOT NULL,
        chunk_count INTEGER NOT NULL,
        error TEXT,
        updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
        PRIMARY KEY (id),
        CONSTRAINT uq_embedding_job_configuration UNIQUE (id, configuration_id),
        FOREIGN KEY(run_id, configuration_id) REFERENCES embedding_runs (id, configuration_id),
        CONSTRAINT uq_embedding_job_source UNIQUE (configuration_id, source_key, source_hash),
        CONSTRAINT ck_embedding_job_kind CHECK (source_kind IN ('caption', 'bio')),
        CONSTRAINT ck_embedding_job_status CHECK (status IN ('RUNNING', 'READY', 'FAILED', 'STALE')),
        FOREIGN KEY(configuration_id) REFERENCES embedding_configurations (id),
        FOREIGN KEY(creator_id) REFERENCES creator_profiles (id) ON DELETE CASCADE,
        FOREIGN KEY(content_id) REFERENCES creator_content_items (id) ON DELETE CASCADE
    )
    """)
    op.execute(
        "CREATE INDEX ix_embedding_job_configuration_status ON embedding_jobs "
        "(configuration_id, status)"
    )
    op.execute("""
    CREATE TABLE text_embeddings (
        id UUID NOT NULL,
        job_id UUID NOT NULL,
        configuration_id UUID NOT NULL,
        dimensions INTEGER NOT NULL,
        chunk_index INTEGER NOT NULL,
        chunk_text TEXT NOT NULL,
        embedded_text TEXT NOT NULL,
        start_offset INTEGER NOT NULL,
        end_offset INTEGER NOT NULL,
        token_count INTEGER NOT NULL,
        forced_split BOOLEAN NOT NULL,
        embedding VECTOR NOT NULL,
        PRIMARY KEY (id),
        FOREIGN KEY(job_id, configuration_id) REFERENCES embedding_jobs (id, configuration_id) ON DELETE CASCADE,
        FOREIGN KEY(configuration_id, dimensions) REFERENCES embedding_configurations (id, dimensions),
        CONSTRAINT uq_text_embedding_chunk UNIQUE (job_id, chunk_index),
        CONSTRAINT ck_text_embedding_dimension CHECK (vector_dims(embedding) = dimensions),
        CONSTRAINT ck_text_embedding_offsets CHECK (start_offset >= 0 AND end_offset > start_offset),
        CONSTRAINT ck_text_embedding_chunk CHECK (chunk_index >= 0 AND token_count > 0)
    )
    """)


def downgrade():
    """Drops generated vectors and their audit history; export before downgrading."""
    op.drop_table("text_embeddings")
    op.drop_table("embedding_jobs")
    op.drop_table("embedding_runs")
    op.drop_table("embedding_configurations")
