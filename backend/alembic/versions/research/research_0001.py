"""Research-only storage (local): corpus embeddings and the Output01 review queue.

Lives in schema `research`, never in the product chain or Supabase. Needs the product head
`cu_0001_content_understanding` (foreign keys into public tables).
"""

from alembic import op

revision = "research_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(
        """
CREATE TABLE research.content_item_embeddings (
  id UUID NOT NULL,
  content_item_id UUID NOT NULL,
  model_version_id UUID NOT NULL,
  input_sha256 BYTEA NOT NULL,
  embedding VECTOR(384) NOT NULL,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  PRIMARY KEY (id),
  CONSTRAINT uq_research_embedding_input UNIQUE (content_item_id, model_version_id, input_sha256),
  CONSTRAINT ck_research_embedding_hash CHECK (length(input_sha256) = 32),
  FOREIGN KEY (content_item_id) REFERENCES creator_content_items (id) ON DELETE RESTRICT,
  FOREIGN KEY (model_version_id) REFERENCES content_model_versions (id) ON DELETE RESTRICT
);
CREATE TABLE research.content_item_review_queue (
  id UUID NOT NULL,
  prediction_id UUID NOT NULL,
  status VARCHAR(16) DEFAULT 'pending' NOT NULL,
  reasons JSONB DEFAULT '[]' NOT NULL,
  sample_seed VARCHAR(120) NOT NULL,
  score_threshold FLOAT NOT NULL,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  resolved_at TIMESTAMP WITH TIME ZONE,
  resolved_by_label_id UUID,
  PRIMARY KEY (id),
  CONSTRAINT uq_research_review_prediction UNIQUE (prediction_id),
  CONSTRAINT ck_research_review_status CHECK (status IN ('pending','done','skipped')),
  CONSTRAINT ck_research_review_threshold CHECK (score_threshold BETWEEN 0 AND 1),
  FOREIGN KEY (prediction_id) REFERENCES content_item_predictions (id) ON DELETE RESTRICT,
  FOREIGN KEY (resolved_by_label_id) REFERENCES content_item_human_labels (id) ON DELETE RESTRICT
);
CREATE INDEX ix_research_review_status ON research.content_item_review_queue (status);
"""
    )


def downgrade() -> None:
    op.execute("DROP TABLE research.content_item_review_queue")
    op.execute("DROP TABLE research.content_item_embeddings")
