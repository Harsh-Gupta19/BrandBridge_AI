# Matching stage 1: eligibility rules and creator representations

Implementation guide for the first two steps of discovery: the deterministic **eligibility
rules** that decide which creators a campaign may consider, and the **creator
representations** (text embeddings) that the ranking step will score them with.

| | |
|---|---|
| **Status** | Backend services and scripts done, tested on a full local copy of Supabase. No API or screen yet. |
| **Branch** | `feature/eligibility-representations` |
| **Architecture** | Build Manual, discovery stage 1 (hard filters) and F5 (creator representations) |
| **Data model** | `eligibility_exclusions`, `creator_representations` (already in the schema, no migration) |
| **Builds on** | Creator setup (`docs/creator-setup/`), brand setup and campaigns (`docs/brand-setup/`) |
| **Last updated** | 7 November 2026 |

---

## Contents

1. [What this adds, in short](#1-what-this-adds-in-short)
2. [Where it sits in discovery](#2-where-it-sits-in-discovery)
3. [Eligibility rules R1–R9](#3-eligibility-rules-r1r9)
4. [Creator representations](#4-creator-representations)
5. [Tables read and written](#5-tables-read-and-written)
6. [Files in this PR](#6-files-in-this-pr)
7. [Running it](#7-running-it)
8. [Example test flow](#8-example-test-flow)
9. [Verifying the results with SQL](#9-verifying-the-results-with-sql)
10. [Results on the full dataset](#10-results-on-the-full-dataset)
11. [Known gaps and follow-ups](#11-known-gaps-and-follow-ups)

### Words used in this guide

| Term | Meaning |
|---|---|
| **Discoverable creator** | `creator_profiles.is_discoverable = true`: the pool every campaign is checked against. |
| **Confirmed requirements** | The `campaign_requirements` row after the brand confirms it on *Check the brief* (D08): `confirmed_at` is set. The rules read nothing else from the campaign side. |
| **FAIL** | A must-have the creator clearly does not meet. Stored with `confidence = 1`; the creator is excluded. |
| **REVIEW** | The rule could not decide (data missing, unverified competitor mention). Stored with `confidence < 1`; the creator stays in the pool, flagged. |
| **Eligible** | A discoverable creator with **no** row in `eligibility_exclusions` for the campaign. |
| **Representation** | One 384-number vector per creator in `creator_representations`, built from their profile and captions. |

---

## 1. What this adds, in short

- **`EligibilityService`** runs nine deterministic rules (no model, no LLM) for one campaign
  over every discoverable creator and writes one row per excluded or flagged creator to
  `eligibility_exclusions`, with a plain-language reason. Re-running a campaign replaces its
  rows.
- **`places.py`** makes location rules understand codes and names alike: `IN` = `India`,
  `IN-MH` = `Maharashtra`, "Pune, Maharashtra" = Pune, Bangalore = Bengaluru.
- **`RepresentationService`** embeds every creator with `BAAI/bge-small-en-v1.5`
  (sentence-transformers, 384 dimensions) and keeps one *current* vector per creator; older
  vectors stay as history.
- Two scripts run them: `scripts/run_eligibility.py` and `scripts/build_representations.py`.
- 51 unit tests.

Nothing calls these from the API yet. Publishing a campaign (D09) still shows the 20-second
"Finding creators who fit" placeholder; wiring Publish to a background eligibility run, scoring
and the shortlist screen are the next PRs (see §11).

## 2. Where it sits in discovery

```
Brief (D07) ──► Check the brief (D08) ──► campaign_requirements (confirmed)
                                                   │
creator_profiles, rate cards, preferences,         ▼
availability, followers, posts ──────────► 1. ELIGIBILITY (this PR)      → eligibility_exclusions
                                                   │  eligible creators
profile + captions ──► 2. REPRESENTATIONS (this PR) → creator_representations
                                                   │
                                                   ▼
                                           3. SCORING / RANKING (next)    → match_scores
                                                   │
                                                   ▼
                                           4. SHORTLIST screen (next)     → "Matched" on D06
```

Eligibility answers *"can this creator do this job at all?"*. Preferences such as the
campaign's category ("travel") are **not** rules: a lifestyle or food creator can still be a
good fit, so category is left to ranking. That is why the eligible pool for a travel campaign
contains tech and food creators; the ranking step puts travel creators first.

## 3. Eligibility rules R1–R9

`app/services/eligibility.py`, `RULE_VERSION = "eligibility-v1"`.

Rules run in this order. **The first FAIL stops** the evaluation and becomes the creator's
only FAIL row; REVIEW flags are collected and stored too. **A requirement that isn't set skips
its rule**: missing is never guessed.

| Rule | Checks | FAIL when | REVIEW when |
|---|---|---|---|
| **R1 GEOGRAPHY** | Creator's country / state / city vs `geographies` | We know the creator is elsewhere | No location on the profile, or the right country but a city we can't place in a state |
| **R2 PLATFORM** | An active rate card on a wanted platform | None | |
| **R3 CONTENT_TYPE** | An active rate for a wanted deliverable. `INSTAGRAM_REEL` = platform INSTAGRAM + type REEL | None | |
| **R4 LANGUAGE** | Creator's languages ∩ `languages` | No overlap | No languages on the profile |
| **R5 BUDGET** | Cheapest matching rate and the creator's own minimum ≤ `max_rate_inr` | Above the cap | |
| **R6 CREATOR_BLOCK** | Creator paused, blocked this brand, or excludes the campaign category | Any of these | |
| **R7 AVAILABILITY** | In-person city (or willing to travel); busy/away blocks vs campaign dates | Wrong city and won't travel, or busy for the **whole** campaign window | |
| **R8 FOLLOWERS** | Newest follower count on a wanted platform ≥ `min_followers` | Below | No follower count on a wanted platform |
| **R9 COMPETITOR** | Paid posts for a listed competitor within the lookback | Verified paid post and policy action `EXCLUDE` | Paid post with action `FLAG`, or unpaid / unverified mentions |

Design points:

- The rule functions take plain dataclasses (`CreatorFacts`, `CampaignFacts`) and are pure, so
  they are tested without a database. `EligibilityService` loads the facts through the
  repositories, runs `evaluate_all`, and writes the rows in one transaction
  (`MatchRepository.replace_exclusions`).
- Only campaigns whose requirements were confirmed are evaluated; otherwise
  `EligibilityError("The brief hasn't been checked yet…")`.
- R9 does nothing until `competitor_registry` and `campaign_competitor_policies` have rows.

### Locations (`app/services/places.py`)

| Input | Read as |
|---|---|
| `IN`, `India` | Country IN |
| `IN-MH`, `Maharashtra` | State IN-MH |
| `Pune`, `Pune, Maharashtra` | City pune (state IN-MH from the city list, or from the text after the comma) |
| `Bangalore`, `Gurgaon`, `New Delhi` | Aliases: bengaluru, gurugram, delhi |
| `Delhi`, `Chandigarh` | City (they are also state / UT names; the city wins) |

A creator with a known Indian city but no country is treated as being in India.

## 4. Creator representations

`app/services/representation.py`, `app/ai/embeddings/encoder.py`.

- **Text embedded** (`build_source_text`), in this order: headline, bio, categories, content
  topics, languages, values statement, then up to 30 recent captions (280 characters each).
  The exact text is stored in `source_text`, so any vector can be reproduced.
- **Model**: `EMBEDDING_MODEL_NAME` (default `BAAI/bge-small-en-v1.5`), normalised vectors of
  384 numbers, in `overall_embedding` (pgvector). `representation_version` is
  `<model>/<date>`, e.g. `bge-small-en-v1.5/2026-11-07`.
- **Swap**: a new row is added as history, then the old current row is retired and the new
  one promoted in the same transaction. A partial unique index guarantees one current row per
  creator. Old rows are never deleted, because `match_scores.representation_version` will
  point at them.
- **Re-running** skips creators whose current row has the same version and the same text.
- The encoder sits behind a `TextEncoder` protocol, so tests use a fake encoder and don't need
  sentence-transformers. The real one needs `pip install -r backend/requirements-ml.txt` and
  downloads the model (~130 MB) on first use.

Representations don't depend on any campaign. Every creator gets one, whatever their category.

## 5. Tables read and written

| Table | Used by | What for |
|---|---|---|
| `campaigns` | Eligibility | `starts_on` / `ends_on` (R7), owning brand (R6) |
| `campaign_requirements` | Eligibility | All campaign-side rule inputs; must have `confirmed_at` |
| `campaign_competitor_policies`, `competitor_registry` | Eligibility | R9 |
| `creator_profiles` | Both | Pool (`is_discoverable`), location, languages, travel; profile text |
| `rate_card_items` (active) | Eligibility | R2, R3, R5 |
| `creator_preferences` | Both | Minimum rate (R5), blocks and pause (R6); values statement |
| `creator_availability` | Eligibility | R7 |
| `social_accounts`, `social_metric_snapshots` | Eligibility | Newest followers per platform (R8) |
| `creator_content_items` | Both | Competitor mentions (R9); captions for the embedding text |
| **`eligibility_exclusions`** | **Written** by eligibility | One row per FAIL / REVIEW: `rule_code`, `detail`, `confidence`, `rule_version` |
| **`creator_representations`** | **Written** by representations | `overall_embedding`, `source_text`, `representation_version`, `is_current` |

No schema change: both output tables already exist (Alembic head unchanged).

## 6. Files in this PR

### New

| File | Purpose |
|---|---|
| `backend/app/services/places.py` | Resolves country / state / city codes and names, city aliases and the city → state list used by R1 and R7 |
| `backend/app/services/representation.py` | Builds the embedding text, encodes in batches, swaps the current row (`RepresentationService.rebuild`) |
| `scripts/run_eligibility.py` | CLI: `--campaign <id>` (repeatable), `--published`, `--dry-run`; prints pass / review / excluded per campaign |
| `scripts/build_representations.py` | CLI: all creators, `--creator <id>`, `--limit N`, `--batch-size`, `--force` |
| `backend/tests/unit/test_eligibility_rules.py` | 35 tests: every rule, FAIL vs REVIEW, codes vs names, deliverable formats, budget, attendance city |
| `backend/tests/unit/test_eligibility_service.py` | 6 tests on SQLite: one row per failing creator, REVIEW rows below confidence 1, re-run replaces rows, dry run writes nothing, unconfirmed brief refused, competitor policy reads recent paid posts |
| `backend/tests/unit/test_places.py` | 2 tests: resolving places and reading creator locations |
| `backend/tests/unit/test_representation.py` | 8 tests with a fake encoder: source text order and trimming, empty profiles, version fits the column, current row written, history kept on swap, skip unless `--force`, seeded format shares and a subset of creators |
| `docs/matching/README.md` | This guide |
| `docs/matching/eligibility_checks.sql` | SQL checks for §9 |

### Changed

| File | Change |
|---|---|
| `backend/app/services/eligibility.py` | The R1–R9 rules, the facts dataclasses and `EligibilityService` (the file was a placeholder docstring) |
| `backend/app/ai/embeddings/encoder.py` | `TextEncoder` protocol, `SentenceTransformerEncoder`, `get_encoder()`, `EncoderUnavailableError` |
| `backend/app/repositories/creator_repo.py` | `list_discoverable`, `list_profiles`, `preferences_for`, `active_rates_for`, `availability_for` (batched reads) |
| `backend/app/repositories/match_repo.py` | `MatchRepository`: `replace_exclusions`, `list_exclusions`, `exclusion_counts` |
| `backend/app/repositories/representation_repo.py` | `RepresentationRepository`: `get_current`, `current_versions`, `add`, `make_current`, `count_current` |
| `backend/app/repositories/social_repo.py` | `latest_followers_by_platform`, `brand_mentions`, `recent_captions` |
| `backend/app/core/config.py` | `embedding_model_name`, `embedding_batch_size` settings |
| `backend/app/models/creator_representation.py` | `sqlite_where` on the existing partial index so the unit tests (SQLite) enforce it too. No schema change. |
| `scripts/README.md` | The two new scripts |
| `docs/README.md` | Link to this guide |

Layering follows the backend rules: SQL only in repositories, the services own the commit,
no route or schema changes.

## 7. Running it

> **The root `.env` points at the shared Supabase database.** Both scripts write to whatever
> `DATABASE_URL` names. Until this PR is merged and a write window is agreed, run them against
> a local database only, or with `--dry-run` on Supabase.

PowerShell, from the repository root:

```powershell
# point this window at local Postgres (overrides the root .env)
$env:DATABASE_URL = "postgresql+psycopg://brandbridge:brandbridge@localhost:5432/brandbridge"
$env:PYTHONIOENCODING = "utf-8"

# eligibility
backend\.venv\Scripts\python scripts\run_eligibility.py --campaign <campaign-uuid>
backend\.venv\Scripts\python scripts\run_eligibility.py --published --dry-run
backend\.venv\Scripts\python scripts\run_eligibility.py --published

# representations (needs requirements-ml.txt once)
backend\.venv\Scripts\pip install -r backend\requirements-ml.txt
backend\.venv\Scripts\python scripts\build_representations.py --limit 20
backend\.venv\Scripts\python scripts\build_representations.py
```

Git Bash: `DATABASE_URL=postgresql+psycopg://brandbridge:brandbridge@localhost:5432/brandbridge backend/.venv/Scripts/python scripts/run_eligibility.py ...`

If PowerShell refuses `.venv\Scripts\activate` ("running scripts is disabled"), call
`.venv\Scripts\python` directly as above, or allow local scripts once with
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

Example output:

```
13c7ef0c-… 'Taj Hotels Giveaway – Win a Free Wedding': 724 pass, 75 review, 581 excluded [AVAILABILITY=114, CONTENT_TYPE=83, FOLLOWERS=381, LANGUAGE=1, PLATFORM=2]
1 campaign(s) evaluated, 0 skipped

encoder BAAI/bge-small-en-v1.5 (384 dimensions)
1657 built, 0 already current, 2 skipped (nothing to embed) at bge-small-en-v1.5/2026-11-07 in 359.6s
```

Tests and lint, from `backend/`:

```powershell
.venv\Scripts\python -m pytest tests/unit/test_eligibility_rules.py tests/unit/test_eligibility_service.py tests/unit/test_places.py tests/unit/test_representation.py
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check .
```

## 8. Example test flow

Tested end to end on a full local copy of Supabase (all 40 tables), brand account
`aman.thakur@example.com` (Taj Hotels).

1. **Local database with real data.** Copy Supabase into local Postgres (read-only on the
   Supabase side) or use your own local data. Both must be at the same Alembic head.
2. **Start the backend on the local database** (port 8001 matches
   `frontend/.env.development.local`):
   ```powershell
   cd backend
   $env:DATABASE_URL = "postgresql+psycopg://brandbridge:brandbridge@localhost:5432/brandbridge"
   .venv\Scripts\python -m uvicorn app.main:app --port 8001 --reload
   ```
3. **Start the frontend**: `cd frontend; npm run dev -- --strictPort`, open
   http://localhost:5173/login.
4. **Log in as a brand** and finish brand setup (D01–D04) if it isn't complete. Seeded
   accounts carry bcrypt password hashes the app can't check (it uses `pbkdf2_sha256`), so on
   a local copy re-hash the account's password first (see §11).
5. **Create or open a campaign**, confirm it on *Check the brief* (D08) and **Publish** on D09.
   Note the campaign id from the URL (`/dashboard/campaigns/<id>/discovery`).
6. **Run eligibility** for it: `scripts\run_eligibility.py --campaign <id>`.
7. **Check the results** with the SQL in §9: start with 1b (what was confirmed) and 3a
   (eligible / review / excluded), then 3b (reasons).
8. **Change one requirement** on *Check the brief* (e.g. location → Chandigarh, or a max rate
   per creator), publish again, rerun step 6 and compare 3a / 3b. The rows are replaced, not
   added to.
9. **Representations**: run `scripts\build_representations.py`, then 4a (coverage) and 4e
   (nearest creators to one creator).

What we saw for "Taj Hotels Giveaway" (requirements as confirmed: India, English,
Instagram Reel / Story or YouTube video, ≥ 12,000 followers, no max rate, 1–30 Nov):
**724 eligible, 75 review, 581 excluded**: followers 381, availability 114, content type 83,
platform 2, language 1. The 75 REVIEW rows are creators with no location on their profile.

## 9. Verifying the results with SQL

[`eligibility_checks.sql`](eligibility_checks.sql) has 29 queries for DBeaver (or `psql`),
grouped in the order the data flows. Replace the campaign id to test another campaign.

| Step | Queries | What it shows |
|---|---|---|
| 1. Campaign input | 1a–1c | Campaign status and dates, the confirmed requirements, competitor rules |
| 2. Creator input | 2a–2e | The pool, rate cards, preferences, busy periods, newest followers |
| 3. Eligibility output | 3a–3e, 3o | Summary, reasons, stored rows, eligible creators, their categories and locations |
| 3. Cross-checks | **CHECK 3f–3n** | Re-derive each rule from the raw tables; **each must return 0 rows** |
| 4. Representations | 4a–4f | Coverage and dimensions, one current row per creator, embedded text, nearest neighbours, a ranking preview |

The cross-checks look for eligible creators who should have been excluded (under the follower
minimum, no matching rate, wrong language, busy for the whole window, over the cap, paused)
and for FOLLOWERS failures that actually meet the minimum. On the full local copy all of them
return 0 rows.

Query 4f previews the next step: among the eligible creators of the travel campaign, the ones
closest to the average travel creator are travel creators (similarity 0.93 for the top one).

## 10. Results on the full dataset

Local copy of Supabase on 7 November 2026: 1,659 creators (1,380 discoverable), 649 campaigns
(217 published), 158,064 posts.

**Eligibility, all 217 published campaigns**: 8 min 48 s, 269,967 rows.

| Eligible creators per campaign | Campaigns |
|---|---|
| 0 | 7 |
| 1–9 | 30 |
| 10–99 | 103 |
| 100 or more | 77 |

Median 50 eligible creators per campaign. FAIL rows by rule: geography 148,347, followers
52,147, budget 32,931, content type 15,822, platform 10,030, availability 4,137. REVIEW rows:
geography 6,224 (mostly no location), followers 329.

The 7 campaigns with no eligible creator have seeded requirements no creator meets, e.g.
"Hotel stays, Explained" wants 150,000+ followers for at most ₹2,500.

**Representations**: 1,657 built, 2 skipped (empty profiles), 6 min. Sanity check: a cooking
creator's nearest neighbours are food creators (similarity 0.90–0.91), a tech creator's are
tech creators (0.73–0.77).

## 11. Known gaps and follow-ups

| # | Gap | Plan |
|---|---|---|
| 1 | No API or screen shows the results; D09 shows a 20-second placeholder and D06 "Matched" stays "—" (it counts `match_scores`). | Next PR: run eligibility in the background on Publish, scoring into `match_scores`, shortlist screen. |
| 2 | Both scripts write to the database in the root `.env` (Supabase) unless `DATABASE_URL` is overridden. | Print the target database and ask for `--yes` on non-local databases. |
| 3 | `representation_version` contains the date, so re-running on another day re-embeds everyone and adds history rows even when nothing changed. | Skip when the model and text are unchanged, whatever the date. |
| 4 | R6 compares blocked categories with `campaign_requirements.category` only; the brief reader often leaves it empty and fills `preferred_categories`. No creator blocks a category used today, so results are unaffected. | Also check `preferred_categories`. |
| 5 | The brief reader (`brief_reader.py`, `brief-rules-0.1`) knows 11 cities and misses "per person" rates, the attendance city and date ranges, so a brief saying Chandigarh was saved as India. Eligibility uses what was confirmed, so the brand must correct D08. | Separate PR: reuse `places.py` in the brief reader, add the missing patterns. |
| 6 | R7 only fails a creator busy for the whole campaign window; partial overlaps pass. | Intended: scoring can penalise partial overlaps. |
| 7 | bge-small reads about 512 tokens, so only the first captions shape the vector. | Acceptable for now; revisit with a per-caption model or chunking. |
| 8 | About 2.4 s per campaign (all creator facts reloaded per campaign). | Fine for scripts; cache the creator facts when running many campaigns. |
| 9 | Seeded users have bcrypt hashes; login only checks `pbkdf2_sha256`, so seeded accounts can't sign in (locally or on brandbridge-ai.com). | Separate fix: re-seed with the app's format, or accept bcrypt in `verify_password`. |
| 10 | No eligibility or representation rows exist on Supabase yet. | After merge, in an agreed window: `run_eligibility.py --published` and `build_representations.py` on Supabase. |
