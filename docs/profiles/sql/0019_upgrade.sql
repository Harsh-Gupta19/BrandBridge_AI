-- Manual upgrade 0018_matching_inputs -> 0019_active_role (users.active_role; no new table).
-- Same result as `alembic upgrade head`. One transaction: it changes nothing if it stops.
BEGIN;

DO $guard$
DECLARE
    current_revision text;
BEGIN
    SELECT version_num INTO STRICT current_revision FROM public.alembic_version;
    IF current_revision <> '0018_matching_inputs' THEN
        RAISE EXCEPTION 'Expected revision 0018_matching_inputs, found %', current_revision;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
               AND table_name = 'users' AND column_name = 'active_role') THEN
        RAISE EXCEPTION 'users.active_role already exists; stop and review';
    END IF;
END
$guard$;

ALTER TABLE users ADD COLUMN active_role VARCHAR(16);

ALTER TABLE users ADD CONSTRAINT ck_users_active_role CHECK (active_role IS NULL OR active_role IN ('CREATOR', 'BRAND'));

UPDATE alembic_version SET version_num = '0019_active_role' WHERE version_num = '0018_matching_inputs';

COMMIT;
