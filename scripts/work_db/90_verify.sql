-- 90: the work copy must match the freeze. Prints one "PASS|..." or "FAIL|..." line per check.
\pset tuples_only on
\pset format unaligned
-- v1 shipped 0013_brand_vertical; v2 ships 0014_search_representations.
SELECT CASE WHEN version_num IN ('0013_brand_vertical', '0014_search_representations')
            THEN 'PASS' ELSE 'FAIL' END
       || '|alembic_version = ' || version_num FROM public.alembic_version;
WITH want(t, n) AS (VALUES
  ('users', 1934), ('creator_profiles', 1648), ('brand_profiles', 326), ('campaigns', 648),
  ('campaign_requirements', 597), ('creator_representations', 0), ('creator_content_clusters', 0),
  ('document_chunks', 0)),
got AS (
  SELECT t, n,
         (xpath('/row/c/text()', query_to_xml(format('SELECT count(*) AS c FROM public.%I', t),
                false, true, '')))[1]::text::bigint AS c
  FROM want)
SELECT CASE WHEN c = n THEN 'PASS' ELSE 'FAIL' END || '|' || t || ' = ' || c || ' (freeze ' || n || ')'
FROM got;
SELECT CASE WHEN count(*) = 1 THEN 'PASS' ELSE 'FAIL' END || '|work_meta rows = ' || count(*)
FROM public.work_meta;
SELECT 'INFO|work_meta ' || image_id || ' ' || splits_sha || ' ' || restored_at FROM public.work_meta;
