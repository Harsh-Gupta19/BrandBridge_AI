> **Legacy (stage 1, eligibility v3).** Kept for history. Matching v3.1 (eligibility-v4, the pair
> engine, stored matches, learned weights) is described in [README.md](README.md).

# Matching stage 1: eligibility rules

For the local creator-ID recommendation test command, see
[manual opportunities testing](../search/README.md#manually-test-creator-opportunities). It adds
rule-based brand/creator fit scores, harmonic ranking and a creator-side gate after these rules.
The creator Opportunities API/page uses the signed-in creator's profile. The learned scoring
model and brand-side publishing/shortlist integration remain pending.

Implementation guide for the first step of discovery: the deterministic **eligibility rules**
that decide which creators a campaign may consider, which need a person's review, and which
are excluded.

| | |
|---|---|
| **Status** | Backend rules and script tested; creator Opportunities API/page integrates these rules. Brand Publish/shortlist wiring remains pending. |
| **Branch** | `feature/eligibility-rules` |
| **Architecture** | Build Manual, discovery stage 1 (hard filters) |
| **Data model** | `eligibility_exclusions` (already in the schema, no migration) |
| **Builds on** | Creator setup (`docs/creator-setup/`), brand setup and campaigns (`docs/brand-setup/`) |
| **Not in this PR** | Creator representations (embeddings): separate PR, `feature/eligibility-representations` |
| **Last updated** | 12 November 2026 |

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

### Words used in this guide

| Term | Meaning |
|---|---|
| **Discoverable creator** | `creator_profiles.is_discoverable = true`: the pool every campaign is checked against. |
| **Confirmed requirements** | The `campaign_requirements` row after the brand confirms it on *Check the brief* (D08): `confirmed_at` is set. The rules read nothing else from the campaign side. |
| **FAIL** | A must-have the creator clearly does not meet. Stored with `confidence = 1`; the creator is excluded. |
| **REVIEW** | The rule could not decide, or the creator is close enough to negotiate. Stored with `confidence < 1`; the creator stays in the pool, flagged for the brand. |
| **Eligible** | A discoverable creator with **no** row in `eligibility_exclusions` for the campaign. |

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

`app/services/eligibility.py`, `RULE_VERSION = "eligibility-v2"`.

Rules run in this order. **The first FAIL stops** the evaluation and becomes the creator's
only FAIL row; REVIEW flags are collected and stored too. **A requirement that isn't set skips
its rule**: missing is never guessed.

| Rule | Checks | FAIL when | REVIEW when |
|---|---|---|---|
| **R1 GEOGRAPHY** | Creator's country / state vs `geographies` (§4) | We know the creator is in another country or state | No location on the profile, or a city we can't put in a state |
| **R2 PLATFORM** | An active rate card on a wanted platform | None | |
| **R3 CONTENT_TYPE** | An active rate for a wanted deliverable. `INSTAGRAM_REEL` = platform INSTAGRAM + type REEL | None | |
| **R4 LANGUAGE** | Creator's languages ∩ `languages` | No overlap | No languages on the profile |
| **R5 BUDGET** | Cheapest matching rate vs `max_rate_inr` (§5) | More than 25% over, or the creator's own minimum is above the cap | Up to 25% over (negotiable) |
| **R6 CREATOR_BLOCK** | Creator paused, blocked this brand, or excludes the campaign category | Any of these | |
| **R7 AVAILABILITY** | In-person city (or willing to travel); busy/away blocks vs campaign dates | Wrong city and won't travel, or busy for the **whole** campaign window | |
| **R9 COMPETITOR** | Paid posts for a listed competitor within the lookback | Verified paid post and policy action `EXCLUDE` | Paid post with action `FLAG`, or unpaid / unverified mentions |

**There is no R8.** The follower rule was removed: audience size is a ranking signal, not an
exclusion, so `campaign_requirements.min_followers` does not exclude anyone. The rule numbers
are kept so R9 still means the competitor rule.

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
| `backend/app/repositories/match_repo.py` | `MatchRepository`: `replace_exclusions`, `list_exclusions`, `exclusion_counts`. Matching v3.1 adds `replace_scores` (atomic delete + bulk insert of scores, evidence and exclusions with `outcome`), `page_scores` (totals over the full set), `get_pair`, `exclusion_counts_by_outcome` (rule × FAIL / REVIEW) and the bulk loaders (`campaign_context`, `creators`, `active_bundles_for`, `verified_accounts_for`, `signed_deals_for`, `negotiations_for`, `creator_representations`, `campaign_representations`, `current_clusters_for`), each a fixed number of queries |
| `backend/app/repositories/social_repo.py` | `brand_mentions` (R9) |
| `scripts/run_eligibility.py` | New CLI: `--campaign <id>` (repeatable), `--published`, `--dry-run` |
| `backend/tests/unit/test_eligibility_rules.py` | 52 tests: every rule, FAIL vs REVIEW, the R1 country/state cases, every R5 zone edge, `budget_fit` |
| `backend/tests/unit/test_eligibility_service.py` | 7 tests on SQLite: rows per creator, follower counts don't exclude, budget REVIEW stored with `1 − fit`, re-run replaces, dry run writes nothing, unconfirmed brief refused, competitor posts |
| `backend/tests/unit/test_places.py` | 3 tests: resolving places, creator locations, `wanted_regions` |
| `docs/matching/legacy-eligibility-v3.md` (was `README.md`), `docs/matching/eligibility_checks.sql` | This guide and the SQL checks |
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
