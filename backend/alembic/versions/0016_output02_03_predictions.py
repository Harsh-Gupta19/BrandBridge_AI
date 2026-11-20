"""Add immutable local-shadow commercial/language predictions and scoped human reviews."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0016_output02_03_predictions"
down_revision = "0015_output01_input_revisions"
branch_labels = None
depends_on = None

PREVIOUS_SUPERSEDES = "CREATE OR REPLACE FUNCTION output01_check_supersedes() RETURNS trigger LANGUAGE plpgsql AS $$\nDECLARE previous uuid; reviewed content_item_predictions%ROWTYPE;\nBEGIN\n IF NEW.prediction_id IS NULL OR NEW.input_hash IS NULL THEN RAISE EXCEPTION 'New human labels require a reviewed input revision'; END IF;\n SELECT * INTO reviewed FROM content_item_predictions WHERE id=NEW.prediction_id;\n IF NOT FOUND OR reviewed.content_item_id<>NEW.content_item_id OR reviewed.input_hash IS DISTINCT FROM NEW.input_hash\n OR (NEW.model_version IS NOT NULL AND NEW.model_version<>reviewed.model_version) THEN RAISE EXCEPTION 'Human review revision mismatch'; END IF;\n PERFORM pg_advisory_xact_lock(hashtextextended(NEW.content_item_id::text || ':' || NEW.head || ':' || NEW.input_hash,0));\n SELECT h.id INTO previous FROM content_item_human_labels h WHERE h.content_item_id=NEW.content_item_id AND h.head=NEW.head AND h.input_hash=NEW.input_hash\n AND NOT EXISTS(SELECT 1 FROM content_item_human_labels n WHERE n.supersedes_id=h.id)\n ORDER BY h.labelled_at DESC,h.id DESC LIMIT 1;\n IF NEW.supersedes_id IS DISTINCT FROM previous THEN RAISE EXCEPTION 'Supersedes must link the latest label for the same item, head and input revision'; END IF;\n RETURN NEW;\nEND $$;"
NEW_SUPERSEDES = "CREATE OR REPLACE FUNCTION output01_check_supersedes() RETURNS trigger LANGUAGE plpgsql AS $$\nDECLARE previous uuid; reviewed record;\nBEGIN\n IF NEW.input_hash IS NULL THEN RAISE EXCEPTION 'New human labels require a reviewed input revision'; END IF;\n IF NEW.head='commercial_intent' THEN\n   SELECT content_item_id,input_hash,model_version INTO reviewed FROM content_item_commercial_intent_predictions WHERE id=NEW.commercial_prediction_id;\n ELSIF NEW.head IN ('language_group','script') THEN\n   SELECT content_item_id,input_hash,model_version INTO reviewed FROM content_item_language_predictions WHERE id=NEW.language_prediction_id;\n ELSE\n   SELECT content_item_id,input_hash,model_version INTO reviewed FROM content_item_predictions WHERE id=NEW.prediction_id;\n END IF;\n IF NOT FOUND OR reviewed.content_item_id<>NEW.content_item_id OR reviewed.input_hash IS DISTINCT FROM NEW.input_hash OR (NEW.model_version IS NOT NULL AND NEW.model_version<>reviewed.model_version) THEN RAISE EXCEPTION 'Human review revision mismatch'; END IF;\n PERFORM pg_advisory_xact_lock(hashtextextended(NEW.content_item_id::text || ':' || NEW.head || ':' || NEW.input_hash,0));\n SELECT h.id INTO previous FROM content_item_human_labels h WHERE h.content_item_id=NEW.content_item_id AND h.head=NEW.head AND h.input_hash=NEW.input_hash AND NOT EXISTS(SELECT 1 FROM content_item_human_labels n WHERE n.supersedes_id=h.id) ORDER BY h.labelled_at DESC,h.id DESC LIMIT 1;\n IF NEW.supersedes_id IS DISTINCT FROM previous THEN RAISE EXCEPTION 'Supersedes must link the latest label for the same item, head and input revision'; END IF;\n RETURN NEW;\nEND $$;"
DEPENDENCY = "CREATE FUNCTION output02_03_check_dependency() RETURNS trigger LANGUAGE plpgsql AS $$\nDECLARE actual_task text;\nBEGIN\n SELECT task INTO actual_task FROM ml_model_versions WHERE model_version=NEW.model_version;\n IF TG_TABLE_NAME='content_item_language_predictions' THEN\n   IF actual_task IS DISTINCT FROM 'output03_language' THEN RAISE EXCEPTION 'Wrong language model task'; END IF;\n ELSE\n   IF actual_task IS DISTINCT FROM 'output02_commercial_intent' THEN RAISE EXCEPTION 'Wrong commercial model task'; END IF;\n   IF NEW.dependency_prediction_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM content_item_predictions p JOIN ml_model_versions m ON m.model_version=p.model_version WHERE p.id=NEW.dependency_prediction_id AND p.content_item_id=NEW.content_item_id AND p.input_hash=NEW.input_hash AND m.task='output01_caption') THEN RAISE EXCEPTION 'Commercial prediction dependency revision mismatch'; END IF;\n   IF NEW.dependency_embedding_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM content_item_embeddings e JOIN ml_model_versions m ON m.model_version=NEW.model_version WHERE e.id=NEW.dependency_embedding_id AND e.content_item_id=NEW.content_item_id AND e.input_hash=NEW.input_hash AND e.encoder_revision=m.encoder_revision AND e.encoder_id=m.encoder_id) THEN RAISE EXCEPTION 'Commercial embedding dependency revision mismatch'; END IF;\n END IF;\n RETURN NEW;\nEND $$;"


def upgrade():
    op.execute(
        "\nCREATE TABLE content_item_commercial_intent_predictions (\n\tcommercial_intent VARCHAR(32), \n\tconfidence_band VARCHAR(8), \n\tdecided_by VARCHAR(16), \n\trule_name VARCHAR(80), \n\torganic_or_sponsored_candidate VARCHAR(12), \n\tdependency_prediction_id UUID, \n\tdependency_embedding_id UUID, \n\tid UUID NOT NULL, \n\tcontent_item_id UUID NOT NULL, \n\tmodel_version VARCHAR(512) NOT NULL, \n\tinput_hash VARCHAR(64) NOT NULL, \n\tinput_index INTEGER NOT NULL, \n\tstatus VARCHAR(16) NOT NULL, \n\tscore FLOAT, \n\tneeds_review BOOLEAN NOT NULL, \n\terror_code VARCHAR(80), \n\ttaxonomy_version VARCHAR(32) NOT NULL, \n\tpreprocessing_version VARCHAR(80) NOT NULL, \n\toutput_schema_version VARCHAR(80) NOT NULL, \n\tpayload JSONB DEFAULT '{}' NOT NULL, \n\tpredicted_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tCONSTRAINT uq_ci_prediction_revision UNIQUE (content_item_id, model_version, input_hash), \n\tCONSTRAINT ck_ci_prediction_hash CHECK (input_hash ~ '^[0-9a-f]{64}$'), \n\tCONSTRAINT ck_ci_prediction_score CHECK (input_index>=0 AND (score IS NULL OR score BETWEEN 0 AND 1)), \n\tCONSTRAINT ck_ci_prediction_status CHECK (status IN ('completed','gated','failed')), \n\tCONSTRAINT ck_ci_class CHECK (commercial_intent IS NULL OR commercial_intent IN ('Brand-sponsored','Affiliate-marketplace','Self-promotion','Organic')), \n\tCONSTRAINT ck_ci_band CHECK (confidence_band IS NULL OR confidence_band IN ('high','medium','low')), \n\tCONSTRAINT ck_ci_decider CHECK (decided_by IS NULL OR decided_by IN ('RULE','MODEL','GATE_DEFAULT')), \n\tCONSTRAINT ck_ci_state CHECK ((status='failed' AND error_code IS NOT NULL AND commercial_intent IS NULL AND score IS NULL AND confidence_band IS NULL AND decided_by IS NULL AND organic_or_sponsored_candidate IS NULL) OR (status IN ('completed','gated') AND error_code IS NULL AND commercial_intent IS NOT NULL AND confidence_band IS NOT NULL AND decided_by IS NOT NULL AND dependency_prediction_id IS NOT NULL AND organic_or_sponsored_candidate IS NOT NULL)), \n\tCONSTRAINT ck_ci_mapping CHECK (status='failed' OR organic_or_sponsored_candidate = CASE WHEN commercial_intent='Organic' THEN 'ORGANIC' WHEN commercial_intent IN ('Brand-sponsored','Affiliate-marketplace') AND confidence_band='high' THEN 'SPONSORED' ELSE 'UNKNOWN' END), \n\tCONSTRAINT ck_ci_model_dependency CHECK (decided_by IS DISTINCT FROM 'MODEL' OR (score IS NOT NULL AND dependency_embedding_id IS NOT NULL)), \n\tCONSTRAINT ck_ci_rule_score CHECK (decided_by IS NULL OR decided_by='MODEL' OR score IS NULL), \n\tCONSTRAINT ck_ci_gate_status CHECK ((status='gated') = (decided_by IS NOT DISTINCT FROM 'GATE_DEFAULT')), \n\tCONSTRAINT ck_ci_gate_mapping CHECK (status<>'gated' OR (commercial_intent='Organic' AND confidence_band='low' AND needs_review)), \n\tFOREIGN KEY(dependency_prediction_id) REFERENCES content_item_predictions (id) ON DELETE RESTRICT, \n\tFOREIGN KEY(dependency_embedding_id) REFERENCES content_item_embeddings (id) ON DELETE RESTRICT, \n\tFOREIGN KEY(content_item_id) REFERENCES creator_content_items (id) ON DELETE RESTRICT, \n\tFOREIGN KEY(model_version) REFERENCES ml_model_versions (model_version) ON DELETE RESTRICT\n)\n\n"
    )
    op.execute(
        "CREATE INDEX ix_ci_prediction_item ON content_item_commercial_intent_predictions (content_item_id)"
    )
    op.execute(
        "CREATE INDEX ix_ci_prediction_version_status ON content_item_commercial_intent_predictions (model_version, status)"
    )
    op.execute(
        "CREATE TRIGGER trg_content_item_commercial_intent_predictions_immutable BEFORE UPDATE OR DELETE ON content_item_commercial_intent_predictions FOR EACH ROW EXECUTE FUNCTION output01_reject_history_mutation()"
    )
    op.execute(
        "\nCREATE TABLE content_item_language_predictions (\n\tlanguage_group VARCHAR(64), \n\tscript VARCHAR(16), \n\tiso_languages JSONB DEFAULT '[]' NOT NULL, \n\tlabel_source VARCHAR(8), \n\trule_name VARCHAR(80), \n\tid UUID NOT NULL, \n\tcontent_item_id UUID NOT NULL, \n\tmodel_version VARCHAR(512) NOT NULL, \n\tinput_hash VARCHAR(64) NOT NULL, \n\tinput_index INTEGER NOT NULL, \n\tstatus VARCHAR(16) NOT NULL, \n\tscore FLOAT, \n\tneeds_review BOOLEAN NOT NULL, \n\terror_code VARCHAR(80), \n\ttaxonomy_version VARCHAR(32) NOT NULL, \n\tpreprocessing_version VARCHAR(80) NOT NULL, \n\toutput_schema_version VARCHAR(80) NOT NULL, \n\tpayload JSONB DEFAULT '{}' NOT NULL, \n\tpredicted_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tCONSTRAINT uq_language_prediction_revision UNIQUE (content_item_id, model_version, input_hash), \n\tCONSTRAINT ck_language_prediction_hash CHECK (input_hash ~ '^[0-9a-f]{64}$'), \n\tCONSTRAINT ck_language_prediction_score CHECK (input_index>=0 AND (score IS NULL OR score BETWEEN 0 AND 1)), \n\tCONSTRAINT ck_language_prediction_status CHECK (status IN ('completed','gated','failed')), \n\tCONSTRAINT ck_language_group CHECK (language_group IS NULL OR language_group IN ('English','Hinglish','Hindi','Other Indian languages & dialects','Unclear')), \n\tCONSTRAINT ck_language_script CHECK (script IS NULL OR script IN ('Latin','Devanagari','Mixed','Other Indic','None')), \n\tCONSTRAINT ck_language_iso_array CHECK (jsonb_typeof(iso_languages)='array'), \n\tCONSTRAINT ck_language_source CHECK (label_source IS NULL OR label_source IN ('RULE','MODEL')), \n\tCONSTRAINT ck_language_state CHECK ((status='failed' AND error_code IS NOT NULL AND language_group IS NULL AND script IS NULL AND label_source IS NULL AND score IS NULL AND iso_languages='[]'::jsonb) OR (status IN ('completed','gated') AND error_code IS NULL AND language_group IS NOT NULL AND script IS NOT NULL AND label_source IS NOT NULL)), \n\tCONSTRAINT ck_language_rule_score CHECK (label_source IS DISTINCT FROM 'RULE' OR score IS NULL), \n\tCONSTRAINT ck_language_gate CHECK (status<>'gated' OR (language_group='Unclear' AND label_source='RULE' AND score IS NULL)), \n\tFOREIGN KEY(content_item_id) REFERENCES creator_content_items (id) ON DELETE RESTRICT, \n\tFOREIGN KEY(model_version) REFERENCES ml_model_versions (model_version) ON DELETE RESTRICT\n)\n\n"
    )
    op.execute(
        "CREATE INDEX ix_language_prediction_item ON content_item_language_predictions (content_item_id)"
    )
    op.execute(
        "CREATE INDEX ix_language_prediction_version_status ON content_item_language_predictions (model_version, status)"
    )
    op.execute(
        "CREATE TRIGGER trg_content_item_language_predictions_immutable BEFORE UPDATE OR DELETE ON content_item_language_predictions FOR EACH ROW EXECUTE FUNCTION output01_reject_history_mutation()"
    )
    op.execute(DEPENDENCY)
    op.execute(
        "CREATE TRIGGER trg_content_item_commercial_intent_predictions_dependency BEFORE INSERT ON content_item_commercial_intent_predictions FOR EACH ROW EXECUTE FUNCTION output02_03_check_dependency()"
    )
    op.execute(
        "CREATE TRIGGER trg_content_item_language_predictions_dependency BEFORE INSERT ON content_item_language_predictions FOR EACH ROW EXECUTE FUNCTION output02_03_check_dependency()"
    )
    op.create_check_constraint(
        "ck_ml_commercial_activation_review",
        "ml_model_versions",
        "NOT(task='output02_commercial_intent' AND status='active' AND metrics_json->>'validation_status'='not_human_reviewed')",
    )
    op.add_column(
        "content_item_human_labels",
        sa.Column("commercial_prediction_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_human_commercial_revision",
        "content_item_human_labels",
        "content_item_commercial_intent_predictions",
        ["commercial_prediction_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.add_column(
        "content_item_human_labels",
        sa.Column("language_prediction_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_human_language_revision",
        "content_item_human_labels",
        "content_item_language_predictions",
        ["language_prediction_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.drop_constraint("ck_human_head", "content_item_human_labels", type_="check")
    op.create_check_constraint(
        "ck_human_head",
        "content_item_human_labels",
        "head IN ('category','subcategory','subject_tags','editorial_format','intent','commercial_intent','language_group','script')",
    )
    op.drop_constraint("ck_human_value_type", "content_item_human_labels", type_="check")
    op.create_check_constraint(
        "ck_human_value_type",
        "content_item_human_labels",
        "(head IN ('category','subcategory','intent','commercial_intent','language_group','script') AND jsonb_typeof(label_value)='string') OR (head IN ('subject_tags','editorial_format') AND jsonb_typeof(label_value)='array')",
    )
    op.create_check_constraint(
        "ck_human_target_family",
        "content_item_human_labels",
        "(head IN ('category','subcategory','subject_tags','editorial_format','intent') AND commercial_prediction_id IS NULL AND language_prediction_id IS NULL) OR (head='commercial_intent' AND commercial_prediction_id IS NOT NULL AND prediction_id IS NULL AND language_prediction_id IS NULL) OR (head IN ('language_group','script') AND language_prediction_id IS NOT NULL AND prediction_id IS NULL AND commercial_prediction_id IS NULL)",
    )
    op.execute(NEW_SUPERSEDES)


def downgrade():
    op.execute(
        "DO $$ BEGIN IF EXISTS(SELECT 1 FROM content_item_commercial_intent_predictions) OR EXISTS(SELECT 1 FROM content_item_language_predictions) OR EXISTS(SELECT 1 FROM content_item_human_labels WHERE head IN ('commercial_intent','language_group','script')) THEN RAISE EXCEPTION 'Cannot downgrade Output02/03 history without losing predictions or human revisions'; END IF; END $$;"
    )
    op.execute(PREVIOUS_SUPERSEDES)
    op.drop_constraint("ck_human_target_family", "content_item_human_labels", type_="check")
    op.drop_constraint("ck_human_head", "content_item_human_labels", type_="check")
    op.create_check_constraint(
        "ck_human_head",
        "content_item_human_labels",
        "head IN ('category','subcategory','subject_tags','editorial_format','intent')",
    )
    op.drop_constraint("ck_human_value_type", "content_item_human_labels", type_="check")
    op.create_check_constraint(
        "ck_human_value_type",
        "content_item_human_labels",
        "(head IN ('category','subcategory','intent') AND jsonb_typeof(label_value)='string') OR (head IN ('subject_tags','editorial_format') AND jsonb_typeof(label_value)='array')",
    )
    op.drop_constraint(
        "fk_human_commercial_revision", "content_item_human_labels", type_="foreignkey"
    )
    op.drop_column("content_item_human_labels", "commercial_prediction_id")
    op.drop_constraint(
        "fk_human_language_revision", "content_item_human_labels", type_="foreignkey"
    )
    op.drop_column("content_item_human_labels", "language_prediction_id")
    op.drop_constraint("ck_ml_commercial_activation_review", "ml_model_versions", type_="check")
    op.drop_table("content_item_language_predictions")
    op.drop_table("content_item_commercial_intent_predictions")
    op.execute("DROP FUNCTION output02_03_check_dependency()")
