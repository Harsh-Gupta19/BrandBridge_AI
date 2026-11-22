-- Manual rollback 0015_content_intelligence -> 0014_search_representations (v2).
-- Refuses while any content data exists (predictions, embeddings, labels or Output01 clusters).
-- Drops the three content tables and the history guard, removes the 0015 columns from
-- model_versions and creator_content_clusters, and content-model rows. One transaction.
BEGIN;

DO $guard$
DECLARE
    current_revision text;
    vector_schema text;
BEGIN
    SELECT version_num INTO STRICT current_revision FROM public.alembic_version;
    IF current_revision <> '0015_content_intelligence' THEN
        RAISE EXCEPTION 'Expected revision 0015_content_intelligence, found %', current_revision;
    END IF;
    SELECT n.nspname INTO vector_schema
    FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
    WHERE e.extname = 'vector';
    PERFORM set_config('search_path', format('public, %I, pg_catalog', vector_schema), true);
END
$guard$;

-- Running downgrade 0015_content_intelligence -> 0014_search_representations

DO $guard$
        BEGIN
            IF (EXISTS (SELECT 1 FROM content_item_predictions) OR EXISTS (SELECT 1 FROM content_item_embeddings) OR EXISTS (SELECT 1 FROM content_item_human_labels) OR EXISTS (SELECT 1 FROM creator_content_clusters WHERE label_source = 'OUTPUT01')) THEN RAISE EXCEPTION 'Content data exists: export or prune it before downgrading 0015'; END IF;
        END
        $guard$;;

DROP INDEX ix_cluster_creator;

DROP INDEX uq_cluster_current;

ALTER TABLE creator_content_clusters DROP CONSTRAINT ck_cluster_role;

ALTER TABLE creator_content_clusters DROP CONSTRAINT ck_cluster_label_source;

ALTER TABLE creator_content_clusters DROP CONSTRAINT fk_cluster_model_version;

ALTER TABLE creator_content_clusters DROP COLUMN built_at;

ALTER TABLE creator_content_clusters DROP COLUMN is_current;

ALTER TABLE creator_content_clusters DROP COLUMN exemplar_item_ids;

ALTER TABLE creator_content_clusters DROP COLUMN top_tag_ids;

ALTER TABLE creator_content_clusters DROP COLUMN mean_confidence;

ALTER TABLE creator_content_clusters DROP COLUMN source_hash;

ALTER TABLE creator_content_clusters DROP COLUMN recipe_version;

ALTER TABLE creator_content_clusters DROP COLUMN encoder_revision;

ALTER TABLE creator_content_clusters DROP COLUMN encoder_name;

ALTER TABLE creator_content_clusters DROP COLUMN embedding_role;

ALTER TABLE creator_content_clusters DROP COLUMN model_version_id;

ALTER TABLE creator_content_clusters DROP COLUMN label_source;

ALTER TABLE creator_content_clusters DROP COLUMN taxonomy_version;

ALTER TABLE creator_content_clusters DROP COLUMN subcategory_id;

ALTER TABLE creator_content_clusters DROP COLUMN category_id;

ALTER TABLE creator_content_clusters DROP CONSTRAINT fk_cluster_representation;

DELETE FROM creator_content_clusters WHERE representation_id IS NULL;

ALTER TABLE creator_content_clusters ALTER COLUMN representation_id SET NOT NULL;

ALTER TABLE creator_content_clusters ADD CONSTRAINT creator_content_clusters_representation_id_fkey FOREIGN KEY(representation_id) REFERENCES creator_representations (id) ON DELETE CASCADE;

ALTER TABLE creator_content_clusters DROP CONSTRAINT fk_cluster_creator;

ALTER TABLE creator_content_clusters DROP COLUMN creator_id;

DROP TRIGGER IF EXISTS trg_content_item_predictions_history ON content_item_predictions;

DROP TRIGGER IF EXISTS trg_content_item_embeddings_history ON content_item_embeddings;

DROP TRIGGER IF EXISTS trg_content_item_human_labels_history ON content_item_human_labels;

DROP TABLE content_item_human_labels;

DROP TABLE content_item_embeddings;

DROP TABLE content_item_predictions;

DROP FUNCTION IF EXISTS content_history_guard();

ALTER TABLE creator_content_items DROP CONSTRAINT uq_content_item_creator;

DELETE FROM model_versions WHERE task <> 'match_ranker';

DROP INDEX uq_model_active_task;

ALTER TABLE model_versions DROP CONSTRAINT ck_model_retired_at;

ALTER TABLE model_versions DROP CONSTRAINT ck_model_output02_reviewed;

ALTER TABLE model_versions DROP CONSTRAINT ck_model_activation_approved;

ALTER TABLE model_versions DROP CONSTRAINT ck_model_active_status;

ALTER TABLE model_versions DROP CONSTRAINT ck_model_status;

ALTER TABLE model_versions DROP CONSTRAINT ck_model_task;

ALTER TABLE model_versions DROP CONSTRAINT fk_model_approved_by;

ALTER TABLE model_versions DROP COLUMN retired_at;

ALTER TABLE model_versions DROP COLUMN activated_at;

ALTER TABLE model_versions DROP COLUMN created_at;

ALTER TABLE model_versions DROP COLUMN validation_report_uri;

ALTER TABLE model_versions DROP COLUMN approved_at;

ALTER TABLE model_versions DROP COLUMN approved_by;

ALTER TABLE model_versions DROP COLUMN unavailable_label_ids;

ALTER TABLE model_versions DROP COLUMN manifest_sha256;

ALTER TABLE model_versions DROP COLUMN encoder_revision;

ALTER TABLE model_versions DROP COLUMN encoder_name;

ALTER TABLE model_versions DROP COLUMN output_schema_version;

ALTER TABLE model_versions DROP COLUMN taxonomy_version;

ALTER TABLE model_versions DROP COLUMN status;

ALTER TABLE model_versions DROP COLUMN task;

ALTER TABLE model_versions ALTER COLUMN artifact_path TYPE VARCHAR(300);

ALTER TABLE model_versions ALTER COLUMN feature_version TYPE VARCHAR(32);

ALTER TABLE model_versions ALTER COLUMN model_version TYPE VARCHAR(32);

UPDATE alembic_version SET version_num='0014_search_representations' WHERE alembic_version.version_num = '0015_content_intelligence';

COMMIT;

