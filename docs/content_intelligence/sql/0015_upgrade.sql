-- Manual upgrade 0014_search_representations -> 0015_content_intelligence (v2, lean content storage).
-- Read ../README.md first. Run the whole file once; it is one transaction and changes nothing if it stops.
BEGIN;

DO $guard$
DECLARE
    current_revision text;
    vector_schema text;
    found_tables text;
BEGIN
    SELECT version_num INTO STRICT current_revision FROM public.alembic_version;
    IF current_revision <> '0014_search_representations' THEN
        RAISE EXCEPTION 'Expected revision 0014_search_representations, found %', current_revision;
    END IF;
    SELECT n.nspname INTO vector_schema
    FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
    WHERE e.extname = 'vector';
    IF vector_schema IS NULL THEN
        RAISE EXCEPTION 'pgvector must already be installed';
    END IF;
    -- Tables from Mohit's earlier branch designs must not exist here.
    SELECT string_agg(table_name, ', ') INTO found_tables
    FROM information_schema.tables
    WHERE table_schema = 'public' AND table_name IN ('content_model_versions', 'ml_model_versions', 'content_item_predictions', 'content_item_human_labels', 'content_item_embeddings', 'content_item_commercial_predictions', 'content_item_language_predictions', 'creator_content_snapshots', 'content_processing_jobs', 'taxonomy_terms', 'creator_content_analysis', 'content_item_review_queue', 'creator_output_snapshots', 'content_item_commercial_intent_predictions');
    IF found_tables IS NOT NULL THEN
        RAISE EXCEPTION 'Content tables already exist: %. Stop and review before upgrading.', found_tables;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conname = 'creator_content_clusters_representation_id_fkey') THEN
        RAISE EXCEPTION 'Expected FK creator_content_clusters_representation_id_fkey not found';
    END IF;
    PERFORM set_config('search_path', format('public, %I, pg_catalog', vector_schema), true);
END
$guard$;

-- Running upgrade 0014_search_representations -> 0015_content_intelligence

DO $guard$
        BEGIN
            IF ((SELECT count(*) FROM model_versions WHERE is_active) > 1) THEN RAISE EXCEPTION 'More than one active model_versions row: keep one active match ranker and retry'; END IF;
        END
        $guard$;;

ALTER TABLE model_versions ALTER COLUMN model_version TYPE VARCHAR(512);

ALTER TABLE model_versions ALTER COLUMN feature_version TYPE VARCHAR(64);

ALTER TABLE model_versions ALTER COLUMN artifact_path TYPE VARCHAR(1024);

ALTER TABLE model_versions ADD COLUMN task VARCHAR(40) DEFAULT 'match_ranker' NOT NULL;

ALTER TABLE model_versions ADD COLUMN status VARCHAR(16) DEFAULT 'candidate' NOT NULL;

ALTER TABLE model_versions ADD COLUMN taxonomy_version VARCHAR(32);

ALTER TABLE model_versions ADD COLUMN output_schema_version VARCHAR(32);

ALTER TABLE model_versions ADD COLUMN encoder_name VARCHAR(120);

ALTER TABLE model_versions ADD COLUMN encoder_revision VARCHAR(64);

ALTER TABLE model_versions ADD COLUMN manifest_sha256 VARCHAR(64);

ALTER TABLE model_versions ADD COLUMN unavailable_label_ids JSONB DEFAULT '[]' NOT NULL;

ALTER TABLE model_versions ADD COLUMN approved_by UUID;

ALTER TABLE model_versions ADD COLUMN approved_at TIMESTAMP WITH TIME ZONE;

ALTER TABLE model_versions ADD COLUMN validation_report_uri VARCHAR(1024);

ALTER TABLE model_versions ADD COLUMN created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL;

ALTER TABLE model_versions ADD COLUMN activated_at TIMESTAMP WITH TIME ZONE;

ALTER TABLE model_versions ADD COLUMN retired_at TIMESTAMP WITH TIME ZONE;

UPDATE model_versions SET status = 'active' WHERE is_active;

ALTER TABLE model_versions ADD CONSTRAINT fk_model_approved_by FOREIGN KEY(approved_by) REFERENCES users (id) ON DELETE SET NULL;

ALTER TABLE model_versions ADD CONSTRAINT ck_model_task CHECK (task IN ('match_ranker', 'output01_caption', 'output02_commercial_intent', 'output03_language'));

ALTER TABLE model_versions ADD CONSTRAINT ck_model_status CHECK (status IN ('candidate', 'active', 'retired'));

ALTER TABLE model_versions ADD CONSTRAINT ck_model_active_status CHECK (is_active = (status = 'active'));

ALTER TABLE model_versions ADD CONSTRAINT ck_model_activation_approved CHECK (task = 'match_ranker' OR status <> 'active' OR (approved_at IS NOT NULL AND validation_report_uri IS NOT NULL));

ALTER TABLE model_versions ADD CONSTRAINT ck_model_output02_reviewed CHECK (task <> 'output02_commercial_intent' OR status <> 'active' OR coalesce(metrics ->> 'validation_status', '') <> 'not_human_reviewed');

ALTER TABLE model_versions ADD CONSTRAINT ck_model_retired_at CHECK (status <> 'retired' OR retired_at IS NOT NULL);

CREATE UNIQUE INDEX uq_model_active_task ON model_versions (task) WHERE is_active = true;

ALTER TABLE creator_content_items ADD CONSTRAINT uq_content_item_creator UNIQUE (id, creator_id);

CREATE TABLE content_item_predictions (
    id UUID NOT NULL, 
    content_item_id UUID NOT NULL, 
    creator_id UUID NOT NULL, 
    model_version_id UUID NOT NULL, 
    output_type VARCHAR(24) NOT NULL, 
    taxonomy_version VARCHAR(32), 
    input_hash VARCHAR(64), 
    status VARCHAR(16) NOT NULL, 
    label VARCHAR(80), 
    label_score NUMERIC(5, 4), 
    sublabel VARCHAR(80), 
    result JSONB DEFAULT '{}' NOT NULL, 
    decided_by VARCHAR(16) DEFAULT 'MODEL' NOT NULL, 
    rule_name VARCHAR(80), 
    error_code VARCHAR(80), 
    dependency_prediction_id UUID, 
    is_current BOOLEAN DEFAULT true NOT NULL, 
    predicted_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_item_pred_output_type CHECK (output_type IN ('OUTPUT01', 'COMMERCIAL_INTENT', 'LANGUAGE')), 
    CONSTRAINT ck_item_pred_status CHECK (status IN ('COMPLETED', 'GATED', 'FAILED')), 
    CONSTRAINT ck_item_pred_decided_by CHECK (decided_by IN ('MODEL', 'RULE', 'MODEL_RULE', 'GATE_DEFAULT')), 
    CONSTRAINT ck_item_pred_score CHECK (label_score IS NULL OR (label_score >= 0 AND label_score <= 1)), 
    CONSTRAINT ck_item_pred_completed_label CHECK (status <> 'COMPLETED' OR label IS NOT NULL), 
    CONSTRAINT ck_item_pred_input_hash CHECK (status = 'FAILED' OR input_hash IS NOT NULL), 
    CONSTRAINT ck_item_pred_gated_unclear CHECK (status <> 'GATED' OR output_type <> 'OUTPUT01' OR label = 'unclear'), 
    CONSTRAINT ck_item_pred_dependency CHECK (output_type <> 'COMMERCIAL_INTENT' OR status <> 'COMPLETED' OR dependency_prediction_id IS NOT NULL), 
    CONSTRAINT fk_item_pred_item FOREIGN KEY(content_item_id, creator_id) REFERENCES creator_content_items (id, creator_id) ON DELETE CASCADE, 
    CONSTRAINT fk_item_pred_model FOREIGN KEY(model_version_id) REFERENCES model_versions (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_item_pred_dependency FOREIGN KEY(dependency_prediction_id) REFERENCES content_item_predictions (id)
);

CREATE UNIQUE INDEX uq_item_pred_current ON content_item_predictions (content_item_id, output_type, model_version_id) WHERE is_current = true;

CREATE INDEX ix_item_pred_creator ON content_item_predictions (creator_id, output_type, model_version_id) WHERE is_current = true;

CREATE INDEX ix_item_pred_review ON content_item_predictions (output_type, label_score) WHERE is_current = true AND status = 'COMPLETED';

CREATE INDEX ix_item_pred_model ON content_item_predictions (model_version_id);

CREATE INDEX ix_item_pred_dependency ON content_item_predictions (dependency_prediction_id);

CREATE TABLE content_item_embeddings (
    id UUID NOT NULL, 
    content_item_id UUID NOT NULL, 
    creator_id UUID NOT NULL, 
    model_version_id UUID NOT NULL, 
    embedding_role VARCHAR(16) NOT NULL, 
    input_hash VARCHAR(64) NOT NULL, 
    embedding VECTOR(384) NOT NULL, 
    is_current BOOLEAN DEFAULT true NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_item_emb_role CHECK (embedding_role IN ('query', 'passage')), 
    CONSTRAINT fk_item_emb_item FOREIGN KEY(content_item_id, creator_id) REFERENCES creator_content_items (id, creator_id) ON DELETE CASCADE, 
    CONSTRAINT fk_item_emb_model FOREIGN KEY(model_version_id) REFERENCES model_versions (id) ON DELETE RESTRICT
);

CREATE UNIQUE INDEX uq_item_emb_current ON content_item_embeddings (content_item_id, model_version_id, embedding_role) WHERE is_current = true;

CREATE INDEX ix_item_emb_creator ON content_item_embeddings (creator_id, model_version_id, embedding_role) WHERE is_current = true;

CREATE INDEX ix_item_emb_model ON content_item_embeddings (model_version_id);

CREATE INDEX ix_item_emb_vec ON content_item_embeddings USING hnsw (embedding vector_cosine_ops);

CREATE TABLE content_item_human_labels (
    id UUID NOT NULL, 
    content_item_id UUID NOT NULL, 
    creator_id UUID NOT NULL, 
    prediction_id UUID, 
    input_hash VARCHAR(64) NOT NULL, 
    field VARCHAR(24) NOT NULL, 
    value JSONB NOT NULL, 
    taxonomy_version VARCHAR(32), 
    source VARCHAR(16) NOT NULL, 
    labelled_by UUID, 
    note VARCHAR(300), 
    is_current BOOLEAN DEFAULT true NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_item_label_field CHECK (field IN ('CATEGORY', 'SUBCATEGORY', 'SUBJECT_TAGS', 'EDITORIAL_FORMAT', 'INTENT', 'COMMERCIAL_INTENT', 'LANGUAGE_GROUP', 'SCRIPT')), 
    CONSTRAINT ck_item_label_source CHECK (source IN ('CREATOR', 'REVIEWER')), 
    CONSTRAINT fk_item_label_item FOREIGN KEY(content_item_id, creator_id) REFERENCES creator_content_items (id, creator_id) ON DELETE CASCADE, 
    CONSTRAINT fk_item_label_prediction FOREIGN KEY(prediction_id) REFERENCES content_item_predictions (id) ON DELETE SET NULL, 
    CONSTRAINT fk_item_label_user FOREIGN KEY(labelled_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE UNIQUE INDEX uq_item_label_current ON content_item_human_labels (content_item_id, field, input_hash) WHERE is_current = true;

CREATE INDEX ix_item_label_creator ON content_item_human_labels (creator_id) WHERE is_current = true;

CREATE INDEX ix_item_label_prediction ON content_item_human_labels (prediction_id);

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
$fn$;;

CREATE TRIGGER trg_content_item_predictions_history BEFORE UPDATE ON content_item_predictions FOR EACH ROW EXECUTE FUNCTION content_history_guard();

CREATE TRIGGER trg_content_item_embeddings_history BEFORE UPDATE ON content_item_embeddings FOR EACH ROW EXECUTE FUNCTION content_history_guard();

CREATE TRIGGER trg_content_item_human_labels_history BEFORE UPDATE ON content_item_human_labels FOR EACH ROW EXECUTE FUNCTION content_history_guard();

ALTER TABLE creator_content_clusters ADD COLUMN creator_id UUID;

UPDATE creator_content_clusters c SET creator_id = r.creator_id FROM creator_representations r WHERE r.id = c.representation_id;

ALTER TABLE creator_content_clusters ALTER COLUMN creator_id SET NOT NULL;

ALTER TABLE creator_content_clusters ADD CONSTRAINT fk_cluster_creator FOREIGN KEY(creator_id) REFERENCES creator_profiles (id) ON DELETE CASCADE;

ALTER TABLE creator_content_clusters DROP CONSTRAINT creator_content_clusters_representation_id_fkey;

ALTER TABLE creator_content_clusters ALTER COLUMN representation_id DROP NOT NULL;

ALTER TABLE creator_content_clusters ADD CONSTRAINT fk_cluster_representation FOREIGN KEY(representation_id) REFERENCES creator_representations (id) ON DELETE SET NULL;

ALTER TABLE creator_content_clusters ADD COLUMN category_id VARCHAR(80);

ALTER TABLE creator_content_clusters ADD COLUMN subcategory_id VARCHAR(120);

ALTER TABLE creator_content_clusters ADD COLUMN taxonomy_version VARCHAR(32);

ALTER TABLE creator_content_clusters ADD COLUMN label_source VARCHAR(16) DEFAULT 'LEGACY' NOT NULL;

ALTER TABLE creator_content_clusters ADD COLUMN model_version_id UUID;

ALTER TABLE creator_content_clusters ADD COLUMN embedding_role VARCHAR(16);

ALTER TABLE creator_content_clusters ADD COLUMN encoder_name VARCHAR(80);

ALTER TABLE creator_content_clusters ADD COLUMN encoder_revision VARCHAR(64);

ALTER TABLE creator_content_clusters ADD COLUMN recipe_version VARCHAR(80);

ALTER TABLE creator_content_clusters ADD COLUMN source_hash VARCHAR(64);

ALTER TABLE creator_content_clusters ADD COLUMN mean_confidence NUMERIC(5, 4);

ALTER TABLE creator_content_clusters ADD COLUMN top_tag_ids JSONB DEFAULT '[]' NOT NULL;

ALTER TABLE creator_content_clusters ADD COLUMN exemplar_item_ids JSONB DEFAULT '[]' NOT NULL;

ALTER TABLE creator_content_clusters ADD COLUMN is_current BOOLEAN DEFAULT true NOT NULL;

ALTER TABLE creator_content_clusters ADD COLUMN built_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL;

ALTER TABLE creator_content_clusters ADD CONSTRAINT fk_cluster_model_version FOREIGN KEY(model_version_id) REFERENCES model_versions (id) ON DELETE RESTRICT;

ALTER TABLE creator_content_clusters ADD CONSTRAINT ck_cluster_label_source CHECK (label_source IN ('LEGACY', 'OUTPUT01'));

ALTER TABLE creator_content_clusters ADD CONSTRAINT ck_cluster_role CHECK (embedding_role IS NULL OR embedding_role IN ('query', 'passage'));

CREATE UNIQUE INDEX uq_cluster_current ON creator_content_clusters (creator_id, label) WHERE is_current = true;

CREATE INDEX ix_cluster_creator ON creator_content_clusters (creator_id) WHERE is_current = true;

UPDATE alembic_version SET version_num='0015_content_intelligence' WHERE alembic_version.version_num = '0014_search_representations';

-- Supabase-specific protection, as in 0014: backend-only tables, no browser Data API access.
ALTER TABLE public.content_item_predictions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.content_item_embeddings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.content_item_human_labels ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.content_item_predictions, public.content_item_embeddings,
    public.content_item_human_labels FROM PUBLIC;
REVOKE ALL ON FUNCTION public.content_history_guard() FROM PUBLIC;
DO $access$
DECLARE
    browser_role text;
BEGIN
    FOREACH browser_role IN ARRAY ARRAY['anon', 'authenticated'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = browser_role) THEN
            EXECUTE format(
                'REVOKE ALL ON TABLE public.content_item_predictions, public.content_item_embeddings, public.content_item_human_labels FROM %I',
                browser_role
            );
        END IF;
    END LOOP;
END
$access$;

COMMIT;
