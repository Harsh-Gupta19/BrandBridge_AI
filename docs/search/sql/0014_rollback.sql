-- Manual downgrade for BrandBridge search representations.
-- Read ../SUPABASE_HANDOVER.md before executing. Run the whole file once.
-- DESTRUCTIVE: drops brand/campaign embedding tables and creator provenance columns.
BEGIN;

-- Stop if the target is not exactly the expected predecessor.
DO $guard$
DECLARE
    current_revision text;
    vector_schema text;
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
    -- Supabase may install vector in extensions rather than public.
    PERFORM set_config('search_path', format('public, %I, pg_catalog', vector_schema), true);
END
$guard$;


-- Running downgrade 0014_search_representations -> 0013_brand_vertical

DROP INDEX ix_campaign_repr_vec;

DROP INDEX uq_campaign_repr_current;

DROP TABLE campaign_representations;

DROP INDEX ix_brand_repr_vec;

DROP INDEX uq_brand_repr_current;

DROP TABLE brand_representations;

DROP INDEX uq_repr_current;

UPDATE creator_representations SET is_current = false WHERE embedding_role <> 'passage';

CREATE UNIQUE INDEX uq_repr_current ON creator_representations (creator_id) WHERE is_current = true;

ALTER TABLE creator_representations DROP CONSTRAINT ck_creator_repr_role;

ALTER TABLE creator_representations DROP COLUMN embedding_role;

ALTER TABLE creator_representations DROP COLUMN recipe_version;

ALTER TABLE creator_representations DROP COLUMN encoder_revision;

ALTER TABLE creator_representations DROP COLUMN source_hash;

UPDATE alembic_version SET version_num='0013_brand_vertical' WHERE alembic_version.version_num = '0014_search_representations';

COMMIT;

