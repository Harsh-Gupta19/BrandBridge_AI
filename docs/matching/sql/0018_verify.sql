-- Read-only checks after 0018_upgrade.sql. Every row should show ok = true.
WITH checks AS (
    SELECT 'revision is 0018_matching_inputs' AS check_name,
           (SELECT version_num FROM public.alembic_version) = '0018_matching_inputs' AS ok
    UNION ALL
    SELECT 'brand_profiles.ml_split varchar(16) and ml_split_assigned_at timestamptz, nullable',
           (SELECT count(*) FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'brand_profiles'
               AND ((column_name = 'ml_split' AND character_maximum_length = 16)
                    OR (column_name = 'ml_split_assigned_at' AND data_type = 'timestamp with time zone'))
               AND is_nullable = 'YES') = 2
    UNION ALL
    SELECT 'brand checks ck_brand_ml_split, ck_brand_ml_split_assigned and partial index ix_brand_ml_split',
           (SELECT count(*) FROM pg_constraint WHERE conrelid = 'public.brand_profiles'::regclass
               AND conname IN ('ck_brand_ml_split', 'ck_brand_ml_split_assigned')) = 2
           AND EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'public' AND indexname = 'ix_brand_ml_split'
                         AND indexdef ILIKE '%WHERE (ml_split IS NOT NULL)%')
    UNION ALL
    SELECT 'ck_brand_vertical accepts legacy values and taxonomy ids',
           pg_get_constraintdef((SELECT oid FROM pg_constraint WHERE conrelid = 'public.brand_profiles'::regclass
                                   AND conname = 'ck_brand_vertical')) ILIKE '%''kids''%''food_and_cooking''%'
    UNION ALL
    SELECT 'campaign_requirements: collaboration_model, deliverables jsonb default [], strict_budget default false',
           (SELECT count(*) FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'campaign_requirements'
               AND ((column_name = 'collaboration_model' AND character_maximum_length = 16 AND is_nullable = 'YES')
                    OR (column_name = 'deliverables' AND data_type = 'jsonb' AND is_nullable = 'NO')
                    OR (column_name = 'strict_budget' AND data_type = 'boolean' AND is_nullable = 'NO'))) = 3
    UNION ALL
    SELECT 'campaign_requirements checks ck_req_collaboration_model and ck_req_deliverables_array',
           (SELECT count(*) FROM pg_constraint WHERE conrelid = 'public.campaign_requirements'::regclass
               AND conname IN ('ck_req_collaboration_model', 'ck_req_deliverables_array')) = 2
    UNION ALL
    SELECT 'eligibility_exclusions.outcome + ck_excl_outcome + ix_excl_campaign_outcome',
           EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                     AND table_name = 'eligibility_exclusions' AND column_name = 'outcome')
           AND EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_excl_outcome')
           AND EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'public' AND indexname = 'ix_excl_campaign_outcome')
    UNION ALL
    SELECT 'match_evidence.source_table varchar(48) and source_id uuid',
           (SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public'
               AND table_name = 'match_evidence'
               AND ((column_name = 'source_table' AND character_maximum_length = 48)
                    OR (column_name = 'source_id' AND data_type = 'uuid'))) = 2
    UNION ALL
    SELECT 'creator_content_clusters.engagement jsonb',
           EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                     AND table_name = 'creator_content_clusters' AND column_name = 'engagement' AND data_type = 'jsonb')
    UNION ALL
    SELECT 'pair_labels.ml_split varchar(16) nullable + ck_pair_label_ml_split + ix_pair_label_ml_split',
           EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                     AND table_name = 'pair_labels' AND column_name = 'ml_split'
                     AND character_maximum_length = 16 AND is_nullable = 'YES')
           AND EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'public.pair_labels'::regclass
                         AND conname = 'ck_pair_label_ml_split')
           AND EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'public' AND indexname = 'ix_pair_label_ml_split'
                         AND indexdef ILIKE '%WHERE (ml_split IS NOT NULL)%')
    UNION ALL
    SELECT 'no match_runs / campaign_terms tables',
           NOT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_schema = 'public'
                         AND table_name IN ('match_runs', 'campaign_terms'))
    UNION ALL
    SELECT 'existing requirements kept their values (deliverables [] and strict_budget false)',
           NOT EXISTS (SELECT 1 FROM public.campaign_requirements
                        WHERE deliverables IS NULL OR strict_budget IS NULL)
)
SELECT check_name, ok FROM checks;

SELECT coalesce(ml_split, '(none)') AS brand_ml_split, count(*) FROM public.brand_profiles GROUP BY 1 ORDER BY 1;

SELECT coalesce(ml_split, '(not marked)') AS pair_label_ml_split, label_source, count(*) FROM public.pair_labels GROUP BY 1, 2 ORDER BY 1, 2;
