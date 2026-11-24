-- Manual rollback 0018_matching_inputs -> 0017_rag_documents.
-- Refused while any 0018 column holds data: export the brand split first
-- (python -m scripts.brand_splits export --split ... ), map taxonomy verticals back to the 12 legacy values,
-- clear or regenerate matching rows, and clear pair_labels.ml_split
-- (python -m scripts.pair_label_splits reset --apply).
BEGIN;

DO $guard$
BEGIN
    IF (SELECT version_num FROM public.alembic_version) <> '0018_matching_inputs' THEN
        RAISE EXCEPTION 'Expected revision 0018_matching_inputs';
    END IF;
    IF EXISTS (SELECT 1 FROM public.brand_profiles WHERE ml_split IS NOT NULL) THEN
        RAISE EXCEPTION 'Brands have an ml_split: export it before rolling back 0018';
    END IF;
    IF EXISTS (SELECT 1 FROM public.brand_profiles WHERE vertical IS NOT NULL AND vertical NOT IN
               ('beauty', 'fashion', 'food', 'tech', 'travel', 'fitness', 'kids', 'lifestyle',
                'entertainment', 'education', 'finance', 'auto')) THEN
        RAISE EXCEPTION 'Brands use taxonomy vertical ids: map them back before rolling back 0018';
    END IF;
    IF EXISTS (SELECT 1 FROM public.campaign_requirements
               WHERE collaboration_model IS NOT NULL OR deliverables <> '[]'::jsonb OR strict_budget)
       OR EXISTS (SELECT 1 FROM public.eligibility_exclusions WHERE outcome IS NOT NULL)
       OR EXISTS (SELECT 1 FROM public.match_evidence WHERE source_table IS NOT NULL OR source_id IS NOT NULL)
       OR EXISTS (SELECT 1 FROM public.creator_content_clusters WHERE engagement IS NOT NULL)
       OR EXISTS (SELECT 1 FROM public.pair_labels WHERE ml_split IS NOT NULL) THEN
        RAISE EXCEPTION '0018 columns hold data: export or clear them before rolling back 0018';
    END IF;
END
$guard$;

DROP INDEX ix_pair_label_ml_split;

ALTER TABLE pair_labels DROP CONSTRAINT ck_pair_label_ml_split;

ALTER TABLE pair_labels DROP COLUMN ml_split;

ALTER TABLE creator_content_clusters DROP COLUMN engagement;

ALTER TABLE match_evidence DROP COLUMN source_id;

ALTER TABLE match_evidence DROP COLUMN source_table;

DROP INDEX ix_excl_campaign_outcome;

ALTER TABLE eligibility_exclusions DROP CONSTRAINT ck_excl_outcome;

ALTER TABLE eligibility_exclusions DROP COLUMN outcome;

ALTER TABLE campaign_requirements DROP CONSTRAINT ck_req_deliverables_array;

ALTER TABLE campaign_requirements DROP CONSTRAINT ck_req_collaboration_model;

ALTER TABLE campaign_requirements DROP COLUMN strict_budget;

ALTER TABLE campaign_requirements DROP COLUMN deliverables;

ALTER TABLE campaign_requirements DROP COLUMN collaboration_model;

ALTER TABLE brand_profiles DROP CONSTRAINT ck_brand_vertical;

ALTER TABLE brand_profiles ADD CONSTRAINT ck_brand_vertical CHECK (vertical IS NULL OR vertical IN ('beauty', 'fashion', 'food', 'tech', 'travel', 'fitness', 'kids', 'lifestyle', 'entertainment', 'education', 'finance', 'auto'));

DROP INDEX ix_brand_ml_split;

ALTER TABLE brand_profiles DROP CONSTRAINT ck_brand_ml_split_assigned;

ALTER TABLE brand_profiles DROP CONSTRAINT ck_brand_ml_split;

ALTER TABLE brand_profiles DROP COLUMN ml_split_assigned_at;

ALTER TABLE brand_profiles DROP COLUMN ml_split;

UPDATE alembic_version SET version_num='0017_rag_documents' WHERE alembic_version.version_num = '0018_matching_inputs';

COMMIT;
