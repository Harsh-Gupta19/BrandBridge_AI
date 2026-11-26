# Brand setup & campaigns (D01 → D09)

Implementation guide for the brand side of BrandBridge: connecting a brand's social accounts,
the company profile, products and guidelines, the brand home, the campaign list and the
new-campaign flow.

| | |
|---|---|
| **Status** | Phase 1 (frontend) complete · Phase 2 (backend) not started |
| **Branch** | `feature/brand-campaign-setup` (not yet committed) |
| **Screens** | D01–D09 from *BrandBridge_PostLogin_Screens_v8.pdf* |
| **Data model** | *BrandBridge_Database_Tables_and_Columns_API_Mapping_V6.xlsx* (proposed migration `brand_presence`) |
| **Builds on** | Creator setup A03 → B09 (`docs/creator-setup/`) |
| **Last updated** | 14 October 2026 (review changes, §14) |

> **This is a living document.** Sections marked **Planned** describe the agreed contract that
> the backend phase will implement; revise them, and the *Revision history* at the end, when
> it lands.

---

## Contents

1. [What was built, in short](#1-what-was-built-in-short)
2. [Phases and status](#2-phases-and-status)
3. [Architecture](#3-architecture)
4. [Screens, routes and the calls they make](#4-screens-routes-and-the-calls-they-make)
5. [API contract (frontend ↔ backend)](#5-api-contract-frontend--backend)
6. [Data model mapping (V6)](#6-data-model-mapping-v6)
7. [Frontend code walkthrough](#7-frontend-code-walkthrough)
8. [Business rules](#8-business-rules)
9. [Social connect and real YouTube sign-in](#9-social-connect-and-real-youtube-sign-in)
10. [Running it locally](#10-running-it-locally)
11. [Testing and verification](#11-testing-and-verification)
12. [Known gaps and decisions to confirm](#12-known-gaps-and-decisions-to-confirm)
13. [Backend phase plan](#13-backend-phase-plan)
14. [Review changes (14 October 2026)](#14-review-changes-14-october-2026)
15. [Matching the V8 mockups for D05–D09](#15-matching-the-v8-mockups-for-d05d09)
16. [Backend phase (15 October 2026)](#16-backend-phase-15-october-2026)
- [A. File inventory](#a-file-inventory)
- [B. Revision history](#b-revision-history)

### Words used in this guide

| Term | Meaning |
|---|---|
| **Brand profile** | A `brand_profiles` row: the company a brand user sets up (one per user). |
| **Setup step** | One brand setup screen: `CONNECT_ACCOUNTS` (D01), `WHAT_WE_FOUND` (D02), `COMPANY` (D03), `PRODUCTS` (D04), `COMPLETE` ("Profile complete"). |
| **Section** | One of the three stepper / completeness groups: Connect, Company, Products & guidelines. Campaigns are not part of the profile. |
| **Complete profile** | Company and Products & guidelines both done. Required before any campaign can be created. |
| **Campaign step** | One new-campaign screen: `DESCRIBE` (D07), `CHECK_BRIEF` (D08), `SHORTLIST` (D09). |
| **Connection** | One attempt to connect a social account, stored in `social_connections` (same mechanism as creators). |
| **Profile kind** | Whose account a social account is: `CREATOR` or `BRAND` (`social_accounts.profile_kind`, new in V6). |
| **Mock mode** | `VITE_API_MOCKS` — the frontend answers some API calls in the browser (MSW) instead of the backend. |
| **Draft save** | A save with `draft: true`: writes fields without completing the step (autosave, "Save draft"). |

---

## 1. What was built, in short

- **Nine screens** for brand setup and campaign creation, following the v8 post-login designs:
  D01 Connect accounts, D02 What we found, D03 Company, D04 Products & guidelines, D05 Brand
  home, D06 Campaigns, D07 Describe, D08 Check the brief, D09 Shape the shortlist.
- **Shared components.** The social connect pieces built for creators (connect dialog, account
  row, connect hook, platform catalogue) and the setup shell (stepper, completeness card, footer,
  rail cards, source badge, two-column layout) were moved into shared folders and are now used
  by both the creator and the brand flow, driven by props (`profileKind`, `readsPosts`, …).
- **"Continue & Save" everywhere.** Every brand step saves through `PUT /brands/{id}` (or
  `POST /brands` the first time) with only its own sections; every campaign step saves through
  `PUT /campaigns/{id}`. The server moves the step on and recomputes completeness.
- **Progressive saving.** D03 saves as you type (draft saves); D04 saves each product as it is
  added or retired; D07 and D09 have "Save draft".
- **Pre-fill from accounts.** Connecting Instagram / YouTube / Bluesky fills only *empty*
  brand fields (name, logo, about, website, country), Instagram first, then YouTube, then
  Bluesky, and tags each with the account it came from ("From Instagram").
- **Brief reading.** D07 turns a plain-language brief into typed fields (budget, dates,
  deliverables, platforms, places, audience age, languages, follower floor, competitors), each
  with the words it came from and a confidence. Deterministic rules — no LLM (AGENTS.md rule 14).
- **Contract and mocks.** Typed API contracts for brands and campaigns, and in-browser mocks that
  behave like the planned backend so the whole journey can be reviewed before the backend exists.
- **Real YouTube sign-in** from the connect dialog, using the OAuth client in
  `backend/app/integrations/youtube/oauth/` (see §9), plus fixes found while testing it.

---

## 2. Phases and status

| Phase | Scope | Status |
|---|---|---|
| **1 · Frontend** | Screens D01–D09, shared components, API contract, mocks, frontend tests, browser walkthrough | **Done** (awaiting review) |
| 1a · Real sign-in | YouTube OAuth reachable from the dialogs; scope and lookup fixes in the backend | **Done** for YouTube · Instagram needs Meta keys |
| **2 · Backend** | Migration, `/brands` and `/campaigns` routes, services, repositories, adapters for `profile_kind`, brand OAuth return URLs, backend tests | **Done on a local database** (branch `feature/brand-campaign-backend`, awaiting local review) |
| 3 · Verification & docs | End-to-end against Supabase with real accounts; update this guide and the Build Manual | Docs updated; Supabase after the local review (§16) |

---

## 3. Architecture

Same modular monolith and layer rule as creator setup: **routes → services → repositories**.

```text
Browser (React, :5173)                        FastAPI (:8001 locally)            Supabase Postgres
───────────────────────                       ───────────────────────            ─────────────────
pages/dashboard/brand-setup/   D01–D04  ─┐    routes   endpoints/brands.py*      brand_profiles (+V6 cols)
pages/dashboard/brand-portal/  D05       │             endpoints/campaigns.py*   brand_products (+V6 cols)
pages/dashboard/campaigns/     D06–D09   │    services BrandService*             campaigns, campaign_requirements
                                         ├──►          CampaignService*          campaign_discovery_policy
services/Brands     brandService         │             brief reader*             campaign_competitor_policies
services/Campaigns  campaignService      │             SocialConnectionService   competitor_registry
services/Integrations integrationService─┘    repos    brand_repo*, campaign_repo* social_accounts (+profile_kind)
                                                       social_repo               social_connections
mocks/ (MSW, VITE_API_MOCKS)  ── answers brand/campaign calls until the * parts exist
```

`*` = planned for the backend phase. Social connections (start, poll, cancel, OAuth complete)
already exist and are shared with creators.

**Where the frontend code lives**

| Path | Role |
|---|---|
| `frontend/src/pages/dashboard/brand-setup/` | D01–D04 and the brand setup shell |
| `frontend/src/pages/dashboard/brand-portal/BrandPortalPage.tsx` | D05 Brand home |
| `frontend/src/pages/dashboard/campaigns/CampaignsPage.tsx` | D06 Campaigns (brand view) |
| `frontend/src/pages/dashboard/campaign-setup/` | D07–D09 and the new-campaign shell (same convention as `creator-setup/` and `brand-setup/`) |
| `frontend/src/components/setup/` | Shared by brand setup and the campaign flow: `Stepper`, `CompletenessCard`, `SetupRailColumns`, `MissingBrandSections` (styles reused from `creator-setup/`) |
| `frontend/src/features/brands/setup/` | Brand flow rules, catalogue, context hook, `useOAuthReturn` |
| `frontend/src/features/campaigns/` | Campaign flow rules, option lists, context hook |
| `frontend/src/services/{Brands,Campaigns}/` | Typed contracts and API clients |
| `frontend/src/mocks/` | `brandMock`, `brandSeeds`, `campaignMock`, `connectionMock` (brand connections), `handlers` |

Creator setup (`pages/dashboard/creator-setup/`, `features/creators/`, `services/Creators/`) is
reused, not moved: brand pages import its components; see §7.1.

---

## 4. Screens, routes and the calls they make

All routes are under `/dashboard` and need the **BRAND** role (see §8.6).

| Screen | Route | Calls | Tables written (backend phase) |
|---|---|---|---|
| A03 Setup hub (brand card) | `/home` | `GET /brands/me` (404 = not started) | — |
| **D01** Connect accounts | `/setup/brand/accounts` · dialog `/setup/brand/accounts/connect/{platform}` | `POST /integrations/{p}/connections`, poll `GET /integrations/connections/{id}`, `POST/PUT /brands` with `social_accounts`, `POST /brands/{id}/social-accounts` (add by handle), `DELETE /integrations/{p}/{account}` | `social_connections`; `social_accounts` (profile_kind = BRAND), `social_metric_snapshots`, `integration_sync_logs`, `brand_profiles` (pre-fill) |
| **D02** What we found | `/setup/brand/accounts/found` | `GET /brands/me/setup/found`, `PUT /brands/{id}` step `WHAT_WE_FOUND` | `brand_profiles` (progress) |
| **D03** Company | `/setup/brand/company` | `PUT /brands/{id}` step `COMPANY` (+ `draft: true` autosaves) | `brand_profiles` |
| **D04** Products & guidelines | `/setup/brand/products` | `PUT /brands/{id}` with `products` (draft per row, then the step), `POST /brands/{id}/documents`, publish = `PUT` with `publish: true` | `brand_products`, `documents` (+ `document_chunks`), `brand_profiles` |
| **Profile complete** (new, after D04) | `/setup/brand/complete` | publish = `PUT /brands/{id}` step `COMPLETE` with `publish: true` | `brand_profiles` |
| **D05** Brand home | `/brand-portal` | `GET /brands/me`, `GET /brands/me/dashboard`, `GET /campaigns?brand=me` | — |
| **D06** Campaigns | `/campaigns` (brand role) | `GET /campaigns?brand=me` | — |
| **D07** Describe | `/campaigns/new` (`?first=1` from "Profile complete") · `/campaigns/{id}/describe` | `POST /campaigns` (**409** until the profile is complete), then `PUT` step `DESCRIBE` with `read_brief` | `campaigns` (DRAFT → PARSED), `campaign_requirements` |
| **D08** Check the brief | `/campaigns/{id}/review` | `GET /competitors?q=`, `PUT` step `CHECK_BRIEF` with `check` (incl. `is_discoverable`) and `competitors` | `campaigns` (→ READY, `confirmed_at`, `is_discoverable`), `campaign_requirements`, `campaign_competitor_policies` |
| **D09** Shape the shortlist | `/campaigns/{id}/discovery` | `PUT` step `SHORTLIST` (+ `publish`) | `campaign_discovery_policy`, `campaigns` (→ PUBLISHED) |

### Screenshots

Not committed (review comment, 16 Oct): screenshots taken while testing stay local in
`docs/brand-setup/screens/` (git-ignored). The reference for each screen is the V8 mockup
(*BrandBridge_PostLogin_Screens_v8.pdf*, pages 35–40 for D05–D09).

---

## 5. API contract (frontend ↔ backend)

Source of truth: `frontend/src/services/Brands/types.ts` and `frontend/src/services/Campaigns/types.ts`.
The backend will mirror them in `backend/app/schemas/brand.py` and `campaign.py` (**Planned**).
All paths start with `/api/v1` and need `Authorization: Bearer <token>` from a **BRAND** user.

### 5.1 Brand profile — **Planned**

| Method | Path | Body | Returns · errors |
|---|---|---|---|
| GET | `/brands/me` | — | `BrandProfile` · **404** not started |
| POST | `/brands` | `BrandProfileWrite` | **201** created / **200** already existed |
| PUT | `/brands/{brand_id}` | `BrandProfileWrite` | `BrandProfile` · **403** not yours · **409** name taken / connection not finished · **422** publish below 60 % |
| GET | `/brands/me/setup/found` | — | `BrandFound` (D02) |
| POST | `/brands/{brand_id}/social-accounts` | `{platform, handle}` | `BrandProfile` (add by handle) |
| POST | `/brands/{brand_id}/documents` | multipart `file` (PDF ≤ 5 MB) | `BrandDocument` · **409** duplicate |
| GET | `/brands/me/dashboard` | — | `BrandDashboard` (D05) |

```jsonc
// D01 · after a connection finished (POST the first time, PUT afterwards)
{ "setup_step": "CONNECT_ACCOUNTS", "social_accounts": [{ "connection_id": "6f0c…" }] }
// D01 · skip connecting
{ "setup_step": "CONNECT_ACCOUNTS" }
// D03 · autosave while typing (does not complete the step)
{ "setup_step": "COMPANY", "draft": true, "profile": { "industry": "food_beverage" } }
// D03 · Save and continue
{ "setup_step": "COMPANY", "profile": { "brand_name": "Aurum Foods", "industry": "food_beverage",
  "website_url": "aurumfoods.in", "description": "Millet-first Indian snacks", "country_code": "IN",
  "city": "Mumbai, Maharashtra", "contact_name": "Ananya Rao", "contact_email": "ananya@aurumfoods.in",
  "gstin": "27ABCDE1234F1Z5", "default_payment_terms_days": 14 } }
// D04 · add / retire a product (draft), then Save and continue
{ "setup_step": "PRODUCTS", "draft": true, "products": [
  { "name": "Jaggery ragi chips, 90 g", "category": "snacks", "price_inr": 99, "status": "ACTIVE" },
  { "id": "b2…", "name": "Bajra puffs, 60 g", "category": null, "price_inr": null, "status": "RETIRED" } ] }
{ "setup_step": "PRODUCTS" }
// D04 · publish (allowed at ≥ 60 %)
{ "setup_step": "PRODUCTS", "draft": true, "publish": true }
```

`BrandProfile` returns: status, `setup_step`, `completed_steps`, `completeness {score,
publish_threshold, sections[]}`, every `brand_profiles` column below, `field_sources`,
`social_accounts` (with latest metrics), `products`, `documents`, `campaign_count`,
`is_discoverable`, `published_at`.

### 5.2 Campaigns — **Planned**

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/campaigns?brand=me&status=` | — | `CampaignSummary[]` (D06) |
| POST | `/campaigns` | `CampaignWrite` step `DESCRIBE` | `Campaign` (DRAFT, or PARSED with `read_brief`) |
| GET | `/campaigns/{id}` | — | `Campaign` |
| POST | `/campaigns` (409) | — | **409** "Finish your brand profile" when Company or Products & guidelines is not done |
| PUT | `/campaigns/{id}` | `CampaignWrite` | `Campaign` · **409** brief not read / not confirmed / unknown competitor |
| GET | `/competitors?q=` | — | `CompetitorEntry[]` from `competitor_registry` |

```jsonc
// D07 · Read my brief (Save draft sends read_brief: false)
{ "step": "DESCRIBE", "read_brief": true, "describe": { "title": "Diwali gifting — millet snack boxes",
  "product_id": "p1…", "raw_brief": "We're launching …", "preferred_platforms": ["INSTAGRAM"],
  "content_formats": ["INSTAGRAM_REEL"] } }
// D08 · Confirm and continue (PARSED → READY) — competitor rules and discoverability are set here
{ "step": "CHECK_BRIEF", "check": { "title": "…", "objective": "LAUNCH", "budget_min": 200000,
  "budget_max": 300000, "starts_on": "2026-10-20", "ends_on": "2026-10-30",
  "requirements": { "platforms": ["INSTAGRAM"], "content_types": ["INSTAGRAM_REEL","INSTAGRAM_STORY"],
    "geographies": ["Mumbai","Pune"], "languages": ["en","hi"], "target_age_min": 25,
    "target_age_max": 40, "min_followers": 20000, "category": null, "max_rate_inr": null,
    "physical_attendance": false, "attendance_city": null,
    "collaboration_model": "PAID", "strict_budget": false,
    "deliverables": [{ "content_type": "INSTAGRAM_REEL", "count": 3 },
                     { "content_type": "INSTAGRAM_STORY", "count": 2 }] },
    "is_discoverable": true },
  "competitors": [{ "competitor_id": "c-haldiram", "association_type": "PAID_PARTNERSHIP",
    "lookback_days": 90, "action": "EXCLUDE" }] }
// D09 · Publish and find creators (Save draft sends publish: false)
{ "step": "SHORTLIST", "discovery": { "mode": "ADJACENT", "enable_fairness_rerank": true },
  "publish": true }
```

### 5.3 Social connections — **Exists** (shared with creators), small change

`POST /integrations/{platform}/connections` now receives `profile_kind` (`CREATOR` | `BRAND`)
and `profile_id` instead of `creator_id`. The backend currently ignores both (accepted as extra
fields); the backend phase stores `profile_kind` on the connection so the right redirect URL and
import path are used.

### 5.4 Enumerations

| Enum | Values |
|---|---|
| `BrandSetupStep` | CONNECT_ACCOUNTS, WHAT_WE_FOUND, COMPANY, PRODUCTS, COMPLETE (was FIRST_CAMPAIGN) |
| `BrandSetupSection` | CONNECT, COMPANY, PRODUCTS (CAMPAIGN removed) |
| `BrandProfileStatus` | NOT_STARTED, DRAFT, PUBLISHED |
| `BrandProductStatus` | ACTIVE, RETIRED (V6 `BrandProductStatus`) |
| `DocumentIngestStatus` | PENDING, PROCESSING, READY, FAILED |
| `CampaignStatus` | DRAFT, PARSED, READY, PUBLISHED, PAUSED, CLOSED, ARCHIVED (V6) |
| `CampaignStep` | DESCRIBE, CHECK_BRIEF, SHORTLIST |
| `CampaignObjective` | AWARENESS, LAUNCH, SALES, CONTENT |
| `Deliverable` | INSTAGRAM_REEL, INSTAGRAM_STORY, INSTAGRAM_POST, YOUTUBE_VIDEO, YOUTUBE_SHORT, BLUESKY_POST |
| `DiscoveryMode` | CONVENTIONAL, ADJACENT, FRESH_TO_VERTICAL, NO_PREFERENCE (V6) |
| `CompetitorAssociation` / `CompetitorAction` | PAID_PARTNERSHIP, ANY_MENTION / EXCLUDE, FLAG |
| `ProfileKind` | CREATOR, BRAND (V6, reuses `InitiatedBy`) |
| `SocialAccountStatus` | VERIFIED, PUBLIC, **HANDLE_ONLY** (new: brand Instagram added by handle), SYNCING, EXPIRED, FAILED |

---

## 6. Data model mapping (V6)

From the *V6 Changes* sheet of the mapping workbook. **None of this is applied yet** — it is the
target of the backend phase. The workbook calls the migration `0010_brand_presence`, but `0010`
is taken by `0010_creator_setup`, so it becomes the next revision (e.g. `0011_brand_presence`).

### 6.1 Screen fields → columns

| Screen field | Table.column | Notes |
|---|---|---|
| Brand name | `brand_profiles.brand_name` | `uq_brand_name_ci` on `lower(brand_name)` → 409 |
| Logo | `brand_profiles.logo_uri` | Pre-filled from `profile_picture_url` / `thumbnails.high` / Bluesky avatar |
| What you make | `brand_profiles.description` | ≤ 280 chars on screen |
| Website | `brand_profiles.website_url`, `website_verified_at` | "Couldn't reach" warning until verified |
| Industry · City · Country | `industry`, `city`, `country_code` (CHAR 2, default `IN`) | "Other" stores the typed industry text in `industry` |
| Contact person · email | `contact_name`, `contact_email` | **Both required.** Never on the public brand page |
| GSTIN | `gstin` | `ck_brand_gstin_format` |
| You pay creators | `default_payment_terms_days` (SMALLINT, default 14) | `ck_brand_payment_terms` 0–120 |
| Completeness · publish | `completeness_score`, `is_discoverable`, `published_at` | Server-computed |
| Brand search | `search_tsv` (generated) | For creator search A04/A05 |
| Products | `brand_products.name, category, price_inr, status, retired_at` | `ck_brand_product_price`. `category` is a catalogue value or, with "Other", the brand's own text |
| Guidelines PDF | `documents` (`owner_type = BRAND`), `document_chunks` | "sections" = chunk count |
| Connected accounts | `social_accounts` with `profile_kind = BRAND`, `profile_id = brand_profiles.id` | Brand rows never get content items |
| Followers | `social_metric_snapshots` | One row per weekly refresh |
| Campaign name · brief | `campaigns.title`, `raw_brief` (stored verbatim) | |
| Product | `campaigns.product_id` | **Missing in V6** — see §12 |
| Budget · dates · objective | `campaigns.budget_min/max`, `starts_on/ends_on`, `objective` | Typed columns |
| Platforms · deliverables | `campaigns.preferred_platforms`, `content_formats`; `campaign_requirements.platforms`, `content_types` | |
| Places · languages · age · followers | `campaign_requirements.geographies`, `languages`, `target_age_min/max`, `min_followers` | |
| Deal · counts · strict budget | `campaign_requirements.collaboration_model`, `deliverables`, `strict_budget` (0018) | Confirmed on D08 with the rest; see "Campaign terms" below |
| Sure / Please check | `campaign_requirements.extraction_confidence` (JSONB) | `parser_version`, `parsed_at` on `campaigns` |
| Confirmed | `campaigns.confirmed_at`, `campaign_requirements.confirmed_by_user_id/confirmed_at` | |
| Preset · fairness | `campaign_discovery_policy.mode`, `enable_fairness_rerank`, `novelty_weight`, `diversity_lambda` | Weights kept in code |
| Competitor rules (D08) | `campaign_competitor_policies` → `competitor_registry` | |
| Discoverable (D08, Yes / No, default Yes) | `campaigns.is_discoverable` BOOLEAN NOT NULL DEFAULT TRUE | **Not in V6** — see §12 |

**Campaign terms (0018, D08).** Three optional fields in `check.requirements`, returned in
`requirements` on every campaign read:

| Field | Values | Rule |
|---|---|---|
| `collaboration_model` | `PAID`, `AFFILIATE`, `BARTER`, `GIFTING` or `null` | Anything else is a 422, including the old `BARTER_PLUS_FEE` (also refused in a creator's `collaboration_types`) |
| `deliverables` | `[{ "content_type": <deliverable>, "count": 1–20 }]`, at most 20 lines, one line per content type | A repeated content type or a count outside 1–20 is a 422 |
| `strict_budget` | `true` / `false` (default `false`) | `true`: no budget stretch, the limit is `max_rate_inr` |

`content_types` is kept in step with `deliverables`:
- deliverables sent: `content_types` (and `campaigns.content_formats`) become their distinct types;
- no deliverables (a client that only knows `content_types`): saved as before, `deliverables` stays `[]`;
- the page sends back the deliverables it was shown, unchanged, with edited `content_types`: the
  content types win, lines of removed types are dropped and a new type gets a count of 1.

Reading the brief again clears `deliverables` (the counts are confirmed again) and keeps the deal
model and `strict_budget`.

**Older content types.** Rows stored before the deliverable names hold `REEL`, `STORY`, `POST`,
`CAROUSEL`, `SHORT` or `VIDEO`. They are read as `INSTAGRAM_REEL`, `INSTAGRAM_STORY`,
`INSTAGRAM_POST`, `INSTAGRAM_POST`, `YOUTUBE_SHORT` and `YOUTUBE_VIDEO` (`app/core/content_types.py`,
which uses the rubric engine's table) in `requirements.content_types`, `content_formats` and the
matching loaders. Nothing stored is changed; writes accept current values only; an unknown value
is refused with its name.

**Older objective.** A stored `CONSIDERATION` is read as `AWARENESS` by the campaign API and by
scoring (same module). Nothing stored is changed until the brand confirms D08 again.

### 6.2 `social_accounts` change (from the brief and V6)

- `creator_id` **renamed** to `profile_id`; FK to `creator_profiles` dropped.
- New `profile_kind VARCHAR(8) NOT NULL DEFAULT 'CREATOR'` — existing rows become `CREATOR`.
- `external_account_id` nullable, with `ck_social_external_id` (only BRAND rows may be NULL — a
  brand Instagram added by handle).
- `ix_social_profile (profile_kind, profile_id)` replaces `ix_social_creator`;
  `ix_social_handle (platform, lower(handle))` and the partial unique `uq_social_handle_only`
  (handles unique only for accounts saved without a platform id).
- Triggers replace the FK: `trg_social_profile_check` (owner must exist) and cleanup triggers on
  `creator_profiles` / `brand_profiles` delete.
- Creator code changes only by the rename: `WHERE profile_kind = 'CREATOR' AND profile_id = :id`.

---

## 7. Frontend code walkthrough

### 7.1 Reusing creator setup (creator flow unchanged)

Creator setup is used as it is on `main`: its files are not moved or renamed and creator
behaviour does not change. Brand and campaign pages import its components; where a brand needs
something extra, the creator component gets an **optional** addition that creators never pass
(review comments, 16 Oct).

| Creator code (on `main`) | How brand / campaign reuse it | Change to the creator file |
|---|---|---|
| `creator-setup/RailCard`, `SetupFooter`, `SourceBadge` | Imported as they are | none |
| `features/creators/setup/catalog.ts` (`PLATFORMS`, `platformName`, `audienceText`) | Imported; `BRAND_PLATFORMS` (no Facebook) lives in `features/brands/setup/catalog.ts` | none |
| `services/Creators/types.ts` (`Platform`, `SocialAccount`, …) | Imported | + `SocialAccountStatus.HandleOnly` (brand Instagram added by handle) |
| `services/Integrations/types.ts` | Imported | + `ProfileKind`; optional `profile_kind`, `profile_id` on the start request |
| `features/creators/setup/useSocialConnect.ts` | Optional `brand` option: start for the brand profile, return to the brand dialog, save to the brand | + `brand` option, `brandOAuthRedirectUri`; one changed line (the parameter list) |
| `creator-setup/accounts/ConnectDialog.tsx` | Optional `brand` prop: profile-only progress (no posts step), brand "we read / we never" text | + `brand` prop; four lines now choose brand or creator text |
| `creator-setup/accounts/PlatformAccountRow.tsx` | Not changed. Brand has `brand-setup/accounts/BrandAccountRow` (no "Sync now"), reusing the creator's `AccountStatusBadge` and row styles | none |
| `creator-setup/SetupStepper`, `CompletenessMeter`, `SetupColumns` | Tied to creator sections, so brand and campaign use `components/setup/{Stepper,CompletenessCard,SetupRailColumns}`, **with the creator's SCSS modules**, not copies | none |

Brand-only additions: `features/brands/setup/useOAuthReturn.ts` (the sign-in result that came
back to a dialog URL, for that platform only, used once) and `hooks/useAutosave.ts`.

i18n: brand copy in `brandSetup.*`, campaign copy in `campaign.*`; shared screens use the
existing `creatorSetup.*` strings (no copies).

### 7.2 Brand setup (D01–D04)

- **`BrandSetupLayout`** loads `GET /brands/me` once, shows the header and the 3-section stepper
  (no section current on "Profile complete"),
  and passes `{profile, setProfile, reload, goToStep}` to the screen (`useBrandSetup`).
- **`useSaveBrandStep`** = `POST /brands` (no profile yet) or `PUT /brands/{id}`, then go to
  `nextBrandStep()`.
- **D01 `BrandConnectAccountsPage`** — `BrandAccountRow` per brand platform; the creator
  `ConnectDialog` with its `brand` option (profile and followers only); `AddByHandleDialog` (creates an empty brand
  first if needed); fallback card ("Add an account by handle", "Skip and type our details");
  footer reads **"Continue without connecting"** when no account is connected.
- **D02 `WhatWeFoundPage`** — table of the five pre-fillable fields with value, source badge or
  "Kept yours"; "Still to add" checklist; followers per account in the rail.
- **D03 `CompanyPage`** — order: Connected accounts, Your company, Contact & billing. Contact
  person and email are required; Industry "Other" shows a text box (stored as the industry).
  react-hook-form + zod; `useAutosave` sends only currently-valid
  fields with `draft: true`; logo checked for ≥ 200 × 200 px and ≤ 2 MB; GSTIN upper-cased and
  pattern-checked; connected-accounts card with Connect links into D01's dialog.
- **D04 `ProductsPage`** — inline add row, retire / bring back (each a draft save); PDF dropzone
  (type and size checked) with reading progress, polled while processing; publish card enabled at
  ≥ 60 %. The category list starts with **"Suggested from your accounts"**
  (`features/brands/setup/categorySuggestions.ts`), preselects the top one with a one-line reason,
  and ends with **"Other: type your own"** (free text, stored as the category). "Save and finish
  profile" goes to "Profile complete".
- **`ProfileCompletePage`** (`/setup/brand/complete`) — "Brand profile completed" (or the
  required sections still open, via `components/setup/MissingBrandSections`), publish card, then
  "Create your first campaign" / "Go to Brand Portal". Create is disabled until complete.

### 7.3 Campaigns (D05–D09)

- **`CampaignFlowLayout`** loads the brand (products) and, with an id, the campaign; shows the
  campaign 3-step stepper. If the brand profile isn't complete it shows **"Finish your brand
  profile first"** with the open sections instead of the form. The first campaign
  (`campaign_count = 0`) gets the heading "Your first campaign".
- **`useSaveCampaign`** = `POST /campaigns` or `PUT /campaigns/{id}`.
- **D07 `DescribePage`** — name, product, brief (word count; ≥ 15 words to read), platforms
  (toggle group with platform logos), deliverables; "Read my brief" shows a reading card with a
  progress bar; "Save draft" saves without reading.
- **D08 `CheckBriefPage`** — one row per extracted field: label, Sure / Please check, the
  source words, and an editable control; then **"Who counts as a competitor"**
  (`CompetitorRulesCard`: registry search, one rule per competitor, pre-filled from the brief)
  and a **Discoverable** row (Yes / No, default Yes) at the end of "Preferences and terms". Confirm saves all of it and
  is disabled with a reason until budget, dates and a deliverable are set.
- **D09 `ShortlistPage`** — preset radio cards and the fairness switch with a before/after line;
  after publishing, a discovery progress card that polls until the ranked list is ready.
- **D06 `CampaignsPage`** — tabs (All / Live / Drafts / Closed), search, funnel counts, row
  menu; drafts open at their step. Other roles keep the placeholder.
- **D05 `BrandPortalPage`** — finish-setup / ready-to-publish banner, four stats, "Waiting on
  you" (drafts and briefs to check), recent campaigns.
- **A03 `BrandSetupCard`** — real brand completeness and checklist; resumes at the next step.

### 7.4 Mocks (offline, review, tests)

| `frontend/.env.development.local` | Calls |
|---|---|
| `VITE_API_MOCKS=true` | Creator, brand, campaign and social-connection calls answered by the in-browser MSW mocks (sign-in simulated) |
| unset / `false` | Real backend (brand and campaign routes: branch `feature/brand-campaign-backend`) |

- `connectionMock.ts` — simulated **brand** connections (profile only, no posts). Creator
  connections stay in `creatorMock.ts`, unchanged.
- `brandMock.ts` — brand profiles in `localStorage`; pre-fill order, `field_sources`,
  completeness, drafts, publish threshold, unique names, add by handle, document reading.
- `campaignMock.ts` — campaigns in `localStorage`; the deterministic **brief reader**
  (`readBrief`), competitor registry, status transitions, discovery timer.
- `handlers.ts` — `main`'s creator handlers unchanged, with brand and campaign handlers in
  front. A brand connection handler answers only brand connections; anything else falls through
  to the creator handlers.

Mock data lives only in the browser; clearing site data resets it.

---

## 8. Business rules

### 8.1 Step order

`CONNECT_ACCOUNTS → WHAT_WE_FOUND → COMPANY → PRODUCTS → COMPLETE ("Profile complete")`.
- Campaigns (D07–D09) are **not** setup steps. They open only once the profile is complete
  (Company and Products & guidelines done); the server refuses `POST /campaigns` before that.
- A stored `setup_step` from before this change (`FIRST_CAMPAIGN`) resumes at `COMPLETE`.
- `WHAT_WE_FOUND` is skipped when no account is connected.
- Unlike creators, a brand **may skip connecting** (V8: "a brand that skips connecting can still
  publish"); every later step opens once a brand profile exists.
- Saving a step adds it to `completed_steps` and moves `setup_step` forward, never back.
  Draft saves do neither.

### 8.2 Completeness and publishing

| Section | Weight | Required for a complete profile | Done when | In progress when |
|---|---|---|---|---|
| Connect accounts | 15 % | no (a brand may skip) | ≥ 1 social account | — |
| Company | 50 % | yes | the fields D03 requires — brand name, industry, city, contact person, contact email (`COMPANY_REQUIRED_FIELDS`) — set **and** the step saved. Website, description, logo and GSTIN are optional | any of those set |
| Products & guidelines | 35 % | yes | ≥ 1 active product **and** the step saved | a product or a document exists |

Campaigns no longer count towards completeness (was 10 / 35 / 25 / 30 % with "First campaign").
In progress counts half. **Publishing needs 60 %**; below that the server refuses (`422`, mock
`409`). Publishing sets `is_discoverable` and `published_at`.

### 8.3 Pre-fill from connected accounts

| Field | Instagram | YouTube | Bluesky |
|---|---|---|---|
| Brand name | `name` | `snippet.title` | `displayName` |
| Logo | `profile_picture_url` | `thumbnails.high` | `avatar` |
| What you make | `biography` | `snippet.description` | `description` |
| Website | `website` (if returned) | — | — |
| Country | — | `snippet.country` | — |

Only empty fields are filled, in the order Instagram → YouTube → Bluesky; a later account only
replaces a value from a lower-priority account. A field the brand typed is marked `BRAND` and
never overwritten. Profile fields are read once, at connect; followers refresh weekly (planned).
Brand accounts never get content sync or matching.

### 8.4 Validation

- GSTIN: `^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$`. Payment terms: on delivery, 7, 14,
  30, 45, 60, 90 days (allowed 0–120).
- Brand name unique ignoring case (409 → "ask to claim").
- Logo ≥ 200 × 200 px, ≤ 2 MB, PNG/JPG/WebP. Guidelines: PDF ≤ 5 MB; duplicate file → 409.
- Company: contact person and contact email required; Industry "Other" needs the typed industry.
- Products: name required and unique within the brand; price a rupee amount or empty; category
  "Other" needs the typed category (≤ 80 characters).
- Campaign brief ≥ 15 words to read, ≤ 4 000 characters. D08: budget min ≤ max, start ≤ end,
  age min ≤ max; confirm needs a budget, both dates and ≥ 1 deliverable.

### 8.5 Brief reading and the shortlist

- **Reader `brief-rules-0.1`** (mock now, backend later): regex/keyword rules for objective,
  budget (₹ ranges, lakh/k/crore), dates (day ranges, months, Diwali), deliverables, platforms
  (named, ticked, or implied — "Reel" → Instagram), cities / tier-2, audience age (needs an age
  word, so "20 to 30 October" is not an age), languages, follower floor, competitor names.
- Each field carries `confidence` and `source_span`; **≥ 0.85 shows "Sure"**, below "Please
  check"; nothing found shows "Not in your brief — please fill in".
- Competitors named in the brief become default policies (`PAID_PARTNERSHIP`, 90 days,
  `EXCLUDE`), editable on **D08** next to what was read, and saved with the confirmation.
- `is_discoverable` (D08, default **yes**): whether creators can find the campaign on their own.
  No: only creators the brand invites from the shortlist see it. Every collaboration still needs
  the brand's approval (rule 17).
- **Product category suggestions** (D04, `categorySuggestions.ts`): deterministic keyword rules
  (rule 14) over the product name, then what the connected accounts said (bio/description, brand
  and account names), then the industry; up to three, best first. The backend can later return
  the same list from the stored account data or an embedding model.
- Presets → weights (kept in code): Conventional 0.05 / 0.10, Adjacent 0.20 / 0.25, Fresh to
  vertical 0.40 / 0.30, No preference 0.15 / 0.20 (novelty / diversity). Fairness on by default.
- Status: `DRAFT` → read → `PARSED` → confirm → `READY` → publish → `PUBLISHED` (discovery runs;
  mock: 20 s, 24 matches). Nothing reaches a creator before a person confirms (rule 17).

### 8.6 Roles

All brand routes need the BRAND role. A signed-in account without it now sees "This part is for
brand accounts" with a way home (previously it was silently sent to home). Adding a role to an
existing account needs `POST /users/me/roles` (A01), not built yet — register with Brand ticked.

---

## 9. Social connect and real YouTube sign-in

### 9.1 How a brand connect runs (YouTube)

1. D01 → **Connect YouTube** → handle → **Continue to YouTube**. A blank tab opens inside the click.
2. `POST /integrations/youtube/connections` (`profile_kind: BRAND`) → `social_connections` row,
   PKCE verifier encrypted, Google consent URL → the tab goes to Google.
3. The person approves. Google redirects the tab to `YOUTUBE_OAUTH_REDIRECT_URI` with `code` and
   `state`; that page posts them to `/integrations/youtube/oauth/complete`, tells the original tab
   and closes.
4. The original tab polls the connection (authorizing → reading → done) and shows progress.
5. On DONE it saves `{setup_step: CONNECT_ACCOUNTS, social_accounts: [{connection_id}]}` to the
   brand profile.

### 9.2 Changes made while getting real sign-in to work

| Problem found | Fix |
|---|---|
| A stopped Vite task left a mocks-on server on :5173; the restart moved to :5174 silently, so the browser kept showing demo data | Killed the stray processes; start with `npm run dev -- --strictPort` |
| Real sign-in needed backend fixes | Moved out of this frontend PR (review comment 5): `YouTubeLookupNotConfigured` (no `YOUTUBE_API_KEY` → channel from sign-in) and optional `youtube.force-ssl` now ship with the backend branch |
| An Instagram dialog showed a YouTube error | The sign-in result now goes only to its own platform's dialog, once (`useOAuthReturn`) on brand pages. The creator page is unchanged; the same fix can be a separate creator PR |
| Root `.env` lacked the OAuth settings added in `.env.example` | Appended them (values the team must supply left empty); generated a local `SOCIAL_TOKEN_ENCRYPTION_KEY` |

### 9.3 Configuration (root `.env`, git-ignored)

| Variable | Value now | Needed for |
|---|---|---|
| `YOUTUBE_CLIENT_SECRET_FILE` | `backend/app/integrations/youtube/oauth/client_secret_web.json` | Google sign-in (present) |
| `YOUTUBE_OAUTH_REDIRECT_URI` | `http://localhost:5173/dashboard/setup/creator/accounts/connect/youtube` | Must also be an *Authorized redirect URI* on the Google client |
| `YOUTUBE_API_KEY` | empty (optional now) | Pre-checks the handle before sign-in |
| `SOCIAL_TOKEN_ENCRYPTION_KEY` | generated locally | Encrypts the PKCE verifier and tokens |
| `INSTAGRAM_APP_ID` / `_SECRET` | **empty** | Instagram sign-in (Meta Business Login app) |
| `INSTAGRAM_API_VERSION`, `_OAUTH_REDIRECT_URI`, `_OAUTH_SCOPES` | `26.0`, creator connect URL, `instagram_business_basic` | Instagram sign-in |

Google also needs the signing-in account added as a **test user** while the app is unpublished.
`client_secret.json` and `token.json` in the same folder belong to an older desktop flow and are
not used by the app.

### 9.4 Current limits

- Google returns to the **creator** connect URL, so the account testing a brand connect also needs
  the creator role (the demo account has both). Phase 2 adds per-kind redirect URLs:
  `…/setup/brand/accounts/connect/{youtube|instagram}`.
- Instagram cannot connect until the Meta keys are set.
- The real backend still reads posts for a brand connection (creator behaviour); phase 2 makes
  brand reads profile-only.

---

## 10. Running it locally

```bash
# Backend. Port 8001 on this machine. The root .env points DATABASE_URL at Supabase; until
# migration 0011 is on Supabase, run against the local Postgres instead (an environment
# variable wins over .env):
cd backend && source .venv/Scripts/activate      # Windows Git Bash
export DATABASE_URL=postgresql+psycopg://brandbridge:brandbridge@localhost:5432/brandbridge
alembic upgrade head                              # local database only
python -m scripts.seed_review_data                # review accounts (refuses non-local hosts)
uvicorn app.main:app --port 8001

# Frontend — VITE_API_* come from frontend/.env.development.local
cd frontend && npm install
npm run dev -- --strictPort                         # http://localhost:5173
```

`frontend/.env.development.local`:

```ini
VITE_API_BASE_URL=http://localhost:8001
VITE_API_PREFIX=/api/v1
VITE_API_MOCKS=false       # false = real backend (brand routes on this branch) · true = mocked
```

Review accounts (password `BrandTest2026`), from `backend/scripts/seed_review_data.py`:
`brand.noaccount@example.com` (setup not started), `brand.connected@example.com` (Instagram and
YouTube @greenleaf.snacks connected, resumes at D02) and `brand.live@example.com` (Aurum Foods,
published, three products, four campaigns). With the real backend, D06 shows 0 matched / invited
/ signed and D05 has no creator decisions: those need matching, proposals and collaborations,
which come in later phases. The mock modes still show the sample numbers.

Demo account (both roles): `demo.brand@example.com` / `BrandDemo2026`.

**Windows note:** stop dev servers from the terminal that started them. If a port stays busy
after stopping, check `netstat -ano | findstr :5173` and end the leftover `node` / `python`
process — otherwise a restart may silently serve an old build.

---

## 11. Testing and verification

### 11.1 Automated

| Suite | Result |
|---|---|
| Frontend `npm run lint` | 0 warnings |
| Frontend `npm test` (Vitest) | **68 / 68** (14 Oct: + refused campaign before a complete profile, + 3 category-suggestion tests in `tests/categorySuggestions.test.ts`; lifecycle test now sets competitors and `is_discoverable` on D08) — 12 new on 13 Oct: `tests/brandSetupFlow.test.ts` (10: flow rules, pre-fill order and "kept yours", creator connection refused, drafts, 60 % publish, retire, unique name, add by handle, brief reading, campaign lifecycle) and `tests/home.test.tsx` (+1 brand card); existing creator tests updated for the shared components |
| Frontend `npm run build` | succeeds |
| Backend `tests/unit/test_creator_api.py` | 18 / 18 — new: YouTube sign-in without an API key |
| Backend `tests/unit/test_youtube_oauth.py` | 3 new pass (optional `force-ssl`, `youtube.readonly` still required, transcripts skipped). 3 older tests in this file and 1 in `test_youtube_social_data_adapter.py` fail as before this work (listed in the creator-setup guide, §13) |

### 11.2 Browser walkthroughs (Playwright, real Chromium)

| Walkthrough | Result |
|---|---|
| Full brand flow, mocks: register → D01 connect Instagram + YouTube (progress, done), Bluesky by handle → D02 → D03 (validation errors, autosave) → D04 (product, retire, PDF read) → D07 (validation, read) → D08 → D09 (preset, competitor) → publish → discovery done → D06 → D05 → publish brand → A03; dark theme | All screens and dialogs pass; screenshots in `screens/` |
| No social account: D01 "Continue without connecting" → D03 → D04 → D07 → D08 → D09 → publish | Passes |
| Creator regression after the refactor: B01 Bluesky lookup → B02 | Passes |
| Creator-only account opening Brand Portal | Shows "This part is for brand accounts" |
| 14 Oct review changes: D03 order, required contact, Industry "Other" → D04 suggested category and "Other: type your own" → campaign gate before the profile is complete → Profile complete → D07 → D08 competitor rules + Discoverable → D09; dark theme | Passes; screenshots updated in `screens/` |

Backend (15 Oct 2026, local): `pytest tests/unit` 208 passed. New: `test_brand_api.py` (11),
`test_brand_setup_rules.py` (5), `test_campaign_api.py` (4), `test_brief_reader.py` (4); the
migration contract expects head `0011_brand_presence`. The 33 failures are the YouTube /
Instagram adapter tests that fail the same way on `main`. Migration 0011 run up → down → up on
local Postgres 16 with `alembic check` clean. Frontend `npm test` 76 / 76.

### 11.3 Still to verify (phase 2/3)

Real YouTube sign-in completing for a brand and the details saved to Supabase; Instagram with
Meta keys; every step persisted to Supabase tables; publish and brand search.

---

## 12. Known gaps and decisions to confirm

| # | Item | Proposal |
|---|---|---|
| 1 | `draft: true` on `PUT /brands` (autosave / Save draft) is not in the brief | Keep — needed so typing doesn't complete a step |
| 2 | `campaigns.product_id` is used by D07 but missing from the V6 columns | Add `product_id UUID NULL → brand_products.id` in the migration |
| 3 | Registering a brand already creates `brand_profiles` (brand name required at sign-up) | Treat it as `NOT_STARTED` until D01 is saved, like creators |
| 4 | Brief reading is rule-based | Keep for v1 (rule 14); an LLM fallback can sit behind the same output later |
| 5 | Logo travels as a data URL | Upload endpoint / storage in phase 2 |
| 6 | Guidelines ingestion (pages, chunks) is simulated | Real upload + chunking with the RAG module in phase 2 |
| 7 | D05 numbers (spend, signed, CPM) are zeros | Real `/brands/me/dashboard` once collaborations exist |
| 8 | D06 row actions Duplicate / Close / Archive show "coming" | Phase 2 |
| 9 | D09 → E01 ranked list not built | Next flow (E01–E05) |
| 10 | Adding a role to an existing account | `POST /users/me/roles` (A01) |
| 11 | Brand/campaign data lives in the browser in mock modes | Goes away with phase 2 |
| 12 | QA users created in Supabase `users`: `qa.brand.*@example.com`, `qa.creator.*@example.com`, `demo.brand@example.com`, and the two review accounts in §14.2 | Delete when no longer needed |
| 13 | `campaigns.is_discoverable` (D08) is not in V6 | Add `is_discoverable BOOLEAN NOT NULL DEFAULT TRUE` to `campaigns` in the migration; creator-side campaign search filters on it |
| 14 | `BrandSetupStep` loses `FIRST_CAMPAIGN`, gains `COMPLETE`; `BrandSetupSection` loses `CAMPAIGN` | Backend enums and completeness weights (15 / 50 / 35) follow the frontend |
| 16 | `exclusivity_days` / `exclusivity_scope` (D08) are not in V6 | Add to `campaign_requirements` (or keep as one `mandatory_constraints` entry) — decide in the migration |
| 18 | D05 "Waiting on you" and "This quarter" need proposals and collaborations (not built) | Seeded for `brand.live@example.com`; real data with flows E–F |
| 19 | `main` now sends `redirect_uri` from the browser, and the backend accepts only the creator connect path (`CONNECT_DIALOG_PATH`) | Brands sign in through `/dashboard/setup/creator/accounts/connect/{platform}` for now; the brand phase adds `/dashboard/setup/brand/accounts/connect/{platform}` to the backend and registers it with Google / Meta |
| 15 | Product category suggestions run in the browser | Move to `GET /brands/me/category-suggestions` (same output) when stored account data is richer |

---

## 13. Backend phase plan

Order of work for phase 2 (each with tests in `backend/tests/unit`, per AGENTS.md):

1. **Migration `0011_brand_presence`** (V6 DDL, renumbered): `brand_profiles` columns and
   constraints, `uq_brand_name_ci`, `ix_brand_search`, `ix_brand_discoverable`;
   `brand_products.price_inr/status/retired_at`; `social_accounts` rename + `profile_kind` +
   triggers; `collaborations.paid_at`; `campaigns.product_id`; `social_connections.profile_kind`.
   Up → down → up on local Postgres, autogenerate clean, then Supabase; update
   `test_migration_contract.py`.
2. **Models** for the new columns; `SocialAccount.creator_id → profile_id` (+ `profile_kind`) and
   every creator query updated to `profile_kind = 'CREATOR'`.
3. **Adapters** (`youtube`, `instagram`, `bluesky` `social_data_adapter.py`): write `profile_id` /
   `profile_kind`; brand imports write the account, a follower snapshot and a sync log — **no**
   content items.
4. **Schemas** `brand.py`, `campaign.py` mirroring §5.
5. **Repositories** `brand_repo.py`, `campaign_repo.py` (all SQL).
6. **Services** `BrandService` (save sections, pre-fill, completeness, publish, found, add by
   handle, documents), `brand_setup.py` rules (mirror of `brandSetupFlow.ts`), `CampaignService`
   (steps, status transitions, confirm, policies), `brief_reader.py` (port of `readBrief`).
7. **Routes** `endpoints/brands.py`, `endpoints/campaigns.py` (BRAND role, 403/404/409/422 mapping).
8. **Social connections**: store `profile_kind`; per-kind redirect URIs
   (`YOUTUBE_OAUTH_REDIRECT_URI_BRAND`, `INSTAGRAM_OAUTH_REDIRECT_URI_BRAND`) and Google/Meta
   registration; brand reads profile-only.
9. **Frontend**: drop `brands` mock mode for brand calls; keep mocks for offline work.
10. **Verify** end to end on Supabase with real accounts; update this guide (§2, §5, §6, §11) and
    append the changes to *BrandBridge_Build_Manual.pdf*.

---

## 14. Review changes (14 October 2026)

Requested after the first frontend review; all frontend, mocks and tests updated.

| # | Request | What changed |
|---|---|---|
| 1 | D03: Connected accounts first, then Your company, then Contact & billing | Card order in `CompanyPage` |
| 2 | Contact person and contact email mandatory | zod rules + error slots; Company is "done" only with both (mock completeness too) |
| 3 | Industry "Other" → type it | Text box under the select; the typed text is saved as `industry`; reopening shows "Other" + the text |
| 4 | AI-driven product category, with an own-category option | "Suggested from your accounts" group (deterministic, §8.5), top suggestion preselected with its reason; "Other: type your own". An industry typed under "Other" is itself suggested (e.g. "Pet Care"); with nothing to go on, the list says how to get suggestions |
| 5 | Brand profile completion independent of campaigns | Sections 15 / 50 / 35 %, `FIRST_CAMPAIGN` → `COMPLETE` ("Profile complete" screen), campaign flow gated on a complete profile (UI + 409) |
| 6 | D08 "is discoverable", default yes | **Discoverable** row (Yes / No, default Yes) in "Preferences and terms" → `campaigns.is_discoverable` |
| 7 | Competitor rules on D08, not D09 | `CompetitorRulesCard` moved to D08 and saved with `CHECK_BRIEF`; D09 keeps presets and fairness |

---

### 14.1 Fixes after the first look (14 October 2026)

- **"Your profile isn't complete yet" with everything typed:** Company "done" still needed website
  and description, which D03 treats as optional. Completeness now uses exactly D03's required
  fields; Website and "What you make" are labelled "(optional)"; the "still to do" list names the
  missing fields (or says to press Save and continue).
- **No suggested categories:** there was nothing to suggest from (no account, no description, an
  industry outside the catalogue, no product name yet). The typed industry is now a suggestion,
  the group is called "Suggested for you", and the empty case explains how to get suggestions.
- **D07 example brief looked like an auto-brief for the wrong product:** the placeholder was a
  fixed ragi-chips example. It is now marked "For example:" and written around the selected
  product and the brand's city (`exampleBrief()` in `campaignFlow.ts`); "Start from this example"
  copies it into the box as an editable draft. The campaign-name placeholder follows the product
  too. A test checks the brief reader understands the example.

### 14.2 Review accounts (password `BrandTest2026`, BRAND role)

| Account | What it shows |
|---|---|
| `brand.noaccount@example.com` | Starts empty: D01 "Continue without connecting", every field typed by hand |
| `brand.connected@example.com` | Instagram and YouTube (@greenleaf.snacks) already connected and verified the first time brand setup opens; resumes at D02 with brand name, description and website (from Instagram) and country (from YouTube) pre-filled and badged; followers in the rail; "Snacks" suggested on D04. Seeded in `mocks/brandSeeds.ts` through the normal pre-fill rules (mock modes only) |

Mock data lives in the browser: to see the connected seed again, clear site data or use a private
window.

---

## 15. Matching the V8 mockups for D05–D09

Second review: the screens were missing parts of the V8 mockups. All added; frontend and mocks
only, with the contract additions listed so the backend can follow.

| Screen | Added |
|---|---|
| **D07** Describe | "Describe it" card; product hint ("Finds creators for this product…"); "Optional, if you already know" card for platforms and deliverables; rail: **What happens next** (read → confirm → match), **If we can't read it automatically**, **A good brief says**; "Takes about 5 seconds". |
| **D08** Check the brief | Status badge "Not confirmed · nothing is matching yet"; **Who can be matched** (must-haves: where, languages, max per creator, goes live, audience age, platforms, minimum followers — "Not set" with the no-floor note); **“Preferred” is ambiguous → Add English**; **Preferences and terms**: **Creator categories**, **Rules creators follow** (add/remove), **Exclusivity** (days, against whom), objective, total budget, deliverables ("From you" when ticked on D07); rail: **Nothing has happened yet**, **How we decide what to check**, **Your brief, word for word** with the read words highlighted (green sure, amber please check). Competitor rules default to **Flag**, 180 days, with the "flag, don't leave out" note. **Discoverable** (Yes / No, default Yes) is the last row of "Preferences and terms". |
| **D09** Shape the shortlist | *Reverted at the user's request* to the earlier page: four preset cards, the fairness switch and its before/after line. The mockup version (list sizes, OFF/ON panels, "When you publish" from a pool of 640 test creators) was removed because its numbers were not meaningful for small lists. Competitor rules stay on D08. |
| **D06** Campaigns | Import brief (.txt/.md → D07 pre-filled); tab counts; filter, **Product** and **sort** selects; columns State · Matched · Invited · Signed · Window · **Budget used** (amount of total + bar); per-row **Open / Review / Results** button and menu; footer ("Matched only counts…", page); three explainer cards. |
| **D05** Brand home | Date and brand name; **Invite teammates**; four stats (**Needs your decision**, **Live campaigns**, **Active collaborations**, **Budget left**); **Needs attention** (oldest unconfirmed brief → Check and confirm); campaigns table with View all; **Waiting on you** (avatar, match %, Review / Review draft / Check and confirm); **This quarter** (spent of budget, cost per 1,000 views, invitations accepted, best views). |

**Brief reader additions** (`brief-rules-0.1`, deterministic): short month names and ranges across
months ("12–26 Oct", "28 Oct to 3 Nov"); max per creator ("max 18k per creator") kept apart from
the total; hedged budgets ("around 3 lakh") and preferences ("Marathi or Hindi preferred") marked
Please check; states (Maharashtra…); creator categories from the brief, or from the product's
category when the brief names none; rules ("no miracle claims", "must be honest about health",
"vegetarian only"); exclusivity ("30 days exclusivity against other millet brands").

**Contract additions**: `CampaignRequirements` gains `preferred_categories`, `mandatory_constraints`
(both in V6 `campaign_requirements`), `exclusivity_days`, `exclusivity_scope` (not in V6, §12);
`ExtractedField` gains `max_rate`, `categories`, `rules`, `exclusivity`; `CampaignSummary` gains
`product_id`;
`BrandDashboard` gains `active_collaborations`, `active_collaborations_detail` and `quarter`;
`PendingDecision` gains `CAPTION`, `creator_name`, `match`. Status labels: PARSED = "Draft — not
confirmed", READY = "Confirmed — not live".

**Review account** `brand.live@example.com` (password `BrandTest2026`): Aurum Foods, published, with
the mockup's four campaigns (Millet Munchies — Diwali and Ragi chips — always on live, Jowar
relaunch waiting to be confirmed, Monsoon snack box closed), three creators waiting on a decision
and this quarter's numbers. The connected review account now uses @greenleaf.snacks so the two
brand names don't clash in one browser.

Tests: `tests/briefReader.test.ts` (6) — the mockup brief read field by field, short months,
product-category fallback.

---

## 16. Backend phase (15 October 2026)

Full detail of every backend change (tables, columns, services, routes, tests, decisions):
[BACKEND_IMPLEMENTATION.md](BACKEND_IMPLEMENTATION.md).

Branch `feature/brand-campaign-backend`, up to date with `main` (frontend PR #29 merged); it
changes no frontend files. Main commits (full log in the implementation guide, §14):

| # | Commit | What |
|---|---|---|
| 1 | Migration and models | `0011_brand_presence` (§13 item 1); `social_accounts.creator_id` → `profile_id` + `profile_kind`, kept as a `creator_id` synonym so creator code is unchanged |
| 2 | Brand profile API | `app/schemas/brand.py`, `services/brand.py`, `services/brand_setup.py`, `repositories/brand_repo.py`, a brand pipeline in each of `adapters/{youtube,instagram,bluesky}/social_data_adapter.py`, `endpoints/brands.py` |
| 3 | Campaign API | `schemas/campaign.py`, `services/campaign.py`, `services/brief_reader.py`, `repositories/campaign_repo.py`, `endpoints/campaigns.py` |
| 4 | Brand sign-in return | Brands come back to `/dashboard/setup/brand/accounts/connect/{platform}`; the API accepts the dialog matching `profile_kind` (`CONNECT_DIALOG_PATHS`) |
| 5–7 | Review data and docs | `backend/scripts/seed_review_data.py`; this section; *As built* notes in the Build Manual (API catalogue 6.2, 6.3) |
| — | YouTube sign-in fixes | Moved here from the frontend PR in review: sign-in works without `YOUTUBE_API_KEY`, and `youtube.force-ssl` (captions) is optional |

How it differs from the original Build Manual design:

- One save per screen (`PUT /campaigns/{id}` with `step`) instead of separate `parse-brief`,
  `confirm-requirements`, `discovery-policy`, `competitor-policy` and `publish` routes, the same
  pattern as creator setup.
- The brief is read by deterministic rules (`brief-rules-0.1`, a port of the mock's
  `readBrief`; keep both in step). An LLM parser can replace it later behind `read_brief`.
- `discovery_running` is true while a published campaign has no `match_scores` yet. Matching is
  not built, so it stays on for now.
- D06 funnel numbers come from `match_scores`, `proposals` and `collaborations`.

Rollout: the backend PR is reviewed first; then, in one agreed window, back up Supabase,
`alembic upgrade head`, squash-merge, redeploy the Azure backend and fill
`competitor_registry`. Migrating Supabase before the merge would break creator setup for
everyone, because `0011` renames `social_accounts.creator_id`. Full runbook:
[BACKEND_IMPLEMENTATION.md](BACKEND_IMPLEMENTATION.md) §12.

---

## A. File inventory

Uncommitted on `feature/brand-campaign-setup`: 49 tracked files changed (+2 360 / −1 008 lines),
Creator setup is unchanged (§7.1); the brand and campaign code is new.

**New — brand and campaign**

| Area | Files |
|---|---|
| Contracts & clients | `services/Brands/{types,brandService}.ts`, `services/Campaigns/{types,campaignService}.ts` |
| Flow rules | `features/brands/setup/{brandSetupFlow,catalog,categorySuggestions,useBrandSetup,useOAuthReturn}.ts`, `features/campaigns/{campaignFlow,campaignDisplay,competitorRules,useCampaignFlow}.ts` |
| Brand pages | `pages/dashboard/brand-setup/{BrandSetupLayout,BrandSetupColumns,BrandCompletenessMeter,OtherValueDialog}.tsx`, `accounts/{BrandConnectAccountsPage,BrandAccountRow,AddByHandleDialog,WhatWeFoundPage}.tsx`, `company/CompanyPage.tsx`, `products/ProductsPage.tsx`, `complete/ProfileCompletePage.tsx` (+ `.module.scss`) |
| Campaign pages | `pages/dashboard/campaign-setup/{CampaignFlowLayout,DescribePage,CheckBriefPage,CompetitorRulesCard,ShortlistPage}.tsx` (+ `.module.scss`); placeholders replaced in `campaigns/CampaignsPage.tsx` (D06), `brand-portal/BrandPortalPage.tsx` (D05), `home/BrandSetupCard.tsx` |
| Shared by brand and campaign | `components/setup/{Stepper,CompletenessCard,SetupRailColumns,MissingBrandSections}.tsx`, `components/RequiredMark.tsx`, `hooks/useAutosave.ts` |
| Mocks | `mocks/{brandMock,brandSeeds,campaignMock,connectionMock}.ts`; brand and campaign handlers added to `mocks/handlers.ts` |
| Tests | `tests/{brandSetupFlow,briefReader,categorySuggestions}.test.ts`, `tests/fixtures/brandProfile.ts`; `tests/home.test.tsx` (brand card) |

**Changed outside the brand and campaign folders** (each one needed by the flow):

| File | Why |
|---|---|
| `app/{navigation,paths}.ts` | Brand setup and new-campaign routes (additions only) |
| `i18n/en.ts` | `brandSetup.*`, `campaign.*`, `common.required`; brand home card copy; "(optional)" removed from sign-up labels now that required fields are marked |
| `pages/{login,register}/*Page.tsx` | Red `*` on required fields (`RequiredMark`), as requested; additions only |
| `pages/dashboard/home/HomePage.tsx` | Loads the brand profile for the brand card |
| `services/Creators/types.ts`, `services/Integrations/types.ts`, `features/creators/setup/useSocialConnect.ts`, `creator-setup/accounts/ConnectDialog.tsx` | Optional brand additions only (§7.1) |
| `.gitignore`, `docs/README.md` | Keep token dumps and local screenshots out of git; link this guide |

**Local only (git-ignored)**: root `.env` (OAuth settings appended), `frontend/.env.development.local`.

---

## B. Revision history

| Date | Version | Change |
|---|---|---|
| 16 Oct 2026 | 0.1.5 | PR review: creator setup restored exactly as on `main` and reused instead of moved (§7.1); new-campaign pages in `pages/dashboard/campaign-setup/`; shared types and enums left in `services/Creators/types.ts`; backend sign-in fixes, the mock runner, route-guard and `VITE_API_MOCKS=brands` changes taken out of this PR; screenshots no longer committed. |
| 13 Oct 2026 | 0.1 | Phase 1 (frontend) complete; real YouTube sign-in reachable; backend plan. |
| 15 Oct 2026 | 0.1.4 | Mandatory fields marked with a red * (`components/RequiredMark`) across sign-in, sign-up, brand and creator setup and the campaign pages; "(optional)" removed from labels; Industry and Product category "Other" now open a dialog (`brand-setup/OtherValueDialog`) instead of an inline text box. |
| 14 Oct 2026 | 0.1.3 | D09 reverted to the earlier page (no test creator pool, no discovery preview); Discoverable moved into D08's "Preferences and terms". |
| 14 Oct 2026 | 0.1.2 | §15: D05–D09 brought in line with the V8 mockups; brief reader additions; test creator pool and discovery preview; `brand.live` review account. |
| 14 Oct 2026 | 0.1.1 | Review changes (§14): D03 order and required contact, Industry "Other", suggested product categories, profile completion independent of campaigns ("Profile complete" + gate), D08 competitor rules and Discoverable. |
| 15 Oct 2026 | 0.2 | Backend phase on a local database: migration `0011_brand_presence`, `/brands` and `/campaigns` routes, `brief_reader.py`, brands return from sign-in to their own connect dialog, review seed script (§16). Supabase pending the local review. |
