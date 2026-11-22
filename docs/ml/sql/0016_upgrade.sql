-- Manual upgrade 0015_content_intelligence -> 0016_creator_ml_split (creator train / validation / test split).
-- Read ../creator-splits.md first. One transaction: it changes nothing if it stops.
BEGIN;

DO $guard$
DECLARE
    current_revision text;
BEGIN
    SELECT version_num INTO STRICT current_revision FROM public.alembic_version;
    IF current_revision <> '0015_content_intelligence' THEN
        RAISE EXCEPTION 'Expected revision 0015_content_intelligence, found %', current_revision;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
               AND table_name = 'creator_profiles' AND column_name IN ('ml_split', 'ml_split_assigned_at')) THEN
        RAISE EXCEPTION 'creator_profiles already has an ml_split column; stop and review';
    END IF;
END
$guard$;

ALTER TABLE creator_profiles ADD COLUMN ml_split VARCHAR(16);

ALTER TABLE creator_profiles ADD COLUMN ml_split_assigned_at TIMESTAMP WITH TIME ZONE;

ALTER TABLE creator_profiles ADD CONSTRAINT ck_creator_ml_split CHECK (ml_split IS NULL OR ml_split IN ('train', 'validation', 'test'));

ALTER TABLE creator_profiles ADD CONSTRAINT ck_creator_ml_split_assigned CHECK ((ml_split IS NULL) = (ml_split_assigned_at IS NULL));

CREATE INDEX ix_creator_ml_split ON creator_profiles (ml_split) WHERE ml_split IS NOT NULL;

UPDATE alembic_version SET version_num='0016_creator_ml_split' WHERE alembic_version.version_num = '0015_content_intelligence';

COMMIT;
