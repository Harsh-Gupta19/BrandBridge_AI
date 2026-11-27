-- Roll back 0019_active_role -> 0018_matching_inputs. Only a preference is lost (the role each
-- user last switched to). One transaction.
BEGIN;

DO $guard$
DECLARE
    current_revision text;
BEGIN
    SELECT version_num INTO STRICT current_revision FROM public.alembic_version;
    IF current_revision <> '0019_active_role' THEN
        RAISE EXCEPTION 'Expected revision 0019_active_role, found %', current_revision;
    END IF;
END
$guard$;

ALTER TABLE users DROP CONSTRAINT ck_users_active_role;

ALTER TABLE users DROP COLUMN active_role;

UPDATE alembic_version SET version_num = '0018_matching_inputs' WHERE version_num = '0019_active_role';

COMMIT;
