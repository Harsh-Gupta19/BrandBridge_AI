-- Manual rollback 0016_creator_ml_split -> 0015_content_intelligence.
-- Refused while any creator has a split: export it first
-- (python -m scripts.creator_splits export --split train|validation|test --output ...).
BEGIN;

DO $guard$
BEGIN
    IF (SELECT version_num FROM public.alembic_version) <> '0016_creator_ml_split' THEN
        RAISE EXCEPTION 'Expected revision 0016_creator_ml_split';
    END IF;
    IF EXISTS (SELECT 1 FROM public.creator_profiles WHERE ml_split IS NOT NULL) THEN
        RAISE EXCEPTION 'Creators have an ml_split: export it before rolling back 0016';
    END IF;
END
$guard$;

DROP INDEX ix_creator_ml_split;

ALTER TABLE creator_profiles DROP CONSTRAINT ck_creator_ml_split_assigned;

ALTER TABLE creator_profiles DROP CONSTRAINT ck_creator_ml_split;

ALTER TABLE creator_profiles DROP COLUMN ml_split_assigned_at;

ALTER TABLE creator_profiles DROP COLUMN ml_split;

UPDATE alembic_version SET version_num='0015_content_intelligence' WHERE alembic_version.version_num = '0016_creator_ml_split';

COMMIT;
