-- Manual upgrade 0017_rag_documents -> 0018_matching_inputs (Matching v3 inputs; no new table).
-- Read ../0018_matching_inputs.md first. One transaction: it changes nothing if it stops.
BEGIN;

DO $guard$
DECLARE
    current_revision text;
BEGIN
    SELECT version_num INTO STRICT current_revision FROM public.alembic_version;
    IF current_revision <> '0017_rag_documents' THEN
        RAISE EXCEPTION 'Expected revision 0017_rag_documents, found %', current_revision;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
               AND ((table_name = 'brand_profiles' AND column_name IN ('ml_split', 'ml_split_assigned_at'))
                 OR (table_name = 'campaign_requirements' AND column_name IN ('collaboration_model', 'deliverables', 'strict_budget'))
                 OR (table_name = 'eligibility_exclusions' AND column_name = 'outcome')
                 OR (table_name = 'match_evidence' AND column_name IN ('source_table', 'source_id'))
                 OR (table_name = 'creator_content_clusters' AND column_name = 'engagement')
                 OR (table_name = 'pair_labels' AND column_name = 'ml_split'))) THEN
        RAISE EXCEPTION 'A 0018 column already exists; stop and review';
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_schema = 'public'
               AND table_name IN ('match_runs', 'campaign_terms')) THEN
        RAISE EXCEPTION 'match_runs / campaign_terms exist: Matching v3 does not use them; stop and review';
    END IF;
END
$guard$;

ALTER TABLE brand_profiles ADD COLUMN ml_split VARCHAR(16);

ALTER TABLE brand_profiles ADD COLUMN ml_split_assigned_at TIMESTAMP WITH TIME ZONE;

ALTER TABLE brand_profiles ADD CONSTRAINT ck_brand_ml_split CHECK (ml_split IS NULL OR ml_split IN ('train', 'validation', 'test'));

ALTER TABLE brand_profiles ADD CONSTRAINT ck_brand_ml_split_assigned CHECK ((ml_split IS NULL) = (ml_split_assigned_at IS NULL));

CREATE INDEX ix_brand_ml_split ON brand_profiles (ml_split) WHERE ml_split IS NOT NULL;

ALTER TABLE brand_profiles DROP CONSTRAINT ck_brand_vertical;

ALTER TABLE brand_profiles ADD CONSTRAINT ck_brand_vertical CHECK (vertical IS NULL OR vertical IN ('beauty', 'fashion', 'food', 'tech', 'travel', 'fitness', 'kids', 'lifestyle', 'entertainment', 'education', 'finance', 'auto', 'food_and_cooking', 'health_and_wellness', 'beauty_and_personal_care', 'tech_and_gadgets', 'music_and_dance', 'comedy', 'film_and_tv', 'kids_and_parenting', 'education_and_finance', 'lifestyle_and_daily_life', 'spirituality_and_motivation', 'other'));

ALTER TABLE campaign_requirements ADD COLUMN collaboration_model VARCHAR(16);

ALTER TABLE campaign_requirements ADD COLUMN deliverables JSONB DEFAULT '[]' NOT NULL;

ALTER TABLE campaign_requirements ADD COLUMN strict_budget BOOLEAN DEFAULT false NOT NULL;

ALTER TABLE campaign_requirements ADD CONSTRAINT ck_req_collaboration_model CHECK (collaboration_model IS NULL OR collaboration_model IN ('PAID', 'AFFILIATE', 'BARTER', 'GIFTING'));

ALTER TABLE campaign_requirements ADD CONSTRAINT ck_req_deliverables_array CHECK (jsonb_typeof(deliverables) = 'array');

ALTER TABLE eligibility_exclusions ADD COLUMN outcome VARCHAR(8);

ALTER TABLE eligibility_exclusions ADD CONSTRAINT ck_excl_outcome CHECK (outcome IS NULL OR outcome IN ('FAIL', 'REVIEW'));

CREATE INDEX ix_excl_campaign_outcome ON eligibility_exclusions (campaign_id, outcome, rule_code);

ALTER TABLE match_evidence ADD COLUMN source_table VARCHAR(48);

ALTER TABLE match_evidence ADD COLUMN source_id UUID;

ALTER TABLE creator_content_clusters ADD COLUMN engagement JSONB;

ALTER TABLE pair_labels ADD COLUMN ml_split VARCHAR(16);

ALTER TABLE pair_labels ADD CONSTRAINT ck_pair_label_ml_split CHECK (ml_split IS NULL OR ml_split IN ('train', 'validation', 'test'));

CREATE INDEX ix_pair_label_ml_split ON pair_labels (ml_split, label_source) WHERE ml_split IS NOT NULL;

UPDATE alembic_version SET version_num='0018_matching_inputs' WHERE alembic_version.version_num = '0017_rag_documents';

COMMIT;
