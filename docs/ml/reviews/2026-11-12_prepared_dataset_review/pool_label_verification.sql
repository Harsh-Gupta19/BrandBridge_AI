BEGIN READ ONLY;
SELECT count(*) AS pool_posts,
 count(*) FILTER (WHERE NULLIF(trim(p.metrics_json->>'content_category'),'') IS NOT NULL) AS category_labelled,
 count(*) FILTER (WHERE NULLIF(trim(p.metrics_json->>'content_category'),'') IS NOT NULL
                   AND NULLIF(trim(p.metrics_json->>'content_topic'),'') IS NOT NULL) AS category_and_topic,
 count(*) FILTER (WHERE NULLIF(trim(p.metrics_json->>'content_category'),'') IS NOT NULL
                   AND NULLIF(trim(p.metrics_json->>'content_topic'),'') IS NULL) AS category_only
FROM public.creator_content_items p
JOIN splits.creator_role r ON r.creator_id=p.creator_id
WHERE r.role='pool';
ROLLBACK;
