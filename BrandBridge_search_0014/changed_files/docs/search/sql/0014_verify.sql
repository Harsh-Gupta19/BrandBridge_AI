-- Read-only post-deployment checks. Run after the complete upgrade transaction.
-- DDL success does not imply embeddings have been generated.

-- 1. Expected revision: 0014_search_representations.
SELECT version_num FROM public.alembic_version;

-- 2. Creator additions and vector storage types.
SELECT table_name, column_name, data_type, is_nullable, column_default
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name IN ('creator_representations', 'brand_representations', 'campaign_representations')
ORDER BY table_name, ordinal_position;

SELECT c.relname AS table_name, a.attname AS column_name,
       format_type(a.atttypid, a.atttypmod) AS vector_type
FROM pg_attribute a
JOIN pg_class c ON c.oid = a.attrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND NOT a.attisdropped
  AND ((c.relname = 'creator_representations' AND a.attname = 'overall_embedding')
       OR (c.relname IN ('brand_representations', 'campaign_representations')
           AND a.attname = 'embedding'));

-- 3. Expect three HNSW cosine indexes and three partial unique current-role indexes.
SELECT tablename, indexname, indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename IN ('creator_representations', 'brand_representations', 'campaign_representations')
ORDER BY tablename, indexname;

-- 4. Foreign keys and role checks; brand/campaign owner FKs should be ON DELETE CASCADE.
SELECT r.relname AS table_name, c.conname, pg_get_constraintdef(c.oid) AS definition
FROM pg_constraint c
JOIN pg_class r ON r.oid = c.conrelid
JOIN pg_namespace n ON n.oid = r.relnamespace
WHERE n.nspname = 'public'
  AND r.relname IN ('creator_representations', 'brand_representations', 'campaign_representations')
ORDER BY r.relname, c.conname;

-- 5. Must return zero rows: duplicate current representations for the same owner and role.
SELECT 'creator' AS kind, creator_id AS owner_id, embedding_role, count(*)
FROM public.creator_representations WHERE is_current
GROUP BY creator_id, embedding_role HAVING count(*) > 1
UNION ALL
SELECT 'brand', brand_id, embedding_role, count(*)
FROM public.brand_representations WHERE is_current
GROUP BY brand_id, embedding_role HAVING count(*) > 1
UNION ALL
SELECT 'campaign', campaign_id, embedding_role, count(*)
FROM public.campaign_representations WHERE is_current
GROUP BY campaign_id, embedding_role HAVING count(*) > 1;

-- 6. Before backfill, the two new tables should be empty. Counts can differ from Docker.
SELECT 'creator' AS kind, count(*) AS current_rows
FROM public.creator_representations WHERE is_current AND embedding_role = 'passage'
UNION ALL
SELECT 'brand', count(*) FROM public.brand_representations
WHERE is_current AND embedding_role = 'passage'
UNION ALL
SELECT 'campaign', count(*) FROM public.campaign_representations
WHERE is_current AND embedding_role = 'passage';

-- 7. Supabase hardening: the two new tables should report rls_enabled = true.
SELECT c.relname AS table_name, c.relrowsecurity AS rls_enabled
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN ('brand_representations', 'campaign_representations');

-- 8. If Supabase browser roles exist, they should have no direct SELECT or INSERT.
SELECT r.rolname, t.table_name,
       has_table_privilege(r.rolname, t.table_name, 'SELECT') AS can_select,
       has_table_privilege(r.rolname, t.table_name, 'INSERT') AS can_insert
FROM pg_roles r
CROSS JOIN (VALUES ('public.brand_representations'), ('public.campaign_representations')) t(table_name)
WHERE r.rolname IN ('anon', 'authenticated');

-- 9. After backfill: verify the model/recipe/role actually used, rather than only row counts.
SELECT 'creator' AS kind, encoder_name, encoder_revision, recipe_version, embedding_role,
       count(*) AS current_rows
FROM public.creator_representations WHERE is_current
GROUP BY encoder_name, encoder_revision, recipe_version, embedding_role
UNION ALL
SELECT 'brand', encoder_name, encoder_revision, recipe_version, embedding_role, count(*)
FROM public.brand_representations WHERE is_current
GROUP BY encoder_name, encoder_revision, recipe_version, embedding_role
UNION ALL
SELECT 'campaign', encoder_name, encoder_revision, recipe_version, embedding_role, count(*)
FROM public.campaign_representations WHERE is_current
GROUP BY encoder_name, encoder_revision, recipe_version, embedding_role;
