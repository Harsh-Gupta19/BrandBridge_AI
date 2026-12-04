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
    assert head == "0024_campaign_content_reqs"
    # alembic_version.version_num is VARCHAR(32): a longer id runs the migration, then fails to
    # record it (the 0022 draft did, on a local test database).
    too_long = [r.revision for r in script.walk_revisions() if len(r.revision) > 32]
    assert not too_long, f"revision ids longer than 32 characters: {too_long}"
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
    # 0017_rag_documents: RAG v1 ownership, statuses, full-text and nullable vectors.
    rag = sql[sql.index("-- Running upgrade 0016_creator_ml_split -> 0017_rag_documents"):]
    for column in (
        "brand_profile_id UUID", "product_id UUID", "campaign_id UUID",
        "visibility VARCHAR(24) DEFAULT 'INTERNAL' NOT NULL", "title VARCHAR(255)",
        "language VARCHAR(8)", "ingest_error TEXT", "updated_at TIMESTAMP WITH TIME ZONE",
        "page_from SMALLINT", "page_to SMALLINT", "section_title VARCHAR(255)",
        "text_sha256 VARCHAR(64)", "encoder_revision VARCHAR(64)",
        "embedding_role VARCHAR(8) DEFAULT 'passage' NOT NULL",
        "created_at TIMESTAMP WITH TIME ZONE",
    ):
        assert f"ADD COLUMN {column}" in rag, column
    assert "fk_documents_brand_profile FOREIGN KEY(brand_profile_id) REFERENCES " \
        "brand_profiles (id) ON DELETE CASCADE" in rag
    for check in ("ck_document_type", "ck_document_visibility", "ck_document_ingest_status",
                  "ck_chunk_embedding_role", "ck_chunk_pages"):
        assert f"CONSTRAINT {check} CHECK" in rag, check
    assert "'PRODUCT_SHEET', 'GUIDELINE', 'OTHER'" in rag
    assert "uq_document_brand_sha256 UNIQUE (brand_profile_id, checksum)" in rag
    assert "RAISE NOTICE '0017_rag_documents: removed % duplicate document(s)'" in rag
    assert "SET document_type = 'GUIDELINE' WHERE document_type = 'CREATOR_GUIDELINES'" in rag
    assert "ADD COLUMN tsv TSVECTOR GENERATED ALWAYS AS " \
        "(to_tsvector('simple', coalesce(chunk_text, ''))) STORED" in rag
    assert "CREATE INDEX ix_chunk_tsv ON document_chunks USING gin (tsv)" in rag
    assert "ALTER TABLE document_chunks ALTER COLUMN embedding DROP NOT NULL" in rag
    # No earlier migration enables row-level security, so 0017 doesn't either.
    assert "ROW LEVEL SECURITY" not in rag
    # 0017_rag_documents also adds cache_hit and the whitelisted details JSON on
    # ai_execution_logs (folded in from the former 0018_ai_log_rag_fields).
    assert "ALTER TABLE ai_execution_logs ADD COLUMN cache_hit BOOLEAN" in rag
    assert "ALTER TABLE ai_execution_logs ADD COLUMN details JSONB DEFAULT '{}'::jsonb NOT NULL" in rag
    assert "0018_ai_log_rag_fields" not in sql
    # 0018_matching_inputs: brand split, campaign terms, FAIL vs REVIEW, evidence sources. No table.
    mi = sql[sql.index("-- Running upgrade 0017_rag_documents -> 0018_matching_inputs"):]
    assert "ALTER TABLE brand_profiles ADD COLUMN ml_split VARCHAR(16)" in mi
    assert "ck_brand_ml_split" in mi and "ck_brand_ml_split_assigned" in mi
    assert "CREATE INDEX ix_brand_ml_split ON brand_profiles (ml_split) WHERE ml_split IS NOT NULL" in mi
    assert "'food_and_cooking'" in mi  # ck_brand_vertical now also takes taxonomy ids
    assert "ALTER TABLE campaign_requirements ADD COLUMN collaboration_model VARCHAR(16)" in mi
    assert "'BARTER_PLUS_FEE'" not in mi
    assert "ALTER TABLE campaign_requirements ADD COLUMN deliverables JSONB DEFAULT '[]' NOT NULL" in mi
    assert "ALTER TABLE campaign_requirements ADD COLUMN strict_budget BOOLEAN DEFAULT false NOT NULL" in mi
    assert "ck_req_collaboration_model" in mi and "ck_req_deliverables_array" in mi
    assert "ALTER TABLE eligibility_exclusions ADD COLUMN outcome VARCHAR(8)" in mi
    assert "CREATE INDEX ix_excl_campaign_outcome ON eligibility_exclusions" in mi
    assert "ALTER TABLE match_evidence ADD COLUMN source_table VARCHAR(48)" in mi
    assert "ALTER TABLE match_evidence ADD COLUMN source_id UUID" in mi
    assert "ALTER TABLE creator_content_clusters ADD COLUMN engagement JSONB" in mi
    assert "ALTER TABLE pair_labels ADD COLUMN ml_split VARCHAR(16)" in mi
    assert "ck_pair_label_ml_split" in mi
    assert (
        "CREATE INDEX ix_pair_label_ml_split ON pair_labels (ml_split, label_source) "
        "WHERE ml_split IS NOT NULL" in mi
    )
    # 0019_active_role: one nullable column on users, no table, no backfill.
    ar = sql[sql.index("-- Running upgrade 0018_matching_inputs -> 0019_active_role"):
             sql.index("-- Running upgrade 0019_active_role -> 0020_match_storage_slim")]
    assert "ALTER TABLE users ADD COLUMN active_role VARCHAR(16)" in ar
    assert (
        "ALTER TABLE users ADD CONSTRAINT ck_users_active_role CHECK "
        "(active_role IS NULL OR active_role IN ('CREATOR', 'BRAND'))" in ar
    )
    assert "CREATE TABLE" not in ar and "UPDATE users" not in ar
    # 0020_match_storage_slim: additive, match tables only (the versions once per run in
    # match_runs, one summary row per campaign, the evidence as one JSONB per stored pair).
    ms = sql[sql.index("-- Running upgrade 0019_active_role -> 0020_match_storage_slim"):
             sql.index("-- Running upgrade 0020_match_storage_slim -> 0021_image_url_text")]
    assert "ALTER TABLE match_scores ADD COLUMN evidence JSONB" in ms
    assert "ALTER TABLE match_scores ADD COLUMN run_id UUID" in ms
    assert "CREATE TABLE match_runs" in ms and "CREATE TABLE match_campaign_summaries" in ms
    summaries = ms[ms.index("CREATE TABLE match_campaign_summaries"):]
    assert "exclusions JSONB," in summaries[:summaries.index(";")]  # E03's compact list
    assert "DROP" not in ms and "UPDATE match" not in ms  # no backfill
    for table in ("users", "creator_profiles", "brand_profiles", "campaigns", "documents"):
        assert f"ALTER TABLE {table}" not in ms
    # 0021_image_url_text: the two image URL columns widen to TEXT (signed CDN URLs pass 500).
    iu = sql[sql.index("-- Running upgrade 0020_match_storage_slim -> 0021_image_url_text"):
             sql.index("-- Running upgrade 0021_image_url_text -> 0022_content_account_index")]
    iu = iu[:iu.index("UPDATE alembic_version")]
    assert "ALTER TABLE brand_profiles ALTER COLUMN logo_uri TYPE TEXT" in iu
    assert "ALTER TABLE creator_profiles ALTER COLUMN profile_image_url TYPE TEXT" in iu
    assert "CREATE TABLE" not in iu and "DROP" not in iu and "UPDATE" not in iu
    # 0022_content_account_index: one index, built CONCURRENTLY (outside a transaction).
    ci = sql[sql.index(
        "-- Running upgrade 0021_image_url_text -> 0022_content_account_index"):
        sql.index("-- Running upgrade 0022_content_account_index -> 0023_rag_messages")]
    ci = ci[:ci.index("UPDATE alembic_version")]
    assert ("CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_content_social_account "
            "ON creator_content_items (social_account_id)") in ci
    assert "COMMIT" in ci  # the autocommit block ends the migration transaction first
    assert "CREATE TABLE" not in ci and "DROP" not in ci and "UPDATE" not in ci
    assert "ALTER TABLE" not in ci
    # 0023_rag_messages: one new table (saved Ask conversations), nothing else touched.
    rm = sql[sql.index("-- Running upgrade 0022_content_account_index -> 0023_rag_messages"):
             sql.index("-- Running upgrade 0023_rag_messages -> 0024_campaign_content_reqs")]
    rm = rm[:rm.index("UPDATE alembic_version")]
    assert "CREATE TABLE rag_messages" in rm
    assert "REFERENCES users (id) ON DELETE CASCADE" in rm
    assert "CREATE INDEX ix_rag_messages_thread ON rag_messages (user_id, conversation_id, created_at)" in rm
    assert rm.count("CREATE TABLE") == 1 and "ALTER TABLE" not in rm and "DROP" not in rm
    # 0024_campaign_content_reqs: eleven columns added to campaign_requirements, nothing else.
    cr = sql[sql.index("-- Running upgrade 0023_rag_messages -> 0024_campaign_content_reqs"):]
    cr = cr[:cr.index("UPDATE alembic_version")]
    for column in ("subcategories JSONB DEFAULT '[]' NOT NULL", "formats_not_wanted JSONB",
                   "requirement_text TEXT", "requirement_text_hash VARCHAR(64)",
                   "requirement_embedding VECTOR(384)", "requirement_encoder_revision VARCHAR(64)"):
        assert f"ALTER TABLE campaign_requirements ADD COLUMN {column}" in cr
    assert cr.count("ADD COLUMN") == 11
    assert "CREATE TABLE" not in cr and "DROP" not in cr and "UPDATE" not in cr
    assert "CREATE TABLE campaign_terms" not in sql
    output.truncate(0)
    output.seek(0)
    command.downgrade(cfg, f"{head}:base", sql=True)
    assert "DROP TABLE users" in output.getvalue()
    assert "DROP INDEX CONCURRENTLY IF EXISTS ix_content_social_account" in output.getvalue()
    assert "DROP TABLE rag_messages" in output.getvalue()
    assert "ALTER TABLE campaign_requirements DROP COLUMN requirement_embedding" in output.getvalue()
    assert "DROP EXTENSION" not in output.getvalue()
