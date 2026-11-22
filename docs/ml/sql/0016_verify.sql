-- Read-only checks after 0016_upgrade.sql. Every row should show ok = true.
WITH checks AS (
    SELECT 'revision is 0016_creator_ml_split' AS check_name,
           (SELECT version_num FROM public.alembic_version) = '0016_creator_ml_split' AS ok
    UNION ALL
    SELECT 'ml_split varchar(16) and ml_split_assigned_at timestamptz, both nullable',
           (SELECT count(*) FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'creator_profiles'
               AND ((column_name = 'ml_split' AND character_maximum_length = 16)
                    OR (column_name = 'ml_split_assigned_at' AND data_type = 'timestamp with time zone'))
               AND is_nullable = 'YES') = 2
    UNION ALL
    SELECT 'check constraints ck_creator_ml_split and ck_creator_ml_split_assigned',
           (SELECT count(*) FROM pg_constraint
             WHERE conrelid = 'public.creator_profiles'::regclass
               AND conname IN ('ck_creator_ml_split', 'ck_creator_ml_split_assigned')) = 2
    UNION ALL
    SELECT 'partial index ix_creator_ml_split',
           EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'public'
                     AND indexname = 'ix_creator_ml_split' AND indexdef ILIKE '%WHERE (ml_split IS NOT NULL)%')
)
SELECT check_name, ok FROM checks;

SELECT coalesce(ml_split, '(none)') AS ml_split, count(*) FROM public.creator_profiles GROUP BY 1 ORDER BY 1;
