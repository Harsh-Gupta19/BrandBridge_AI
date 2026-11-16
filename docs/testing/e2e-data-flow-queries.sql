-- =====================================================================================
-- BrandBridge AI: end-to-end data-flow test queries (creator -> brand -> campaign)
-- =====================================================================================
-- How to use
--   1. Sign up one creator and one brand in the UI, then replace the two e-mails below
--      (find/replace 'creator@test.com' and 'brand@test.com').
--   2. Run the sections in order while you click through the product. Each section says
--      which screen / API call fills the table, so you can run it right after that step.
--   3. Enum columns are cast to text so the queries work in psql and the Supabase editor.
--
-- Schema head: alembic 0011_brand_presence. Source of truth: backend/app/models/*.py.
-- Migrations: backend/alembic/versions.
-- =====================================================================================


-- =====================================================================================
-- PHASE 0: SIGN-UP (POST /auth/register, POST /auth/login)
-- =====================================================================================

-- users: one row per login identity. Written only by auth_service.register(); email is
-- unique, the password is stored as a bcrypt hash. Both profiles hang off this row.
SELECT id, email, status, is_active, created_at
FROM users
WHERE email IN ('creator@test.com', 'brand@test.com');

-- user_roles: which hats the user wears (CREATOR / BRAND / ADMIN). Written at register time
-- from the roles chosen on the sign-up form; one user can hold both roles.
SELECT u.email, r.role::text AS role, r.activated_at
FROM user_roles r
JOIN users u ON u.id = r.user_id
WHERE u.email IN ('creator@test.com', 'brand@test.com')
ORDER BY u.email, r.role;

-- Expect: 2 users, creator@test.com -> CREATOR, brand@test.com -> BRAND.
-- Nothing else exists yet: creator_profiles / brand_profiles are created on the first
-- setup save, not at sign-up.


-- =====================================================================================
-- PHASE 1: CREATOR CONNECTS A SOCIAL ACCOUNT
--          (Setup step CONNECT_ACCOUNTS -> POST /integrations/{platform}/connections,
--           OAuth callback, GET /integrations/connections/{id} polling, then import)
-- =====================================================================================

-- social_connections: the server-side state machine for ONE connect attempt. Written by
-- services/social_connection.py: start() inserts it (stage AUTHORIZING, oauth_state and
-- PKCE verifier stored here, never in memory); the OAuth callback / background reader moves
-- stage AUTHORIZING -> READING_PROFILE -> READING_POSTS -> DONE (or FAILED / CANCELLED) and
-- keeps the raw provider JSON in `payload`. When the data is imported into the social tables,
-- payload and credentials are cleared and social_account_id / imported_at are set.
-- Run this repeatedly while the dialog polls to watch progress move.
SELECT c.id, c.platform::text AS platform, c.profile_kind, c.mode, c.stage,
       c.progress, c.progress_message, c.posts_read, c.posts_total,
       c.handle, c.external_account_id,
       c.oauth_state IS NOT NULL            AS has_oauth_state,
       c.pkce_verifier_ciphertext IS NOT NULL AS has_pkce,
       c.credentials_ciphertext IS NOT NULL AS has_credentials,
       c.payload IS NOT NULL                AS has_raw_payload,
       c.payload -> 'oauth_redirect_uri'    AS redirect_uri_used,
       c.payload -> 'oauth_return_to'       AS return_to,
       c.error, c.social_account_id, c.imported_at, c.created_at, c.updated_at
FROM social_connections c
JOIN users u ON u.id = c.user_id
WHERE u.email = 'creator@test.com'
ORDER BY c.created_at DESC;

-- Expected sequence for one OAuth connection:
--   stage=AUTHORIZING, has_oauth_state=true, has_pkce=true, payload has the redirect URIs
--   -> stage=READING_PROFILE / READING_POSTS, progress rising, posts_read/posts_total filling
--   -> stage=DONE, has_raw_payload=true (raw channel + posts JSON), social_account_id NULL
--   -> after import: social_account_id set, imported_at set, has_raw_payload=false,
--      has_credentials=false, creator_id set.

-- Peek inside the raw payload while a connection is DONE but not yet imported (debug only).
SELECT c.id, c.platform::text, jsonb_object_keys(c.payload) AS payload_key
FROM social_connections c
JOIN users u ON u.id = c.user_id
WHERE u.email = 'creator@test.com' AND c.payload IS NOT NULL;


-- social_accounts: the connected channel / handle itself. Written ONLY by the platform
-- adapters (app/adapters/<platform>/social_data_adapter.py, persist_*_combined) from the
-- connection payload. profile_id is polymorphic: creator_profiles.id when profile_kind=CREATOR,
-- brand_profiles.id when profile_kind=BRAND (no FK). token_ciphertext holds the AES-256-GCM
-- encrypted OAuth token and must never leave the database.
SELECT a.id, a.profile_kind::text AS profile_kind, a.profile_id, a.platform::text AS platform,
       a.handle, a.external_account_id, a.profile_url, a.account_type,
       a.verified_by_oauth, a.granted_scopes, a.token_ciphertext IS NOT NULL AS has_token,
       a.token_expires_at, a.sync_status, a.last_synced_at,
       a.data_provenance::text AS provenance, a.created_at
FROM social_accounts a
JOIN creator_profiles cp ON cp.id = a.profile_id AND a.profile_kind::text = 'CREATOR'
JOIN users u ON u.id = cp.user_id
WHERE u.email = 'creator@test.com'
ORDER BY a.platform;
-- Expect: 1 row per connected platform. OAuth -> verified_by_oauth=true, provenance
-- AUTHORIZED_API, has_token=true. Bluesky public lookup -> verified_by_oauth=false,
-- provenance PUBLIC_OBSERVABLE, has_token=false. sync_status SUCCESS.


-- social_metric_snapshots: a dated roll-up of the account (followers, views, engagement) taken
-- at import. Adapter-written, append-only: every re-sync adds a row, never updates one.
-- platform_specific keeps whatever the API gave that has no typed column.
SELECT s.id, a.platform::text AS platform, a.handle, s.captured_at,
       s.followers, s.total_content, s.total_views, s.sample_size,
       s.sample_window_start, s.sample_window_end,
       s.average_views, s.median_views, s.average_likes, s.average_comments,
       s.engagement_rate, s.posts_last_30_days,
       s.data_provenance::text AS provenance,
       jsonb_pretty(s.platform_specific) AS platform_specific
FROM social_metric_snapshots s
JOIN social_accounts a ON a.id = s.social_account_id
JOIN creator_profiles cp ON cp.id = a.profile_id AND a.profile_kind::text = 'CREATOR'
JOIN users u ON u.id = cp.user_id
WHERE u.email = 'creator@test.com'
ORDER BY a.platform, s.captured_at DESC;
-- Expect: >= 1 snapshot per account. NULL in a typed column means the platform did not
-- share that number (e.g. Instagram total_views).


-- creator_content_items: the individual posts / videos read from the platform. Adapter-written,
-- upserted by (creator_id, external_content_id). Typed counts (view/like/comment/share) are
-- what the matcher and content analysis use; metrics_json keeps the raw per-post stats.
SELECT ci.id, a.platform::text AS platform, ci.external_content_id, ci.media_type::text AS media_type,
       left(ci.caption, 80) AS caption, ci.published_at,
       ci.view_count, ci.like_count, ci.comment_count, ci.share_count,
       ci.organic_or_sponsored, ci.brand_entity, ci.detection_confidence,
       ci.data_provenance::text AS provenance,
       ci.transcript IS NOT NULL AS has_transcript
FROM creator_content_items ci
JOIN creator_profiles cp ON cp.id = ci.creator_id
JOIN users u ON u.id = cp.user_id
LEFT JOIN social_accounts a ON a.id = ci.social_account_id
WHERE u.email = 'creator@test.com'
ORDER BY ci.published_at DESC
LIMIT 50;

-- Count per platform, and compare with social_connections.posts_read.
SELECT a.platform::text AS platform, count(*) AS items,
       min(ci.published_at) AS oldest, max(ci.published_at) AS newest,
       count(ci.view_count) AS with_views, count(ci.like_count) AS with_likes
FROM creator_content_items ci
JOIN creator_profiles cp ON cp.id = ci.creator_id
JOIN users u ON u.id = cp.user_id
LEFT JOIN social_accounts a ON a.id = ci.social_account_id
WHERE u.email = 'creator@test.com'
GROUP BY a.platform;


-- integration_sync_logs: one row per provider call batch (import, token refresh, failure).
-- Adapter-written. This is where to look when a connection ends in FAILED.
SELECT l.id, l.platform::text AS platform, a.handle, l.request_class, l.status,
       l.error_category, left(l.error_detail, 120) AS error_detail,
       l.latency_ms, l.correlation_id, l.created_at
FROM integration_sync_logs l
LEFT JOIN social_accounts a ON a.id = l.social_account_id
LEFT JOIN creator_profiles cp ON cp.id = a.profile_id
LEFT JOIN users u ON u.id = cp.user_id
WHERE u.email = 'creator@test.com' OR l.social_account_id IS NULL
ORDER BY l.created_at DESC
LIMIT 30;


-- =====================================================================================
-- PHASE 2: CREATOR PROFILE SETUP
--          (POST /creators on first save, then PUT /creators/{id} once per step:
--           FIRST_SYNC -> BASICS -> CONTENT -> RATES_AVAILABILITY -> VALUES -> REVIEW)
-- =====================================================================================

-- creator_profiles: the creator's public identity plus the setup bookkeeping. Created by
-- services/creator.py on the first save (409 if no social account is connected yet).
-- Each PUT sends only its own sections; the server recomputes setup_step, completed_steps and
-- completeness_score (services/creator_setup.py, weights CONNECT/PROFILE/RATES/VALUES).
-- content_analysis is a deterministic keyword/hashtag summary of creator_content_items
-- (services/content_analysis.py, no LLM) written right after import; field_sources says
-- whether each field came from the platform (prefilled) or the creator (typed).
SELECT cp.id, cp.user_id, cp.display_name, cp.headline, cp.status, cp.setup_step,
       cp.completed_steps, cp.completeness_score, cp.is_discoverable, cp.published_at,
       cp.bio, cp.location, cp.city, cp.country_code, cp.languages,
       cp.categories, cp.content_topics, cp.content_formats, cp.custom_formats,
       cp.travel_willingness, cp.travel_scope, cp.profile_image_url,
       cp.data_provenance::text AS provenance, cp.profile_version,
       cp.field_sources,
       cp.content_analysis ->> 'status'   AS analysis_status,
       cp.content_analysis ->> 'decision' AS analysis_decision,
       cp.audience_summary,
       cp.created_at, cp.updated_at
FROM creator_profiles cp
JOIN users u ON u.id = cp.user_id
WHERE u.email = 'creator@test.com';

-- Expected progression (re-run after each "Save and continue"):
--   after connect+import : status DRAFT, setup_step FIRST_SYNC or BASICS, completed_steps
--                          ['CONNECT_ACCOUNTS'], content_analysis.status READY
--   after BASICS         : display_name/bio/location/languages filled, field_sources shows
--                          which came from the platform
--   after CONTENT        : categories/content_topics/content_formats filled,
--                          content_analysis.decision set (accepted / edited suggestions)
--   after RATES          : completeness_score climbs (see rate tables below)
--   after VALUES         : completed_steps has 5 entries
--   after REVIEW/publish : status PUBLISHED, published_at set, is_discoverable true,
--                          completeness_score close to 1.0

-- Full content analysis JSON (what the CONTENT step suggests to the creator).
SELECT jsonb_pretty(cp.content_analysis)
FROM creator_profiles cp JOIN users u ON u.id = cp.user_id
WHERE u.email = 'creator@test.com';


-- rate_card_items: one price per (platform, content_type, rate_format/label). Written by the
-- RATES_AVAILABILITY step (services/creator.py _apply_rate_card): the step replaces the active
-- set, so old rows are deactivated (active=false) rather than deleted.
SELECT r.id, r.platform::text AS platform, r.content_type::text AS content_type,
       r.rate_format, r.label, r.rate_amount, r.currency, r.usage_days,
       r.is_negotiable, r.active, r.effective_from, r.effective_to, r.created_at
FROM rate_card_items r
JOIN creator_profiles cp ON cp.id = r.creator_id
JOIN users u ON u.id = cp.user_id
WHERE u.email = 'creator@test.com'
ORDER BY r.active DESC, r.platform, r.content_type;

-- rate_card_bundles: named packages ("Launch pack") priced as one; items is a JSON list of the
-- rate_card_items they combine. Same step, same replace semantics.
SELECT b.id, b.name, b.price_inr, b.active, jsonb_pretty(b.items) AS items, b.created_at
FROM rate_card_bundles b
JOIN creator_profiles cp ON cp.id = b.creator_id
JOIN users u ON u.id = cp.user_id
WHERE u.email = 'creator@test.com';

-- creator_availability: date ranges the creator marked AVAILABLE / UNAVAILABLE. Same step;
-- the step's list replaces the previous ranges.
SELECT av.id, av.start_date, av.end_date, av.status, av.notes
FROM creator_availability av
JOIN creator_profiles cp ON cp.id = av.creator_id
JOIN users u ON u.id = cp.user_id
WHERE u.email = 'creator@test.com'
ORDER BY av.start_date;


-- creator_preferences: the VALUES step. One row per creator (creator_id is the PK), upserted by
-- services/creator.py _apply_preferences. These become hard filters on the creator side of the
-- match (excluded categories / brands, minimum rate, pause).
SELECT p.creator_id, p.accepted_categories, p.excluded_categories, p.excluded_brand_ids,
       p.preferred_models, p.min_rate_inr, p.content_restrictions, p.values_statement,
       p.max_campaigns_month, p.responds_within_hours, p.is_paused, p.updated_at
FROM creator_preferences p
JOIN creator_profiles cp ON cp.id = p.creator_id
JOIN users u ON u.id = cp.user_id
WHERE u.email = 'creator@test.com';


-- One-shot creator summary: what GET /creators/me is assembled from.
SELECT cp.display_name, cp.status, cp.setup_step, cp.completeness_score,
       (SELECT count(*) FROM social_accounts a
         WHERE a.profile_id = cp.id AND a.profile_kind::text = 'CREATOR')      AS accounts,
       (SELECT count(*) FROM creator_content_items ci WHERE ci.creator_id = cp.id) AS content_items,
       (SELECT count(*) FROM rate_card_items r WHERE r.creator_id = cp.id AND r.active) AS active_rates,
       (SELECT count(*) FROM rate_card_bundles b WHERE b.creator_id = cp.id AND b.active) AS bundles,
       (SELECT count(*) FROM creator_availability av WHERE av.creator_id = cp.id) AS availability_ranges,
       EXISTS (SELECT 1 FROM creator_preferences p WHERE p.creator_id = cp.id) AS has_preferences
FROM creator_profiles cp
JOIN users u ON u.id = cp.user_id
WHERE u.email = 'creator@test.com';


-- =====================================================================================
-- PHASE 3: BRAND SETUP
--          (CONNECT_ACCOUNTS -> WHAT_WE_FOUND -> COMPANY -> PRODUCTS -> COMPLETE;
--           POST /brands, PUT /brands/{id}, POST /brands/{id}/social-accounts,
--           POST /brands/{id}/documents, GET /brands/me/setup/found)
-- =====================================================================================

-- social_connections for the brand: same state machine as the creator, but profile_kind=BRAND
-- and brand_id (not creator_id) is filled at import. brand_id stays NULL until the first
-- brand save creates the brand_profiles row.
SELECT c.id, c.platform::text AS platform, c.profile_kind, c.mode, c.stage, c.progress,
       c.handle, c.brand_id, c.social_account_id, c.imported_at, c.error, c.created_at
FROM social_connections c
JOIN users u ON u.id = c.user_id
WHERE u.email = 'brand@test.com'
ORDER BY c.created_at DESC;

-- brand_profiles: the company record. Created by services/brand.py on the first save
-- (POST /brands); _prefill() copies name / website / description / logo from the connected
-- account (field_sources records that), later steps overwrite what the user edits.
-- Required sections for campaigns: COMPANY and PRODUCTS done (brand_setup.REQUIRED_SECTIONS).
-- search_tsv is a generated full-text column for brand search.
SELECT bp.id, bp.user_id, bp.brand_name, bp.industry, bp.website_url, bp.website_verified_at,
       left(bp.description, 120) AS description, bp.logo_uri, bp.city, bp.country_code,
       bp.contact_name, bp.contact_email, bp.gstin, bp.default_payment_terms_days,
       bp.status, bp.setup_step, bp.completed_steps, bp.completeness_score,
       bp.is_discoverable, bp.published_at, bp.field_sources, bp.created_at, bp.updated_at
FROM brand_profiles bp
JOIN users u ON u.id = bp.user_id
WHERE u.email = 'brand@test.com';

-- Expected progression:
--   first save (connect or company) : status DRAFT, setup_step WHAT_WE_FOUND or COMPANY
--   after COMPANY                   : brand_name/industry/website/contact filled
--   after PRODUCTS                  : completeness_score up, products below
--   COMPLETE                        : status PUBLISHED, published_at set


-- social_accounts for the brand: written by the brand adapters (persist_brand_*), either via an
-- OAuth / public connection or "add by handle" (POST /brands/{id}/social-accounts, which stores
-- HANDLE_ONLY rows with no metrics). profile_id = brand_profiles.id, profile_kind = BRAND.
SELECT a.id, a.platform::text AS platform, a.handle, a.external_account_id, a.profile_url,
       a.verified_by_oauth, a.sync_status, a.data_provenance::text AS provenance,
       a.token_ciphertext IS NOT NULL AS has_token, a.last_synced_at, a.created_at,
       (SELECT count(*) FROM social_metric_snapshots s WHERE s.social_account_id = a.id) AS snapshots
FROM social_accounts a
JOIN brand_profiles bp ON bp.id = a.profile_id AND a.profile_kind::text = 'BRAND'
JOIN users u ON u.id = bp.user_id
WHERE u.email = 'brand@test.com'
ORDER BY a.platform;
-- Expect: handle-only rows have snapshots=0 and provenance CREATOR_PROVIDED; connected rows
-- have 1 snapshot (followers / total_content for the "What we found" card). Brands never get
-- creator_content_items.

-- Brand metric snapshot (feeds GET /brands/me/setup/found).
SELECT a.platform::text AS platform, a.handle, s.captured_at, s.followers, s.total_content,
       s.total_views, jsonb_pretty(s.platform_specific) AS platform_specific
FROM social_metric_snapshots s
JOIN social_accounts a ON a.id = s.social_account_id
JOIN brand_profiles bp ON bp.id = a.profile_id AND a.profile_kind::text = 'BRAND'
JOIN users u ON u.id = bp.user_id
WHERE u.email = 'brand@test.com'
ORDER BY s.captured_at DESC;


-- brand_products: what the brand sells; the PRODUCTS step (services/brand.py _apply_products).
-- Products are never deleted, only RETIRED (retired_at), because campaigns reference them.
SELECT p.id, p.name, p.category, p.price_inr, left(p.description, 80) AS description,
       p.status::text AS status, p.retired_at, p.created_at, p.updated_at
FROM brand_products p
JOIN brand_profiles bp ON bp.id = p.brand_id
JOIN users u ON u.id = bp.user_id
WHERE u.email = 'brand@test.com'
ORDER BY p.status, p.name;


-- documents: the creator-guidelines PDF (POST /brands/{id}/documents). The file is stored on
-- disk under uploads/brands/<brand_id>/ and this row records it; ingest_status READY when the
-- PDF has extractable text, FAILED for scans. owner_type/owner_id is polymorphic (BRAND -> brand
-- profile). document_chunks (RAG) are NOT written yet: that needs the embedding pipeline.
SELECT d.id, d.owner_type, d.owner_id, d.document_type, d.filename, d.storage_uri,
       d.mime_type, d.checksum, d.page_count, d.ingest_status, d.uploaded_by, d.created_at,
       (SELECT count(*) FROM document_chunks dc WHERE dc.document_id = d.id) AS chunks
FROM documents d
JOIN brand_profiles bp ON bp.id = d.owner_id AND d.owner_type = 'BRAND'
JOIN users u ON u.id = bp.user_id
WHERE u.email = 'brand@test.com'
ORDER BY d.created_at DESC;
-- Expect: chunks = 0 today. A second upload of the same file is rejected by checksum.


-- One-shot brand summary (what GET /brands/me and /brands/me/dashboard read).
SELECT bp.brand_name, bp.status, bp.setup_step, bp.completeness_score,
       (SELECT count(*) FROM social_accounts a
         WHERE a.profile_id = bp.id AND a.profile_kind::text = 'BRAND')                    AS accounts,
       (SELECT count(*) FROM brand_products p WHERE p.brand_id = bp.id AND p.status::text = 'ACTIVE') AS active_products,
       (SELECT count(*) FROM documents d WHERE d.owner_id = bp.id AND d.owner_type = 'BRAND') AS documents,
       (SELECT count(*) FROM campaigns c WHERE c.brand_profile_id = bp.id)                 AS campaigns
FROM brand_profiles bp
JOIN users u ON u.id = bp.user_id
WHERE u.email = 'brand@test.com';


-- =====================================================================================
-- PHASE 4: CAMPAIGN  (D06 list -> D07 Describe -> D08 Check the brief -> D09 Shortlist)
--          POST /campaigns, PUT /campaigns/{id} per step, GET /competitors
-- =====================================================================================

-- campaigns: the brief and its lifecycle. Created by services/campaign.py (brand must have
-- COMPANY + PRODUCTS done). DESCRIBE saves raw_brief and runs the deterministic brief reader
-- (services/brief_reader.py, parser_version 'brief-rules-0.1', no LLM) -> status PARSED.
-- CHECK_BRIEF is the human confirmation of what was read -> status READY (confirmed_at), and
-- publishing -> PUBLISHED (published_at). is_discoverable opens it to creators.
SELECT c.id, c.title, c.status::text AS status, c.setup_step, c.objective,
       c.product_id, pr.name AS product, c.is_discoverable,
       c.budget_min, c.budget_max, c.budget_amount, c.currency,
       c.starts_on, c.ends_on, c.target_country, c.target_audience,
       c.preferred_platforms, c.creator_categories, c.content_formats,
       left(c.raw_brief, 160) AS raw_brief, left(c.brief, 160) AS brief,
       c.parser_version, c.parsed_at, c.confirmed_at, c.published_at,
       c.created_at, c.updated_at
FROM campaigns c
JOIN brand_profiles bp ON bp.id = c.brand_profile_id
JOIN users u ON u.id = bp.user_id
LEFT JOIN brand_products pr ON pr.id = c.product_id
WHERE u.email = 'brand@test.com'
ORDER BY c.updated_at DESC;

-- Expected progression for one campaign:
--   POST /campaigns            : status DRAFT,  setup_step DESCRIBE, raw_brief NULL
--   DESCRIBE "Read my brief"   : status PARSED, setup_step CHECK_BRIEF, raw_brief set,
--                                parser_version + parsed_at set, requirements row below with
--                                extraction_confidence per field
--   CHECK_BRIEF confirm        : status READY,  setup_step SHORTLIST, confirmed_at set,
--                                requirements.confirmed_by_user_id / confirmed_at set
--   Publish                    : status PUBLISHED, published_at set, is_discoverable true


-- campaign_requirements: the structured targeting the matcher will filter on (one row per
-- campaign, campaign_id is the PK). First filled by the brief reader with
-- extraction_confidence {field: {value, confidence, evidence}}; fields under 0.85 are shown
-- for checking. The CHECK_BRIEF save overwrites it with what the brand confirmed.
SELECT r.campaign_id, r.category, r.preferred_categories, r.target_age_min, r.target_age_max,
       r.geographies, r.languages, r.platforms, r.content_types, r.mandatory_constraints,
       r.min_followers, r.max_rate_inr, r.physical_attendance, r.attendance_city,
       r.exclusivity_days, r.exclusivity_scope,
       r.confirmed_by_user_id, r.confirmed_at,
       jsonb_pretty(r.extraction_confidence) AS extraction_confidence
FROM campaign_requirements r
JOIN campaigns c ON c.id = r.campaign_id
JOIN brand_profiles bp ON bp.id = c.brand_profile_id
JOIN users u ON u.id = bp.user_id
WHERE u.email = 'brand@test.com'
ORDER BY c.updated_at DESC;


-- competitor_registry: a SHARED reference list of brands (seeded, searched by GET /competitors
-- on D08). Not owned by any brand; the brief reader matches brand names and aliases against it.
SELECT id, parent_entity, brand, product_line, aliases, handles
FROM competitor_registry
ORDER BY brand
LIMIT 50;

-- campaign_competitor_policies: per-campaign rules about competitor ties. The brief reader
-- inserts one per competitor it recognises (PAID_ONLY, 180 days, FLAG); D08 lets the brand
-- change association_type (PAID_ONLY / ANY_MENTION), lookback_days and action (FLAG / EXCLUDE).
-- Eligibility will use these against creator_content_items.brand_entity.
SELECT cpp.id, c.title AS campaign, cr.brand AS competitor, cr.parent_entity,
       cpp.association_type, cpp.lookback_days, cpp.action
FROM campaign_competitor_policies cpp
JOIN campaigns c ON c.id = cpp.campaign_id
JOIN competitor_registry cr ON cr.id = cpp.competitor_id
JOIN brand_profiles bp ON bp.id = c.brand_profile_id
JOIN users u ON u.id = bp.user_id
WHERE u.email = 'brand@test.com'
ORDER BY c.updated_at DESC, cr.brand;


-- campaign_discovery_policy: how adventurous the shortlist should be (CONVENTIONAL / ADJACENT /
-- FRESH_TO_VERTICAL / NO_PREFERENCE), novelty weight, fairness re-rank and diversity lambda.
-- Written by the D09 discovery save (PUT /campaigns/{id} with the discovery section); one row
-- per campaign. Read by the (future) matcher and MMR re-ranker.
SELECT dp.campaign_id, c.title, dp.mode::text AS mode, dp.vertical_experience,
       dp.novelty_weight, dp.min_transferable_fit, dp.enable_fairness_rerank, dp.diversity_lambda
FROM campaign_discovery_policy dp
JOIN campaigns c ON c.id = dp.campaign_id
JOIN brand_profiles bp ON bp.id = c.brand_profile_id
JOIN users u ON u.id = bp.user_id
WHERE u.email = 'brand@test.com';


-- Campaign funnel, exactly what D06 shows (repositories/campaign_repo.py Funnel):
-- scored = any match_scores row, matched = PASS creators, invited = brand-initiated proposals,
-- signed = collaborations. All zero today because matching / proposals are not built yet;
-- a PUBLISHED campaign with scored=false shows "discovery running".
SELECT c.title, c.status::text AS status,
       (SELECT count(*) FROM match_scores m WHERE m.campaign_id = c.id) > 0               AS scored,
       (SELECT count(DISTINCT m.creator_id) FROM match_scores m
         WHERE m.campaign_id = c.id AND m.eligibility_status::text = 'PASS')              AS matched,
       (SELECT count(*) FROM proposals p
         WHERE p.campaign_id = c.id AND p.initiated_by::text = 'BRAND'
           AND p.status::text <> 'DRAFT')                                                 AS invited,
       (SELECT count(*) FROM collaborations col WHERE col.campaign_id = c.id)             AS signed,
       (SELECT coalesce(sum(col.agreed_amount), 0) FROM collaborations col
         WHERE col.campaign_id = c.id)                                                    AS committed_spend_inr
FROM campaigns c
JOIN brand_profiles bp ON bp.id = c.brand_profile_id
JOIN users u ON u.id = bp.user_id
WHERE u.email = 'brand@test.com';


-- =====================================================================================
-- PHASE 5: DOWNSTREAM TABLES (schema exists, no writer yet). Run to confirm they stay empty
--          now, and re-use the same queries once each module lands.
-- =====================================================================================

-- eligibility_exclusions : hard-filter failures per (campaign, creator) with rule_code,
--                          e.g. competitor tie, below min followers. Writer: services/eligibility.py (stub).
-- match_scores           : one row per (campaign, creator, direction, versions) with structured,
--                          semantic, brand-side, creator-side, reciprocal and reranked scores.
--                          Writer: discovery service + app/ml/inference (stubs).
-- match_evidence         : the "why" bullets shown under a match, each with provenance.
-- creator_representations: pgvector(384) embedding of the creator's content; one is_current row
--                          per creator. Writer: embeddings pipeline (not built).
-- creator_content_clusters: topic clusters under a representation (label, share, embedding).
-- document_chunks        : RAG chunks + embeddings of the brand guideline PDFs. Writer: knowledge service (stub).
-- proposals / proposal_versions : invitations and counter-offers (brand <-> creator), each
--                          version immutable. Writer: proposals endpoint (placeholder).
-- collaborations / agreements / messages : the signed deal, its drafted agreement (needs both
--                          approvals) and the thread. Writer: collaborations service (stub).
-- collaboration_outcomes : delivered metrics after the deal, training signal for the ranker.
-- pair_labels / model_versions / experiment_runs : ML training labels and artifact registry.
-- ai_execution_logs      : one row per LLM / LangGraph run (cost, latency, prompt version).
--                          Nothing writes it today because all current logic is deterministic.
-- wall_posts / wall_comments / wall_reactions / wall_follows : community wall (later).
SELECT 'eligibility_exclusions' AS tbl, count(*) FROM eligibility_exclusions
UNION ALL SELECT 'match_scores',            count(*) FROM match_scores
UNION ALL SELECT 'match_evidence',          count(*) FROM match_evidence
UNION ALL SELECT 'creator_representations', count(*) FROM creator_representations
UNION ALL SELECT 'creator_content_clusters',count(*) FROM creator_content_clusters
UNION ALL SELECT 'document_chunks',         count(*) FROM document_chunks
UNION ALL SELECT 'proposals',               count(*) FROM proposals
UNION ALL SELECT 'proposal_versions',       count(*) FROM proposal_versions
UNION ALL SELECT 'collaborations',          count(*) FROM collaborations
UNION ALL SELECT 'agreements',              count(*) FROM agreements
UNION ALL SELECT 'messages',                count(*) FROM messages
UNION ALL SELECT 'collaboration_outcomes',  count(*) FROM collaboration_outcomes
UNION ALL SELECT 'pair_labels',             count(*) FROM pair_labels
UNION ALL SELECT 'model_versions',          count(*) FROM model_versions
UNION ALL SELECT 'experiment_runs',         count(*) FROM experiment_runs
UNION ALL SELECT 'ai_execution_logs',       count(*) FROM ai_execution_logs
UNION ALL SELECT 'wall_posts',              count(*) FROM wall_posts
ORDER BY 1;


-- =====================================================================================
-- PHASE 6: WHOLE-DATABASE VIEW AND INTEGRITY CHECKS
-- =====================================================================================

-- Row count of every table in dependency order (quick "what did this test session create").
SELECT 'users' AS tbl, count(*) FROM users
UNION ALL SELECT 'user_roles',               count(*) FROM user_roles
UNION ALL SELECT 'social_connections',       count(*) FROM social_connections
UNION ALL SELECT 'social_accounts',          count(*) FROM social_accounts
UNION ALL SELECT 'social_metric_snapshots',  count(*) FROM social_metric_snapshots
UNION ALL SELECT 'creator_content_items',    count(*) FROM creator_content_items
UNION ALL SELECT 'integration_sync_logs',    count(*) FROM integration_sync_logs
UNION ALL SELECT 'creator_profiles',         count(*) FROM creator_profiles
UNION ALL SELECT 'rate_card_items',          count(*) FROM rate_card_items
UNION ALL SELECT 'rate_card_bundles',        count(*) FROM rate_card_bundles
UNION ALL SELECT 'creator_availability',     count(*) FROM creator_availability
UNION ALL SELECT 'creator_preferences',      count(*) FROM creator_preferences
UNION ALL SELECT 'brand_profiles',           count(*) FROM brand_profiles
UNION ALL SELECT 'brand_products',           count(*) FROM brand_products
UNION ALL SELECT 'documents',                count(*) FROM documents
UNION ALL SELECT 'campaigns',                count(*) FROM campaigns
UNION ALL SELECT 'campaign_requirements',    count(*) FROM campaign_requirements
UNION ALL SELECT 'competitor_registry',      count(*) FROM competitor_registry
UNION ALL SELECT 'campaign_competitor_policies', count(*) FROM campaign_competitor_policies
UNION ALL SELECT 'campaign_discovery_policy',count(*) FROM campaign_discovery_policy;

-- Connections that finished but were never imported (data stuck in payload; should be none
-- after the dialog's final step). Stale AUTHORIZING rows are normal for abandoned sign-ins.
SELECT c.id, u.email, c.platform::text, c.profile_kind, c.stage, c.created_at
FROM social_connections c JOIN users u ON u.id = c.user_id
WHERE c.stage = 'DONE' AND c.social_account_id IS NULL;

-- Imported connections that still hold secrets (must be none: payload and credentials are
-- cleared at import).
SELECT c.id, c.platform::text, c.imported_at
FROM social_connections c
WHERE c.social_account_id IS NOT NULL
  AND (c.payload IS NOT NULL OR c.credentials_ciphertext IS NOT NULL);

-- Orphan social accounts (profile_id has no FK, so check by hand).
SELECT a.id, a.profile_kind::text, a.profile_id, a.platform::text, a.handle
FROM social_accounts a
LEFT JOIN creator_profiles cp ON cp.id = a.profile_id AND a.profile_kind::text = 'CREATOR'
LEFT JOIN brand_profiles  bp ON bp.id = a.profile_id AND a.profile_kind::text = 'BRAND'
WHERE cp.id IS NULL AND bp.id IS NULL;

-- Content items whose account was disconnected (social_account_id SET NULL on delete).
SELECT count(*) AS items_without_account
FROM creator_content_items WHERE social_account_id IS NULL;

-- Accounts with no snapshot (handle-only brand rows are expected here; creators are not).
SELECT a.id, a.profile_kind::text, a.platform::text, a.handle, a.data_provenance::text
FROM social_accounts a
WHERE NOT EXISTS (SELECT 1 FROM social_metric_snapshots s WHERE s.social_account_id = a.id);

-- Campaigns that are READY/PUBLISHED without confirmed requirements (should be none).
SELECT c.id, c.title, c.status::text
FROM campaigns c
LEFT JOIN campaign_requirements r ON r.campaign_id = c.id
WHERE c.status::text IN ('READY', 'PUBLISHED') AND r.confirmed_at IS NULL;

-- Migration head currently applied (should be 0011_brand_presence).
SELECT version_num FROM alembic_version;


-- =====================================================================================
-- CLEAN-UP (local database only). Deletes the two test users and everything under them.
-- Order matters because creator_profiles.user_id and brand_profiles.user_id have no cascade.
-- =====================================================================================
-- BEGIN;
-- DELETE FROM social_accounts a USING creator_profiles cp, users u
--   WHERE a.profile_id = cp.id AND cp.user_id = u.id AND u.email = 'creator@test.com';
-- DELETE FROM social_accounts a USING brand_profiles bp, users u
--   WHERE a.profile_id = bp.id AND bp.user_id = u.id AND u.email = 'brand@test.com';
-- DELETE FROM campaigns c USING brand_profiles bp, users u
--   WHERE c.brand_profile_id = bp.id AND bp.user_id = u.id AND u.email = 'brand@test.com';
-- DELETE FROM documents d USING brand_profiles bp, users u
--   WHERE d.owner_id = bp.id AND bp.user_id = u.id AND u.email = 'brand@test.com';
-- DELETE FROM creator_profiles cp USING users u WHERE cp.user_id = u.id AND u.email = 'creator@test.com';
-- DELETE FROM brand_profiles  bp USING users u WHERE bp.user_id = u.id AND u.email = 'brand@test.com';
-- DELETE FROM users WHERE email IN ('creator@test.com', 'brand@test.com');  -- cascades roles + connections
-- COMMIT;
