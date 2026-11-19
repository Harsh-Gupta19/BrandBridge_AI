-- Counts and taxonomy coverage; no source data modification.
SELECT count(*) AS posts, count(DISTINCT creator_id) AS creators
FROM annotation.training_examples;

SELECT c.name AS category, count(*) AS posts
FROM annotation.training_examples p
JOIN annotation.content_taxonomy_terms c
  ON c.taxonomy_id=p.taxonomy_id AND c.kind='category' AND c.id=p.category_id
GROUP BY c.name ORDER BY posts DESC;

SELECT partition, inclusion_source, data_provenance, count(*)
FROM annotation.dataset_membership GROUP BY 1,2,3 ORDER BY 1,2,3;

SELECT status, count(*) FROM annotation.current_post_annotations GROUP BY status;

-- Commercial labels are weak; inspect provenance before choosing training targets.
SELECT commercial_intent_id, count(*) FROM annotation.training_examples GROUP BY 1;

-- Post IDs selected for relabeling in the user-supplied workbook.
SELECT post_id, mapping_metadata->>'relabel_pool' AS relabel_pool
FROM annotation.current_post_annotations
WHERE nullif(mapping_metadata->>'relabel_pool','') IS NOT NULL;
