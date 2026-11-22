-- Read-only checks after 0015_upgrade.sql (v2). Every row should show ok = true.
WITH checks AS (
    SELECT 'revision is 0015_content_intelligence' AS check_name,
           (SELECT version_num FROM public.alembic_version) = '0015_content_intelligence' AS ok
    UNION ALL
    SELECT 'three new tables exist',
           (SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'
              AND table_name IN ('content_item_predictions', 'content_item_embeddings',
                                 'content_item_human_labels')) = 3
    UNION ALL
    SELECT 'no duplicate registry, snapshot, job or taxonomy tables',
           (SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'
              AND table_name IN ('content_model_versions', 'ml_model_versions',
                                 'creator_content_snapshots', 'content_processing_jobs',
                                 'taxonomy_terms', 'content_item_commercial_predictions',
                                 'content_item_language_predictions')) = 0
    UNION ALL
    SELECT 'model_versions.model_version is varchar(512)',
           (SELECT character_maximum_length FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'model_versions'
               AND column_name = 'model_version') = 512
    UNION ALL
    SELECT 'model_versions has task, status and approval columns',
           (SELECT count(*) FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'model_versions'
               AND column_name IN ('task', 'status', 'approved_at', 'validation_report_uri',
                                   'encoder_revision', 'manifest_sha256')) = 6
    UNION ALL
    SELECT 'content_item_embeddings.embedding is vector(384) with a role',
           (SELECT format_type(a.atttypid, a.atttypmod) FROM pg_attribute a
              JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'public' AND c.relname = 'content_item_embeddings'
               AND a.attname = 'embedding') = 'vector(384)'
           AND EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_item_emb_role')
    UNION ALL
    SELECT 'HNSW index ix_item_emb_vec',
           EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'public'
                     AND indexname = 'ix_item_emb_vec' AND indexdef ILIKE '%USING hnsw%')
    UNION ALL
    SELECT 'partial unique current indexes (4) and one active model per task',
           (SELECT count(*) FROM pg_indexes WHERE schemaname = 'public'
              AND indexname IN ('uq_item_pred_current', 'uq_item_emb_current',
                                'uq_item_label_current', 'uq_cluster_current')
              AND indexdef ILIKE '%WHERE (is_current = true)%') = 4
           AND EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'public'
                         AND indexname = 'uq_model_active_task')
    UNION ALL
    SELECT 'post and creator links cascade (3 composite FKs + cluster creator)',
           (SELECT count(*) FROM pg_constraint
             WHERE contype = 'f' AND confdeltype = 'c'
               AND conname IN ('fk_item_pred_item', 'fk_item_emb_item', 'fk_item_label_item',
                               'fk_cluster_creator')) = 4
    UNION ALL
    SELECT 'model links restrict (predictions, embeddings, clusters)',
           (SELECT count(*) FROM pg_constraint
             WHERE contype = 'f' AND confdeltype = 'r'
               AND conname IN ('fk_item_pred_model', 'fk_item_emb_model',
                               'fk_cluster_model_version')) = 3
    UNION ALL
    SELECT 'people and prediction links set null (4)',
           (SELECT count(*) FROM pg_constraint
             WHERE contype = 'f' AND confdeltype = 'n'
               AND conname IN ('fk_item_label_user', 'fk_item_label_prediction',
                               'fk_model_approved_by', 'fk_cluster_representation')) = 4
    UNION ALL
    SELECT 'Output02 dependency is NO ACTION',
           EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_item_pred_dependency'
                     AND confdeltype = 'a')
    UNION ALL
    SELECT 'history guard on the three tables (UPDATE only)',
           (SELECT count(*) FROM pg_trigger t JOIN pg_class r ON r.oid = t.tgrelid
             WHERE NOT t.tgisinternal AND t.tgname LIKE 'trg_%_history'
               AND r.relname IN ('content_item_predictions', 'content_item_embeddings',
                                 'content_item_human_labels')) = 3
    UNION ALL
    SELECT 'RLS on the three new tables',
           (SELECT count(*) FROM pg_class WHERE relrowsecurity
              AND oid IN ('public.content_item_predictions'::regclass,
                          'public.content_item_embeddings'::regclass,
                          'public.content_item_human_labels'::regclass)) = 3
    UNION ALL
    SELECT 'every cluster has a creator',
           NOT EXISTS (SELECT 1 FROM public.creator_content_clusters WHERE creator_id IS NULL)
    UNION ALL
    SELECT 'is_active matches status on every model',
           NOT EXISTS (SELECT 1 FROM public.model_versions
                        WHERE is_active <> (status = 'active'))
)
SELECT check_name, ok FROM checks;

SELECT 'content_item_predictions' AS table_name, count(*) FROM public.content_item_predictions
UNION ALL SELECT 'content_item_embeddings', count(*) FROM public.content_item_embeddings
UNION ALL SELECT 'content_item_human_labels', count(*) FROM public.content_item_human_labels
UNION ALL SELECT 'creator_content_clusters', count(*) FROM public.creator_content_clusters
UNION ALL SELECT 'model_versions', count(*) FROM public.model_versions;
