-- Manual upgrade for BrandBridge search representations.
-- Read ../SUPABASE_HANDOVER.md before executing. Run the whole file once.
BEGIN;

-- Stop if the target is not exactly the expected predecessor.
DO $guard$
DECLARE
    current_revision text;
    vector_schema text;
BEGIN
    SELECT version_num INTO STRICT current_revision FROM public.alembic_version;
    IF current_revision <> '0013_brand_vertical' THEN
        RAISE EXCEPTION 'Expected revision 0013_brand_vertical, found %', current_revision;
    END IF;
    SELECT n.nspname INTO vector_schema
    FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
    WHERE e.extname = 'vector';
    IF vector_schema IS NULL THEN
        RAISE EXCEPTION 'pgvector must already be installed';
    END IF;
    -- Supabase may install vector in extensions rather than public.
    PERFORM set_config('search_path', format('public, %I, pg_catalog', vector_schema), true);
END
$guard$;


-- Running upgrade 0013_brand_vertical -> 0014_search_representations

ALTER TABLE creator_representations ADD COLUMN source_hash VARCHAR(64);

ALTER TABLE creator_representations ADD COLUMN encoder_revision VARCHAR(64) DEFAULT 'legacy' NOT NULL;

ALTER TABLE creator_representations ADD COLUMN recipe_version VARCHAR(80) DEFAULT 'legacy' NOT NULL;

ALTER TABLE creator_representations ADD COLUMN embedding_role VARCHAR(16) DEFAULT 'passage' NOT NULL;

ALTER TABLE creator_representations ADD CONSTRAINT ck_creator_repr_role CHECK (embedding_role IN ('query', 'passage'));

DROP INDEX uq_repr_current;

CREATE UNIQUE INDEX uq_repr_current ON creator_representations (creator_id, embedding_role) WHERE is_current = true;

CREATE TABLE brand_representations (
    id UUID NOT NULL, 
    brand_id UUID NOT NULL, 
    source_text TEXT NOT NULL, 
    source_hash VARCHAR(64) NOT NULL, 
    encoder_name VARCHAR(80) NOT NULL, 
    encoder_revision VARCHAR(64) NOT NULL, 
    recipe_version VARCHAR(80) NOT NULL, 
    representation_version VARCHAR(32) NOT NULL, 
    embedding_role VARCHAR(16) DEFAULT 'passage' NOT NULL, 
    embedding VECTOR(384) NOT NULL, 
    is_current BOOLEAN DEFAULT true NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_brand_repr_role CHECK (embedding_role IN ('query', 'passage')), 
    FOREIGN KEY(brand_id) REFERENCES brand_profiles (id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX uq_brand_repr_current ON brand_representations (brand_id, embedding_role) WHERE is_current = true;

CREATE INDEX ix_brand_repr_vec ON brand_representations USING hnsw (embedding vector_cosine_ops);

CREATE TABLE campaign_representations (
    id UUID NOT NULL, 
    campaign_id UUID NOT NULL, 
    source_text TEXT NOT NULL, 
    source_hash VARCHAR(64) NOT NULL, 
    encoder_name VARCHAR(80) NOT NULL, 
    encoder_revision VARCHAR(64) NOT NULL, 
    recipe_version VARCHAR(80) NOT NULL, 
    representation_version VARCHAR(32) NOT NULL, 
    embedding_role VARCHAR(16) DEFAULT 'passage' NOT NULL, 
    embedding VECTOR(384) NOT NULL, 
    is_current BOOLEAN DEFAULT true NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_campaign_repr_role CHECK (embedding_role IN ('query', 'passage')), 
    FOREIGN KEY(campaign_id) REFERENCES campaigns (id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX uq_campaign_repr_current ON campaign_representations (campaign_id, embedding_role) WHERE is_current = true;

CREATE INDEX ix_campaign_repr_vec ON campaign_representations USING hnsw (embedding vector_cosine_ops);

UPDATE alembic_version SET version_num='0014_search_representations' WHERE alembic_version.version_num = '0013_brand_vertical';

-- Supabase-specific protection, in addition to the portable Alembic schema changes.
-- These new tables are for the backend, not direct browser Data API access.
ALTER TABLE public.brand_representations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.campaign_representations ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.brand_representations, public.campaign_representations FROM PUBLIC;
DO $access$
DECLARE
    browser_role text;
BEGIN
    FOREACH browser_role IN ARRAY ARRAY['anon', 'authenticated'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = browser_role) THEN
            EXECUTE format(
                'REVOKE ALL ON TABLE public.brand_representations, public.campaign_representations FROM %I',
                browser_role
            );
        END IF;
    END LOOP;
END
$access$;

COMMIT;

