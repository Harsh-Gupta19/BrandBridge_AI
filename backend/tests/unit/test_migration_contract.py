"""Migration graph and offline SQL checks that do not require a running database."""

from io import StringIO
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

from alembic import command

BACKEND = Path(__file__).resolve().parents[2]


def test_linear_migration_chain_and_offline_sql(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://test:test@localhost/test")
    output = StringIO()
    cfg = Config(output_buffer=output)
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert len(heads) == 1, f"migration graph has several heads: {heads}"
    head = heads[0]
    assert head == "0016_creator_ml_split"
    version_files = list((BACKEND / "alembic" / "versions").glob("[0-9]*.py"))
    assert len(list(script.walk_revisions())) == len(version_files)
    command.upgrade(cfg, "head", sql=True)
    sql = output.getvalue()
    assert "CREATE EXTENSION IF NOT EXISTS vector" in sql
    assert "USING hnsw" in sql
    assert "VECTOR(384)" in sql
    assert "CREATE TABLE user_roles" in sql
    assert "CREATE TABLE wall_follows" in sql
    assert "fk_proposals_match_score_id" in sql
    assert "CREATE TABLE social_connections" in sql
    assert "CREATE TABLE rate_card_bundles" in sql
    assert "ADD COLUMN like_count BIGINT" in sql
    # 0011_brand_presence: brands share social_accounts; triggers replace the foreign key.
    assert "RENAME creator_id TO profile_id" in sql
    assert "CREATE TRIGGER trg_social_profile_check" in sql
    assert "CREATE UNIQUE INDEX uq_brand_name_ci ON brand_profiles (lower(brand_name))" in sql
    assert "GENERATED ALWAYS AS (to_tsvector(" in sql
    # 0012_creator_gender: optional self-declared gender.
    assert "ADD COLUMN gender VARCHAR(24)" in sql
    # 0013_brand_vertical: one vertical per brand, checked and indexed.
    assert "ADD COLUMN vertical VARCHAR(32)" in sql
    assert "ck_brand_vertical" in sql
    assert "CREATE INDEX ix_brand_vertical ON brand_profiles (vertical)" in sql
    # 0014_search_representations: brand/campaign vectors and creator provenance.
    assert "CREATE TABLE brand_representations" in sql
    assert "CREATE TABLE campaign_representations" in sql
    assert "ADD COLUMN encoder_revision" in sql
    # 0015_content_intelligence: three content tables, main's registry and clusters extended.
    assert "CREATE TABLE content_item_predictions" in sql
    assert "CREATE TABLE content_item_embeddings" in sql
    assert "CREATE TABLE content_item_human_labels" in sql
    for absent in ("content_model_versions", "ml_model_versions", "taxonomy_terms",
                   "creator_content_snapshots", "content_processing_jobs",
                   "creator_content_analysis", "content_item_review_queue",
                   "creator_output_snapshots"):
        assert f"CREATE TABLE {absent}" not in sql
    assert "ALTER TABLE model_versions ALTER COLUMN model_version TYPE VARCHAR(512)" in sql
    assert "uq_content_item_creator" in sql
    assert "CREATE TRIGGER trg_content_item_predictions_history" in sql
    assert "CREATE INDEX ix_item_emb_vec ON content_item_embeddings USING hnsw" in sql
    # 0016_creator_ml_split: the frozen creator split for model work, NULL by default.
    assert "ALTER TABLE creator_profiles ADD COLUMN ml_split VARCHAR(16)" in sql
    assert "ALTER TABLE creator_profiles ADD COLUMN ml_split_assigned_at TIMESTAMP WITH TIME ZONE" in sql
    assert "ck_creator_ml_split" in sql and "ck_creator_ml_split_assigned" in sql
    assert "CREATE INDEX ix_creator_ml_split ON creator_profiles (ml_split) WHERE ml_split IS NOT NULL" in sql
    output.truncate(0)
    output.seek(0)
    command.downgrade(cfg, f"{head}:base", sql=True)
    assert "DROP TABLE users" in output.getvalue()
    assert "DROP EXTENSION" not in output.getvalue()
