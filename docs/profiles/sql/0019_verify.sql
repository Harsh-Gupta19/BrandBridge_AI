-- Verify 0019_active_role. Every row must show ok = true.
SELECT 'revision is 0019_active_role' AS check_name,
       (SELECT version_num FROM public.alembic_version) = '0019_active_role' AS ok
UNION ALL
SELECT 'users.active_role is varchar(16), nullable',
       EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_schema = 'public' AND table_name = 'users' AND column_name = 'active_role'
                 AND data_type = 'character varying' AND character_maximum_length = 16
                 AND is_nullable = 'YES')
UNION ALL
SELECT 'ck_users_active_role exists',
       EXISTS (SELECT 1 FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid
               WHERE t.relname = 'users' AND c.conname = 'ck_users_active_role' AND c.contype = 'c')
UNION ALL
SELECT 'no unexpected values',
       NOT EXISTS (SELECT 1 FROM users WHERE active_role IS NOT NULL
                   AND active_role NOT IN ('CREATOR', 'BRAND'));
