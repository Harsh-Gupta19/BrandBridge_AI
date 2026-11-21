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
    # Top-level product revisions only; annotation_training/ and research/ are separate trees.
    version_files = [
        f for f in (BACKEND / "alembic" / "versions").glob("*.py") if not f.name.startswith("_")
    ]
    assert len(list(script.walk_revisions())) == len(version_files)
    # alembic_version.version_num is VARCHAR(32).
    assert all(len(rev.revision) <= 32 for rev in script.walk_revisions())
    assert head == "cu_0001_content_understanding"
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
    # cu_0001_content_understanding: squashed content-understanding storage.
    content = sql.split("-> cu_0001_content_understanding")[1]
    for table in (
        "taxonomy_terms", "content_model_versions", "content_item_predictions",
        "content_item_commercial_predictions", "content_item_language_predictions",
        "content_item_human_labels", "creator_content_snapshots", "content_processing_jobs",
    ):
        assert f"CREATE TABLE {table}" in content
        assert f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY" in content
    assert "CREATE VIEW creator_content_evidence_current" in content
    assert "CREATE VIEW content_item_outputs_current" in content
    assert "UNIQUE NULLS NOT DISTINCT (content_item_id, model_version_id, input_sha256)" in content
    assert "input_sha256 BYTEA" in content and "payload" not in content
    assert content.count("ON CONFLICT (taxonomy_version, kind, term_id) DO UPDATE") == 1
    assert "'brand_sponsored','affiliate_marketplace','self_promotion','organic'" in content
    assert "ARRAY['anon', 'authenticated']" in content
    assert "GRANT" not in content
    # Research data and the squashed-away tables never reach the product chain.
    for absent in (
        "research.", "content_item_embeddings", "content_item_review_queue",
        "ml_model_versions", "creator_content_analysis", "creator_output_snapshots",
        "content_item_commercial_intent_predictions",
    ):
        assert absent not in sql
    output.truncate(0)
    output.seek(0)
    command.downgrade(cfg, f"{head}:base", sql=True)
    assert "DROP TABLE users" in output.getvalue()
    assert "DROP EXTENSION" not in output.getvalue()


def test_taxonomy_seed_covers_every_term():
    import importlib.util
    import json

    path = BACKEND / "alembic/versions/cu_0001_content_understanding.py"
    spec = importlib.util.spec_from_file_location("cu_0001", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    data = json.loads(module.TAXONOMY_FILE.read_text())
    seed = module.seed_taxonomy_sql()
    assert seed.count("\n('") + seed.count("VALUES\n(") >= 1
    for term in data["terms"]:
        assert "'" + term["id"] + "'" in seed
    assert "'1.1-draft'" in seed
    assert "ARRAY['hi','en']::text[]" in seed  # hinglish ISO codes


def test_research_tree_is_separate_and_local():
    cfg = Config()
    cfg.set_main_option("script_location", str(BACKEND / "alembic/research"))
    cfg.set_main_option("version_locations", str(BACKEND / "alembic/versions/research"))
    script = ScriptDirectory.from_config(cfg)
    assert script.get_heads() == ["research_0001"]
    env = (BACKEND / "alembic/research/env.py").read_text()
    assert 'version_table_schema="research"' in env
    assert "DATABASE_URL" not in env.split('"""', 2)[-1]
