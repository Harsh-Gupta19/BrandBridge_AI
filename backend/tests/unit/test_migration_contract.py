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
    # The head comes from the script directory, so a new migration does not break this test;
    # the chain must stay linear and cover every file in versions/.
    heads = script.get_heads()
    assert len(heads) == 1, f"migration graph has several heads: {heads}"
    head = heads[0]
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
    # 0014_search_representations: brand/campaign search vectors and creator provenance.
    assert "CREATE TABLE brand_representations" in sql
    assert "CREATE TABLE campaign_representations" in sql
    assert "ADD COLUMN encoder_revision" in sql
    assert (
        "uq_campaign_repr_current ON campaign_representations (campaign_id, embedding_role) "
        "WHERE is_current" in sql
    )
    # 0015_representations_and_labels: product vectors, discovery's campaign columns, pinning.
    assert "CREATE TABLE brand_product_representations" in sql
    assert "ALTER TABLE campaign_representations ADD COLUMN product_repr_id UUID" in sql
    assert "ck_camp_repr_text_source" in sql
    assert "ADD COLUMN campaign_representation_version VARCHAR(32)" in sql
    assert "ADD COLUMN gender_visible BOOLEAN DEFAULT false NOT NULL" in sql
    assert "ADD COLUMN ai_assisted BOOLEAN DEFAULT false NOT NULL" in sql
    output.truncate(0)
    output.seek(0)
    command.downgrade(cfg, f"{head}:base", sql=True)
    assert "DROP TABLE users" in output.getvalue()
    assert "DROP EXTENSION" not in output.getvalue()
