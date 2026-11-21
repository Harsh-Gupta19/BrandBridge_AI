# Matching stage 1: eligibility rules and creator representations

For the local creator-ID recommendation test command, see
[manual opportunities testing](../search/README.md#manually-test-creator-opportunities). It adds
rule-based brand/creator fit scores, harmonic ranking and a creator-side gate after these rules.
The creator Opportunities API/page uses the signed-in creator's profile. The learned scoring
model and brand-side publishing/shortlist integration remain pending.

Implementation guide for the first two steps of discovery: the deterministic **eligibility
rules** that decide which creators a campaign may consider (part A, PR #37), and the
**creator representations**: one multilingual text embedding plus a language profile per
creator, which the ranking step will score with (part B).

| | |
|---|---|
| **Status** | Both parts: backend services and scripts done, tested on a full local copy of Supabase. No API or screen yet. |
| **Branch** | A: `feature/eligibility-rules` (PR #37). B: `feature/creator-representations`, built on A. |
| **Architecture** | Build Manual, discovery stage 1 (hard filters) |
| **Data model** | `eligibility_exclusions`, `creator_representations` (both already in the schema, no migration) |
| **Builds on** | Creator setup (`docs/creator-setup/`), brand setup and campaigns (`docs/brand-setup/`) |
| **Last updated** | 14 November 2026 |

---

## Contents

1. [What this adds, in short](#1-what-this-adds-in-short)
2. [Where it sits in discovery](#2-where-it-sits-in-discovery)
3. [The rules](#3-the-rules)
4. [R1 geography: country and state only](#4-r1-geography-country-and-state-only)
5. [R5 budget: pass, review, fail](#5-r5-budget-pass-review-fail)
6. [Tables read and written](#6-tables-read-and-written)
7. [Files in this PR](#7-files-in-this-pr)
8. [Running it and checking the results](#8-running-it-and-checking-the-results)
9. [Results on the full dataset](#9-results-on-the-full-dataset)
10. [Known gaps and follow-ups](#10-known-gaps-and-follow-ups)

**Part B: creator representations**

11. [What the representation is](#11-what-the-representation-is)
12. [The language profile](#12-the-language-profile)
13. [Running it: the ML container](#13-running-it-the-ml-container)
14. [Checking the results](#14-checking-the-results)
15. [Results on the full dataset](#15-results-on-the-full-dataset)
16. [Representation gaps and follow-ups](#16-representation-gaps-and-follow-ups)
17. [Category probe: a dev tool to test the embeddings](#17-category-probe-a-dev-tool-to-test-the-embeddings)

### Words used in this guide

| Term | Meaning |
|---|---|
| **Discoverable creator** | `creator_profiles.is_discoverable = true`: the pool every campaign is checked against. |
| **Confirmed requirements** | The `campaign_requirements` row after the brand confirms it on *Check the brief* (D08): `confirmed_at` is set. The rules read nothing else from the campaign side. |
| **FAIL** | A must-have the creator clearly does not meet. Stored with `confidence = 1`; the creator is excluded. |
| **REVIEW** | The rule could not decide, or the creator is close enough to negotiate. Stored with `confidence < 1`; the creator stays in the pool, flagged for the brand. |
| **Eligible** | A discoverable creator with **no** row in `eligibility_exclusions` for the campaign. |
| **Representation** | One 384-number vector per creator in `creator_representations` (part B), built from their profile and captions, plus a language profile in `topic_metadata`. |

---

## 1. What this adds, in short

- **`EligibilityService`** runs the rules below for one campaign over every discoverable
  creator and writes one row per excluded or flagged creator to `eligibility_exclusions`,
  with a plain-language reason. Re-running a campaign replaces its rows. No model and no LLM
  are involved.
- **`places.py`** makes location rules understand codes and names alike: `IN` = `India`,
  `IN-MH` = `Maharashtra`, Bangalore = Bengaluru, and knows which state a city is in.
- **`scripts/run_eligibility.py`** runs it for one campaign or every published campaign
  (`--dry-run` writes nothing).
- 62 unit tests and 13 SQL cross-checks.

Nothing calls this from the API yet. Publishing a campaign (D09) still shows the
"Finding creators who fit" placeholder; wiring Publish to an eligibility run, scoring and the
shortlist screen are the next PRs (§10).

## 2. Where it sits in discovery

```
Brief (D07) ──► Check the brief (D08) ──► campaign_requirements (confirmed)
                                                   │
creator_profiles, rate cards, preferences,         ▼
availability, posts ─────────────────────► 1. ELIGIBILITY (this PR)  → eligibility_exclusions
                                                   │  eligible + review creators
                                                   ▼
                                           2. SCORING / RANKING (next) → match_scores
                                                   │
                                                   ▼
                                           3. SHORTLIST screen (next)  → "Matched" on D06
```

Eligibility answers *"can this creator do this job at all?"*. Preferences such as the
campaign's category ("travel") and audience size are **not** rules: they are left to ranking.

## 3. The rules

`app/services/eligibility.py`, `RULE_VERSION = "eligibility-v4"`. The value sets the rules
compare (categories, formats and deliverables, verticals, sensitive tags, rule codes) live in
`app/domain/vocab.py`, the shared vocabulary from Data Dictionary v1.2; a spelling difference
is never a mismatch.

Rules run in this order. **The first FAIL stops** the evaluation and becomes the creator's
only FAIL row; REVIEW flags are collected and stored too. **A requirement that isn't set skips
its rule**: missing is never guessed.

| Rule | Checks | FAIL when | REVIEW when |
|---|---|---|---|
| **R1 GEOGRAPHY** | Creator's country / state vs `geographies` (§4) | We know the creator is in another country or state | No location on the profile, or a city we can't put in a state |
| **R2 PLATFORM** | An active rate card on a wanted platform | None | |
| **R3 CONTENT_TYPE** | An active rate for a wanted deliverable, through `vocab.FORMAT_EQUIV` / `RATE_PAIRS`: `INSTAGRAM_POST` is met by a POST **or** CAROUSEL rate, `YOUTUBE_LONG_FORM` = `YOUTUBE_VIDEO`, `YOUTUBE_SHORTS` = `YOUTUBE_SHORT` | None | |
| **R8 FOLLOWERS** | Largest latest follower count on a campaign platform vs `min_followers` (`stretch_policy.follower_floor_v1`) | Below the floor | Between the floor and the minimum, or no count |
| **R4 LANGUAGE** | Creator's languages ∩ `languages` | No overlap | No languages on the profile |
| **R5 BUDGET** | The ask (cheapest matching rate or the creator's own minimum, whichever is higher) vs `max_rate_inr` (`stretch_policy.budget_stretch_v2`) | Above the stretch limit | Over the cap but within the stretch (negotiable) |
| **R6 CREATOR_BLOCK** | Creator paused, blocked this brand, excludes one of the campaign's **sensitive tags** (`vocab.sensitive_tags` over title, product and brand industry, never the brief, which carries the brand's own "no alcohol" rules: a beer under the vertical "food" is still Alcohol), or excludes its category / a preferred category | Any of these | |
| **R7 AVAILABILITY** | In-person city (or willing to travel); busy/away blocks vs campaign dates | Wrong city and won't travel, or busy for the **whole** campaign window | |
| **R9 COMPETITOR** | Paid posts for a listed competitor within the lookback | Verified paid post and policy action `EXCLUDE` | Paid post with action `FLAG`, or unpaid / unverified mentions |

The order is R1, R2, R3, R8, R4, R5, R6, R7, R9: the follower floor (R8, `eligibility-v3`)
runs right after the content-type rule so a brief's reach floor is checked before language and
budget. Excluded categories are stored as the 14 canonical sensitive tags
(`vocab.SENSITIVE_CATEGORIES`, normalised on write in the creator service); R6 compares
normalised values on both sides, so "alcohol" typed in setup still blocks an "Alcohol" campaign.

Design points:

- The rule functions take plain dataclasses (`CreatorFacts`, `CampaignFacts`) and are pure, so
  they are tested without a database. `EligibilityService` loads the facts through the
  repositories, runs `evaluate_all`, and writes the rows in one transaction
  (`MatchRepository.replace_exclusions`).
- Only campaigns whose requirements were confirmed are evaluated; otherwise
  `EligibilityError("The brief hasn't been checked yet…")`.
- R9 does nothing until `competitor_registry` and `campaign_competitor_policies` have rows.

## 4. R1 geography: country and state only

Creators have a `country_code` and a `city`, no state column. Campaigns list countries, states
and cities. R1 compares at **country and state level only**: a city, in the brief or on the
profile, counts as the state it is in.

| In the brief | Read as |
|---|---|
| `IN`, `India` | Country IN |
| `IN-MH`, `Maharashtra` | State IN-MH |
| `Pune`, `Mumbai` | State IN-MH (city → state from `places.CITY_STATE`) |
| `Delhi`, `Chandigarh` | State IN-DL, IN-CH |
| A place we can't resolve | Ignored, logged once per run; if nothing resolves, R1 is skipped |

| Creator | Campaign wants | Result |
|---|---|---|
| Mumbai | Pune | Pass (both IN-MH) |
| Nagpur | `IN-MH` | Pass |
| Delhi | Pune | **FAIL**: "Delhi (IN-DL) is not in Pune" |
| Delhi | India | Pass |
| London, GB | `IN-MH` | **FAIL**: "GB is not in IN-MH" |
| No country, no city | anything | **REVIEW** 0.5: "No location on the profile" |
| IN, no city | `IN-MH` | **REVIEW** 0.6: state unknown |
| IN, no city | India | Pass |
| Kolhapur (not in our city list) | `IN-MH` | **REVIEW** 0.6: "can't tell which state Kolhapur is in" |

A creator with a known Indian city and no country is treated as being in India. "Pune,
Maharashtra" is read from the text after the comma when the city isn't in the list.

R7 (in-person attendance) still compares **cities**: attending in Chandigarh means being in
Chandigarh or willing to travel.

## 5. R5 budget: pass, review, fail

```
if the campaign has no max_rate_inr:        skip the rule
if min_rate_inr (creator's floor) > cap:     FAIL   (the creator's own decision)
if no matching rate:                         skip   (R2 / R3 decide)

r = cheapest matching rate / cap

r ≤ 1.00          PASS
1.00 < r ≤ 1.25   REVIEW   budget_fit = 1 − 2 × (r − 1)       (1.0 → 0.5)
r > 1.25          FAIL
```

| Cap ₹10,000, creator asks | r | Result | budget_fit | Stored confidence |
|---|---|---|---|---|
| ₹10,000 | 1.00 | PASS | 1.00 | (no row) |
| ₹10,001 | 1.0001 | REVIEW | ≈1.00 | 0.05 (the minimum) |
| ₹11,000 | 1.10 | REVIEW: "… (10% over, negotiable)" | 0.80 | 0.20 |
| ₹12,000 | 1.20 | REVIEW | 0.60 | 0.40 |
| ₹12,500 | 1.25 | REVIEW | 0.50 | 0.50 |
| ₹12,600 | 1.26 | **FAIL**: "… (26% over)" | | 1 |

- **Why a review zone.** Brands negotiate; ₹1,000 over a ₹10,000 cap is a conversation, not a
  deal-breaker. Most budget failures are far over the cap, so a hard limit is kept beyond 25%.
- **Why 25%.** First quotes are commonly negotiated down by 10–25%. On this data a 25% zone
  adds about 33 creators per campaign to review before the other rules (26 at 20%, 62 at 50%),
  far fewer after them. The slope follows the tolerance (`0.5 / BUDGET_TOLERANCE`), so
  changing `BUDGET_TOLERANCE` keeps budget_fit at 0.5 on the edge. Tune it once brands'
  decisions on REVIEW creators are recorded.
- **Stored confidence is `1 − budget_fit`**, at least `MIN_REVIEW_CONFIDENCE` (0.05): how
  strongly the flag counts against the creator, in line with the other REVIEW values (0.4–0.9).
  Storing the fit itself would round a ₹1-over rate to 1.000, which reads as excluded.
- `budget_fit()` is public so the scoring stage can use the same number for ranking.

## 6. Tables read and written

| Table | What for |
|---|---|
| `campaigns` | `starts_on` / `ends_on` (R7), owning brand (R6) |
| `campaign_requirements` | All campaign-side rule inputs; must have `confirmed_at` |
| `campaign_competitor_policies`, `competitor_registry` | R9 |
| `creator_profiles` | Pool (`is_discoverable`), country, city, languages, travel |
| `rate_card_items` (active) | R2, R3, R5 |
| `creator_preferences` | Minimum rate (R5), blocks and pause (R6) |
| `creator_availability` | R7 |
| `creator_content_items` | Competitor mentions (R9) |
| **`eligibility_exclusions`** | **Written**: one row per FAIL / REVIEW: `rule_code`, `detail`, `confidence`, `rule_version` |

No schema change: the output table already exists (Alembic head unchanged).

## 7. Files in this PR

| File | Change |
|---|---|
| `backend/app/services/eligibility.py` | The rules, the facts dataclasses and `EligibilityService` (the file was a placeholder docstring) |
| `backend/app/services/places.py` | New: country / state codes and names, city aliases, city → state, `wanted_regions` |
| `backend/app/repositories/creator_repo.py` | `list_discoverable`, `preferences_for`, `active_rates_for`, `availability_for` (batched reads) |
| `backend/app/repositories/match_repo.py` | `MatchRepository`: `replace_exclusions`, `list_exclusions`, `exclusion_counts` |
| `backend/app/repositories/social_repo.py` | `brand_mentions` (R9) |
| `scripts/run_eligibility.py` | New CLI: `--campaign <id>` (repeatable), `--published`, `--dry-run` |
| `backend/tests/unit/test_eligibility_rules.py` | 52 tests: every rule, FAIL vs REVIEW, the R1 country/state cases, every R5 zone edge, `budget_fit` |
| `backend/tests/unit/test_eligibility_service.py` | 7 tests on SQLite: rows per creator, follower counts don't exclude, budget REVIEW stored with `1 − fit`, re-run replaces, dry run writes nothing, unconfirmed brief refused, competitor posts |
| `backend/tests/unit/test_places.py` | 3 tests: resolving places, creator locations, `wanted_regions` |
| `docs/matching/README.md`, `docs/matching/eligibility_checks.sql` | This guide and the SQL checks |
| `scripts/README.md`, `docs/README.md` | Links |

Layering follows the backend rules: SQL only in repositories, the service owns the commit,
no route or schema changes.

## 8. Running it and checking the results

> **The root `.env` points at the shared Supabase database.** The script writes to whatever
> `DATABASE_URL` names. Until this PR is merged and a write window is agreed, run it against a
> local database only, or with `--dry-run` on Supabase.

PowerShell, from the repository root:

```powershell
# point this window at local Postgres (overrides the root .env)
$env:DATABASE_URL = "postgresql+psycopg://brandbridge:brandbridge@localhost:5432/brandbridge"
$env:PYTHONIOENCODING = "utf-8"

backend\.venv\Scripts\python scripts\run_eligibility.py --campaign <campaign-uuid>
backend\.venv\Scripts\python scripts\run_eligibility.py --published --dry-run
backend\.venv\Scripts\python scripts\run_eligibility.py --published
```

`--published` only picks `PUBLISHED` campaigns; `--campaign <id>` runs any campaign whose
brief is confirmed.

Then open [`eligibility_checks.sql`](eligibility_checks.sql) in DBeaver (or `psql`), on the
`brandbridge` database, and run each query on its own. Replace the campaign id to test another
campaign.

| Step | Queries | What it shows |
|---|---|---|
| 1. Campaign input | 1a–1c | Campaign status and dates, the confirmed requirements (with the budget review limit), competitor rules |
| 2. Creator input | 2a–2e | The pool, where creators are, rate cards, preferences, busy periods |
| 3. Output | 3a–3e, 3m, 3q | Summary, reasons, stored rows, eligible creators, budget zones, locations |
| 3. Cross-checks | **CHECK 3f–3l, 3n–3p** | Re-derive each rule from the raw tables; **each must return 0 rows** |

Rates are matched to the brief exactly as the rules do (see the note at the top of the SQL
file: `INSTAGRAM_REEL`, or a plain `REEL` on a wanted platform). The budget checks (3n, 3o)
also verify that no creator within 25% is excluded, none beyond it
is a REVIEW, and each REVIEW's confidence equals `max(0.05, 2 × (r − 1))`.

Tests and lint, from `backend/`:

```powershell
.venv\Scripts\python -m pytest tests/unit/test_eligibility_rules.py tests/unit/test_eligibility_service.py tests/unit/test_places.py
.venv\Scripts\ruff check app/services/eligibility.py app/services/places.py
```

## 9. Results on the full dataset

Local copy of Supabase on 12 November 2026: 1,659 creators (1,380 discoverable),
649 campaigns (217 published).

**"Taj Hotels Giveaway"** (brief as confirmed: Chandigarh / `IN-CH`, English, Hindi or
Punjabi, Instagram Reel / Story or YouTube video, up to ₹1,12,000, in person in Chandigarh):
**62 eligible, 62 review, 1,256 excluded**: geography 1,097, availability 133, budget 13,
content type 13. The REVIEW rows are 61 creators with no location and 1 creator asking
₹1,16,000 (4% over, confidence 0.071). Every eligible creator is in Chandigarh. All CHECK queries return 0 rows.

**All 217 published campaigns:**

| Creators with no row (fully eligible) per campaign | Campaigns |
|---|---|
| 0 | 0 |
| 1–9 | 7 |
| 10–99 | 89 |
| 100 or more | 121 |

Median 135 fully eligible creators per campaign. Rows by rule:

| Rule | FAIL | REVIEW |
|---|---|---|
| Geography | 148,347 | 28,362 |
| Budget | 30,789 | 2,038 |
| Content type | 15,822 | |
| Platform | 10,030 | |
| Availability | 4,241 | |

Compared with the first version of the rules (hard follower and budget limits): no campaign
is left with zero eligible creators any more (7 before), the median rose from 50, the 52,147
follower exclusions are gone, and 2,038 near-budget creators are now reviews instead of
exclusions. Across all 32,827 budget rows, none is excluded inside the 25% zone, none is a
REVIEW outside it, and every REVIEW's confidence equals `max(0.05, 2 × (r − 1))`. Geography REVIEW rows rose because creators with no location used to be excluded
by a later rule (mostly followers) before their flag could be stored.

## 10. Known gaps and follow-ups

| # | Gap | Plan |
|---|---|---|
| 1 | Creator Opportunities now shows live rule/scoring results, but D09 still shows a placeholder and D06 "Matched" stays "—" (it counts persisted `match_scores`). | Next PR: run eligibility in the background on Publish, persist scoring into `match_scores`, and wire the brand shortlist screen. |
| 2 | The script writes to the database in the root `.env` (Supabase) unless `DATABASE_URL` is overridden. | Print the target database and ask for `--yes` on non-local databases. |
| 3 | `places.CITY_STATE` knows 56 cities; a city outside it is a REVIEW, and a brief naming only unknown places skips R1. | Grow the list, or add a state field to creator setup. |
| 4 | `BUDGET_TOLERANCE` is the same for every campaign; some brands' caps are strict. | Per-campaign strict / flexible switch on `campaign_discovery_policy` (needs a migration). |
| 5 | R6 compares blocked categories with `campaign_requirements.category` only; the brief reader often leaves it empty and fills `preferred_categories`. | Also check `preferred_categories`. |
| 6 | The brief reader (`brief_reader.py`) knows 11 cities and misses "per person" rates, the attendance city and date ranges. Eligibility uses what was confirmed, so the brand must correct D08. | Separate PR: reuse `places.py` in the brief reader. |
| 7 | R7 only fails a creator busy for the whole campaign window; partial overlaps pass. | Intended: scoring can penalise partial overlaps. |
| 8 | Seeded users have bcrypt hashes; login only checks `pbkdf2_sha256`, so seeded accounts can't sign in. | Separate fix: re-seed with the app's format, or accept bcrypt in `verify_password`. |
| 9 | No eligibility rows exist on Supabase yet. | After merge, in an agreed window: `run_eligibility.py --published` on Supabase. |

---

# Part B: creator representations

## 11. What the representation is

`app/services/representation.py`, `app/ai/embeddings/encoder.py`. One row per creator in
`creator_representations` (`is_current = true`), older rows kept as history.

**Model:** `intfloat/multilingual-e5-small` (sentence-transformers, 384 dimensions, so the
existing `vector(384)` column and HNSW index are reused: no migration). It is multilingual on
purpose: 30% of captions are in Devanagari or another Indic script, 3% are Hinglish in Latin
letters, and the earlier English-only model (`bge-small-en`) read those poorly. e5 wants an
instruction prefix, `passage: ` on stored text and `query: ` on a brief; the encoder adds it.

**Text, embedded in two parts** because the model reads only ~512 tokens:

| Part | Content | Embedded as |
|---|---|---|
| Profile passage | headline, bio, categories, content topics, values statement | one passage |
| Caption chunks | newest 60 captions, each cut at 280 chars, cleaned, packed into chunks of ~1,000 chars | one passage per chunk, then averaged |

`overall_embedding = normalise(0.5 x profile + 0.5 x mean(chunks))` (`PROFILE_WEIGHT`). On
the full data a creator averages 12.8 chunks and ~11,500 characters embedded; the old single
blob stopped after ~1,500.

**Cleaning** (`clean_text`): URLs, `@mentions` and emoji removed; `#hashtags` kept as words
(`#millets` -> `millets`); letters, digits and combining marks of every script preserved, so
Hindi, Tamil, Bengali and the rest survive intact. Language codes from the profile are not
embedded (they are structured data, rule R4).

**Reproducibility:** `source_text` stores the profile passage and every chunk (`===` and
`---` separators); `topic_metadata` stores the weights, chunk count and categories;
`representation_version` is `multilingual-e5-small/src-v2` (model + text recipe, no date), so
re-running skips creators whose text is unchanged. A run that only changes metadata (a new
language-profile version) updates `topic_metadata` in place without re-encoding.

**A property to plan for:** e5 compresses cosine similarities into a narrow band (0.86-0.97
across creators). The order is reliable; the raw number is not a 0-1 score. The scoring step
should calibrate it per campaign (rank or z-score within the candidate set).

## 12. The language profile

`app/services/language_id.py`. Stored in `topic_metadata` next to the declared `languages`:

```json
"spoken_languages":  {"hi": 0.9, "en": 0.1},
"caption_languages": {"en": 0.5, "hi": 0.3, "hi-Latn": 0.2},
"dominant_language": "hi", "language_posts": 200, "language_id_version": "lid-v2"
```

- **spoken**: the platform's audio tag (YouTube `default_audio_language`, normalised:
  `en-IN` -> `en`, `zxx` ignored), counted over **all** the creator's posts. 95% consistent per
  creator in the data.
- **caption**: detected from the newest 200 captions, in this order: the script decides for the
  Indic languages (Devanagari, Bengali, Gurmukhi, Gujarati, Tamil, Telugu, Kannada, Malayalam,
  Urdu); Latin text is `hi-Latn` when it carries enough romanised-Hindi function words
  ("hai", "yaar", "bahut"...); otherwise `en`, unless the optional **fastText lid.176** model
  is present, which also splits Devanagari into Hindi / Marathi / Nepali and recognises other
  Latin-script languages. Without fastText the rules alone run (Windows, CI).
- Spoken and written are kept apart because they disagree often: half the videos spoken in
  Hindi carry a Latin-script caption. `dominant_language` prefers spoken.
- Nothing is written to `creator_content_items`: that table belongs to the adapters.

Validation against the platform's own tags (20,000 real YouTube captions,
`notebooks/evaluation/caption_language_eval.py`): Devanagari captions of Hindi-audio creators
are detected `hi` 97% of the time and of Marathi-audio creators `mr` 77%; the Hinglish rule
fires on 11% of Latin captions from Hindi-audio creators against 3% from English-audio ones,
and the captions it flags are genuine Hinglish. Romanised Tamil / Telugu is not detected (no
rule yet); the spoken signal covers those creators.

## 13. Running it: the ML container

PyTorch does not run on every Windows machine (Smart App Control blocks it), so the embedding
scripts run in a Linux container defined in `backend/Dockerfile.ml` and the compose `ml`
profile. The repository is mounted, so code changes need no rebuild; the model cache is a
volume, so the 470 MB download happens once. The `ml` service never starts with
`docker compose up`.

```powershell
docker compose up -d postgres
docker compose --profile ml build ml                                                   # once
docker compose --profile ml run --rm ml python scripts/build_representations.py --limit 20
docker compose --profile ml run --rm ml python scripts/build_representations.py            # everyone, ~1 h CPU
docker compose --profile ml run --rm ml python scripts/build_representations.py            # again: 0 built
docker compose --profile ml run --rm ml python scripts/probe_brief.py --campaign <id>
docker compose --profile ml run --rm ml python scripts/probe_brief.py --text "Hindi tech reviewer for a budget phone launch"
```

The container's `DATABASE_URL` points at the local `postgres` service and overrides the root
`.env`. `--force` re-embeds everyone; `--creator <uuid>` one person. The report line reads
`N built (P passages encoded), N metadata refreshed, N already current, N skipped`.

Unit tests need neither the model nor Docker (a fake encoder, the rule-based detector):

```powershell
cd backend
.venv\Scripts\python -m pytest tests/unit/test_representation.py tests/unit/test_language_id.py
```

## 14. Checking the results

[`representations_checks.sql`](representations_checks.sql) has 22 queries for DBeaver on the
local database; find-and-replace the example creator (`BS Tech Hindi Gyan`) and campaign id.

| Step | Queries | What it shows |
|---|---|---|
| 1. Creator input | 1a-1c | Profile text, posts, caption scripts, the platform's audio tag |
| 2. Output | 2a, 2e, 2g-2j | Coverage, creators with nothing to embed, the stored text and metadata, nearest neighbours, dominant languages, declared vs detected |
| 2. Cross-checks | **CHECK 2b, 2c, 2d, 2f, 2k, 2l** | One current row per creator; 384 unit-length dims; everyone with text has a vector; text, chunk count and language profile agree; no evidence ignored; history kept. **Each must return 0 rows.** |
| 3. Brand side | 3a-3c + `probe_brief.py` | The brief, eligible creators' detected vs wanted languages, a ranking preview; the script encodes the brief itself |

**pgvector and filters.** `ORDER BY embedding <=> q LIMIT n` with a `WHERE` (e.g. only eligible
creators) lets the HNSW index pick its nearest candidates *before* the filter, so fewer rows
than `n` come back, sometimes none. Set `hnsw.iterative_scan = relaxed_order` (pgvector >= 0.8;
Supabase has 0.8.2) in the session, as `probe_brief.py` does, or pre-filter the candidates.
The scoring pipeline must do one of the two.

## 15. Results on the full dataset

Local copy of Supabase, 14 November 2026: 1,659 creators, 158,064 posts.

- **Coverage:** 1,657 current vectors (the 2 missing have no text at all), 384 dims, unit
  length, 12.8 caption chunks and ~11,500 characters embedded per creator on average. Full run
  about an hour on a laptop CPU; a re-run with nothing changed takes 28 s and builds 0.
- **Nearest neighbours cross scripts:** BS Tech Hindi Gyan (Hindi captions) -> Ashish Technical
  0.970, Aayuxii Hindi Tech Tutorial 0.956; Suzzi's Way (English food) -> DelishXO Creations
  0.971; Pocoyo Hindi (104 Hindi posts, kids) -> GS Parenting 0.924, Learning Lab with Rayyan
  (English kids) 0.920.
- **Brief probe:** "Hindi tech reviewer for a budget smartphone launch" and the same brief in
  Devanagari both return Hindi and English tech channels in the top 10.
- **Language profiles:** 1,657 creators; see section 12 for the validation.
- All 6 CHECK queries return 0 rows.

## 16. Representation gaps and follow-ups

| # | Gap | Plan |
|---|---|---|
| 1 | Nothing reads the vectors yet; `probe_brief.py` is a dev helper. | Scoring pipeline: brief -> query vector -> calibrated semantic score + budget fit + language fit into `match_scores`. |
| 2 | Raw e5 cosine is compressed (0.86-0.97). | Calibrate per campaign in scoring; never show the raw number. |
| 3 | HNSW returns fewer rows than asked under a filter. | `hnsw.iterative_scan = relaxed_order` or pre-filtered candidates in the scoring query. |
| 4 | Campaign briefs are long and full of boilerplate ("Campaign:", "Type: giveaway"); the model reads the first ~512 tokens. | Encode a brief *summary* (objective, deliverables, audience) rather than the raw brief. |
| 5 | Romanised Tamil / Telugu / Bengali captions are detected as English. | Word lists like the Hinglish one, or fastText's romanised-language labels where they exist. |
| 6 | `PROFILE_WEIGHT`, chunk size and the encoder choice (e5-small vs bge-m3) are untested against labels. | Embedding evaluation on the freeze-v1 validation split once labels exist; tune there, report on test. |
| 7 | The ML image carries 336 MB of NVIDIA NCCL pulled in by `xgboost` on Linux (the API image too). | Pin `xgboost-cpu` on Linux, or drop xgboost from the base requirements. |
| 8 | No representations exist on Supabase yet. | After merge, in an agreed window, run `build_representations.py` against Supabase from the container (`DATABASE_URL` override). |

## 17. Category probe: a dev tool to test the embeddings

*Branch `feature/category-probe`.* "Which categories does this text belong to?" answered from
the vectors alone, with no trained model: the text is embedded like a creator (same cleaning,
passage prefix) and compared with the **category centroids** (mean vector of the creators who
declare a category) and with the **k nearest creators**, who vote for their declared
categories (`app/ml/inference/category_similarity.py`).

| Where | What |
|---|---|
| `scripts/probe_categories.py --text "..."` / `--creator <uuid>` / `--evaluate` | CLI, in the ML container |
| `POST /api/v1/ml/category-probe` (`app/api/v1/endpoints/ml_probes.py`) | Signed-in users; **404 unless `ENABLE_ML_PROBES=true`**, so the base API never loads PyTorch |
| `/dashboard/dev/category-probe` (`frontend/src/pages/dashboard/dev/CategoryProbePage.tsx`) | A textarea, the categories by both methods, the nearest creators, and the cleaned text the model read. Not in the nav; by URL. |

Run the API from the ML container so the encoder is available, then the frontend as usual:

```powershell
docker compose --profile ml run --rm -p 8001:8001 -e ENABLE_ML_PROBES=true ml uvicorn app.main:app --host 0.0.0.0 --port 8001
cd frontend; npm run dev -- --strictPort        # http://localhost:5173/dashboard/dev/category-probe
```

The first request loads the model (~20 s); after that a probe takes under a second. The index
over all current vectors is cached per process and rebuilt when `creator_representations`
changes.

**How good is it?** Two measurements, on the local copy (1,657 creators, 20 categories):

| Test | Text embedded | kNN P@1 | kNN R@3 |
|---|---|---|---|
| Leave-one-out on the stored vectors (`--evaluate`) | profile + captions, which **contain the declared category words** | 97.6% | 0.91 |
| **Real captions only**, the creator's own vector excluded (400 creators, YouTube posts) | 1 caption | **72.5%** | 0.77 |
| same | 5 captions | **84.8%** | 0.85 |

Quote the second: the first is inflated because the profile passage embeds the category words.
Majority-class baseline ("always lifestyle"): 26%. kNN beats centroids on real posts (85% vs
74%); the page shows both, trust the vote. Strong where there is data (tech 93%, fitness 94%,
food 87% hit@3), weak for small categories (gaming 14 creators, finance 7, art 19, near 0), and
"lifestyle" is a catch-all predicted for most creators.

**Short Hinglish text is the weak spot.** "Aaj banayenge ghar ka masala dosa bina tawa ke,
recipe comment me #dosa" comes out *music / comedy* (food 0.12): the small model does not
understand "banayenge" or "bina tawa ke", and "dosa" + "recipe" alone are not enough; adding
`#homecooking` lifts food to 0.67. The 72.5% one-caption number already reflects this. The fix
is a stronger multilingual encoder (the encoder comparison, §16 gap 6), not a rule here.

**Mean-centering was tried and rejected.** Subtracting the mean creator vector spreads the
narrow cosine band (0.86-0.97) but lowers accuracy on real captions (kNN P@1 72.5% -> 66.7%
from one caption, 84.8% -> 83.3% from five). `CategoryIndex(center=True)` keeps it available
for experiments; the page and the API use raw cosines, scale the centroid bars relative to
each other, and scoring must still calibrate per campaign.

## 18. Campaign and product vectors (F5b, migrations 0014 and 0015)

Creators have had vectors since migration 0006; campaigns and products never did, so Direction
B could not run and the semantic part of a score could not be reproduced. Main's
`0014_search_representations` (Global Search) created `campaign_representations` and
`brand_representations` with an E5 `embedding_role` column (`query` / `passage`), one current
row per owner *and role*, the embedded text, its `source_hash`, the encoder's pinned revision
and the recipe. Our `0015_representations_and_labels` adds `brand_product_representations`,
discovery's columns on the shared campaign table (`product_id`, `product_repr_id`,
`text_source`) and `match_scores.campaign_representation_version`, the fourth version string
on every score. Discovery writes and reads the campaign's **`query`** row only; search will
keep its own `passage` row next to it.

**Recipes** (`app/services/campaign_representation.py`; a recipe change is a new version):

| Version | Text that is embedded | Notes |
|---|---|---|
| `multilingual-e5-small/prod-r1` | `{name}. Category: {category}. {description}` | Brand names and handles -> `[BRAND]`; `has_description` tells the ranker how much to trust it |
| `multilingual-e5-small/camp-r1` | `{title}. Objective: {objective}. Category: {categories}. Product: {product text}` or `Brand: {brand description}` (`text_source = BRAND_FALLBACK`). `Brief: {key messages}` | Listed competitors -> `[COMPETITOR]`; budget, dates, rates and compensation lines are excluded; both are encoded as **queries** (they search the creators' passage vectors) |

The key messages come from the structured brief's "Key messages" / "Creative direction" /
"Creators" lines when present, otherwise from the brand's own words sentence by sentence,
dropping every sentence about money, dates or rates. Masking: `app/ai/embeddings/masking.py`.

**When it runs.** Publishing (`CampaignService._save`, `publish: true`) writes the campaign
vector, and the product's if it is missing or stale, **in the same transaction**. The encoder
failing rolls the publish back and the API answers 503 "try again". The encoder being *absent*
(the base API image has no PyTorch) only logs a warning and the publish succeeds; set
`REQUIRE_CAMPAIGN_VECTOR=true` to refuse instead. Existing rows are built with

```powershell
docker compose --profile ml run --rm ml python scripts/backfill_representations.py --kind all
```

which commits per row and skips rows whose text and model are unchanged.

**Reading it.** `GET /api/v1/campaigns/{id}/representation` (the brand's own campaigns) returns
the version, the encoder, `text_source` and the exact `source_text`. It is the first thing to
open when a ranking looks wrong: it shows what the system understood the campaign to be about.

**Tests.** `tests/unit/test_campaign_representation.py` (masking, both recipes, swap keeps
history, encoder failure) and the F5b block of `tests/unit/test_campaign_api.py` (publish writes
the vector, rolls back on encoder error, succeeds without the ML stack, 404 before publishing,
403 for another brand). Unit tests never load a model: an autouse fixture makes the encoder
"not installed" and the tests that need one inject a fake.

## 19. Discovery stage 2: retrieval from the stored campaign vector

`app/services/discovery.py` (`DiscoveryService.retrieve_candidates`) runs stage 1 and stage 2
for one campaign:

1. **Eligibility** (`EligibilityService.run_for_campaign`, `eligibility-v4`) replaces the
   campaign's `eligibility_exclusions` and returns who failed and who carries a REVIEW flag.
2. **Retrieval**: the campaign's current `camp-r1` query vector is compared with every current,
   discoverable creator vector by cosine through the HNSW index
   (`RepresentationRepository.nearest_creators`, `set_config('hnsw.ef_search', 200, true)` for
   the transaction only), the excluded creators are left out in SQL, and the top
   `RECOMMENDATION_TOP_N` (75) come back as `Candidate(creator_id, semantic_score,
   eligibility_status, rank)` inside a `CandidatePool` that records both vector versions, the
   rule version, how many were searched, excluded and flagged.

Nothing is embedded per request: a campaign without a vector is refused with "publish it (or
run the backfill) first". Stages 3 to 6 (features, scoring, re-rank, persisting `match_scores`
with the four version strings) consume this pool next.

```powershell
docker compose --profile ml run --rm ml python scripts/run_discovery.py --title "Black Friday Sale – Pickles" --show 12
```

Settings: `RECOMMENDATION_TOP_N`, `HNSW_EF_SEARCH`. Tests: `tests/unit/test_discovery.py`
(orchestration with fakes: excluded removed, REVIEW carried, top-N and persist flags, errors).

## 20. Discovery stages 3 to 6: features, scores, re-rank, persist

`DiscoveryService.generate_for_campaign` runs the whole Direction A pipeline and answers from
what it wrote (`POST /api/v1/campaigns/{id}/recommendations/generate`; the stored ranking is
`GET /api/v1/campaigns/{id}/recommendations`).

| Stage | Code | What it does |
|---|---|---|
| 3 features | `app/ml/features/builder.py`, `feat-v1` | `build_pair_features(campaign, creator)`: 24 features from stored rows only (profile, audience, channel, commercial, performance, semantic, reciprocity inputs, trust, missingness flags). Categories, formats and platforms compared through the vocabulary |
| 4 scoring | `app/ml/inference/ranker.py`, `reciprocal.py` | Sml from the active ranker (`rules-v1` until a trained artifact is registered in `model_versions`); Sb under the objective's `SCORING_PROFILES` entry minus the 0.10 REVIEW penalty; Sc = 0.30 accepted + 0.25 pay + 0.15 model + 0.10 values + 0.10 workload + 0.10 audience; Sr = harmonic mean |
| 5 re-rank | `app/ml/inference/rerank.py` | MMR over the top 30 with `diversity_lambda` and the `min_transferable_fit` floor, only when `campaign_discovery_policy.enable_fairness_rerank` is on; both `reciprocal_score` and `reranked_score` are stored |
| 6 persist | `repositories/match_repo.py` | One transaction: exclusion rows, one `match_scores` row per candidate with the **four** version strings (`feat-v1`, `rules-v1`, creator and campaign representation versions), `components` with every feature and side component, evidence rows (SEMANTIC, FEATURE, METRIC) for the top K and WARNING evidence for REVIEW pairs |

Objective → profile: AWARENESS → AWARENESS, CONSIDERATION and LAUNCH → NICHE_CREDIBILITY,
SALES → DIRECT_RESPONSE, CONTENT → UGC; `UNIVERSAL` exists for the fixed-weights comparison in
the report. The weights are hypotheses under test, not facts.

```powershell
docker compose --profile ml run --rm ml python scripts/run_discovery.py --title "Black Friday Sale – Pickles" --generate --show 10
```

Tests: `tests/unit/test_scoring.py` (contract, both sides, the Pair A / Pair B inversion, the
MS-PRIYA example, MMR), `tests/unit/test_discovery_service.py` (SQLite end to end: rows,
versions, penalty, evidence, re-run replaces, policy re-rank, the API with 403 / 404).

## 21. Direction B: a creator's opportunity feed (F8)

`DiscoveryService.refresh_for_creator` is the same pipeline seen from the creator's side:

1. The creator's hard blocks: a paused creator sees nothing; blocked brands and sensitive
   exclusions are the inverse of R6.
2. The same rules, inverted: `evaluate(creator_facts, campaign_facts)` for every published
   campaign with a current vector and confirmed requirements; a FAIL removes the campaign,
   REVIEW flags are carried.
3. Retrieval: the creator's current vector against every current `campaign_representations`
   row, an in-memory dot product (the supplement's rule at hundreds of campaigns; the HNSW
   index on `ix_camp_repr_vec` takes over past a few thousand).
4. The same `build_pair_features`, the same ranker, Sb, Sc and `reciprocal()`; campaigns under
   the creator-side gate (`CREATOR_SIDE_GATE`, 0.5) are dropped.
5. Persist: `match_scores` rows with `direction = CREATOR_TO_BRAND`, the four version strings,
   plain-language `why` reasons inside `components`, evidence for the top K.

For one pair the semantic score and the versions are identical in both directions
(`test_direction_b_feed_matches_direction_a_for_the_same_pair`). API:
`GET /api/v1/creators/me/opportunity-feed` (computed on first open) and
`POST /api/v1/creators/me/opportunities/refresh`.
