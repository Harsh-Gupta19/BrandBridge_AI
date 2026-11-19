"""Additive Output01 A+C storage; no changes to existing truth tables."""

from alembic import op

revision = "0014_output01_storage"
down_revision = "0013_brand_vertical"
branch_labels = None
depends_on = None


def upgrade():
    # Foundation already enables vector. Retain it on downgrade, including if pre-existing.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(
        "CREATE FUNCTION output01_scored_labels_valid(value jsonb, cap integer) RETURNS boolean\nLANGUAGE plpgsql IMMUTABLE AS $$\nDECLARE element jsonb; identifiers text[] := ARRAY[]::text[];\nBEGIN\n IF jsonb_typeof(value) <> 'array' THEN RETURN false; END IF;\n IF cap IS NOT NULL AND jsonb_array_length(value)>cap THEN RETURN false; END IF;\n FOR element IN SELECT * FROM jsonb_array_elements(value) LOOP\n  IF jsonb_typeof(element)<>'object' OR jsonb_typeof(element->'id') IS DISTINCT FROM 'string'\n   OR jsonb_typeof(element->'score') IS DISTINCT FROM 'number' THEN RETURN false; END IF;\n  IF (element->>'score')::numeric NOT BETWEEN 0 AND 1 OR element->>'id'=ANY(identifiers) THEN RETURN false; END IF;\n  identifiers := array_append(identifiers,element->>'id');\n END LOOP;\n RETURN true;\nEND $$;"
    )
    op.execute(
        "CREATE FUNCTION output01_reject_history_mutation() RETURNS trigger LANGUAGE plpgsql AS $$\nBEGIN RAISE EXCEPTION 'Output01 history is append-only'; END $$;"
    )
    op.execute(
        "CREATE FUNCTION output01_check_supersedes() RETURNS trigger LANGUAGE plpgsql AS $$\nDECLARE previous uuid;\nBEGIN\n PERFORM pg_advisory_xact_lock(hashtextextended(NEW.content_item_id::text || ':' || NEW.head,0));\n SELECT h.id INTO previous FROM content_item_human_labels h\n WHERE h.content_item_id=NEW.content_item_id AND h.head=NEW.head\n AND NOT EXISTS (SELECT 1 FROM content_item_human_labels n WHERE n.supersedes_id=h.id)\n ORDER BY h.labelled_at DESC,h.id DESC LIMIT 1;\n IF NEW.supersedes_id IS DISTINCT FROM previous THEN\n  RAISE EXCEPTION 'Supersedes must link the latest label for the same item and head';\n END IF;\n RETURN NEW;\nEND $$;"
    )
    op.execute(
        "\nCREATE TABLE ml_model_versions (\n\tmodel_version VARCHAR(512) NOT NULL, \n\ttask VARCHAR(64) NOT NULL, \n\tstatus VARCHAR(16) DEFAULT 'candidate' NOT NULL, \n\ttaxonomy_version VARCHAR(32) NOT NULL, \n\tpreprocessing_version VARCHAR(80) NOT NULL, \n\toutput_schema_version VARCHAR(80) NOT NULL, \n\tencoder_id VARCHAR(160) NOT NULL, \n\tencoder_revision VARCHAR(64) NOT NULL, \n\tmanifest_hash VARCHAR(64) NOT NULL, \n\tstorage_uri TEXT NOT NULL, \n\tunavailable_tag_ids JSONB DEFAULT '[]' NOT NULL, \n\tmetrics_json JSONB DEFAULT '{}' NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tactivated_at TIMESTAMP WITH TIME ZONE, \n\tretired_at TIMESTAMP WITH TIME ZONE, \n\tPRIMARY KEY (model_version), \n\tCONSTRAINT ck_ml_registry_status CHECK (status IN ('candidate','active','retired')), \n\tCONSTRAINT ck_ml_manifest_hash CHECK (manifest_hash ~ '^[0-9a-f]{64}$'), \n\tCONSTRAINT ck_ml_unavailable_array CHECK (jsonb_typeof(unavailable_tag_ids)='array')\n)\n\n"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_ml_active_task ON ml_model_versions (task) WHERE status = 'active'"
    )
    op.execute(
        "\nCREATE TABLE content_item_predictions (\n\tid UUID NOT NULL, \n\tcontent_item_id UUID NOT NULL, \n\tmodel_version VARCHAR(512) NOT NULL, \n\tinput_index INTEGER NOT NULL, \n\tstatus VARCHAR(16) NOT NULL, \n\terror_code VARCHAR(80), \n\tgate_reason VARCHAR(160), \n\thead_execution_status JSONB NOT NULL, \n\tcategory_id VARCHAR(120), \n\tcategory_score FLOAT, \n\tcategory_top3 JSONB DEFAULT '[]' NOT NULL, \n\tsubcategory_id VARCHAR(240), \n\tsubcategory_score FLOAT, \n\tsubject_tags JSONB DEFAULT '[]' NOT NULL, \n\teditorial_format JSONB DEFAULT '[]' NOT NULL, \n\tintent_id VARCHAR(80), \n\tintent_score FLOAT, \n\ttruncated BOOLEAN, \n\toriginal_token_count INTEGER, \n\treview_flags JSONB DEFAULT '[]' NOT NULL, \n\tinput_hash VARCHAR(64), \n\tpredicted_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tCONSTRAINT uq_content_prediction_version UNIQUE (content_item_id, model_version), \n\tCONSTRAINT ck_prediction_status CHECK (status IN ('completed','gated','failed')), \n\tCONSTRAINT ck_prediction_counts CHECK (input_index >= 0 AND (original_token_count IS NULL OR original_token_count >= 0)), \n\tCONSTRAINT ck_prediction_hash CHECK (input_hash IS NULL OR input_hash ~ '^[0-9a-f]{64}$'), \n\tCONSTRAINT ck_prediction_scores CHECK (category_score BETWEEN 0 AND 1 AND subcategory_score BETWEEN 0 AND 1 AND intent_score BETWEEN 0 AND 1), \n\tCONSTRAINT ck_prediction_label_lists CHECK (output01_scored_labels_valid(category_top3,3) AND output01_scored_labels_valid(subject_tags,NULL) AND output01_scored_labels_valid(editorial_format,2)), \n\tCONSTRAINT ck_prediction_state CHECK ((status='completed' AND category_id IS NOT NULL AND category_score IS NOT NULL AND subcategory_id IS NOT NULL AND subcategory_score IS NOT NULL AND intent_id IS NOT NULL AND intent_score IS NOT NULL AND input_hash IS NOT NULL AND truncated IS NOT NULL AND original_token_count IS NOT NULL AND error_code IS NULL AND gate_reason IS NULL) OR (status='gated' AND category_id='unclear' AND category_score IS NULL AND gate_reason IS NOT NULL AND error_code IS NULL AND subcategory_id IS NULL AND intent_id IS NULL AND subject_tags='[]'::jsonb AND editorial_format='[]'::jsonb AND category_top3='[]'::jsonb) OR (status='failed' AND error_code IS NOT NULL AND category_id IS NULL AND subcategory_id IS NULL AND intent_id IS NULL AND subject_tags='[]'::jsonb AND editorial_format='[]'::jsonb AND category_top3='[]'::jsonb)), \n\tFOREIGN KEY(content_item_id) REFERENCES creator_content_items (id) ON DELETE RESTRICT, \n\tFOREIGN KEY(model_version) REFERENCES ml_model_versions (model_version) ON DELETE RESTRICT\n)\n\n"
    )
    op.execute(
        "CREATE INDEX ix_prediction_content_item ON content_item_predictions (content_item_id)"
    )
    op.execute(
        "CREATE INDEX ix_prediction_version_status ON content_item_predictions (model_version, status)"
    )
    op.execute(
        "\nCREATE TABLE content_item_human_labels (\n\tid UUID NOT NULL, \n\tcontent_item_id UUID NOT NULL, \n\thead VARCHAR(32) NOT NULL, \n\tlabel_value JSONB NOT NULL, \n\tlabelled_by UUID NOT NULL, \n\tlabelled_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tsource VARCHAR(24) NOT NULL, \n\tmodel_version VARCHAR(512), \n\tsupersedes_id UUID, \n\tPRIMARY KEY (id), \n\tCONSTRAINT ck_human_head CHECK (head IN ('category','subcategory','subject_tags','editorial_format','intent')), \n\tCONSTRAINT ck_human_source CHECK (source IN ('review_queue','manual')), \n\tCONSTRAINT ck_human_value_type CHECK ((head IN ('category','subcategory','intent') AND jsonb_typeof(label_value)='string') OR (head IN ('subject_tags','editorial_format') AND jsonb_typeof(label_value)='array')), \n\tCONSTRAINT ck_human_format_cap CHECK (head <> 'editorial_format' OR jsonb_array_length(label_value)<=2), \n\tCONSTRAINT uq_human_supersedes UNIQUE (supersedes_id), \n\tFOREIGN KEY(content_item_id) REFERENCES creator_content_items (id) ON DELETE RESTRICT, \n\tFOREIGN KEY(labelled_by) REFERENCES users (id) ON DELETE RESTRICT, \n\tFOREIGN KEY(model_version) REFERENCES ml_model_versions (model_version) ON DELETE RESTRICT, \n\tFOREIGN KEY(supersedes_id) REFERENCES content_item_human_labels (id) ON DELETE RESTRICT\n)\n\n"
    )
    op.execute(
        "CREATE INDEX ix_human_item_head ON content_item_human_labels (content_item_id, head, labelled_at)"
    )
    op.execute(
        "\nCREATE TABLE content_item_embeddings (\n\tid UUID NOT NULL, \n\tcontent_item_id UUID NOT NULL, \n\tencoder_id VARCHAR(160) NOT NULL, \n\tencoder_revision VARCHAR(64) NOT NULL, \n\tinput_hash VARCHAR(64) NOT NULL, \n\tembedding VECTOR(384) NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tCONSTRAINT uq_content_embedding_input UNIQUE (content_item_id, encoder_revision, input_hash), \n\tCONSTRAINT ck_embedding_input_hash CHECK (input_hash ~ '^[0-9a-f]{64}$'), \n\tFOREIGN KEY(content_item_id) REFERENCES creator_content_items (id) ON DELETE RESTRICT\n)\n\n"
    )
    op.execute(
        "\nCREATE TABLE creator_content_analysis (\n\tid UUID NOT NULL, \n\tcreator_profile_id UUID NOT NULL, \n\tmodel_version VARCHAR(512) NOT NULL, \n\tcompleted_count INTEGER NOT NULL, \n\tgated_count INTEGER NOT NULL, \n\tfailed_count INTEGER NOT NULL, \n\tcategory_shares JSONB DEFAULT '{}' NOT NULL, \n\tsubcategory_shares JSONB DEFAULT '{}' NOT NULL, \n\ttop_tags JSONB DEFAULT '[]' NOT NULL, \n\teligible_for_matching BOOLEAN NOT NULL, \n\tcomputed_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tCONSTRAINT uq_creator_analysis_version UNIQUE (creator_profile_id, model_version), \n\tCONSTRAINT ck_analysis_counts CHECK (completed_count>=0 AND gated_count>=0 AND failed_count>=0), \n\tCONSTRAINT ck_analysis_eligibility CHECK (eligible_for_matching = (completed_count >= 10)), \n\tFOREIGN KEY(creator_profile_id) REFERENCES creator_profiles (id) ON DELETE RESTRICT, \n\tFOREIGN KEY(model_version) REFERENCES ml_model_versions (model_version) ON DELETE RESTRICT\n)\n\n"
    )
    op.execute("CREATE INDEX ix_analysis_creator ON creator_content_analysis (creator_profile_id)")
    op.execute(
        "\nCREATE TABLE content_item_review_queue (\n\tid UUID NOT NULL, \n\tprediction_id UUID NOT NULL, \n\tstatus VARCHAR(16) DEFAULT 'pending' NOT NULL, \n\treasons JSONB DEFAULT '[]' NOT NULL, \n\tsample_seed VARCHAR(120) NOT NULL, \n\tscore_threshold FLOAT NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tresolved_at TIMESTAMP WITH TIME ZONE, \n\tresolved_by_label_id UUID, \n\tPRIMARY KEY (id), \n\tCONSTRAINT ck_review_status CHECK (status IN ('pending','done','skipped')), \n\tCONSTRAINT ck_review_threshold CHECK (score_threshold BETWEEN 0 AND 1), \n\tUNIQUE (prediction_id), \n\tFOREIGN KEY(prediction_id) REFERENCES content_item_predictions (id) ON DELETE RESTRICT, \n\tFOREIGN KEY(resolved_by_label_id) REFERENCES content_item_human_labels (id) ON DELETE RESTRICT\n)\n\n"
    )
    op.execute("CREATE INDEX ix_review_status ON content_item_review_queue (status)")
    op.execute(
        "CREATE TRIGGER trg_content_item_predictions_immutable BEFORE UPDATE OR DELETE ON content_item_predictions FOR EACH ROW EXECUTE FUNCTION output01_reject_history_mutation()"
    )
    op.execute(
        "CREATE TRIGGER trg_content_item_human_labels_immutable BEFORE UPDATE OR DELETE ON content_item_human_labels FOR EACH ROW EXECUTE FUNCTION output01_reject_history_mutation()"
    )
    op.execute(
        "CREATE TRIGGER trg_output01_human_supersedes BEFORE INSERT ON content_item_human_labels FOR EACH ROW EXECUTE FUNCTION output01_check_supersedes()"
    )


def downgrade():
    op.drop_table("content_item_review_queue")
    op.drop_table("creator_content_analysis")
    op.drop_table("content_item_embeddings")
    op.drop_table("content_item_human_labels")
    op.drop_table("content_item_predictions")
    op.drop_table("ml_model_versions")
    op.execute("DROP FUNCTION output01_check_supersedes()")
    op.execute("DROP FUNCTION output01_reject_history_mutation()")
    op.execute("DROP FUNCTION output01_scored_labels_valid(jsonb,integer)")
