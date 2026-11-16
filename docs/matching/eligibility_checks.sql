-- Eligibility rules: checks for a LOCAL database (DBeaver or psql). See README.md section 8.
-- Example campaign: "Taj Hotels Giveaway" 13c7ef0c-9da3-53e7-8840-a21fdc66be6e.
-- For another campaign, find-and-replace that id.
-- Run each query on its own (Ctrl+Enter in DBeaver with the cursor inside it).
-- Every query whose name starts with "CHECK" must return 0 rows / 0 violations.
-- The budget checks use the same 25% tolerance as BUDGET_TOLERANCE in eligibility.py.
-- A rate "matches" the brief as in eligibility._matching_rates: a deliverable
-- ('INSTAGRAM_REEL' = platform INSTAGRAM + type REEL), or a plain type ('REEL') on any wanted
-- platform, or, when the brief lists no types, any rate on a wanted platform.


-- ============================================================================================
-- STEP 1 · INPUT: the campaign and the requirements the rules read
-- ============================================================================================

-- 1a. The campaign: its dates feed R7. (--published only picks PUBLISHED campaigns;
--     --campaign <id> runs any campaign whose brief is confirmed.)
SELECT c.title, c.status, c.starts_on, c.ends_on, c.published_at, c.parser_version, b.brand_name
FROM campaigns c JOIN brand_profiles b ON b.id = c.brand_profile_id
WHERE c.id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e';

-- 1b. The confirmed requirements (the ONLY rule inputs on the campaign side).
--     Start here when a result looks odd: e.g. geographies = ["Chandigarh"] not India.
--     min_followers is shown for reference only: there is no follower rule.
SELECT geographies        AS r1_location,
       platforms          AS r2_platforms,
       content_types      AS r3_content_types,
       languages          AS r4_languages,
       max_rate_inr       AS r5_max_rate,
       round(max_rate_inr * 1.25) AS r5_review_up_to,
       category           AS r6_category,
       physical_attendance AS r7_in_person, attendance_city AS r7_city,
       min_followers      AS not_a_rule_min_followers,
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
       count(*) FILTER (WHERE country_code IS NULL
                          AND coalesce(city, '') = '')                 AS no_location_r1_review,
       count(*) FILTER (WHERE country_code IS NOT NULL
                          AND coalesce(city, '') = '')                 AS country_only_r1,
       count(*) FILTER (WHERE languages IS NULL
                          OR jsonb_array_length(languages) = 0)        AS no_languages_r4,
       count(*) FILTER (WHERE travel_willingness)                      AS willing_to_travel_r7
FROM creator_profiles WHERE is_discoverable;

-- 2b. Where the creators are (R1 reads the country and the state of the city).
SELECT country_code, city, count(*) AS creators
FROM creator_profiles WHERE is_discoverable
GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 30;

-- 2c. Active rate cards by platform and type (R2, R3, R5 read these).
SELECT i.platform, i.content_type, count(DISTINCT i.creator_id) AS creators,
       min(i.rate_amount) AS cheapest, round(avg(i.rate_amount)) AS average
FROM rate_card_items i JOIN creator_profiles p ON p.id = i.creator_id
WHERE i.active AND p.is_discoverable
GROUP BY 1, 2 ORDER BY 1, 2;

-- 2d. Preferences (R5 floor, R6 blocks / pause).
SELECT count(*)                                              AS with_preferences,
       count(*) FILTER (WHERE is_paused)                     AS paused,
       count(*) FILTER (WHERE min_rate_inr IS NOT NULL)      AS with_min_rate,
       count(*) FILTER (WHERE jsonb_array_length(coalesce(excluded_categories, '[]')) > 0)
                                                             AS blocking_some_category
FROM creator_preferences;

-- 2e. Busy periods that overlap the campaign dates (R7).
SELECT a.status, count(DISTINCT a.creator_id) AS creators
FROM creator_availability a, campaigns c
WHERE c.id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
  AND a.status::text <> 'AVAILABLE'
  AND a.start_date <= c.ends_on AND a.end_date >= c.starts_on
GROUP BY 1;


-- ============================================================================================
-- STEP 3 · OUTPUT: eligibility_exclusions (+ cross-checks against the raw data)
-- ============================================================================================

-- 3a. Summary: eligible / review / excluded.
WITH pc AS (SELECT creator_id, max(confidence) = 1 AS failed
            FROM eligibility_exclusions
            WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e' GROUP BY 1)
SELECT (SELECT count(*) FROM creator_profiles WHERE is_discoverable) - count(*) AS eligible,
       count(*) FILTER (WHERE NOT failed) AS review,
       count(*) FILTER (WHERE failed)     AS excluded
FROM pc;

-- 3b. By rule and outcome.
SELECT rule_code, CASE WHEN confidence = 1 THEN 'EXCLUDED' ELSE 'REVIEW' END AS outcome,
       count(*) AS creators, min(confidence) AS min_conf, max(confidence) AS max_conf
FROM eligibility_exclusions
WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
GROUP BY 1, 2 ORDER BY creators DESC;

-- 3c. Most common reasons.
SELECT rule_code, detail, confidence, count(*) AS creators
FROM eligibility_exclusions
WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
GROUP BY 1, 2, 3 ORDER BY creators DESC LIMIT 30;

-- 3d. The stored rows, with names.
SELECT p.display_name, p.country_code, p.city, e.rule_code, e.detail, e.confidence,
       e.rule_version, e.created_at
FROM eligibility_exclusions e JOIN creator_profiles p ON p.id = e.creator_id
WHERE e.campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
ORDER BY e.rule_code, p.display_name LIMIT 200;

-- 3e. Eligible creators (no row) and their categories.
SELECT p.display_name, p.city, p.country_code, p.categories, p.languages
FROM creator_profiles p
WHERE p.is_discoverable
  AND NOT EXISTS (SELECT 1 FROM eligibility_exclusions e
                  WHERE e.campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
                    AND e.creator_id = p.id)
ORDER BY p.display_name;

-- CHECK 3f. At most one FAIL per creator (the first FAIL stops the evaluation). Expect 0 rows.
SELECT creator_id, count(*)
FROM eligibility_exclusions
WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e' AND confidence = 1
GROUP BY 1 HAVING count(*) > 1;

-- CHECK 3g. Only discoverable creators, the current rule version, no follower rule. Expect 0.
SELECT e.creator_id, e.rule_code, e.rule_version
FROM eligibility_exclusions e JOIN creator_profiles p ON p.id = e.creator_id
WHERE e.campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
  AND (NOT p.is_discoverable OR e.rule_version <> 'eligibility-v4'
       OR e.rule_code::text = 'FOLLOWERS');

-- The checks below re-derive each rule from the raw tables and look for ELIGIBLE creators
-- that should have been excluded, or FAILs that should not be FAILs.

-- CHECK 3h (R1). Creators with no location at all were excluded by geography. Expect 0 rows.
--      No location is a REVIEW, never a FAIL.
SELECT p.display_name, e.detail
FROM eligibility_exclusions e JOIN creator_profiles p ON p.id = e.creator_id
WHERE e.campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
  AND e.rule_code::text = 'GEOGRAPHY' AND e.confidence = 1
  AND p.country_code IS NULL AND coalesce(p.city, '') = '';

-- CHECK 3i (R1). Eligible creators in another country, for a campaign that names places.
--      Expect 0 rows. (Same-country / other-state is eyeballed in 3o: states come from the
--      city list in places.py, which SQL doesn't have.)
WITH req AS (SELECT * FROM campaign_requirements
             WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e')
SELECT p.display_name, p.country_code, p.city, req.geographies
FROM creator_profiles p CROSS JOIN req
WHERE p.is_discoverable
  AND jsonb_array_length(coalesce(req.geographies, '[]')) > 0
  AND p.country_code IS NOT NULL AND p.country_code <> 'IN'
  AND NOT (req.geographies ? p.country_code)
  AND NOT EXISTS (SELECT 1 FROM eligibility_exclusions e
                  WHERE e.campaign_id = req.campaign_id AND e.creator_id = p.id);

-- CHECK 3j (R2 + R3). Eligible creators with no active rate for a wanted deliverable. Expect 0.
--      Matching rates as described at the top of this file.
WITH req AS (SELECT * FROM campaign_requirements
             WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e')
SELECT p.display_name
FROM creator_profiles p CROSS JOIN req
WHERE p.is_discoverable
  AND jsonb_array_length(coalesce(req.content_types, '[]')) > 0
  AND NOT EXISTS (SELECT 1 FROM rate_card_items i
                  WHERE i.creator_id = p.id AND i.active
                    AND (req.content_types ? (i.platform::text || '_' || i.content_type::text)
                     OR ((req.content_types ? i.content_type::text
                          OR jsonb_array_length(coalesce(req.content_types, '[]')) = 0)
                         AND (jsonb_array_length(coalesce(req.platforms, '[]')) = 0
                              OR req.platforms ? i.platform::text))))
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

-- 3m (R5). Budget zones for this campaign: r = cheapest matching rate / cap.
--      Returns nothing when the campaign has no max rate (R5 skipped).
WITH req AS (SELECT * FROM campaign_requirements
             WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'),
r AS (SELECT p.id, min(i.rate_amount) / req.max_rate_inr AS r
      FROM creator_profiles p CROSS JOIN req
      JOIN rate_card_items i ON i.creator_id = p.id AND i.active
       AND (req.content_types ? (i.platform::text || '_' || i.content_type::text)
        OR ((req.content_types ? i.content_type::text
             OR jsonb_array_length(coalesce(req.content_types, '[]')) = 0)
            AND (jsonb_array_length(coalesce(req.platforms, '[]')) = 0
                 OR req.platforms ? i.platform::text)))
      WHERE p.is_discoverable AND req.max_rate_inr > 0
      GROUP BY p.id, req.max_rate_inr)
SELECT CASE WHEN r <= 1 THEN 'a) within the cap: pass'
            WHEN r <= 1.25 THEN 'b) up to 25% over: REVIEW'
            ELSE 'c) more than 25% over: FAIL' END AS zone,
       count(*) AS creators
FROM r GROUP BY 1 ORDER BY 1;

-- CHECK 3n (R5). Eligible creators over 25% above the cap, or whose own floor is above it.
--      Expect 0 rows.
WITH req AS (SELECT * FROM campaign_requirements
             WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e')
SELECT p.display_name
FROM creator_profiles p CROSS JOIN req
LEFT JOIN creator_preferences pr ON pr.creator_id = p.id
WHERE p.is_discoverable AND req.max_rate_inr IS NOT NULL
  AND (pr.min_rate_inr > req.max_rate_inr
       OR (SELECT min(i.rate_amount) FROM rate_card_items i
           WHERE i.creator_id = p.id AND i.active
             AND (req.content_types ? (i.platform::text || '_' || i.content_type::text)
              OR ((req.content_types ? i.content_type::text
                   OR jsonb_array_length(coalesce(req.content_types, '[]')) = 0)
                  AND (jsonb_array_length(coalesce(req.platforms, '[]')) = 0
                       OR req.platforms ? i.platform::text))))
          > req.max_rate_inr * 1.25)
  AND NOT EXISTS (SELECT 1 FROM eligibility_exclusions e
                  WHERE e.campaign_id = req.campaign_id AND e.creator_id = p.id
                    AND e.confidence = 1);

-- CHECK 3o (R5). BUDGET rows in the wrong zone, or a REVIEW whose confidence isn't
--      max(0.05, 2 x (r - 1)) (= 1 - budget_fit). Expect 0 rows.
WITH req AS (SELECT * FROM campaign_requirements
             WHERE campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'),
b AS (SELECT e.creator_id, e.confidence, e.detail, pr.min_rate_inr,
             (SELECT min(i.rate_amount) FROM rate_card_items i
              WHERE i.creator_id = e.creator_id AND i.active
                AND (req.content_types ? (i.platform::text || '_' || i.content_type::text)
                 OR ((req.content_types ? i.content_type::text
                      OR jsonb_array_length(coalesce(req.content_types, '[]')) = 0)
                     AND (jsonb_array_length(coalesce(req.platforms, '[]')) = 0
                          OR req.platforms ? i.platform::text))))
             / req.max_rate_inr AS r,
             req.max_rate_inr AS cap
      FROM eligibility_exclusions e CROSS JOIN req
      LEFT JOIN creator_preferences pr ON pr.creator_id = e.creator_id
      WHERE e.campaign_id = req.campaign_id AND e.rule_code::text = 'BUDGET')
SELECT creator_id, r, confidence, detail
FROM b
WHERE (confidence = 1 AND r <= 1.25 AND coalesce(min_rate_inr, 0) <= cap)
   OR (confidence < 1 AND (r IS NULL OR r <= 1 OR r > 1.25))
   OR (confidence < 1 AND abs(confidence - greatest(0.05, 2 * (r - 1))) > 0.001);

-- CHECK 3p (R6). Eligible creators who are paused. Expect 0 rows.
SELECT p.display_name
FROM creator_profiles p JOIN creator_preferences pr ON pr.creator_id = p.id
WHERE p.is_discoverable AND pr.is_paused
  AND NOT EXISTS (SELECT 1 FROM eligibility_exclusions e
                  WHERE e.campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
                    AND e.creator_id = p.id);

-- 3q (R1). Where the eligible and review creators are - eyeball against 1b's location.
--      Cities count as their state: for a Chandigarh campaign every city here should be in
--      IN-CH, or be a REVIEW (no location, or a city places.py can't put in a state).
SELECT p.country_code, p.city, count(*) AS creators,
       bool_or(e.creator_id IS NOT NULL) AS has_review_flag
FROM creator_profiles p
LEFT JOIN eligibility_exclusions e
       ON e.creator_id = p.id AND e.campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
      AND e.rule_code::text = 'GEOGRAPHY'
WHERE p.is_discoverable
  AND NOT EXISTS (SELECT 1 FROM eligibility_exclusions f
                  WHERE f.campaign_id = '13c7ef0c-9da3-53e7-8840-a21fdc66be6e'
                    AND f.creator_id = p.id AND f.confidence = 1)
GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 30;
