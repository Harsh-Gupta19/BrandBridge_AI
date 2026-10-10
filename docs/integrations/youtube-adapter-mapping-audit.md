# YouTube Adapter Mapping Audit

Analysis date: 2026-10-09. No application mapping or database rows were changed for this audit.

Implementation follow-up: see [YouTube Adapter Import](youtube-adapter-import.md)
for the expanded adapter behavior. The findings below describe the pre-change code.

## Scope and Sources

Reviewed all 400 rows in the Columns sheet of
`BrandBridge_Database_Tables_and_Columns_API_Mapping_V4.xlsx`, covering 38 tables.
The workbook's Table/Column cells identify destinations; YT comments describe intended mapping.
API-source columns were also reviewed. Workbook annotations such as "ADD TO JSON" are design
suggestions, not instructions to execute or evidence that those fields currently exist.

Compared with:

- `backend/app/adapters/youtube/social_data_adapter.py`
- `backend/app/models/` and live Supabase public column metadata
- `backend/app/integrations/social_oauth/youtube.py`
- Four saved combined YouTube payloads, including HarshplaysXP and an empty Mayank channel

The live application schema matches the models: 38 tables, 400 columns, revision
`0009_wall`, with no missing or extra application columns. One workbook correction:
`document_chunks.chunk_metadata` is the ORM attribute; the actual DB column is `metadata`.

331 YT cells describe internal/app data. The other 69 cells include API mappings,
derivations, unavailable fields and future AI work; they are not all direct YouTube fields.
The current adapter writes only `social_accounts`, `social_metric_snapshots`,
`creator_content_items`, and `integration_sync_logs`.

## Verified Defects and Gaps

| Issue | Current behavior | Recommended behavior |
| --- | --- | --- |
| Zero-view videos | Excluded from average and median | Keep known zeros; omit missing values only |
| Snapshot capture time | Database now() at import | metadata.collected_at; record import time separately |
| Sample date window | First/last daily Analytics rows | Min/max published timestamps of sampled videos; keep Analytics dates separately |
| 30-day activity | Recomputed relative to import time | Relative to original collection time, with coverage metadata |
| Video format | <=60 seconds means SHORT | Reconcile collector's <=180-second heuristic and preserve uncertainty |
| Caption | Title only | Title plus description, keeping originals |
| Video metrics | Raw statistics only plus a few raw fields | Include normalized analytics/derived values and provenance |
| Creator profile | Never enriched | Propose non-destructive enrichment with creator edits taking precedence |
| Account handle | Submitted input preferred | Verified customUrl preferred; channel IDs are not handles |
| Status | Always SUCCESS | Separate successful DB persistence from partial provider collection |
| OAuth verification | Always true for a file import | Pass trusted callback context; imported JSON alone does not prove verification |
| Refresh annotations | transcript=None and sponsorship=UNKNOWN overwrite on every import | Preserve enriched values when upstream has no new evidence |

For HarshplaysXP (99 sampled videos, 59 zero-view videos):

| Metric | Current adapter | Including known zero views |
| --- | --- | --- |
| Average views | 72.28 | 29.20 |
| Median views | 10.50 | 0.00 |

The 60-second versus 180-second heuristic disagrees for 10 HarshplaysXP videos,
1 Manjusha video and 5 Harsh Trails videos. This confirms internal inconsistency,
not that either heuristic identifies official Shorts reliably.

Duration alone is insufficient: YouTube's classification also depends on aspect
ratio and upload date. See [YouTube Shorts rules](https://support.google.com/youtube/answer/15424877).
The `hasPaidProductPlacement` flag is available in
[video paid-placement details](https://developers.google.com/youtube/v3/docs/videos).
Caption downloads need appropriate authorization and track permissions; see
[caption download requirements](https://developers.google.com/youtube/v3/docs/captions/download).
Neither transcripts nor paid-placement flags are collected in the reviewed payloads.

## Mapping Policy

1. Use the normalized payload as a versioned common input, with documented raw-source
   fallbacks for older payloads. Recompute aggregates when the existing normalized values
   treat missing data as zero; blindly copying normalized metrics is not sufficient.
2. Validate provider, channel IDs and per-video ownership across metadata, authorized
   channel and raw/normalized resources before writing.
3. Keep lifetime public statistics separate from date-window Analytics metrics. Never
   combine metrics with different periods into one engagement formula.
4. Keep unknown as NULL or UNKNOWN. Empty demographics/country reports are unavailable
   evidence, not a zero-percent audience. Record status, reasons and sample coverage.
5. Use collected_at for historical facts and define historical import behavior. Do not
   mark an existing newer account sync as older, nor invent new observations on every replay.
6. Preserve creator edits and derived annotations. Profile enrichment is a suggested merge,
   not a mandate to replace the creator's profile with their latest platform description.
7. Keep tokens out of JSON/logs. Encrypted token storage belongs to the live OAuth callback;
   define encryption key management before implementing it. Saved files cannot recreate tokens.
8. Keep representation, clustering, matching, agreement and outcome writes in their owning
   workflows. Foreign keys, embeddings and human decisions cannot be invented by the adapter.

## Collector Changes Needed

- Caption retrieval and paid-placement collection are optional collector extensions.
- The callback currently uses `collect_youtube_analytics(credentials)`, which has no sampled
  video IDs and falls back to top-video reporting. Pass collected IDs to
  `collect_youtube_analytics_for_videos()` when joining exact per-video metrics.
- Capture per-request status, safe error information, latency and correlation IDs upstream.
  Existing report summaries permit report-level logs, not exact HTTP-call logs.
- Supply live credentials.expiry to account token metadata; old JSON only includes scopes
  and has_refresh_token. Do not estimate expiry from the time of a later import.
- Track pagination/completeness so sample statistics are not described as full-channel activity.

## Implementation Order

1. Correct zeros, timestamps, sample windows, numeric handling and replay-safe updates.
2. Add normalized/raw fallback mapping, video analytics, topics, demographics and lineage.
3. Add non-destructive creator-profile enrichment with explicit merge/version policy.
4. Add truthful sync diagnostics and trusted OAuth credential metadata handling.
5. Extend collector coverage for paid placement/captions only when needed; keep AI and
   collaboration-dependent mappings in their separate workflows.

Most mapping fixes fit existing JSONB and nullable columns. A schema change may be needed
for durable field-level profile provenance, official content-type confidence, idempotency
keys, or cluster membership. These should be explicit design decisions, not hidden changes.

Suggested regression cases: zero and missing counts; empty channel; timezone-aware old
payload; unsorted publication dates; future timestamps; partial Analytics failures;
profile edited by creator; existing transcript; conflicting channel IDs; missing token
metadata; repeated/concurrent imports; per-video joins with mismatched date windows.

## Complete Column Inventory

Every workbook column appears below. "Internal" means generated by the owning workflow,
not that the importer should create that workflow's rows. IDs and foreign keys in the four
adapter-owned tables are populated by the adapter/defaults. Other fields are left to their
application workflow. Current state reflects code inspection, not populated-value counts.

### agreements

10 columns. 1 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `collaboration_id` | Internal – Copied from collaborations.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `version` | Internal – Backend increments when the agreement is regenerated (default 1); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `draft_text` | Internal – Drafted by AI from the accepted proposal; both sides can edit; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `evidence_refs` | { source: metadata.provider, id: normalized.videos[].id, field: "statistics.viewCount", value: normalized.videos[].statistics.viewCount, captured_at: metadata.collected_at } | Agreement workflow only: reference actual agreed deliverable/evidence. Do not create agreements during social import. |
| `generated_by` | Internal – Set by the backend (AI_DRAFT or MANUAL); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `status` | Internal – Workflow state set as each side approves (default DRAFT); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `brand_approved_at` | Internal – Set by the backend when the brand clicks ‘Approve’; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `creator_approved_at` | Internal – Set by the backend when the creator clicks ‘Approve’ (blank until then); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### ai_execution_logs

17 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `workflow_type` | Internal – Set by the backend: which AI feature ran; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `subject_type` | Internal – Set by the backend: kind of record the AI worked on; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `subject_id` | Internal – Set by the backend: id of that record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `actor_user_id` | Internal – Copied from users.id (foreign key) – the logged-in user who triggered the AI call; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `provider` | Internal – Backend config: AI provider used; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `model` | Internal – Backend config: model name used for the call; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `prompt_version` | Internal – Backend config: version of the prompt template; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `state_version` | Internal – Backend: version of the workflow state machine; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `latency_ms` | Internal – Measured by the backend around the AI call; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `estimated_cost` | Internal – Calculated by the backend from token counts × price list; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `input_tokens` | Internal – Returned in the AI provider’s response (usage); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `output_tokens` | Internal – Returned in the AI provider’s response (usage); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `status` | Internal – Set by the backend (SUCCESS / FAILED / TIMEOUT); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `error_category` | Internal – Set by the backend when a call fails (blank on success); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `correlation_id` | Internal – Generated by the backend per request to trace logs end-to-end; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### brand_products

7 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `brand_id` | Internal – Copied from brand_profiles.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `name` | Internal – Typed by the brand user under ‘Products’ in Brand setup; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `description` | Internal – Typed by the brand user under ‘Products’; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `category` | Internal – Picked from the category list under ‘Products’; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `updated_at` | Internal – Set automatically by the ORM every time the row is changed; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### brand_profiles

8 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `user_id` | Internal – Copied from users.id (foreign key) – the logged-in user who owns this record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `brand_name` | Internal – Typed by the brand user in Brand setup; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `industry` | Internal – Picked from a dropdown in Brand setup; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `website_url` | Internal – Typed by the brand user in Brand setup; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `description` | Internal – Typed by the brand user in Brand setup (‘About your brand’); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `updated_at` | Internal – Set automatically by the ORM every time the row is changed; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### campaign_competitor_policies

6 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `campaign_id` | Internal – Copied from campaigns.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `competitor_id` | Internal – Copied from competitor_registry.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `association_type` | Internal – Brand picks what counts as ‘worked with a competitor’ (default PAID_ONLY); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `lookback_days` | Internal – Brand picks how far back to check (default 180 days); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `action` | Internal – Brand picks what to do with such creators (default EXCLUDE); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### campaign_discovery_policy

7 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `campaign_id` | Internal – Copied from campaigns.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `mode` | Internal – Brand picks in ‘Who should we find?’ (Conventional / Adjacent / Fresh); default NO_PREFERENCE; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `vertical_experience` | Internal – Brand picks whether prior food-brand work is Required / Preferred / Not needed; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `novelty_weight` | Internal – Backend sets from the chosen mode (system default 0.000); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `min_transferable_fit` | Internal – Backend setting per mode (default 0.620); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `enable_fairness_rerank` | Internal – Admin / brand toggle in advanced settings (default FALSE); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `diversity_lambda` | Internal – Backend setting for re-ranking diversity (default 0.300); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### campaign_requirements

17 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `campaign_id` | Internal – Copied from campaigns.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `category` | Internal – AI brief parser extracts; brand confirms on the review step; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `target_age_min` | Internal – AI brief parser extracts; brand confirms; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `target_age_max` | Internal – AI brief parser extracts; brand confirms; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `geographies` | Internal – AI brief parser extracts; brand confirms; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `languages` | Internal – AI brief parser extracts; brand confirms; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `platforms` | Internal – AI brief parser extracts; brand confirms; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `content_types` | Internal – AI brief parser extracts; brand confirms; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `preferred_categories` | Internal – AI brief parser extracts; brand confirms; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `mandatory_constraints` | Internal – AI brief parser extracts hard rules; brand confirms; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `min_followers` | Internal – AI brief parser extracts; brand confirms; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `max_rate_inr` | Internal – AI brief parser extracts; brand confirms; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `physical_attendance` | Internal – AI brief parser extracts; brand confirms (default FALSE); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `attendance_city` | Internal – AI brief parser extracts; brand confirms; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `extraction_confidence` | Internal – Written by the AI brief parser (confidence per extracted field); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `confirmed_by_user_id` | Internal – Backend stores the logged-in brand user who clicked ‘Confirm’; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `confirmed_at` | Internal – Set by the backend when the brand confirms the requirements; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### campaigns

24 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `brand_profile_id` | Internal – Copied from brand_profiles.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `title` | Internal – Typed by the brand in the Create campaign form (AI may suggest from the brief); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `brief` | Internal – Cleaned brief text produced by the AI brief parser from raw_brief, confirmed by the brand; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `budget_amount` | Internal – Typed by the brand in the Create campaign form; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `target_country` | Internal – Picked by the brand (pre-filled by the AI parser); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `target_audience` | Internal – AI brief parser extracts it; brand confirms/edits on the review step; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `preferred_platforms` | Internal – Brand ticks platforms in the campaign form (AI pre-fills); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `creator_categories` | Internal – Brand picks categories (AI pre-fills from the brief); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `content_formats` | Internal – Brand picks formats (AI pre-fills from the brief); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `raw_brief` | Internal – Pasted or uploaded by the brand exactly as written (text or PDF text); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `objective` | Internal – Picked by the brand (Awareness / Consideration / Sales), AI suggests; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `status` | Internal – Workflow state set by the backend as the brand moves through Draft → Publish; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `budget_min` | Internal – Extracted by the AI brief parser, confirmed by the brand; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `budget_max` | Internal – Extracted by the AI brief parser, confirmed by the brand; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `currency` | Internal – Default 'INR'; brand can change in the campaign form; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `starts_on` | Internal – Picked by the brand on the date picker; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `ends_on` | Internal – Picked by the brand on the date picker; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `parser_version` | Internal – Set by the backend: version of the AI brief parser that ran; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `parsed_at` | Internal – Set by the backend when the AI parser finishes; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `confirmed_at` | Internal – Set by the backend when the brand clicks ‘Confirm details’; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `published_at` | Internal – Set by the backend when the brand clicks ‘Publish campaign’; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `updated_at` | Internal – Set automatically by the ORM every time the row is changed; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### collaboration_outcomes

8 columns. 1 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `proposal_id` | Internal – Copied from proposals.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `accepted` | Internal – Set by the backend from the proposal result; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `completed` | Internal – Set when the brand marks the collaboration Completed; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `brand_rating` | Internal – Brand gives 1–5 stars in the post-campaign feedback form; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `creator_rating` | Internal – Creator gives 1–5 stars in the post-campaign feedback form; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `outcome_metrics` | normalized.videos[] where id = deliverable video → statistics + analytics | Outcome workflow only: requires deliverable-video and collaboration linkage. Do not create outcomes for every imported video. |
| `recorded_at` | Internal – Database default now() when the outcome is saved; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### collaborations

11 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `accepted_proposal_id` | Internal – Copied from proposals.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `campaign_id` | Internal – Copied from campaigns.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `creator_id` | Internal – Copied from creator_profiles.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `brand_id` | Internal – Copied from brand_profiles.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `status` | Internal – Workflow state set by the backend as work moves forward (default ACTIVE); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `agreed_amount` | Internal – Copied from the accepted proposal version; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `currency` | Internal – Copied from the accepted proposal (default INR); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `starts_on` | Internal – Copied from the accepted proposal / agreed dates; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `ends_on` | Internal – Copied from the accepted proposal / agreed dates; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### competitor_registry

6 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `parent_entity` | Internal – Maintained by Admin / brand in the competitor list (manual entry or CSV import); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `brand` | Internal – Maintained by Admin / brand in the competitor list; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `product_line` | Internal – Maintained by Admin / brand in the competitor list; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `aliases` | Internal – Typed by Admin so AI detection can match spelling variants; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `handles` | Internal – Typed by Admin (known social handles of the competitor); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### creator_availability

6 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `creator_id` | Internal – Copied from creator_profiles.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `start_date` | Internal – Creator picks on the availability calendar; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `end_date` | Internal – Creator picks on the availability calendar; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `status` | Internal – Creator picks (Available / Busy / Away); default AVAILABLE; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `notes` | Internal – Optional note typed by the creator; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### creator_content_clusters

6 columns. 3 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `representation_id` | Internal – Copied from creator_representations.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `label` | Not in API – AI names clusters of normalized.videos[].title/description | Separate clustering/enrichment workflow; no direct API label. |
| `share` | Derived: videos in cluster ÷ normalized.derived_creator_metrics.video_count_collected | Separate workflow: cluster membership count / explicitly defined sampled-video count. |
| `embedding` | Internal – Computed by the embedding model as the centre of the cluster’s items; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `item_count` | Derived: count of normalized.videos[] in the cluster | Separate workflow: count actual persisted cluster membership; schema currently has no membership table. |

### creator_content_items

14 columns. 11 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – generated by backend (uuid4); not in JSON | Mapped: adapter supplies identity/linkage or model/database default generates it. |
| `creator_id` | Internal – social_accounts.creator_id of the matched account | Mapped: adapter supplies identity/linkage or model/database default generates it. |
| `social_account_id` | Internal – social_accounts.id, looked up by metadata.channel_id | Mapped: adapter supplies identity/linkage or model/database default generates it. |
| `external_content_id` | normalized.videos[].id | Mapped from raw video id; use normalized id with raw fallback and validate channel ownership. |
| `media_type` | Derived: ( Backed by Content Type Enum) normalized.videos[].derived.short_form_heuristic (true → SHORT, false → VIDEO); also normalized.videos[].duration_seconds | Partial: current <=60-second rule conflicts with collector <=180-second heuristic. Duration alone does not prove official Shorts classification. |
| `caption` | normalized.videos[].title + normalized.videos[].description | Partial: only title is mapped; include description as requested, preserving separate originals in metrics_json. |
| `transcript` | normalized.videos[].transcript from captions.list + captions.download; fallback to youtube_transcripts.videos[] by video_id | Maps nonempty downloaded text from successful results; preserves existing text on missing, empty or failed downloads. Existing collector samples the top 10 videos by views. Requires youtube.force-ssl and owner permissions. caption_available is availability only, never transcript text; status, language and track kind are retained in metrics_json. |
| `published_at` | normalized.videos[].published_at | Mapped from raw snippet timestamp; normalized timestamp plus raw fallback is compatible. |
| `organic_or_sponsored` | normalized.videos[].has_paid_product_placement from videos.list part=paidProductPlacementDetails → hasPaidProductPlacement; raw field also supported | TRUE maps to SPONSORED. FALSE, absent or invalid flags preserve existing annotations; unclassified content remains UNKNOWN because no declaration does not prove organic content. The boolean flag and classification basis are retained in metrics_json. |
| `brand_entity` | Not in API – AI extracts from normalized.videos[].description + hashtags[] | Separate extraction workflow; preserve existing annotations during refresh. |
| `detection_evidence` | Not in API – AI-written note quoting normalized.videos[].description | Separate extraction workflow; evidence must cite actual source text/flags. |
| `detection_confidence` | Not in API – AI-derived score | Separate extraction workflow; do not fabricate scores. |
| `metrics_json` | normalized.videos[].statistics + normalized.videos[].analytics + normalized.videos[].derived | Partial: raw statistics/details exist, but normalized per-video analytics, derived metrics, tags, language and provenance are omitted. Merge updates without erasing annotations. |
| `data_provenance` | normalized.provenance.video_metadata | Partial: hardcoded AUTHORIZED_API; distinguish observed API data from derived labels. |

### creator_preferences

11 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `creator_id` | Internal – Copied from creator_profiles.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `accepted_categories` | Internal – Creator picks in the ‘Values’ step of setup; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `excluded_categories` | Internal – Creator picks ‘Never work with’ categories in the Values step; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `excluded_brand_ids` | Internal – Creator blocks specific brands in Settings; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `preferred_models` | Internal – Creator picks deal types in the Rates step; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `min_rate_inr` | Internal – Typed by the creator in the Rates step; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `values_statement` | Internal – Typed by the creator in the Values step; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `content_restrictions` | Internal – Creator picks restrictions in the Values step; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `max_campaigns_month` | Internal – Typed by the creator in the Rates step; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `responds_within_hours` | Internal – Picked by the creator in the Rates step; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `updated_at` | Internal – Set automatically by the ORM every time the row is changed; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### creator_profiles

21 columns. 13 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `user_id` | Internal – Copied from users.id (foreign key) – the logged-in user who owns this record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `display_name` | authorized_channel.title | Missing: propose channel title as an initial value; preserve creator edits and cross-platform identity. |
| `bio` | authorized_channel.description | Missing: initial description enrichment; do not overwrite creator-provided bio on every sync. |
| `location` | authorized_channel.country (country only) | Missing: channel country is only coarse location; do not manufacture city or full address. |
| `categories` | authorized_channel.topic_details.topicCategories[] (map Wikipedia URLs → app categories) | Missing: deterministic topic-URL to app-taxonomy mapping; retain unmapped source topics. |
| `audience_summary` | normalized.demographics.rows[] (ageGroup, gender, viewerPercentage) + normalized.country_analytics.rows[] | Stored separately under audience_summary.youtube.demographics and country_analytics with report dates, availability and measurement basis. Empty successful reports retain rows=[] and availability=empty_report; no zero percentages or assumed suppression reason. Country views are not follower residence or follower counts. Other-platform and manual metadata are preserved. |
| `country_code` | authorized_channel.country | Missing: channel country maps here; audience top country must not overwrite creator country. |
| `city` | N/A – not in YouTube API (creator enters it) | Not available: creator-provided only. |
| `languages` | normalized.videos[].default_language + normalized.videos[].default_audio_language (+ authorized_channel.default_language, null here) | Missing: deduplicate channel/video declared language codes; no unsupported language inference. |
| `content_topics` | normalized.derived_creator_metrics.top_hashtags[].hashtag + top_tags[].tag | Missing: normalized hashtags/tags can supply candidate topics; keep source evidence. |
| `content_formats` | Derived: normalized.derived_creator_metrics.short_form_heuristic_ratio / long_form_heuristic_ratio → [SHORT, VIDEO] | Missing: derive observed formats; identify duration heuristics as uncertain rather than verified Shorts. |
| `travel_willingness` | Internal – Creator ticks ‘Happy to travel for shoots’ in Profile step (default FALSE); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `profile_image_url` | youtube_data_api_v3.channel.snippet.thumbnails.high.url | Missing: use channel high thumbnail with medium/default fallbacks; preserve chosen profile image. |
| `headline` | Not in API – AI writes it from authorized_channel.description | Not an API field: creator or separate enrichment workflow. |
| `is_discoverable` | Internal – Creator toggle ‘Show me to brands’ (default TRUE); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `completeness_score` | Internal – Calculated by the backend from how many profile sections are filled; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `data_provenance` | normalized.provenance.channel_metadata | Missing: preserve CREATOR_PROVIDED for mixed profiles; current schema has row-level provenance only. Record field sources in a defined metadata structure or propose schema extension separately. |
| `profile_version` | Internal – Backend increments by 1 every time the creator saves profile changes; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `updated_at` | Internal – Set automatically by the ORM every time the row is changed; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### creator_representations

11 columns. 3 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `creator_id` | Internal – Copied from creator_profiles.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `representation_version` | Internal – Set by the AI profile-builder job (version of the build recipe); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `encoder_name` | Internal – Set by the AI job: name of the text-embedding model used; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `source_text` | Derived: authorized_channel.description + normalized.videos[].title + description | Prepare from description and titles/descriptions in a representation service; adapter should not insert an incomplete representation. |
| `overall_embedding` | Internal – Computed by the embedding model from source_text (384 numbers); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `topic_metadata` | normalized.derived_creator_metrics.top_topic_categories[] + top_hashtags[] | Separate representation workflow: mapped topics, tags and source evidence. |
| `style_metadata` | normalized.derived_creator_metrics.average_duration_seconds, short_form_heuristic_ratio, upload_frequency_per_30_days | Separate representation workflow: duration/cadence and analytics, preserving date ranges. |
| `value_metadata` | Internal – AI job summarises the creator’s Values-step answers; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `is_current` | Internal – Backend sets TRUE on the newest version, FALSE on older ones; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### document_chunks

8 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `document_id` | Internal – Copied from documents.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `chunk_index` | Internal – Set by the ingest job (order of the chunk in the file); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `chunk_text` | Internal – Text cut from the document by the ingest job; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `page_number` | Internal – Page the text came from, found by the ingest job; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `embedding` | Internal – Computed by the embedding model from chunk_text (384 numbers); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `token_count` | Internal – Counted by the ingest job; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `chunk_metadata` | Internal – Written by the ingest job (heading, section); not from YouTube/Instagram JSON | Schema naming correction: ORM attribute chunk_metadata maps to DB column metadata; no YouTube mapping. |

### documents

12 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `owner_type` | Internal – Set by the backend from where the file was uploaded (BRAND / CREATOR / CAMPAIGN); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `owner_id` | Internal – Set by the backend: id of the owning brand / creator / campaign; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `document_type` | Internal – Picked by the uploader (Brief, Brand guidelines, Media kit…); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `filename` | Internal – Original file name from the user’s upload; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `storage_uri` | Internal – Set by the backend after saving the file to object storage; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `mime_type` | Internal – Detected by the backend from the uploaded file; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `checksum` | Internal – SHA-256 calculated by the backend on upload; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `page_count` | Internal – Counted by the document ingest job; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `ingest_status` | Internal – Set by the ingest job (PENDING → PROCESSING → READY / FAILED); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `uploaded_by` | Internal – Copied from users.id (foreign key) – the logged-in user who uploaded the file; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### eligibility_exclusions

8 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `campaign_id` | Internal – Copied from campaigns.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `creator_id` | Internal – Copied from creator_profiles.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `rule_code` | Internal – Set by the eligibility rule engine (which rule removed the creator); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `rule_version` | Internal – Set by the rule engine; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `detail` | Internal – Plain-language reason written by the rule engine; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `confidence` | Internal – Copied from AI detection_confidence of the evidence item; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### experiment_runs

10 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `run_name` | Internal – Typed by the data scientist when launching an offline experiment; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `variant` | Internal – Set in the experiment config; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `dataset_version` | Internal – Set in the experiment config (labelled pairs snapshot); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `feature_version` | Internal – Set in the experiment config; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `model_version` | Internal – Set in the experiment config; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `split_strategy` | Internal – Set in the experiment config; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `metrics` | Internal – Written by the evaluation script; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `notes` | Internal – Typed by the data scientist; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### integration_sync_logs

10 columns. 6 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Mapped: adapter supplies identity/linkage or model/database default generates it. |
| `social_account_id` | Internal – social_accounts.id, looked up by metadata.channel_id | Mapped: adapter supplies identity/linkage or model/database default generates it. |
| `platform` | metadata.provider | Mapped: YOUTUBE. |
| `request_class` | One log row per call: youtube_data_api_v3.(channel, playlist_items, videos, playlists) and youtube_analytics_api.reports.(channel_summary, daily, per_video, country, demographics) | Partial: one YOUTUBE_OAUTH_IMPORT row is not per-call logging. Retain import log and add collector report/block logs; exact HTTP-call logging needs collector instrumentation. |
| `status` | youtube_data_api_v3.status; youtube_analytics_api.reports.<report>.status | Partial: unconditional SUCCESS hides optional failures. Preserve SUCCESS/PARTIAL/ERROR per operation. |
| `error_category` | Derived: reason inside youtube_data_api_v3.channel._brandbridge_restricted_fields.error (e.g. ERROR_MISSING_SCOPE); youtube_analytics_api.reports.<report>.error | Missing: classify reported errors deterministically; empty rows alone are not failures. |
| `error_detail` | youtube_data_api_v3.channel._brandbridge_restricted_fields.error (full text); youtube_analytics_api.reports.<report>.error | Missing: preserve sanitized provider diagnostics; strip tokens, keys and sensitive request URLs. |
| `latency_ms` | Named Data API timings such as youtube_data_api_v3.videos_latency_ms (fallback: video_collection.latency_ms), plus Analytics report latency_ms | Maps measured channel, playlist_items, videos, comments and playlists block durations to separate YT_DATA_* sync logs; Analytics timings remain attached to their report logs. Block durations may span several calls/pages and are not single-request latency. Integer DB milliseconds use half-up rounding. Missing/invalid timing remains NULL; skipped comment collection has NULL latency. collection_timestamp and DB import duration are never used as latency. |
| `correlation_id` | Internal – Generated by the backend per sync run to trace logs; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Mapped: adapter supplies identity/linkage or model/database default generates it. |

### match_evidence

8 columns. 4 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `match_score_id` | Internal – Copied from match_scores.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `kind` | Internal – Set by the matching engine (type of evidence shown to users); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `label` | Internal – Plain-language label written by the matching engine for the UI; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `value_text` | Copied from the chosen metric, e.g. normalized.derived_creator_metrics.median_views | Matching workflow only: needs actual match_score context; reuse persisted evidence. |
| `value_numeric` | e.g. normalized.derived_creator_metrics.median_views / authorized_channel.statistics.subscriberCount | Matching workflow only: needs feature definition and provenance; no independent import row. |
| `provenance` | normalized.provenance.<block of that metric> | Matching workflow only: copy relevant API/derived source lineage. |
| `captured_at` | metadata.collected_at | Matching workflow only: copy original evidence timestamp, not ranking time. |

### match_scores

18 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `campaign_id` | Internal – Copied from campaigns.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `creator_id` | Internal – Copied from creator_profiles.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `direction` | Internal – Set by the matching engine (who the score is for); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `eligibility_status` | Internal – Set by the eligibility rule engine before scoring; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `structured_score` | Internal – Calculated by the matching engine from hard filters (location, followers, rate); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `semantic_score` | Internal – Calculated by the matching engine (content-to-brief similarity); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `brand_side_score` | Internal – Calculated: how well the creator fits the brand’s needs; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `creator_side_score` | Internal – Calculated: how well the campaign fits the creator’s preferences; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `reciprocal_score` | Internal – Calculated: combination of brand-side and creator-side scores; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `reranked_score` | Internal – Calculated after the fairness / diversity re-rank; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `final_rank` | Internal – Position assigned after re-ranking; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `feature_version` | Internal – Set by the matching engine (feature recipe version); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `model_version` | Internal – Copied from the active row in model_versions; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `representation_version` | Internal – Copied from the creator’s current representation; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `scoring_profile` | Internal – Chosen from the campaign’s discovery mode; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `components` | Internal – Written by the matching engine: score breakdown shown as ‘Why this match’; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `computed_at` | Internal – Database default now() when the score is saved; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### messages

6 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `collaboration_id` | Internal – Copied from collaborations.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `proposal_id` | Internal – Copied from proposals.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `sender_user_id` | Internal – Copied from users.id (foreign key) – the logged-in user who sent the message; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `body` | Internal – Typed by the user in the collaboration chat; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### model_versions

9 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `model_version` | Internal – Set by the training pipeline; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `algorithm` | Internal – Set by the training pipeline; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `feature_version` | Internal – Set by the training pipeline; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `trained_at` | Internal – Set by the training pipeline when training ends; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `train_rows` | Internal – Counted by the training pipeline; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `metrics` | Internal – Written by the training pipeline (validation scores); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `artifact_path` | Internal – Set by the training pipeline after saving the model file; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `is_active` | Internal – Admin flips to TRUE to put a model live (default FALSE); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### pair_labels

11 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `campaign_id` | Internal – Copied from campaigns.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `creator_id` | Internal – Copied from creator_profiles.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `rater_id` | Internal – ID of the human rater (or ‘synthetic-gen’) who labelled the pair; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `brand_rating` | Internal – Rater scores brand-side fit 1–5 using the rubric; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `creator_rating` | Internal – Rater scores creator-side fit 1–5 using the rubric; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `mutually_relevant` | Internal – Rater decides, or derived as both ratings ≥ 4; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `rationale` | Internal – Typed by the rater; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `label_source` | Internal – Set by the labelling tool (HUMAN / SYNTHETIC / OUTCOME); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `rubric_version` | Internal – Set by the labelling tool; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### proposal_versions

10 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `proposal_id` | Internal – Copied from proposals.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `version_no` | Internal – Backend numbers each offer/counter-offer 1, 2, 3…; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `amount` | Internal – Typed by whoever makes the (counter) offer; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `currency` | Internal – Default 'INR'; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `deliverables` | Internal – Picked in the counter-offer form; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `message` | Internal – Typed by whoever makes the counter-offer; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_by_user_id` | Internal – Copied from users.id (foreign key) – the logged-in user who made this offer; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_by_role` | Internal – Set by the backend from the sender’s role; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### proposals

17 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `campaign_id` | Internal – Copied from campaigns.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `creator_profile_id` | Internal – Copied from creator_profiles.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `status` | Internal – Workflow state set by the backend as users act (default DRAFT); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `message` | Internal – Typed by the sender (AI can draft it; user edits before sending); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `commercial_offer` | Internal – Typed by the sender in the proposal form; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `initiated_by` | Internal – Set by the backend from the sender’s role (default CREATOR); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `match_score_id` | Internal – Copied from match_scores.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `deliverables` | Internal – Picked by the sender in the proposal form; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `currency` | Internal – Default 'INR'; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `collaboration_model` | Internal – Picked by the sender (Paid / Barter / Affiliate); default PAID; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `available_from` | Internal – Picked by the creator when applying (or taken from availability); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `current_version` | Internal – Backend increments when a counter-offer creates a new version; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `ai_assisted` | Internal – Backend sets TRUE if the user used ‘Draft with AI’; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `responded_at` | Internal – Set by the backend when the other side accepts / rejects / counters; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `updated_at` | Internal – Set automatically by the ORM every time the row is changed; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### rate_card_items

11 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `creator_id` | Internal – Copied from creator_profiles.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `platform` | Internal – Creator picks platform for each rate in the Rates step; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `content_type` | Internal – Creator picks format for each rate in the Rates step; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `rate_amount` | Internal – Typed by the creator in the Rates step; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `currency` | Internal – Default 'INR'; creator can change; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `is_negotiable` | Internal – Creator toggle ‘Open to negotiation’ (default TRUE); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `active` | Internal – Backend default TRUE; set FALSE when the creator replaces the rate; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `effective_from` | Internal – Database default CURRENT_DATE when the rate is saved; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `effective_to` | Internal – Set by the backend when a newer rate replaces this one (blank = current); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### social_accounts

15 columns. 12 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – generated by backend (uuid4) when the row is created; not in JSON | Mapped: adapter supplies identity/linkage or model/database default generates it. |
| `creator_id` | Internal – creator_profiles.id of the logged-in creator (carried in OAuth state); not in JSON | Mapped: adapter supplies identity/linkage or model/database default generates it. |
| `platform` | metadata.provider ("youtube" → YOUTUBE) | Mapped: connector sets YOUTUBE; reject mismatched payload provider. |
| `external_account_id` | metadata.channel_id | Mapped: metadata/authorized channel ID; reconcile all identity sources before writing. |
| `handle` | metadata.handle | Partial: metadata wins even if it is a channel ID or search text. Prefer verified channel customUrl; normalize only actual handles. |
| `profile_url` | Derived: "https://www.youtube.com/" + authorized_channel.custom_url | Partial: constructed from submitted handle, which may be a channel ID and generate an invalid @URL. Prefer verified customUrl, otherwise /channel/{id}. |
| `account_type` | N/A – YouTube has no account type (store NULL) | Workbook mismatch: adapter writes CHANNEL; workbook requests NULL. Choose and document one convention; both fit the nullable string schema. |
| `verified_by_oauth` | normalized.authentication.login_type = "google_oauth" and metadata.channel_id is present, or trusted callback context | Maps the requested saved OAuth provenance after channel identity checks. Saved JSON imports must be trusted: this flag does not prove a currently valid grant or authorize the importing user. Existing TRUE is preserved. |
| `token_ciphertext` | authorization.access_token + authorization.refresh_token, already AES-GCM encrypted by the collector | Stores a UTF-8 binary JSON bundle of the individually encrypted token values. Plaintext is rejected; absent tokens preserve existing ciphertext. Never included in audience/content JSON or logs. Keep SOCIAL_TOKEN_ENCRYPTION_KEY consistent to decrypt later. |
| `granted_scopes` | authorization.scopes[] | Mapped from authorization.scopes; use actual granted scopes from live credentials, with source validation. |
| `token_expires_at` | authorization.token_received_at + authorization.expires_in | New JSON pairs the original token-response lifetime with receipt time and stores remaining_expires_in separately. Adapter honors live callback expiry first, then saved absolute expiry for legacy files, then original_expires_in/expires_in plus receipt time. Missing lifetime remains unavailable; no expiry based on import time. |
| `last_synced_at` | metadata.collected_at | Partial: import time is used. For saved payloads use validated metadata.collected_at; prevent historical imports from moving latest sync backward. |
| `sync_status` | youtube_data_api_v3.status + youtube_analytics_api.status | Both successful and no failed subreports → OK; failed optional reports → PARTIAL; failed required Data API collection → ERROR; missing outcomes → UNKNOWN. Integration sync logs retain SUCCESS/PARTIAL/ERROR statuses. |
| `data_provenance` | normalized.provenance.channel_metadata | Partial: hardcoded AUTHORIZED_API; derive/validate source and authentication context. |
| `created_at` | Internal – set automatically by the database (now()); not in JSON | Mapped: adapter supplies identity/linkage or model/database default generates it. |

### social_metric_snapshots

17 columns. 15 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – generated by backend (uuid4); not in JSON | Mapped: adapter supplies identity/linkage or model/database default generates it. |
| `social_account_id` | Internal – social_accounts.id, looked up by metadata.channel_id | Mapped: adapter supplies identity/linkage or model/database default generates it. |
| `captured_at` | metadata.collected_at | Incorrect for replay: DB defaults to now(); use validated metadata.collected_at and retain import time separately. |
| `followers` | authorized_channel.statistics.subscriberCount (string → int) | Mapped: string subscriberCount to int; absent/hidden count stays NULL, not zero. Do not substitute subscribers gained minus lost. |
| `total_content` | authorized_channel.statistics.videoCount (string → int) | Mapped: channel videoCount; keep separate from sampled-video count. |
| `total_views` | authorized_channel.statistics.viewCount (string → int) | Mapped: channel lifetime viewCount; do not substitute report-window views. |
| `sample_size` | normalized.derived_creator_metrics.video_count_collected | Mapped: len(raw videos); count deduplicated valid sampled IDs, not all malformed rows. |
| `sample_window_start` | Derived: min(normalized.videos[].published_at) | Mismatch: currently first daily Analytics row; workbook asks earliest sampled-video published_at. Store report-window dates separately in platform_specific. |
| `sample_window_end` | Derived: max(normalized.videos[].published_at) | Mismatch: currently last daily Analytics row; workbook asks latest sampled-video published_at. Sort valid timestamps, not input order. |
| `average_views` | normalized.derived_creator_metrics.average_views | Bug: zero-view videos are excluded by a truthiness filter. Include known zeros; exclude absent values only. |
| `median_views` | normalized.derived_creator_metrics.median_views | Bug: same zero-exclusion inflates median. Use same explicitly defined sample as average. |
| `average_likes` | normalized.derived_creator_metrics.average_likes | Mapped with known zeros retained; preserve missing values and record valid denominator count. |
| `average_comments` | normalized.derived_creator_metrics.average_comments | Mapped with known zeros retained; preserve missing values and record valid denominator count. |
| `engagement_rate` | normalized.derived_creator_metrics.engagement_rate_by_views (fraction) | Mapped as fraction (likes+comments)/views. Use Decimal arithmetic and record formula/sample; Analytics shares must remain a separate period-specific metric. |
| `posts_last_30_days` | normalized.derived_creator_metrics.videos_last_30_days | Partial: uses import-time clock. Anchor to collected_at; enforce upper date bound and mark incomplete/paginated samples. |
| `platform_specific` | { hiddenSubscriberCount: authorized_channel.statistics.hiddenSubscriberCount, topicCategories: authorized_channel.topic_details.topicCategories[], channel_analytics: normalized.channel_analytics.rows[0] (averageViewPercentage, estimatedMinutesWatched, subscribersGained/Lost), normalized.derived_creator_metrics.(average_duration_seconds, short_form_heuristic_ratio, views_to_subscriber_ratio, upload_frequency_per_30_days) } | Partial: only daily report, IDs and hidden count stored. Add channel summary, country, demographics, topic categories, per-video report coverage, derived metrics, diagnostics, sample/report date ranges and field provenance. |
| `data_provenance` | normalized.provenance.channel_metadata | Partial: source is hardcoded. Raw metrics and derived aggregates need distinct field-level lineage. |

### user_roles

4 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `user_id` | Internal – Copied from users.id (foreign key) – the logged-in user who owns this record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `role` | Internal – Chosen by the person on the 'I am a Creator / Brand' step after sign-up; ADMIN set manually; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `activated_at` | Internal – Database default now() when the role is granted; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### users

7 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `email` | Internal – Typed by the person on the Sign-up screen (verified by e-mail link); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `hashed_password` | Internal – Backend hashes the password typed at sign-up (bcrypt); plain password is never stored; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `is_active` | Internal – Backend default TRUE; set FALSE by Admin when an account is disabled; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `status` | Internal – Backend default 'ACTIVE'; changed by Admin actions (suspend / delete request); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `updated_at` | Internal – Set automatically by the ORM every time the row is changed; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### wall_comments

7 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `post_id` | Internal – Copied from wall_posts.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `author_user_id` | Internal – Copied from users.id (foreign key) – the logged-in user who posted; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `author_role` | Internal – Set by the backend from the commenter’s role; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `body` | Internal – Typed by the commenter; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `status` | Internal – Backend default PUBLISHED; changed by moderation; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### wall_follows

4 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `follower_user_id` | Internal – Copied from users.id (foreign key) – the logged-in user who clicked Follow; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `followed_profile_id` | Internal – Set by the backend: profile id the user clicked ‘Follow’ on; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `followed_kind` | Internal – Set by the backend from the followed profile type; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### wall_posts

15 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `id` | Internal – Generated by the backend (uuid4) when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `author_user_id` | Internal – Copied from users.id (foreign key) – the logged-in user who posted; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `author_role` | Internal – Set by the backend from the poster’s role; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `author_profile_id` | Internal – Set by the backend: poster’s brand_profiles.id or creator_profiles.id; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `post_kind` | Internal – Picked by the poster (Idea / Campaign call / Update); default IDEA; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `body` | Internal – Typed by the poster on the Wall composer; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `topics` | Internal – Poster picks tags (AI suggests from the text); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `media_uri` | Internal – Set by the backend after the poster uploads an image; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `linked_campaign_id` | Internal – Poster picks one of their campaigns to attach (optional); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `visibility` | Internal – Poster picks Members / Followers / Public; default MEMBERS; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `status` | Internal – Backend default PUBLISHED; set HIDDEN / REMOVED by moderation; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `reply_count` | Internal – Counter kept by the backend (+1 per comment); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `reaction_count` | Internal – Counter kept by the backend (+1 per reaction); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `edited_at` | Internal – Set by the backend when the poster edits (blank if never); not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |

### wall_reactions

3 columns. 0 non-internal YT annotations.

| Column | Workbook YT mapping/comment | Current state and recommendation |
| --- | --- | --- |
| `post_id` | Internal – Copied from wall_posts.id (foreign key) of the parent record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `user_id` | Internal – Copied from users.id (foreign key) – the logged-in user who owns this record; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
| `created_at` | Internal – Set automatically by the database/ORM when the row is created; not from YouTube/Instagram JSON | Internal: generated/defaulted or maintained by the owning application workflow; not a direct YouTube mapping. |
