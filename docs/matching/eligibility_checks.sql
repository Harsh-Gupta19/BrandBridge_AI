-- Eligibility + representations: checks for a LOCAL database (DBeaver or psql). See README.md section 9.
-- Example campaign: "Taj Hotels Giveaway" 13c7ef0c-9da3-53e7-8840-a21fdc66be6e.
-- For another campaign, find-and-replace that id.
-- Run each query on its own (Ctrl+Enter in DBeaver with the cursor inside it).
-- Every query whose name starts with "CHECK" must return 0 rows / 0 violations.


-- ============================================================================================
-- STEP 1 · INPUT: the campaign and the requirements the rules read
-- ============================================================================================

-- 1a. The campaign: must be PUBLISHED, and its dates feed R7.
SELECT c.title, c.status, c.starts_on, c.ends_on, c.published_at, c.parser_version, b.brand_name
FROM campaigns c JOIN brand_profiles b ON b.id = c.brand_profile_id
WHERE c.id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e';

-- 1b. The confirmed requirements (the ONLY rule inputs on the campaign side).
--     Start here when a result looks odd: e.g. geographies = ["India"] not Chandigarh.
SELECT geographies        AS r1_location,
       platforms          AS r2_platforms,
       content_types      AS r3_content_types,
       languages          AS r4_languages,
       max_rate_inr       AS r5_max_rate,
       category           AS r6_category,
       physical_attendance AS r7_in_person, attendance_city AS r7_city,
       min_followers      AS r8_min_followers,
       preferred_categories, confirmed_at
FROM campaign_requirements
WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e';

-- 1c. Competitor rules (R9). Empty = R9 does nothing for this campaign.
SELECT r.brand, p.association_type, p.lookback_days, p.action
FROM campaign_competitor_policies p JOIN competitor_registry r ON r.id = p.competitor_id
WHERE p.campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e';


-- ============================================================================================
-- STEP 2 · INPUT: the creator side (the pool the rules run over)
-- ============================================================================================

-- 2a. The pool: discoverable creators, and how many lack the data some rules need.
SELECT count(*)                                                        AS discoverable,
       count(*) FILTER (WHERE country_code IS NULL AND city IS NULL)   AS no_location_r1,
       count(*) FILTER (WHERE languages IS NULL
                          OR jsonb_array_length(languages) = 0)        AS no_languages_r4,
       count(*) FILTER (WHERE travel_willingness)                      AS willing_to_travel_r7
FROM creator_profiles WHERE is_discoverable;

-- 2b. Active rate cards by platform and type (R2, R3, R5 read these).
SELECT i.platform, i.content_type, count(DISTINCT i.creator_id) AS creators,
       min(i.rate_amount) AS cheapest, round(avg(i.rate_amount)) AS average
FROM rate_card_items i JOIN creator_profiles p ON p.id = i.creator_id
WHERE i.active AND p.is_discoverable
GROUP BY 1, 2 ORDER BY 1, 2;

-- 2c. Preferences (R5 floor, R6 blocks / pause).
SELECT count(*)                                              AS with_preferences,
       count(*) FILTER (WHERE is_paused)                     AS paused,
       count(*) FILTER (WHERE min_rate_inr IS NOT NULL)      AS with_min_rate,
       count(*) FILTER (WHERE jsonb_array_length(coalesce(excluded_categories, '[]')) > 0)
                                                             AS blocking_some_category
FROM creator_preferences;

-- 2d. Busy periods that overlap the campaign dates (R7).
SELECT a.status, count(DISTINCT a.creator_id) AS creators
FROM creator_availability a, campaigns c
WHERE c.id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
  AND a.status::text <> 'AVAILABLE'
  AND a.start_date <= c.ends_on AND a.end_date >= c.starts_on
GROUP BY 1;

-- 2e. Newest follower count per creator and platform (R8) - first 20.
SELECT p.display_name, a.platform, s.followers, s.captured_at
FROM creator_profiles p
JOIN social_accounts a ON a.profile_id = p.id
JOIN LATERAL (SELECT followers, captured_at FROM social_metric_snapshots s
              WHERE s.social_account_id = a.id ORDER BY captured_at DESC LIMIT 1) s ON true
WHERE p.is_discoverable
ORDER BY p.display_name LIMIT 20;


-- ============================================================================================
-- STEP 3 · OUTPUT 1: eligibility_exclusions (+ cross-checks against the raw data)
-- ============================================================================================

-- 3a. Summary: eligible / review / excluded.
WITH pc AS (SELECT creator_id, max(confidence) = 1 AS failed
            FROM eligibility_exclusions
            WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e' GROUP BY 1)
SELECT (SELECT count(*) FROM creator_profiles WHERE is_discoverable) - count(*) AS eligible,
       count(*) FILTER (WHERE NOT failed) AS review,
       count(*) FILTER (WHERE failed)     AS excluded
FROM pc;

-- 3b. By rule and reason.
SELECT rule_code, CASE WHEN confidence = 1 THEN 'EXCLUDED' ELSE 'REVIEW' END AS outcome,
       detail, count(*) AS creators
FROM eligibility_exclusions
WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
GROUP BY 1, 2, 3 ORDER BY creators DESC;

-- 3c. The stored rows, with names.
SELECT p.display_name, p.city, e.rule_code, e.detail, e.confidence, e.rule_version, e.created_at
FROM eligibility_exclusions e JOIN creator_profiles p ON p.id = e.creator_id
WHERE e.campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
ORDER BY e.rule_code, p.display_name LIMIT 200;

-- 3d. Eligible creators (no row) and their categories.
SELECT p.display_name, p.city, p.country_code, p.categories, p.languages
FROM creator_profiles p
WHERE p.is_discoverable
  AND NOT EXISTS (SELECT 1 FROM eligibility_exclusions e
                  WHERE e.campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
                    AND e.creator_id = p.id)
ORDER BY p.display_name;

-- 3e. Category mix of the eligible creators (category is NOT a hard rule, ranking uses it).
SELECT cat, count(*) AS eligible_creators
FROM creator_profiles p, jsonb_array_elements_text(coalesce(p.categories, '[]')) cat
WHERE p.is_discoverable
  AND NOT EXISTS (SELECT 1 FROM eligibility_exclusions e
                  WHERE e.campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
                    AND e.creator_id = p.id)
GROUP BY 1 ORDER BY 2 DESC;

-- CHECK 3f. At most one FAIL per creator (the first FAIL stops the evaluation). Expect 0 rows.
SELECT creator_id, count(*)
FROM eligibility_exclusions
WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e' AND confidence = 1
GROUP BY 1 HAVING count(*) > 1;

-- CHECK 3g. Only discoverable creators were evaluated, one rule version. Expect 0 rows.
SELECT e.creator_id, e.rule_version
FROM eligibility_exclusions e JOIN creator_profiles p ON p.id = e.creator_id
WHERE e.campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
  AND (NOT p.is_discoverable OR e.rule_version <> 'eligibility-v1');

-- The checks below re-derive each rule from the raw tables and look for ELIGIBLE creators
-- that should have been excluded, or FAILs that should have passed.

-- CHECK 3h (R8). Eligible creators under the follower minimum on the wanted platforms. Expect 0.
WITH req AS (SELECT * FROM campaign_requirements
             WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'),
best AS (SELECT a.profile_id, max(s.followers) AS followers
         FROM social_accounts a
         CROSS JOIN req
         JOIN LATERAL (SELECT followers FROM social_metric_snapshots s
                       WHERE s.social_account_id = a.id ORDER BY captured_at DESC LIMIT 1) s ON true
         WHERE req.platforms ? a.platform::text
         GROUP BY 1)
SELECT p.display_name, best.followers, req.min_followers
FROM creator_profiles p CROSS JOIN req JOIN best ON best.profile_id = p.id
WHERE p.is_discoverable AND req.min_followers IS NOT NULL
  AND best.followers < req.min_followers
  AND NOT EXISTS (SELECT 1 FROM eligibility_exclusions e
                  WHERE e.campaign_id = req.campaign_id AND e.creator_id = p.id);

-- CHECK 3i (R8). FOLLOWERS failures that actually meet the minimum. Expect 0 rows.
WITH req AS (SELECT * FROM campaign_requirements
             WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e')
SELECT p.display_name, e.detail
FROM eligibility_exclusions e CROSS JOIN req
JOIN creator_profiles p ON p.id = e.creator_id
WHERE e.campaign_id = req.campaign_id AND e.rule_code::text = 'FOLLOWERS' AND e.confidence = 1
  AND EXISTS (SELECT 1 FROM social_accounts a
              JOIN LATERAL (SELECT followers FROM social_metric_snapshots s
                            WHERE s.social_account_id = a.id
                            ORDER BY captured_at DESC LIMIT 1) s ON true
              WHERE a.profile_id = p.id AND req.platforms ? a.platform::text
                AND s.followers >= req.min_followers);

-- CHECK 3j (R2 + R3). Eligible creators with no active rate for a wanted deliverable. Expect 0.
--      'INSTAGRAM_REEL' in the brief = platform INSTAGRAM + content type REEL on the rate card.
WITH req AS (SELECT * FROM campaign_requirements
             WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e')
SELECT p.display_name
FROM creator_profiles p CROSS JOIN req
WHERE p.is_discoverable
  AND jsonb_array_length(coalesce(req.content_types, '[]')) > 0
  AND NOT EXISTS (SELECT 1 FROM rate_card_items i
                  WHERE i.creator_id = p.id AND i.active
                    AND req.content_types ? (i.platform::text || '_' || i.content_type::text))
  AND NOT EXISTS (SELECT 1 FROM eligibility_exclusions e
                  WHERE e.campaign_id = req.campaign_id AND e.creator_id = p.id);

-- CHECK 3k (R4). Eligible creators who speak none of the wanted languages. Expect 0 rows.
WITH req AS (SELECT * FROM campaign_requirements
             WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e')
SELECT p.display_name, p.languages, req.languages AS wanted
FROM creator_profiles p CROSS JOIN req
WHERE p.is_discoverable
  AND jsonb_array_length(coalesce(req.languages, '[]')) > 0
  AND jsonb_array_length(coalesce(p.languages, '[]')) > 0
  AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements_text(p.languages) l
                  WHERE req.languages ? lower(l))
  AND NOT EXISTS (SELECT 1 FROM eligibility_exclusions e
                  WHERE e.campaign_id = req.campaign_id AND e.creator_id = p.id);

-- CHECK 3l (R7). Eligible creators busy for the WHOLE campaign window. Expect 0 rows.
SELECT p.display_name, a.status, a.start_date, a.end_date
FROM creator_profiles p
JOIN creator_availability a ON a.creator_id = p.id
JOIN campaigns c ON c.id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
WHERE p.is_discoverable AND a.status::text <> 'AVAILABLE'
  AND a.start_date <= c.starts_on AND a.end_date >= c.ends_on
  AND NOT EXISTS (SELECT 1 FROM eligibility_exclusions e
                  WHERE e.campaign_id = c.id AND e.creator_id = p.id);

-- CHECK 3m (R5). Eligible creators whose cheapest matching rate or own floor is above the cap.
--      Returns 0 rows trivially when the campaign has no max rate (R5 skipped).
WITH req AS (SELECT * FROM campaign_requirements
             WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e')
SELECT p.display_name
FROM creator_profiles p CROSS JOIN req
LEFT JOIN creator_preferences pr ON pr.creator_id = p.id
WHERE p.is_discoverable AND req.max_rate_inr IS NOT NULL
  AND (pr.min_rate_inr > req.max_rate_inr
       OR (SELECT min(i.rate_amount) FROM rate_card_items i
           WHERE i.creator_id = p.id AND i.active
             AND req.content_types ? (i.platform::text || '_' || i.content_type::text))
          > req.max_rate_inr)
  AND NOT EXISTS (SELECT 1 FROM eligibility_exclusions e
                  WHERE e.campaign_id = req.campaign_id AND e.creator_id = p.id);

-- CHECK 3n (R6). Eligible creators who are paused. Expect 0 rows.
SELECT p.display_name
FROM creator_profiles p JOIN creator_preferences pr ON pr.creator_id = p.id
WHERE p.is_discoverable AND pr.is_paused
  AND NOT EXISTS (SELECT 1 FROM eligibility_exclusions e
                  WHERE e.campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
                    AND e.creator_id = p.id);

-- 3o (R1). Where the eligible and review creators are - eyeball against 1b's location.
SELECT p.country_code, p.city, count(*) AS creators,
       bool_or(e.creator_id IS NOT NULL) AS has_review_flag
FROM creator_profiles p
LEFT JOIN eligibility_exclusions e
       ON e.creator_id = p.id AND e.campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
WHERE p.is_discoverable
  AND NOT EXISTS (SELECT 1 FROM eligibility_exclusions f
                  WHERE f.campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
                    AND f.creator_id = p.id AND f.confidence = 1)
GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 30;


-- ============================================================================================
-- STEP 4 · OUTPUT 2: creator_representations (one vector per creator, campaign-independent)
-- ============================================================================================

-- 4a. Coverage: how many creators have a current vector, which model and version.
SELECT encoder_name, representation_version, count(*) AS rows,
       count(*) FILTER (WHERE is_current) AS current_rows,
       min(vector_dims(overall_embedding)) AS dims_min, max(vector_dims(overall_embedding)) AS dims_max
FROM creator_representations GROUP BY 1, 2;

-- CHECK 4b. A creator with more than one current vector. Expect 0 rows.
SELECT creator_id, count(*) FROM creator_representations
WHERE is_current GROUP BY 1 HAVING count(*) > 1;

-- 4c. Creators without a current vector (2 expected: nothing to embed).
SELECT p.display_name, p.headline, p.bio
FROM creator_profiles p
WHERE NOT EXISTS (SELECT 1 FROM creator_representations r
                  WHERE r.creator_id = p.id AND r.is_current);

-- 4d. Exactly what was embedded for a few creators.
SELECT p.display_name, p.categories, left(r.source_text, 300) AS embedded_text
FROM creator_representations r JOIN creator_profiles p ON p.id = r.creator_id
WHERE r.is_current LIMIT 10;

-- 4e. Nearest creators to one creator (cosine similarity, 1 = identical).
--     Change the name to try others, e.g. a travel creator from 3d.
SELECT p.display_name, p.categories,
       round((1 - (r.overall_embedding <=> me.v))::numeric, 3) AS similarity
FROM creator_representations r JOIN creator_profiles p ON p.id = r.creator_id,
     (SELECT r2.overall_embedding AS v FROM creator_representations r2
      JOIN creator_profiles p2 ON p2.id = r2.creator_id
      WHERE p2.display_name = 'Technical Guruji' AND r2.is_current) me
WHERE r.is_current
ORDER BY r.overall_embedding <=> me.v LIMIT 10;

-- 4f. Preview of ranking (step 3, not built yet): eligible creators closest to the travel
--     creators on average. Travel creators should rise to the top - that's what scoring adds.
WITH eligible AS (
  SELECT p.id FROM creator_profiles p
  WHERE p.is_discoverable
    AND NOT EXISTS (SELECT 1 FROM eligibility_exclusions e
                    WHERE e.campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
                      AND e.creator_id = p.id)),
travel AS (
  SELECT avg(r.overall_embedding) AS v
  FROM creator_representations r JOIN creator_profiles p ON p.id = r.creator_id
  WHERE r.is_current AND p.categories ? 'travel')
SELECT p.display_name, p.categories,
       round((1 - (r.overall_embedding <=> travel.v))::numeric, 3) AS closeness_to_travel
FROM eligible JOIN creator_profiles p ON p.id = eligible.id
JOIN creator_representations r ON r.creator_id = p.id AND r.is_current, travel
ORDER BY r.overall_embedding <=> travel.v LIMIT 20;
