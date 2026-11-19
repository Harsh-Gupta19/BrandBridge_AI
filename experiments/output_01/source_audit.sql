-- Pool-only current labels. Caption text is never returned by this stage.
SELECT p.id::text AS post_id, p.creator_id::text, s.platform,
 d.partition, d.identity_group::text, d.split_version, d.data_provenance,
 a.run_id, a.taxonomy_id, a.status, a.caption_sha256,
 a.category_id, a.subcategory_id, a.subject_tag_ids, a.editorial_format_ids,
 a.intent_id, a.language_id, a.mapping_metadata,
 a.field_metadata, a.original_labels->'effective_features'->'topics' AS prior_topics
FROM annotation.current_post_annotations a
JOIN public.creator_content_items p ON p.id=a.post_id
JOIN public.social_accounts s ON s.id=p.social_account_id
JOIN annotation.dataset_membership d ON d.post_id=p.id
JOIN splits.creator_role r ON r.creator_id=p.creator_id
WHERE r.role='pool'
ORDER BY p.id
