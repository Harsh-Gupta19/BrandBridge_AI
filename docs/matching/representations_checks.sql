-- Creator representations + language profiles: checks for a LOCAL database (DBeaver or psql).
-- See README.md, "Creator representations".
--
-- Example creator:  'BS Tech Hindi Gyan'                      (find-and-replace for another)
-- Example campaign: 13c7ef0c-9da3-53e7-8840-a21fdc66be6e     (find-and-replace for another)
--
-- Run each query on its own (Ctrl+Enter in DBeaver with the cursor inside it).
-- Every query whose name starts with "CHECK" must return 0 rows.
-- The brief-based ranking (encode a campaign brief, rank eligible creators) needs the encoder,
-- so it is a script, not SQL:  scripts/probe_brief.py (section 3 below).


-- ============================================================================================
-- STEP 1 · INPUT: what one creator gives the embedding and the language profile
-- ============================================================================================

-- 1a. The profile text that becomes the "profile passage" (headline, bio, categories, topics,
--     values statement). Language codes are NOT embedded; they are shown for 2h.
SELECT p.display_name, p.headline, left(p.bio, 200) AS bio, p.categories, p.content_topics,
       p.languages AS declared_languages, pr.values_statement
FROM creator_profiles p LEFT JOIN creator_preferences pr ON pr.creator_id = p.id
WHERE p.display_name = 'BS Tech Hindi Gyan';

-- 1b. Their posts: how many, which scripts the captions use, and the platform's audio tags.
--     The newest 60 captions are embedded; the newest 200 posts feed the language profile.
SELECT count(*) AS posts,
       count(*) FILTER (WHERE coalesce(caption, '') <> '') AS with_caption,
       count(*) FILTER (WHERE caption ~ '[ऀ-ॿ]') AS devanagari_captions,
       count(*) FILTER (WHERE caption ~ '[஀-௿ఀ-౿ಀ-೿ഀ-ൿঀ-৿਀-੿઀-૿]') AS other_indic_captions,
       count(*) FILTER (WHERE metrics_json ? 'default_audio_language') AS with_audio_tag,
       mode() WITHIN GROUP (ORDER BY metrics_json->>'default_audio_language') AS top_audio_tag
FROM creator_content_items c JOIN creator_profiles p ON p.id = c.creator_id
WHERE p.display_name = 'BS Tech Hindi Gyan';

-- 1c. The newest 5 captions as stored (raw), to compare with the cleaned text in 2f.
SELECT c.published_at::date, left(c.caption, 160) AS caption,
       c.metrics_json->>'default_audio_language' AS audio
FROM creator_content_items c JOIN creator_profiles p ON p.id = c.creator_id
WHERE p.display_name = 'BS Tech Hindi Gyan'
ORDER BY c.published_at DESC NULLS LAST LIMIT 5;


-- ============================================================================================
-- STEP 2 · OUTPUT: creator_representations (one current vector + metadata per creator)
-- ============================================================================================

-- 2a. Coverage: model, version, rows, dimensions, how much text was embedded, language ids.
SELECT encoder_name, representation_version,
       count(*) AS rows, count(*) FILTER (WHERE is_current) AS current_rows,
       min(vector_dims(overall_embedding)) AS dims_min, max(vector_dims(overall_embedding)) AS dims_max,
       round(avg((topic_metadata->>'caption_chunks')::int), 1) AS avg_caption_chunks,
       round(avg(length(source_text))) AS avg_chars_embedded,
       count(*) FILTER (WHERE is_current AND topic_metadata ? 'dominant_language') AS with_language_profile
FROM creator_representations GROUP BY 1, 2 ORDER BY 2;

-- CHECK 2b. A creator with more than one current vector. Expect 0 rows.
SELECT creator_id, count(*) FROM creator_representations
WHERE is_current GROUP BY 1 HAVING count(*) > 1;

-- CHECK 2c. A current vector that is not 384 numbers of unit length, or whose encoder /
--      version disagree with the rest. Expect 0 rows.
SELECT r.creator_id, vector_dims(r.overall_embedding) AS dims,
       round(vector_norm(r.overall_embedding)::numeric, 4) AS norm, r.encoder_name, r.representation_version
FROM creator_representations r
WHERE r.is_current
  AND (vector_dims(r.overall_embedding) <> 384
       OR abs(vector_norm(r.overall_embedding) - 1) > 0.01
       OR r.encoder_name <> 'intfloat/multilingual-e5-small'
       OR r.representation_version <> 'multilingual-e5-small/src-v2');

-- CHECK 2d. A creator with something to embed (profile text or a caption) but no current
--      vector. Expect 0 rows after a full run of scripts/build_representations.py.
SELECT p.display_name
FROM creator_profiles p
WHERE (coalesce(p.headline, '') <> '' OR coalesce(p.bio, '') <> ''
       OR jsonb_array_length(coalesce(p.categories, '[]')) > 0
       OR EXISTS (SELECT 1 FROM creator_content_items c
                  WHERE c.creator_id = p.id AND coalesce(c.caption, '') <> ''))
  AND NOT EXISTS (SELECT 1 FROM creator_representations r
                  WHERE r.creator_id = p.id AND r.is_current);

-- 2e. Creators without a current vector, and what they have (expected: nothing to embed).
SELECT p.display_name, p.headline, left(p.bio, 60) AS bio, p.categories,
       (SELECT count(*) FROM creator_content_items c
        WHERE c.creator_id = p.id AND coalesce(c.caption, '') <> '') AS captions
FROM creator_profiles p
WHERE NOT EXISTS (SELECT 1 FROM creator_representations r
                  WHERE r.creator_id = p.id AND r.is_current);

-- CHECK 2f. Stored text and metadata that don't agree with each other: a missing source
--      text, a chunk count different from the chunks actually stored, no language profile,
--      or a profile from another language-id version. Expect 0 rows.
SELECT r.creator_id, r.topic_metadata->>'caption_chunks' AS chunks_claimed,
       coalesce(array_length(string_to_array(
           nullif(split_part(r.source_text, E'\n===\n', 2), ''), E'\n---\n'), 1), 0) AS chunks_stored,
       r.topic_metadata->>'language_id_version' AS lid
FROM creator_representations r
WHERE r.is_current
  AND (r.source_text IS NULL
       OR (r.topic_metadata->>'caption_chunks')::int <>
          coalesce(array_length(string_to_array(
              nullif(split_part(r.source_text, E'\n===\n', 2), ''), E'\n---\n'), 1), 0)
       OR r.topic_metadata->>'language_id_version' IS DISTINCT FROM 'lid-v2'
       OR NOT (r.topic_metadata ? 'dominant_language'));

-- 2g. Exactly what was embedded for the example creator, and the metadata.
--     '===' separates the profile passage from the caption chunks, '---' the chunks.
SELECT p.display_name,
       (r.topic_metadata->>'caption_chunks')::int AS chunks, length(r.source_text) AS chars,
       r.topic_metadata->'spoken_languages' AS spoken, r.topic_metadata->'caption_languages' AS written,
       r.topic_metadata->>'dominant_language' AS dominant, r.topic_metadata->'languages' AS declared,
       left(r.source_text, 600) AS embedded_text
FROM creator_representations r JOIN creator_profiles p ON p.id = r.creator_id
WHERE r.is_current AND p.display_name = 'BS Tech Hindi Gyan';

-- 2h. Nearest creators to the example creator (cosine similarity, 1 = identical). Expect the
--     same niche regardless of script: a Hindi tech channel next to English tech channels.
--     Note: e5 similarities sit in a narrow band (~0.85-0.97); the ORDER is what matters.
--     Note: with a WHERE filter next to ORDER BY <=>, the HNSW index filters AFTER picking its
--     nearest candidates and can return fewer rows than LIMIT. Run
--        SET hnsw.iterative_scan = relaxed_order;   (pgvector >= 0.8)
--     in the session first, as scripts/probe_brief.py does.
SELECT p.display_name, p.categories, r.topic_metadata->>'dominant_language' AS lang,
       round((1 - (r.overall_embedding <=> me.v))::numeric, 3) AS similarity
FROM creator_representations r JOIN creator_profiles p ON p.id = r.creator_id,
     (SELECT r2.overall_embedding AS v FROM creator_representations r2
      JOIN creator_profiles p2 ON p2.id = r2.creator_id
      WHERE p2.display_name = 'BS Tech Hindi Gyan' AND r2.is_current) me
WHERE r.is_current
ORDER BY r.overall_embedding <=> me.v LIMIT 10;

-- 2i. Language profiles across all creators: what the platform says they speak.
SELECT coalesce(topic_metadata->>'dominant_language', '(none)') AS dominant_language,
       count(*) AS creators
FROM creator_representations WHERE is_current
GROUP BY 1 ORDER BY 2 DESC LIMIT 15;

-- 2j. Declared vs detected: creators whose dominant detected language is not among the
--     languages they declared on their profile. Informational; scoring will weigh this.
SELECT p.display_name, r.topic_metadata->'languages' AS declared,
       r.topic_metadata->>'dominant_language' AS detected,
       r.topic_metadata->'spoken_languages' AS spoken
FROM creator_representations r JOIN creator_profiles p ON p.id = r.creator_id
WHERE r.is_current
  AND r.topic_metadata->>'dominant_language' IS NOT NULL
  AND NOT (r.topic_metadata->'languages' ? (r.topic_metadata->>'dominant_language'))
  AND r.topic_metadata->>'dominant_language' <> 'hi-Latn'
ORDER BY p.display_name LIMIT 40;

-- CHECK 2k. Language profile that ignored available evidence: posts carry audio tags but the
--      stored spoken_languages is empty, or captions exist but caption_languages is empty.
--      Expect 0 rows.
SELECT p.display_name
FROM creator_representations r JOIN creator_profiles p ON p.id = r.creator_id
WHERE r.is_current
  AND ((r.topic_metadata->'spoken_languages' = '{}'::jsonb
        AND EXISTS (SELECT 1 FROM creator_content_items c WHERE c.creator_id = p.id
                    AND c.metrics_json->>'default_audio_language' NOT IN ('', 'zxx')))
       OR (r.topic_metadata->'caption_languages' = '{}'::jsonb
           AND EXISTS (SELECT 1 FROM creator_content_items c WHERE c.creator_id = p.id
                       AND c.caption ~ '[A-Za-zऀ-ॿ஀-௿ఀ-౿ಀ-೿ഀ-ൿঀ-৿਀-੿઀-૿]')));

-- CHECK 2l. History is kept: no creator lost an older row when re-embedded (every creator's
--      row count is >= 1 and at most one is current). Expect 0 rows.
SELECT creator_id, count(*) AS rows, count(*) FILTER (WHERE is_current) AS current_rows
FROM creator_representations GROUP BY 1
HAVING count(*) FILTER (WHERE is_current) <> 1;


-- ============================================================================================
-- STEP 3 · BRAND SIDE: a campaign against the vectors (with the eligibility rows of PR #37)
-- ============================================================================================

-- 3a. The campaign and the brief text the probe script will encode.
SELECT c.title, c.status, left(coalesce(c.brief, c.raw_brief, ''), 300) AS brief,
       r.category, r.preferred_categories, r.languages AS wanted_languages, r.geographies
FROM campaigns c LEFT JOIN campaign_requirements r ON r.campaign_id = c.id
WHERE c.id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e';

-- 3b. Eligible creators (no eligibility row) and whether their detected language matches
--     what the brief wants. The language rule (R4) used the DECLARED languages; this shows
--     where the detected one disagrees, which scoring will use.
WITH req AS (SELECT * FROM campaign_requirements
             WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e')
SELECT p.display_name, r.topic_metadata->>'dominant_language' AS detected,
       r.topic_metadata->'languages' AS declared, req.languages AS wanted,
       (req.languages ? coalesce(r.topic_metadata->>'dominant_language', '')) AS detected_matches
FROM creator_profiles p CROSS JOIN req
JOIN creator_representations r ON r.creator_id = p.id AND r.is_current
WHERE p.is_discoverable
  AND NOT EXISTS (SELECT 1 FROM eligibility_exclusions e
                  WHERE e.campaign_id = req.campaign_id AND e.creator_id = p.id)
ORDER BY detected_matches, p.display_name;

-- 3c. Preview of ranking without the encoder: eligible creators closest to the average
--     vector of creators in the campaign's category (or preferred categories). Creators of
--     that category should rise to the top. The real ranking encodes the brief itself:
--        docker compose --profile ml run --rm ml python scripts/probe_brief.py --campaign <id>
WITH req AS (SELECT * FROM campaign_requirements
             WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'),
wanted AS (SELECT lower(x) AS cat FROM req, jsonb_array_elements_text(
             coalesce(req.preferred_categories, '[]') || to_jsonb(array_remove(ARRAY[req.category], NULL))) x),
centroid AS (
  SELECT avg(r.overall_embedding) AS v
  FROM creator_representations r JOIN creator_profiles p ON p.id = r.creator_id
  WHERE r.is_current AND EXISTS (SELECT 1 FROM wanted w
                                 WHERE p.categories ? w.cat)),
eligible AS (
  SELECT p.id FROM creator_profiles p, req
  WHERE p.is_discoverable
    AND NOT EXISTS (SELECT 1 FROM eligibility_exclusions e
                    WHERE e.campaign_id = req.campaign_id AND e.creator_id = p.id))
SELECT p.display_name, p.categories, r.topic_metadata->>'dominant_language' AS lang,
       round((1 - (r.overall_embedding <=> centroid.v))::numeric, 3) AS closeness
FROM eligible JOIN creator_profiles p ON p.id = eligible.id
JOIN creator_representations r ON r.creator_id = p.id AND r.is_current, centroid
WHERE centroid.v IS NOT NULL
ORDER BY r.overall_embedding <=> centroid.v LIMIT 20;
