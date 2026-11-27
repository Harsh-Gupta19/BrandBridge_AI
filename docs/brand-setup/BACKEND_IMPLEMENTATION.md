# Brand Setup and Campaigns: Backend Implementation

**Covers:** brand setup (D01–D05) and campaigns (D06–D09), backend phase
**Branch:** `feature/brand-campaign-backend`, up to date with `main` (which has the frontend,
PR #29). Compared with `main` it changes only `backend/`, the docs, `AGENTS.md` and
`.gitignore`: no frontend files.
**Status (16 Oct 2026):** built and tested on a local PostgreSQL database; not yet applied to
Supabase; no PR yet (raised separately after the local review)
**Companion guide:** [README.md](README.md) (screens, frontend, business rules)

This document explains every backend change made for brand setup and campaigns: what was added
or changed, where it lives, and why. Read §1 for the overview, §2 for the database and §3–§8 for
the code layers. §9 covers tests, §10 the decisions that differ from the Build Manual, and §11–§12
how to run it and how to roll it out.

---

## Contents

1. [Overview](#1-overview)
2. [Database: migration 0011_brand_presence](#2-database-migration-0011_brand_presence)
3. [Models](#3-models)
4. [Schemas (API contract)](#4-schemas-api-contract)
5. [Repositories](#5-repositories)
6. [Services](#6-services)
7. [Adapters](#7-adapters)
8. [API routes](#8-api-routes)
9. [Tests](#9-tests)
10. [Design decisions and differences from the Build Manual](#10-design-decisions-and-differences-from-the-build-manual)
11. [Running and checking it locally](#11-running-and-checking-it-locally)
12. [Rolling out to Supabase](#12-rolling-out-to-supabase)
13. [Known limitations](#13-known-limitations)
14. [Commit log and file inventory](#14-commit-log-and-file-inventory)

---

## 1. Overview

### 1.1 What was built

| Area | What it does |
|---|---|
| **Brand setup API** | Saves each brand setup screen (connect accounts, what we found, company, products), pre-fills fields from connected accounts, works out completeness and publishes the brand profile |
| **Brand social accounts** | Brands connect Instagram, YouTube and Bluesky through the same connection flow as creators, but only the profile and follower count are read (no posts) |
| **Guidelines upload** | A brand uploads creator-guidelines PDFs (5 MB each; the same file twice is refused) |
| **Brand home (D05)** | Live campaigns, budget and briefs waiting to be checked |
| **Campaign API** | Create a campaign, read its brief, let the brand confirm the reading, set the shortlist preset and publish |
| **Brief reader** | Reads a free-text brief into structured requirements with a confidence and the source words for each field. Deterministic rules, no LLM |
| **Competitor search** | Searches the shared competitor list for D08 |
| **Review data** | A script that loads three review brand accounts into a local database |

### 1.2 Layers

The work follows the backend rules in `AGENTS.md`:

```
HTTP request
  └─ Route            app/api/v1/endpoints/{brands,campaigns,integrations}.py
       translates HTTP ↔ Pydantic, maps domain errors to status codes, calls ONE service method
  └─ Service          app/services/{brand,brand_setup,campaign,brief_reader,social_connection}.py
       business rules, owns the transaction (commit / rollback)
  └─ Repository       app/repositories/{brand_repo,campaign_repo}.py
       all SQL; never commits
  └─ Adapter          app/adapters/{youtube,instagram,bluesky}/social_data_adapter.py
       the only code that writes social_accounts / social_metric_snapshots / integration_sync_logs
  └─ Model            app/models/*.py  (SQLAlchemy 2, identical to the migration)
```

Schemas (`app/schemas/brand.py`, `app/schemas/campaign.py`) are Pydantic and never import
SQLAlchemy models.

### 1.3 How a brand moves through the system

```
Register (role BRAND)          → users, user_roles, brand_profiles (status NOT_STARTED)
D01 Connect accounts           → social_connections (profile_kind BRAND) → worker reads profile
    "Save and continue"        → social_accounts + snapshot + sync log; empty fields pre-filled
D02 What we found              → GET /brands/me/setup/found
D03 Company                    → brand_profiles (company + contact fields)
D04 Products and guidelines    → brand_products, documents
    Profile complete           → completeness ≥ required sections; publish at ≥ 60 %
D07 Describe the campaign      → campaigns (DRAFT, raw_brief stored as written)
    "Read my brief"            → brief_reader → campaigns (PARSED), campaign_requirements (draft)
D08 Check the brief            → brand confirms → campaign_requirements.confirmed_* (READY)
                                 + campaign_competitor_policies
D09 Shape the shortlist        → campaign_discovery_policy; publish → PUBLISHED
D06 / D05                      → lists and numbers read back from the tables above
```

---

## 2. Database: migration `0011_brand_presence`

**File:** `backend/alembic/versions/0011_brand_presence.py`
**Revision:** `0011_brand_presence`, down revision `0010_creator_setup`

**Why:** the V6 data map ("V6 Changes" sheet) proposed these changes as `0010_brand_presence`.
`0010` was already used by creator setup, so this is `0011`. Two columns the screens needed
were not in V6 and were added here (`campaigns.product_id`, `campaigns.is_discoverable`), plus
`campaigns.setup_step` and the exclusivity columns.

### 2.1 `brand_profiles`

| Column | Type / default | Why |
|---|---|---|
| `logo_uri` | varchar(500), null | Logo from a connected account or upload (D02/D03) |
| `city` | varchar(120), null | Required on D03 |
| `country_code` | char(2), default `'IN'` | Pre-filled from YouTube; default India |
| `contact_name` | varchar(160), null | Required on D03 (contact person) |
| `contact_email` | varchar(255), null | Required on D03 |
| `gstin` | varchar(15), null | Optional GST number |
| `default_payment_terms_days` | smallint, default 14 | Payment terms shown to creators |
| `completeness_score` | numeric(4,3), default 0 | Computed on every save (§6.1) |
| `is_discoverable` | boolean, default false | Set true when the brand publishes |
| `published_at` | timestamptz, null | When the profile was published |
| `website_verified_at` | timestamptz, null | Reserved for website verification |
| `status` | varchar(16), default `'NOT_STARTED'` | NOT_STARTED → DRAFT → PUBLISHED. A profile is created at registration, so "not started" must be told apart from "started" |
| `setup_step` | varchar(24), default `'CONNECT_ACCOUNTS'` | Screen to resume at |
| `completed_steps` | jsonb, default `[]` | Steps saved with "Save and continue" (not drafts) |
| `field_sources` | jsonb, default `{}` | Which account filled each field (`INSTAGRAM`, `YOUTUBE`, `BLUESKY`) or `BRAND` when typed; typed fields are never overwritten |
| `search_tsv` | tsvector, generated from name, industry, city, description | Brand search (later phase) |

| Constraint / index | Rule | Why |
|---|---|---|
| `ck_brand_gstin_format` | GSTIN matches `^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$` | Valid GSTINs only (also checked in the schema for a friendly message) |
| `ck_brand_payment_terms` | `default_payment_terms_days BETWEEN 0 AND 120` | Sensible terms |
| `uq_brand_name_ci` | unique on `lower(brand_name)` | One brand per name, ignoring case |
| `ix_brand_search` | GIN on `search_tsv` | Fast text search |
| `ix_brand_discoverable` | partial index where `is_discoverable = true` | Fast "discoverable brands" queries |

### 2.2 `brand_products`

| Column | Type / default | Why |
|---|---|---|
| `price_inr` | numeric(12,2), null | Price shown on D04 and used for campaign context |
| `status` | varchar(12), default `'ACTIVE'` | ACTIVE or RETIRED. Retired products stay linked to past campaigns but can't be picked for new ones |
| `retired_at` | timestamptz, null | When it was retired |

Constraint `ck_brand_product_price`: `price_inr IS NULL OR price_inr >= 0`.

### 2.3 `social_accounts`: one table for creator and brand accounts

| Change | Why |
|---|---|
| `creator_id` **renamed** to `profile_id` | The owner can now be a creator or a brand |
| `profile_kind` varchar(8), default `'CREATOR'` | Says which kind of profile `profile_id` points to. Existing rows become CREATOR automatically |
| FK `social_accounts_creator_id_fkey` **dropped** | One column can't have a foreign key to two tables |
| Triggers `trg_social_profile_check`, `trg_creator_profile_social_cleanup`, `trg_brand_profile_social_cleanup` | Replace the foreign key: check the owner exists in the right table, and delete a profile's accounts when the profile is deleted (what `ON DELETE CASCADE` did before) |
| `external_account_id` now nullable | A brand's Instagram added by handle has no account id (no sign-in, no public API) |
| `ck_social_external_id` | `external_account_id` may be NULL only for BRAND rows, so creator rows keep the old rule |
| `ix_social_creator` dropped → `ix_social_profile` (`profile_kind`, `profile_id`) | Index for the new owner lookup |
| `ix_social_handle` (`platform`, `lower(handle)`) and partial unique `uq_social_handle_only` (same, `WHERE external_account_id IS NULL`) | An account's identity is its platform id (`uq_social_platform_account`, from `0004`); handles can repeat because people rename accounts and a platform can give one account different ids per app (Supabase has one such Instagram account). The handle is the identity, and unique, only for an account saved without an id (a brand's Instagram added by handle) |

**Why reuse the table instead of a new `brand_social_accounts` table:** brands use the same
sign-in, token handling, follower snapshots and sync logs. One table keeps one connection flow,
one set of adapters and one "already connected to another profile" check.

### 2.4 Other tables

| Table | Change | Why |
|---|---|---|
| `social_connections` | `profile_kind` (default CREATOR); `brand_id` FK → `brand_profiles` ON DELETE SET NULL | A connection in progress knows whether it is for a brand, so the worker reads the profile only |
| `collaborations` | `paid_at` timestamptz | For the "pays within N days" trust number (later phase) |
| `campaigns` | `product_id` FK → `brand_products` ON DELETE SET NULL | The product a campaign is about (D07); NULL = whole brand |
| `campaigns` | `is_discoverable` boolean, default true | D08 "Discoverable": creators can find the campaign on their own |
| `campaigns` | `setup_step` varchar(16), default `'DESCRIBE'` | Screen to resume at (DESCRIBE, CHECK_BRIEF, SHORTLIST) |
| `campaigns` | index `ix_campaign_brand` (`brand_profile_id`, `updated_at`) | D06 lists a brand's campaigns newest first |
| `campaign_requirements` | `exclusivity_days` smallint, `exclusivity_scope` varchar(120), check 0–365 | Exclusivity asked for in the brief ("30 days against other millet brands") |

Tables used but **not changed**: `campaign_discovery_policy`, `campaign_competitor_policies`,
`competitor_registry`, `documents`, `document_chunks`, `match_scores`, `proposals`.

### 2.5 Downgrade

`downgrade()` reverses everything. Brand rows in `social_accounts` are deleted first, because
they can't go back into a creator-only table. The foreign key is then restored with
`ON DELETE CASCADE`.

### 2.6 How it was verified

- On local PostgreSQL 16.15 with pgvector: upgrade → downgrade → upgrade runs cleanly, and
  `alembic check` reports no difference between models and migrations.
- Triggers and constraints were exercised inside a transaction that was rolled back.
- Supabase was checked **read-only** (22 Oct) for data that would break the new unique
  indexes: no duplicate brand names (case-insensitive). It has one Instagram handle on two
  creator accounts with different account ids, which is why the handle rule is partial.
  A scratch database seeded with that same duplicate upgrades cleanly.
- `tests/unit/test_migration_contract.py` now expects head `0011_brand_presence` and 11
  revisions.

---

## 3. Models

| File | Change | Why |
|---|---|---|
| `models/brand_profile.py` | All §2.1 columns, constraints and indexes | Model identical to the migration |
| `models/brand_product.py` | `price_inr`, `status` (`BrandProductStatus`), `retired_at`, price check | §2.2 |
| `models/social_account.py` | `profile_id`, `profile_kind` (`InitiatedBy`), nullable `external_account_id`, new indexes and check; **`creator_id = synonym("profile_id")`** | The synonym lets all existing creator code keep reading and writing `creator_id` without edits. New code uses `profile_id` + `profile_kind` |
| `models/social_connection.py` | `profile_kind`, `brand_id` | §2.4 |
| `models/campaign.py` | `product_id`, `is_discoverable`, `setup_step`, `ix_campaign_brand` | §2.4 |
| `models/campaign_requirement.py` | `exclusivity_days`, `exclusivity_scope`, check | §2.4 |
| `models/collaboration.py` | `paid_at` | §2.4 |
| `models/enums.py` | `BrandProductStatus` (ACTIVE, RETIRED) | Product lifecycle |

`repositories/social_repo.py` was also changed: `list_connected_accounts` now filters
`profile_kind == CREATOR`, so creator screens never show brand accounts.

---

## 4. Schemas (API contract)

The schemas mirror the frontend's TypeScript types field for field
(`frontend/src/services/Brands/types.ts`, `frontend/src/services/Campaigns/types.ts`). A script
compared all 25 interface/model pairs and found no mismatches.

### 4.1 `app/schemas/brand.py`

| Structure | Purpose |
|---|---|
| `BrandProfileStatus` | NOT_STARTED, DRAFT, PUBLISHED |
| `BrandSetupStep` | CONNECT_ACCOUNTS, WHAT_WE_FOUND, COMPANY, PRODUCTS, COMPLETE |
| `BrandSetupSection` | CONNECT, COMPANY, PRODUCTS (completeness sections) |
| `BrandProductStatusApi`, `DocumentIngestStatus` | Product and document states |
| `BrandProfileWrite` | Body of `POST /brands` and `PUT /brands/{id}`: `setup_step`, `draft`, `profile`, `social_accounts` (connection ids), `products`, `publish`. Each step sends only its own sections |
| `BrandProfileFields` | Writable company fields. Validates GSTIN format and email; unknown fields are refused |
| `BrandProductWrite` | A product row; new rows have no id, retiring sends `status: RETIRED` |
| `AddByHandleRequest` | `platform` + `handle` |
| `BrandProfileOut` | Full profile with accounts, products, documents, completeness, `field_sources`, `campaign_count` |
| `BrandCompletenessOut`, `BrandSectionCompletenessOut` | Score, publish threshold, per-section status |
| `BrandFoundOut`, `FoundFieldOut` | D02: what each account filled in and what it couldn't tell us |
| `BrandDocumentOut`, `BrandProductOut` | Rows on D04 |
| `BrandDashboardOut`, `BrandQuarterOut`, `PendingDecisionOut` | D05 numbers |

### 4.2 `app/schemas/campaign.py`

| Structure | Purpose |
|---|---|
| `CampaignStatusApi` | DRAFT, PARSED, READY, PUBLISHED, PAUSED, CLOSED, ARCHIVED |
| `CampaignStep` | DESCRIBE, CHECK_BRIEF, SHORTLIST |
| `Deliverable`, `CampaignObjective`, `DiscoveryModeApi` | Option lists |
| `CompetitorAssociation` | PAID_PARTNERSHIP, ANY_MENTION (stored as PAID_ONLY / ANY_MENTION) |
| `CompetitorAction` | EXCLUDE, FLAG |
| `CampaignWrite` | Body of `POST /campaigns` and `PUT /campaigns/{id}`: `step`, `describe`, `read_brief`, `check`, `competitors`, `discovery`, `publish` |
| `CampaignDescribe` | D07: title (≤ 120), product, raw brief (≤ 4000), ticked platforms and deliverables |
| `CampaignCheck`, `RequirementsFields` | D08: the values the brand confirms. Age 13–99, exclusivity 0–365 days. Since 0018: `collaboration_model` (PAID / AFFILIATE / BARTER / GIFTING), `deliverables` (`DeliverableCount`: content type + count 1–20, no repeated type) and `strict_budget`; `content_types` follows the deliverables (`settle_deliverables` in `services/campaign.py`) |
| `DiscoveryWrite`, `CompetitorPolicyWrite` | D09 preset; one competitor rule (defaults PAID_PARTNERSHIP, 180 days, FLAG) |
| `CampaignOut`, `RequirementsOut`, `ExtractionOut`, `DiscoveryPolicyOut`, `CompetitorPolicyOut`, `CompetitorEntryOut` | One campaign in full |
| `CampaignSummaryOut` | One D06 row, with funnel counts |
| Constants `TITLE_MAX = 120`, `BRIEF_MAX = 4000`, `MIN_BRIEF_WORDS = 15` | Same limits as the frontend |

### 4.3 Small changes to existing schemas

| File | Change | Why |
|---|---|---|
| `schemas/integration.py` | `StartConnectionRequest` gains `profile_kind` (CREATOR / BRAND, default CREATOR) and `profile_id` | A connection says whose account it is |
| `schemas/creator.py` | `SocialAccountStatus.HANDLE_ONLY` | A brand Instagram saved by handle, shown without a tick |

---

## 5. Repositories

### 5.1 `app/repositories/brand_repo.py`, `BrandRepository`

| Method | SQL it owns |
|---|---|
| `get`, `get_by_user`, `add` | brand_profiles |
| `name_taken(brand_name, except_id)` | case-insensitive name check (matches `uq_brand_name_ci`) |
| `list_products`, `count_active_products`, `add_product` | brand_products |
| `list_documents`, `find_document_by_checksum`, `add_document`, `chunk_counts` | documents with `owner_type = 'BRAND'`, document_chunks |
| `list_accounts` | social_accounts where `profile_kind = BRAND`, not disconnected, not MANUAL |
| `latest_snapshots` | newest social_metric_snapshots per account |
| `list_campaigns`, `count_campaigns` | campaigns for D05 and the profile's campaign count |

### 5.2 `app/repositories/campaign_repo.py`, `CampaignRepository`

| Method | SQL it owns |
|---|---|
| `get`, `list_for_brand(brand_id, status)`, `add` | campaigns |
| `get_requirements`, `get_discovery_policy`, `add_part` | the one-to-one tables |
| `list_competitor_policies`, `replace_competitor_policies` | campaign_competitor_policies joined to competitor_registry; replaced as a set |
| `list_competitors`, `get_competitors`, `search_competitors(q)` | competitor_registry; search by brand, parent company or alias, case-insensitive, 10 results |
| `product_names` | product names for D06 rows |
| `funnels(campaign_ids)` → `Funnel` | D06 counts in four grouped queries (no N+1): scored rows and matched creators (`match_scores`, PASS), invitations (`proposals` from the brand, not DRAFT), signed and committed spend (`collaborations`) |

---

## 6. Services

### 6.1 `app/services/brand_setup.py`: brand setup rules (no database access)

Mirrors the frontend's `features/brands/setup/brandSetupFlow.ts`; the two must stay in step.

| Name | Value / behaviour | Why |
|---|---|---|
| `STEP_ORDER` | CONNECT_ACCOUNTS → WHAT_WE_FOUND → COMPANY → PRODUCTS → COMPLETE | Screen order |
| `SECTION_WEIGHTS` | CONNECT 15 %, COMPANY 50 %, PRODUCTS 35 % | Agreed in the 14 Oct review |
| `REQUIRED_SECTIONS` | COMPANY, PRODUCTS | Connecting is optional; a brand can skip it |
| `COMPANY_REQUIRED_FIELDS` | brand_name, industry, city, contact_name, contact_email | Exactly the fields marked * on D03 |
| `PUBLISH_THRESHOLD` | 0.6 | A profile can be published at 60 % |
| `PREFILL_FIELDS`, `PREFILL_ORDER` | brand_name, logo_uri, description, website_url, country_code; Instagram > YouTube > Bluesky | Which account wins when several offer a value |
| `next_step`, `advance`, `parse_step` | WHAT_WE_FOUND is skipped without accounts; setup never moves backwards; unknown or old steps resume at the end | Resume safely |
| `compute_completeness(BrandFacts)` → `BrandCompleteness` | Score, per-section status, `is_complete`, `can_publish` | Computed on the server, never trusted from the client |
| `missing_company_fields` | Which required D03 fields are empty | Section "in progress" |
| `prefill(current, sources, platform, values)` | Fills only empty fields or fields from a lower-ranked account; never a field marked BRAND (typed) | The brand's own typing always wins |

### 6.2 `app/services/brand.py`, `BrandService`

| Method | What it does |
|---|---|
| `get_profile_for(user)` | The user's brand profile row |
| `completeness(profile)` | Completeness computed afresh; used by the campaign service to gate campaigns |
| `get_mine(user)` | `GET /brands/me`; `None` (404) while NOT_STARTED |
| `found(user)` | D02: each pre-fillable field, which account offered it, and fields accounts can't fill |
| `create(user, body)` | First save. The registration profile already exists, so this returns it updated (200), or creates one (201) |
| `update(user, brand_id, body)` | Every later save; 403 if it isn't the user's profile |
| `add_by_handle(...)` | D01 "Add by handle": Bluesky and YouTube are looked up publicly; Instagram is saved by handle only (no public API) |
| `upload_document(...)` | D04 guidelines: PDF only, ≤ 5 MB, must open with `pypdf`; SHA-256 duplicate check; scans with no text are stored as FAILED with a clear message; file saved under `settings.uploads_dir/brands/{brand_id}/`, and removed again if the database save fails |
| `dashboard(user)` | D05: live campaigns, total budget, briefs waiting (PARSED). Applications, drafts and quarter results stay empty until proposals and collaborations exist |
| `_save(...)` | The core of each save, in order: (1) import connected accounts and pre-fill, (2) apply the step's sections, (3) progress and completeness, (4) publish if asked and ≥ 60 %. One transaction; rolled back on any error |

Domain errors (routes map them to HTTP): `BrandNotFoundError`, `BrandForbiddenError`,
`BrandNameTakenError`, `ProductNameTakenError`, `ProductNotFoundError`, `BrandIncompleteError`,
`DocumentRejectedError`, `HandleLookupError`.

### 6.3 `app/services/brief_reader.py`: deterministic brief reading

**Why deterministic:** AGENTS.md rule 14 (prefer deterministic code where it is enough), and the
Build Manual's own advice to ship the confirm flow before the LLM parser. It is a Python port of
the frontend mock's `readBrief` (`frontend/src/mocks/campaignMock.ts`), so both read a brief the
same way. **Keep the two in step.**

`read_brief(brief, *, platforms, deliverables, product_category, competitors, today)` →
`BriefReading` with `objective`, `budget_min/max`, `starts_on/ends_on`, `competitor_ids`,
`requirements` and an `extraction` list (one `Extraction(field, confidence, source_span)` per
field).

| Field | Rule | Confidence |
|---|---|---|
| objective | launch / sales / awareness / content keywords | 0.9 found, 0.4 not |
| budget | "₹2–3 lakh" range, or a single amount ("budget around 3 lakh", "Budget: INR 75,000"); lakh / k / crore. "Rs" / "INR" count only as words of their own, so "creators 50" or "offers 20" is not a budget | 0.93 range, 0.8 single, 0.7 hedged ("around"), 0.3 none |
| dates | "12–26 Oct", "28 Oct to 3 Nov", Diwali (20 Oct–10 Nov), a month name. Dates are upcoming: already past this year → next year; "28 Dec to 5 Jan" crosses the new year | 0.92 / 0.7 / 0.75 / 0.3 |
| deliverables | Reels, Stories, posts, Shorts, videos, Bluesky + ticked on D07 | 0.88 words, 0.95 ticked only, 0.35 none |
| platforms | named, ticked, or implied by a deliverable (Reel → Instagram) | 0.95 / 0.88 / 0.3 |
| geographies | 11 cities, 8 states, "tier 2"; default India | 0.86 / 0.4 |
| audience_age | "aged 18–24", "25–35 year olds" (needs an age word, so dates aren't read as ages) | 0.85 / 0.35 |
| languages | 7 languages; "preferred" marks it as a preference | 0.9, 0.7 preferred, 0.5 none (default English) |
| min_followers, max_rate | "20k followers", "max 18k per creator" | 0.88 / 0.9, 0.5 none |
| categories | 11 creator categories by keyword; else from the product's category | 0.88 / 0.7 / 0.4 |
| rules | "no …", "must be …", "… only" | 0.86 / 0.5 |
| exclusivity | "30 days exclusivity against …" | 0.9 / 0.5 |
| competitors | brand names and aliases from `competitor_registry` | 0.82 / 0.6 |

Confidence ≥ 0.85 shows "Sure" on D08; below shows "Please check". The parser version
`brief-rules-0.1` is stored with each reading.

### 6.4 `app/services/campaign.py`, `CampaignService`

| Method | What it does |
|---|---|
| `list_mine(user, status)` | D06 rows with product name and funnel counts |
| `get(user, id)` | One campaign; 404 if missing, 403 if another brand's |
| `search_competitors(q)` | D08 competitor search |
| `create(user, body)` | First save of D07: a DRAFT. Refused (409) unless the brand profile is complete |
| `update(user, id, body)` | Every later save; applies the parts in order below |

What each part of a save does:

| Part | Effect | Rules |
|---|---|---|
| `describe` | Title, product, raw brief, ticked platforms and deliverables | Product must be the brand's and ACTIVE |
| `describe` + `read_brief` | Runs the reader → DRAFT/PARSED becomes **PARSED**, step CHECK_BRIEF; requirements saved **unconfirmed**; named competitors start as "flag paid partnerships, 180 days" | Brief ≥ 15 words |
| `check` | The brand's confirmed values become the campaign's requirements: `confirmed_at` and `confirmed_by_user_id` are set; PARSED → **READY**; step SHORTLIST; discovery defaults to ADJACENT with fairness on | Brief must be read first; min ≤ max for budget and age; start ≤ end. The page echoes `requirements.confirmed_at`; it is ignored (`RequirementsCheck`): only the server sets it |
| `competitors` | Replaces the competitor rules as a set | Every competitor must exist in the registry |
| `discovery` | Saves the preset and its weights (`DISCOVERY_WEIGHTS`) | Brief must be confirmed |
| `publish` | READY → **PUBLISHED**, `published_at`; again on a published campaign: no change | Brief must be confirmed (human approval, AGENTS.md rule 17). A paused, closed or archived campaign can't be published again |
| *Live campaign* (published, paused, closed, archived) | `describe`, `check` and `competitors` are refused (409): creators may have seen it. Only `discovery` (the shortlist preset) can still change | — |

`DISCOVERY_WEIGHTS` (novelty, diversity): CONVENTIONAL 0.05/0.10, ADJACENT 0.20/0.25,
FRESH_TO_VERTICAL 0.40/0.30, NO_PREFERENCE 0.15/0.20. These are the same values the frontend mock uses.

Errors: `CampaignNotFoundError`, `CampaignForbiddenError`, `BrandSetupNeededError`,
`CampaignRejectedError` (carries a plain-language message for the brand).

### 6.5 `app/services/social_connection.py`: brand connections

| Change | Why |
|---|---|
| `start(..., brand=None)` stores `profile_kind` and `brand_id` | The worker and import know it's a brand connection |
| `_read_brand_profile` worker step | Brands: read profile and followers only, through the platform adapter's `brand_profile_from_<platform>`; no posts |
| `import_brand_connection(user, brand, connection_id)` | Saves a finished brand connection through `persist_brand_<platform>`; refuses a connection started for a creator |
| `disconnect(..., brand=None)` | Brands can disconnect their own accounts |
| `_prepare_youtube`: no `YOUTUBE_API_KEY` → no pre-sign-in lookup | The channel comes from the Google account that signs in (`YouTubeLookupNotConfigured`). Kept next to `main`'s `ConnectionConfigurationError` (503 when `SOCIAL_TOKEN_ENCRYPTION_KEY` is missing) |
| `CONNECT_DIALOG_PATHS` and `_redirect_uri(platform, requested, profile_kind)` | After Google / Meta sign-in, creators return to `/dashboard/setup/creator/accounts/connect/{platform}` and brands to `/dashboard/setup/brand/accounts/connect/{platform}`. The API accepts only the dialog matching the profile kind. Brands used to be sent to the creator dialog, which only creators can open |

### 6.6 Other service-adjacent changes

| File | Change | Why |
|---|---|---|
| `integrations/social_oauth/youtube.py` | `verify_authorized_channel` also returns `thumbnail_url` | The channel picture pre-fills the brand logo |
| `integrations/social_oauth/{config,youtube}.py` | `YOUTUBE_OAUTH_OPTIONAL_SCOPES` / `YOUTUBE_CAPTIONS_SCOPE`: `youtube.force-ssl` is requested but optional, and transcripts are skipped without it; `YouTubeLookupNotConfigured` | People can untick captions on Google's consent screen; sign-in works without a `YOUTUBE_API_KEY`. Moved here from the frontend PR in review |
| `core/config.py` | `uploads_dir` (default `data/uploads`, git-ignored) | Where guideline PDFs are stored |
| `requirements.txt` | `python-multipart`, `pypdf` | File upload parsing; reading PDF text |

---

## 7. Adapters

AGENTS.md backend rule 5: only adapters write `social_accounts`, `social_metric_snapshots` and
`integration_sync_logs`.

Each platform adapter has its **own complete brand pipeline**, in a "Brand accounts" section at
the end of the file, next to its creator pipeline (whose code is unchanged). There is no shared
adapter module: what a platform returns, how its accounts are identified and what its snapshot
keeps differ, so each adapter reads and saves its own platform.

| Adapter | Read (`brand_profile_from_<platform>`) | Identity | Snapshot keeps (`social_metric_snapshots`) |
|---|---|---|---|
| `adapters/youtube/social_data_adapter.py` | `verify_authorized_channel()` at sign-in, or a public lookup (add by handle) | channel id; else handle | subscribers (NULL when the channel hides them), videos, **total views**; channel id, custom URL, channel start date, default language, topic categories |
| `adapters/instagram/social_data_adapter.py` | Graph API `/me` at sign-in; `brand_profile_from_instagram_handle` for add by handle (no public API) | Instagram user id; else handle (by-handle accounts have no id) | followers, media count; Instagram user id, account type, **follows count** |
| `adapters/bluesky/social_data_adapter.py` | public `getProfile` (no sign-in) | DID (checked to be a valid `did:`); else handle | followers, post count; DID, **follows count**, account created date, labels |

Every snapshot also keeps the same five display keys (`display_name`, `description`,
`picture_url`, `website_url`, `country_code`), which D02 "What we found" reads, and the
platform's raw profile response under `platform_specific.raw` (AGENTS.md backend rule 5;
profile reads carry no tokens). Brand accounts list their permissions as
`read_profile_and_followers` + `read_only` (signed in) or `public_data`, the labels the
frontend's brand account row knows.

**`persist_brand_<platform>(db, *, brand_id, profile, verified_by_oauth, data_provenance,
token_expires_at=None)`** in each adapter:

1. Finds the account by the platform's id, else by handle (case-insensitive, per platform).
2. Refuses it with a `ValueError` (plain-language message, e.g. "This YouTube channel is already
   connected to another profile on BrandBridge") if another creator or brand has it, the same
   convention as the creator pipelines. The services catch it around the save only and return
   409.
3. Writes or refreshes the `social_accounts` row (`profile_kind = BRAND`). Brand accounts keep
   **no tokens**: the profile is read once, at connect.
4. Adds a `social_metric_snapshots` row when anything was read (an Instagram added by handle
   gets none).
5. Adds an `integration_sync_logs` row: `YOUTUBE_BRAND_PROFILE`, `INSTAGRAM_BRAND_PROFILE` or
   `BLUESKY_BRAND_PROFILE`, status SUCCESS, or SKIPPED when nothing was read.

**`BrandAccountRead`** (`app/schemas/integration.py`, Pydantic) is what a read returns and a save
takes: `platform`, `external_account_id`, `handle`, `display_name`, `description`, `website_url`,
`picture_url`, `country_code`, `followers`, `total_content`, `total_views`, `profile_url`,
`account_type` and `platform_specific` (the platform's extras). Between reading and saving it
waits on `social_connections.payload` (`to_payload` / `from_payload`); `prefill_values()` gives
the brand fields it can fill.

History: the first version had a separate `adapters/brand/brand_account_adapter.py`, then a
shared `adapters/common.py`; both were folded into the platform adapters on 16 Oct at the
team's request.

---

## 8. API routes

All routes are under `/api/v1`. Brand and campaign routes need the BRAND role (403 otherwise),
and a brand only reads or writes its own data.

### 8.1 Brands: `app/api/v1/endpoints/brands.py`

| Method and path | Purpose | Success | Errors |
|---|---|---|---|
| `GET /brands/me` | The signed-in brand's profile | 200 | 404 until setup starts |
| `POST /brands` | First save of brand setup | 201 new / 200 registration profile | 409, 422 |
| `PUT /brands/{brand_id}` | Save one setup step | 200 | 403, 404, 409, 422 |
| `GET /brands/me/setup/found` | D02 "What we found" | 200 | 404 |
| `GET /brands/me/dashboard` | D05 numbers | 200 | 404 |
| `POST /brands/{brand_id}/social-accounts` | Add an account by handle | 200 | 409 (not found / taken) |
| `POST /brands/{brand_id}/documents` | Upload the guidelines PDF (multipart) | 201 | 409 (type, size, duplicate, unreadable) |

Status mapping: 404 not found · 403 not yours · 409 name taken, product name taken, connection
or document refused, handle not found · 422 below 60 % on publish, invalid fields (e.g. GSTIN).

### 8.2 Campaigns: `app/api/v1/endpoints/campaigns.py`

Replaces the earlier placeholder route.

| Method and path | Purpose | Success | Errors |
|---|---|---|---|
| `GET /campaigns?brand=me&status=` | D06 list | 200 | — |
| `POST /campaigns` | First save of D07 (DRAFT) | 201 | 409 profile incomplete / no describe; 422 |
| `GET /campaigns/{campaign_id}` | One campaign | 200 | 403, 404 |
| `PUT /campaigns/{campaign_id}` | Save one step (D07–D09) | 200 | 403, 404, 409 rule broken (message shown to the brand; includes a live or ended campaign), 422 |
| `GET /competitors?q=` | Search the competitor registry | 200 | — |

### 8.3 Integrations: `app/api/v1/endpoints/integrations.py`

| Change | Why |
|---|---|
| New `Member` dependency: CREATOR **or** BRAND role | Brands use the same connection routes |
| `POST /integrations/{platform}/connections` checks the role against `profile_kind` and passes the brand profile | A creator can't start a brand connection and vice versa |
| Read, cancel and disconnect accept brands | Same flow for both |

---

## 9. Tests

All new behaviour is covered in `backend/tests/unit` (in-memory SQLite, JSONB compiled as JSON).

| File | Tests | What they prove |
|---|---|---|
| `test_brand_api.py` | 12 | Profile hidden until setup starts; drafts vs saves and required fields; bad GSTIN and taken name refused; products, retire and the 60 % publish rule; Bluesky brand connection reads profile only and pre-fills; brand accounts stored as BRAND rows; a creator connection can't be saved to a brand; Instagram by handle; guideline upload checks; a failed upload save leaves no file behind; only brands, and only their own profile; brand sign-in returns to the brand dialog |
| `test_brand_setup_rules.py` | 5 | Step order and skipping; never moving backwards; completeness weights and required sections; Company needs every required field; pre-fill priority and "typed wins" |
| `test_campaign_api.py` | 4 | Full flow describe → read → check (echoing `confirmed_at`, as the page does) → shortlist → publish, including competitor rules, discovery weights and who confirmed; a live campaign refuses brief and requirement edits but takes a new preset; a closed campaign can't be published again; incomplete brand refused; short briefs, bad ranges, unknown products and competitors refused with nothing saved; a brand only sees its own campaigns, creators get 403 |
| `test_brief_reader.py` | 6 | Every field with its source words; vague briefs fall back to defaults and ask to check; date ranges, ticked deliverables, hedged budgets; ages need an age word; "Rs" / "INR" only as words; dates upcoming and across the new year |
| `test_youtube_oauth.py` | +3 | Sign-in without the optional captions scope works; `youtube.readonly` is still required; transcripts skipped without caption access |
| `test_creator_api.py` | +1 | YouTube sign-in works without `YOUTUBE_API_KEY` (channel from the Google account) |
| `test_brand_adapters.py` | 10 | Each platform's read keeps its own numbers and details (YouTube views and hidden subscribers, Instagram follows, Bluesky DID and labels; a bad DID is refused); each save writes a BRAND account, a snapshot and its sync log, and refreshes rather than duplicates; Instagram by handle logs SKIPPED; an account on another profile is refused; the raw profile is kept; permission labels; a handle may repeat across account ids but is unique for handle-only accounts |
| `test_migration_contract.py` | updated | Head is `0011_brand_presence`, 11 revisions |

`tests/conftest.py` gained SQLite stand-ins for PostgreSQL features: `TSVECTOR` compiles to
TEXT, a deterministic `to_tsvector` function is registered, and `::json` casts are stripped from
server defaults.

**Result (22 Oct 2026):** `pytest tests/unit`: **225 passed**, 33 failed.
The 33 failures are existing YouTube/Instagram adapter tests that fail the same way on `main`;
30 of them read raw JSON files under `data/raw/social_connections/` that are no longer in the
repository. `ruff check` is clean on every changed file.

---

## 10. Design decisions and differences from the Build Manual

| Decision | Instead of (Build Manual / V6) | Why |
|---|---|---|
| One save per screen: `PUT /campaigns/{id}` with `step` and that step's parts | Separate `parse-brief`, `confirm-requirements`, `discovery-policy`, `competitor-policy`, `publish` routes | Same pattern as creator and brand setup; one transaction per screen; the frontend already sends this shape |
| Products saved through `PUT /brands/{id}` | `GET/POST /brands/{id}/products` | D04 saves products together with the step |
| Deterministic `brief_reader.py` | LLM parser | AGENTS.md rule 14; no outage risk; testable. An LLM can replace it later behind the same `read_brief` flag. Only confirmed requirements count either way |
| Reuse `social_accounts` with `profile_kind` | A separate brand accounts table | One connection flow, one set of adapters, one "already connected" check |
| Triggers instead of a foreign key on `social_accounts.profile_id` | FK to `creator_profiles` | One column now points at two tables |
| `creator_id` kept as a synonym | Updating every creator query | No risk to working creator code |
| Brand accounts keep no tokens | Store tokens like creators | The profile is read once; nothing to refresh |
| Brand sign-in returns to the brand dialog | Per-kind redirect env vars (`…_REDIRECT_URI_BRAND`) in the original plan | AGENTS.md rule 7 now passes the dialog URL from the frontend; only a second registered path is needed |
| `discovery_running` = published with no `match_scores` yet | A timer (mock) | Honest: it reflects real data |
| No fake creators, proposals or collaborations in the review data | The mock's sample funnel numbers | Invented numbers were rejected in review; D06 shows 0 until matching exists |

---

## 11. Running and checking it locally

### 11.1 Database connection (DBeaver or psql)

| Setting | Value |
|---|---|
| Host / port | `localhost` / `5432` |
| Database | `brandbridge` |
| Username / password | `brandbridge` / `brandbridge` |

This is the **local** review database only. Never share or commit Supabase credentials.

### 11.2 Start everything

```bash
cd backend && source .venv/Scripts/activate        # Windows Git Bash
export DATABASE_URL=postgresql+psycopg://brandbridge:brandbridge@localhost:5432/brandbridge
alembic upgrade head                                # local database only
python -m scripts.seed_review_data                  # review accounts
uvicorn app.main:app --port 8001                    # API + Swagger at http://localhost:8001/docs

cd ../frontend                                      # frontend/.env.development.local: VITE_API_MOCKS=false
npm run dev -- --strictPort                         # http://localhost:5173
```

An environment variable `DATABASE_URL` overrides the root `.env` (which points at Supabase).

### 11.3 Review data: `backend/scripts/seed_review_data.py`

Run with `python -m scripts.seed_review_data`. It **refuses any host but localhost**, and skips
accounts that already exist, so it is safe to run again. Everything goes through the real
services, so pre-fill, completeness and the brief reader behave exactly as they do from the
screens. Password for every account: `BrandTest2026`.

| Account | State |
|---|---|
| `brand.noaccount@example.com` | Registered only: setup starts empty |
| `brand.connected@example.com` | Greenleaf Snacks: Instagram and YouTube connected (@greenleaf.snacks), fields pre-filled, resumes at D02 |
| `brand.live@example.com` | Aurum Foods: published, 3 products, 4 campaigns (2 live, 1 waiting to be checked, 1 closed) |
| `competitor_registry` | 7 entries (Haldiram's, Lay's, Kurkure, Bingo!, Too Yumm!, Slurrp Farm, Yoga Bar) |

### 11.4 Useful queries

```sql
-- Brands and their setup state
SELECT u.email, b.brand_name, b.status, b.setup_step, b.completeness_score, b.field_sources
FROM users u JOIN brand_profiles b ON b.user_id = u.id ORDER BY u.email;

-- Brand social accounts
SELECT platform, handle, profile_kind, verified_by_oauth, sync_status
FROM social_accounts WHERE profile_kind = 'BRAND';

-- Campaigns and what the brand confirmed
SELECT c.title, c.status, c.setup_step, c.budget_max, r.geographies, r.mandatory_constraints,
       r.confirmed_at, r.extraction_confidence -> 'parser_version' AS parser
FROM campaigns c LEFT JOIN campaign_requirements r ON r.campaign_id = c.id
ORDER BY c.updated_at DESC;
```

### 11.5 Example: test the brief reader through the API

In Swagger (`http://localhost:8001/docs`): `POST /auth/login` with
`brand.live@example.com` / `BrandTest2026`, then **Authorize** with the access token.

1. `POST /campaigns`:
   ```json
   {"step": "DESCRIBE", "describe": {"title": "Test campaign", "product_id": null,
    "raw_brief": "Launching our millet chips in Pune for Diwali. Budget ₹2-3 lakh, max 10k per creator. Two Reels each. No miracle claims. Marathi or Hindi preferred.",
    "preferred_platforms": [], "content_formats": []}}
   ```
   → 201, `status: DRAFT`. Copy the `id`.
2. `PUT /campaigns/{id}` with the same `describe` and `"read_brief": true`
   → `status: PARSED`, `step: CHECK_BRIEF`. In the response:
   - `budget_min` 200000, `budget_max` 300000, `requirements.max_rate_inr` 10000
   - `requirements.mandatory_constraints` `["No miracle claims"]`
   - `extraction` has `{"field": "budget", "confidence": 0.93, "source_span": "₹2-3 lakh"}`
     and `languages` at 0.7 (a preference, so "Please check")
   - `requirements.confirmed_at` is `null`: nothing counts until the brand confirms.
3. In DBeaver, run the campaigns query in §11.4 to see the same values stored.

Or with pytest: `pytest tests/unit/test_campaign_api.py -v`.

---

## 12. Rolling out to Supabase

Supabase is shared: the live Azure backend and every teammate's backend use it, and they run
`main`'s code, which reads `social_accounts.creator_id`. `0011` renames that column, so the
migration, the merge and the redeploy happen **together, in one agreed window**, after the PR
is approved. Migrating Supabase before the merge would break creator setup for everyone until
the merge lands.

**Before the window**

1. The local review is done and the backend PR is approved (squash merge, so the design files
   in one merge commit don't reach `main`).
2. **Register the brand redirect URIs** with Google and Meta, for every site in use:
   `{origin}/dashboard/setup/brand/accounts/connect/youtube` and `…/instagram` (each site now
   needs four: creator and brand × YouTube and Instagram).
3. Agree the time with the team; nobody runs a backend against Supabase during the window.
4. Re-run the read-only Supabase checks (no duplicate brand names, ignoring case; no duplicate
   handles among accounts **without** a platform id).

**The window (about 15 minutes)**

1. Back up Supabase (dashboard backup, or `pg_dump`).
2. From `backend/`, with `DATABASE_URL` = Supabase: `alembic upgrade head`; `alembic current`
   shows `0011_brand_presence`.
3. Squash and merge the PR.
4. Redeploy the Azure backend from `main` (build and push the image, restart App Service).
5. Smoke test on the live site: a creator connects Bluesky; a brand starts setup.
6. Teammates pull `main` and restart their backends.
7. Fill `competitor_registry` with the team's reviewed list (the seed script refuses Supabase).

**If something goes wrong:** before the merge, `alembic downgrade 0010_creator_setup` (it deletes
only brand rows in `social_accounts`); after the merge, restore the backup and redeploy the
previous image.

---

## 13. Known limitations

- **Discovery is not built:** `discovery_running` stays true for published campaigns, and D06's
  matched / invited / signed numbers stay at 0 until matching, proposals and collaborations
  exist.
- **D05 decisions and quarter numbers** are empty for the same reason.
- **Closing a campaign** has no screen or route yet (the seed sets CLOSED directly).
- **Guideline PDFs** are stored on local disk (`data/uploads`), not cloud storage; chunking and
  embedding for knowledge Q&A is a later phase.
- **Brief reader** is rule-based: unusual phrasing gets low confidence and must be checked on D08.
  Keep it in step with the frontend mock's `readBrief`.
- **Instagram** sign-in needs Meta app keys; until then brands can add Instagram by handle.
- **Sign-in return tab:** `main`'s app-level handler (`frontend/src/features/creators/setup/readOAuthReturn.ts`) recognises the creator connect URL only. A brand sign-in returns to the brand connect dialog, which finishes it the existing way; covering the brand URL there is a small change for a later frontend PR.

---

## 14. Commit log and file inventory

| Commit | Summary |
|---|---|
| `f63fd43` | 1/7 Migration `0011_brand_presence` and models |
| `7ede5c2` | 2/7 Brand profile API (D01–D05) |
| `a646b58` | 3/7 Campaign API (D06–D09) and brief reader |
| `f7b4b17` | 4/7 Brands sign in through the brand connect dialog |
| `ffde38d` | 5–6/7 Review seed for the local database |
| `246049d` | 7/7 Docs for the backend phase |
| `4e13725` | Brand accounts moved into the platform adapters |
| `b58cd15` | This implementation guide |
| `15314ce` | Merge `main` (frontend PR #29, redirect fix `2f7c1c0`); YouTube sign-in fixes re-applied here |
| `8f94504` | Design files kept out of git (`.gitignore`) |
| `bee562c` | Each platform adapter owns its brand pipeline; `adapters/common.py` removed |
| `3f632e1` | Architecture, API and integration docs updated |

**New files:** `alembic/versions/0011_brand_presence.py`,
`app/services/brand_setup.py`, `app/services/brief_reader.py`, `scripts/seed_review_data.py`,
`tests/unit/test_brand_api.py`, `test_brand_adapters.py`, `test_brand_setup_rules.py`,
`test_campaign_api.py`, `test_brief_reader.py`.

**Placeholders replaced with real code:** `app/api/v1/endpoints/brands.py`, `campaigns.py`;
`app/services/brand.py`, `campaign.py`; `app/repositories/brand_repo.py`, `campaign_repo.py`;
`app/schemas/brand.py`, `campaign.py`.

**Existing files changed:** `app/adapters/{youtube,instagram,bluesky}/social_data_adapter.py`,
`app/api/v1/endpoints/integrations.py`, `app/core/config.py`,
`app/integrations/social_oauth/youtube.py`, `app/models/{brand_product,brand_profile,campaign,campaign_requirement,collaboration,enums,social_account,social_connection}.py`,
`app/repositories/social_repo.py`, `app/schemas/{creator,integration}.py` (`integration.py`: `BrandAccountRead`),
`app/integrations/social_oauth/config.py`, `app/services/social_connection.py`,
`requirements.txt`, `tests/conftest.py`, `tests/unit/{test_creator_api,test_migration_contract,test_youtube_oauth}.py`.

**Outside `backend/`:** `AGENTS.md` (rule 7: brands return to their own connect dialog, four
redirect URIs per site); `.gitignore` (`data/uploads/` for guideline PDFs, and the local design
files). Docs: this guide, `docs/brand-setup/README.md` §16, *As built* notes in
`BrandBridge_Build_Manual.html`, the API map `docs/api/README.md`,
`docs/architecture/{database-migrations,data-model-roadmap,technical-implementation-guide}.md`,
`docs/project-structure.md`, `docs/integrations/{README,youtube-adapter-import,
instagram-adapter-import,bluesky-adapter-import}.md`, `backend/README.md` and
`backend/app/README.md`. No frontend files: the brand sign-in return (`brandOAuthRedirectUri`)
shipped with the frontend PR (#29).

In total, compared with `main`: 57 files (41 code and test files under `backend/`, 2 backend
READMEs, 12 docs, `AGENTS.md`, `.gitignore`).

**YouTube sign-in fixes (moved here from the frontend PR in review):**
`app/integrations/social_oauth/{config,youtube}.py` and `app/services/social_connection.py`. Without
`YOUTUBE_API_KEY` the pre-sign-in handle lookup is skipped and the channel comes from the Google
account that signed in (`YouTubeLookupNotConfigured`); `youtube.force-ssl` (captions) is requested
but optional (`YOUTUBE_OAUTH_OPTIONAL_SCOPES`), so transcripts are skipped without it. Tests:
`test_youtube_oauth.py` (3), `test_creator_api.py::test_youtube_oauth_works_without_an_api_key`.
