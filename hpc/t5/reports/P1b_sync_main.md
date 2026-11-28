# T5 P1b: branch and throwaway brought level with main

Status (28 Nov 2026): done, not pushed. The 3 local T5 commits were **rebased onto origin/main
a9f14a0** (no merge commit). The throwaway was upgraded from Alembic 0019 to 0020, and the workload
is pinned. Topic 5, owner Manjusha, branch `Manjusha-Data-pipeline-workflow`. A single PR will be
raised at the end, and a teammate merges it.

**Baseline from here on: manifest `49291dadb51f…`, workload pin `hpc/t5/flows/workload_pin.json`
(as_of 2026-11-28, 46 campaigns x 1,382 creators).**

Machine for every number here: Intel Core i5-6300U @ 2.40 GHz, 2 cores / 4 threads, 15.9 GiB,
Windows 10 Pro 19045. Docker VM 4 CPU / 7.7 GiB, pgvector/pgvector:pg17 (PG 17.11). Python 3.13.5.

## 1. Rebase onto origin/main

| Check | Result |
|---|---|
| `git fetch origin` | `origin/main` = `a9f14a0` (unchanged since P1) |
| Pushed before? | no: the branch has no upstream, no remote branch contains the 3 commits, and `origin` has no `Manjusha-Data-pipeline-workflow` |
| `git rebase origin/main` | clean, 3/3 commits, no conflicts. Nothing under `hpc/` or `profiles/` changed on main |
| Tests after the rebase (Rule A) | 40 passed (`hpc/t5/.venv`). 39 passed + 1 skipped in `backend/.venv`, where the demo needs matplotlib |

| T5 commit | Before the rebase | After the rebase |
|---|---|---|
| P0 DB guard, throwaway, environment | `99b7ac7` | `9e59be9` |
| P1 flow map, workload counts | `b34c603` | `7f8a0c3` |
| P2 span timer, report tool | `b4cf908` | `e32c065` |

Rows in `results.csv` written before P1b keep the SHA they were measured on (`0143c7c` /
`99b7ac7` / `b4cf908`). This table maps them to the rebased commits; the code in each pair is the same.

```mermaid
gitGraph
  commit id: "0143c7c (#60)"
  branch pr61
  commit id: "ef4bd1a AI routing"
  checkout main
  merge pr61 id: "abb346a (#61)"
  branch pr62
  commit id: "f779613 slim (0020)"
  checkout main
  merge pr62 id: "a9f14a0 (#62)"
  branch Manjusha-Data-pipeline-workflow
  commit id: "9e59be9 T5 P0"
  commit id: "7f8a0c3 T5 P1"
  commit id: "e32c065 T5 P2"
  commit id: "P1b (pending yes)"
```

## 2. What came in from main (4 commits, 44 files, +2,382 / −216 lines)

| Commit | What |
|---|---|
| `ef4bd1a` / merge `abb346a` (PR #61) | AI data routing. Each chain call picks an LLM by the kind of data in it |
| `f779613` / merge `a9f14a0` (PR #62) | Matching storage slim. Stores the top 200 per campaign and the top 3 per creator, with compact evidence and exclusion lists. Adds **Alembic 0020** |

By area, the files changed are: backend/app 24, backend/tests 11, frontend 4, docs 2, `backend/scripts/discovery.py`,
`.env.example` and the migration. Nothing under `hpc/` changed.

### Alembic 0020 (`0020_match_storage_slim`): additive, match tables only

| Object | Change | Data |
|---|---|---|
| `match_scores.evidence` | new JSONB column, nullable. The pair's evidence as one list | NULL on old rows |
| `match_scores.run_id` | new UUID column, nullable. Points to `match_runs` | NULL on old rows |
| `match_runs` | new table: `run_id` (PK), `versions` JSONB, `created_at` | empty until a run writes |
| `match_campaign_summaries` | new table per campaign: `run_id`, `computed_at`, `counts`, `top_scores` (the 20 best Sr scores), `exclusions` (creator IDs + rule codes) | empty until a run writes |
| `match_evidence`, `eligibility_exclusions` | unchanged. New runs no longer write them; old rows are deleted when their campaign is regenerated | – |
| Backfill | none | – |

### The match-writing path, before and after PR #62

| | Before (0019) | After (0020, `app/services/match_storage.py`) |
|---|---|---|
| `match_scores` per campaign | every scored pair (ELIGIBLE + REVIEW), **in both directions** | top **200 ELIGIBLE** brand→creator pairs, kept in their full-ranking order |
| Creator→brand rows | one per scored pair, then `rerank_creators` | top **3 campaigns per creator**, written once after all campaigns (`write_creator_tops`) |
| Evidence | one `match_evidence` row per item | a JSONB list in the score row |
| Exclusions | one `eligibility_exclusions` row per FAIL/REVIEW rule outcome | one compact list in `match_campaign_summaries` |
| REVIEW pairs and pairs outside the top 200 | stored | not stored: scored live when a screen opens them (cached 120 s) |
| Versions | copied into every row's components | once per run in `match_runs` |

### Effect on rows per campaign (46 pinned campaigns)

"Before" is the `would_write` count of the pre-PR62 dry run in section 4. "After" is the upper
bound from the code: min(200, eligible) per campaign, at most 3 rows per pool creator, and 1 summary per campaign.

| Rows per generate-all run | Before 0020 (rows) | After 0020 (rows) |
|---|---:|---:|
| `match_scores` | 45,464 (both directions) | 4,532 brand→creator + at most 4,146 creator tops |
| `match_evidence` | 501,968 | 0 (inside `match_scores.evidence`) |
| `eligibility_exclusions` | 126,949 | 0 (inside the summaries) |
| `match_campaign_summaries` / `match_runs` | – | 46 / 1 |
| **Total** | **674,381** | **at most 8,725** (about 77x fewer) |
| Per campaign, average (min–max) | 14,660 (5,998–30,824) | 98.5 score rows (0–200) + 1 summary |

Only 11 of the 46 campaigns have more than 200 eligible creators, so for the other 35 the 200 cap
does not bind. The number of eligible creators per campaign ranges from 0 to 386.

![rows written before vs after](../figures/P1b_rows_written_before_after.png)

## 3. Throwaway upgraded (guard first)

| Step | Result |
|---|---|
| `hpc/t5/db/guard.py` | `guard: safe 127.0.0.1:56450/bb_t5_throwaway` |
| `alembic current` before / after | `0019_active_role` / `0020_match_storage_slim (head)` |
| Upgrade time | not captured (no `bc` in Git Bash). It is DDL only: 2 columns + 2 tables, one transaction |
| Model tables | 45 → **47** (`match_runs`, `match_campaign_summaries`); none missing in the database |
| Total rows | 256,065 (unchanged: the new tables are empty and `match_scores` was already 0) |
| Manifest SHA | `f05b43372ea7ae4d09b7cf0c30f1f4a0d5f43896eaa332a56af1399dd845b9f9` → **`49291dadb51f00aba4f0c7016ee0b04e5f67f6599615c24e976127b1a251786c`** |
| Why it changed | the two new tables join the hashed set as `[0, null]`. Leaving them out of the new manifest gives `f05b4337…` exactly (checked) |
| Files | counts only: `hpc/t5/reports/data/P1b_manifest.json`. The full manifest is outside the repo: `C:\bb_dumps\P1b_manifest_full.json` |

## 4. Pre-PR62 reference timing (optional, done before the rebase)

`python -m scripts.discovery generate-all --verbose`, **dry run** (it reads everything, scores
everything and writes nothing). The code was the branch before the rebase (base `0143c7c`, Alembic 0019), and the throwaway was
still at manifest `f05b4337…`. The campaign set is exactly the 46 pinned campaigns (checked by sha256). Data
without campaign IDs: `hpc/t5/reports/data/P1b_pre62_generate_all.json`.

| Measure | Value |
|---|---:|
| Process wall time (s), including Python start | 561.9 |
| Script total (s) | 557.0 |
| Campaigns × creators | 46 × 1,382 = 63,572 pairs |
| Pairs: eligible / review / excluded | 5,647 / 17,085 / 40,840 |
| Per campaign p50 / p95 / max (s) | 11.48 / 17.13 / 19.38 |
| Per campaign min (s) | 7.34 |
| Campaigns above 10 s | **38 of 46** |

![per-campaign seconds, pre-PR62](../figures/P1b_pre62_per_campaign_seconds.png)

What it means: a dry run of one campaign already takes 7–19 s on this laptop. The in-request generate
on `PUT /campaigns/{id}` (flow A) has a **10 s deadline** (`MATCHING_GENERATE_TIMEOUT_SECONDS`).
At that deadline the scores are cleared and the campaign shows "not generated". So on this laptop
most campaigns would time out on confirm. This is an indication only, not a P3 result:
- the code is pre-PR62;
- the batch scores pairs, while the request path scores them for one campaign plus the deadline checks;
- no spans were used;
- CPU and RSS were not captured, because the Windows venv `python.exe` is a launcher process.

P3 repeats this with spans on the 0020 code. The results.csv row is `P1b_pre62_generate_all_dryrun`.

## 5. Workload pin

`hpc/t5/flows/workload_pin.json` (written by `workload_counts.py --write-pin`). From here on, every
run uses this pin, not "live today". The pin holds:
- `as_of_date` and the live-campaign filter;
- the 46 campaign IDs (no names) and their sha256;
- the pool size and a sha256 of the pool IDs (the pool IDs are not stored);
- the manifest SHA and the code it was made for.

| Pin field | Value |
|---|---|
| as_of_date | 2026-11-28 |
| campaigns | 46 (`campaign_ids_sha256` `9ca535f0b721…`) |
| creator pool size | 1,382 (`creator_pool_ids_sha256` `ec6298f75149…`) |
| pairs | 63,572 |
| manifest | `49291dadb51f…` |

Re-run of the workload counts with the pin (`--pin`, `hpc/t5/reports/data/P1b_workload_pinned.json`):

| Check | Result |
|---|---|
| Pinned campaigns that are live as of 2026-11-28 | 46 of 46 |
| Campaigns live on that date but not in the pin | 0 |
| Campaign set matches the pin's sha256 | yes |
| Pool size now / matches the pin's sha256 | 1,382 / yes |
| Other counts | unchanged from P1 (content items 158,093, product sheets 1,086, brands 339). `match_runs` 0, summaries 0 |

How later runs use it: `generate-all --campaign ID` (repeatable) with the pin's IDs. The `today`
inside the script is still the real date, which also feeds eligibility, so every run must record its UTC date. After
28 Nov, some pinned campaigns stop being "live" according to the script's own filter, and the script then skips them (`not_live`).
P3 must therefore run on the pin date, or use a fixed-date option. The code on main has no such option,
so P3 has to decide this (it would need a code change).

## 6. PR #61: AI data routing and the fake LLM

Every chain call (explain, brief parse, proposal and agreement drafts) now asks `DataRouter` which LLM it may use:

| Data in the call | Route | LLM |
|---|---|---|
| all synthetic (seeded brands and campaigns, synthetic creators) | `main` | `LLM_*` (normally Gemini), with the usual `LLM_FALLBACK_*` retry |
| any real or gold data (public creators, sign-ups, test split, labelled pairs, user text) | `fallback` | `LLM_FALLBACK_*` (Groq) only, and only when `GROQ_ZDR_CONFIRMED=true` |
| otherwise | `none` | no LLM call: the chain's plain-code template |

The code's own count (2026-11-28) is 147 synthetic, 1,501 public and 14 signed-up creators. With
`GROQ_ZDR_CONFIRMED=false` (the default), **an explain call on a real creator makes no LLM call at all**.
For flow A's "explanations (fake LLM)", P3 must choose one of two options:
- measure only pairs with synthetic creators, or
- set `GROQ_ZDR_CONFIRMED=true` locally with both `LLM_*` and `LLM_FALLBACK_*` pointing at the
  shared fake LLM (fixed 1.85 s).

Either way, nothing leaves the machine, because the fake LLM is the only configured endpoint. Each run must
record which option it used.

**M3 scope:** PR #62 (0020) already writes only the top 200 per campaign, the top 3 per creator and one
summary row. That is about 77x fewer rows than before PR #62 (674,381 -> at most 8,725 per run).
- **M3** therefore shrinks to COPY for the remaining rows plus the summary write.
- **M3b** (slim evidence) is largely done by #62.
- **Scoring** (rules + features) is now expected to dominate generate, so **M1 is the main lever**.

Pre-PR62 reference: p50 11.5 s / p95 17.1 s per campaign, 38 of 46 above the 10 s confirm deadline
(old code, no spans, indicative only).

## 7. results.csv rows added

| item | wall_s | p50_s / p95_s | manifest | flags |
|---|---:|---|---|---|
| `P1b_pre62_generate_all_dryrun` | 561.864 | 11.48 / 17.13 (per campaign) | `f05b4337…` | dry_run, pre_pr62_reference, workload=pin, cpu_rss_not_captured |
| `P1b_alembic_0020_throwaway` | – | – | `49291dad…` | no_timing |
| `P1b_workload_pinned` | – | – | `49291dad…` | counts_only, git_dirty |

## 8. Problems and fixes

| # | Problem | Effect | Fix |
|---|---|---|---|
| 1 | The branch and the throwaway were 4 commits / 1 migration behind main | baselines would time the old write path | rebased onto origin/main `a9f14a0` (no merge, no push); throwaway upgraded to 0020; new manifest `49291dad…` |
| 2 | "Live today" shrinks daily (46 on 28 Nov, 17 on 5 Dec) | baselines would not be comparable | `workload_pin.json` + `--pin` check |
| 3 | The script's own `today` still drives its live filter and eligibility | pinned campaigns drop out after 28 Nov | recorded. P3 decides between running on the pin date and adding a fixed-date option (a code change) |
| 4 | Windows venv `python.exe` is a launcher, so psutil saw the launcher, not the interpreter | cpu_s / max_rss_mb of the reference run not captured | recorded as `cpu_rss_not_captured`. P3 measures inside the process (spans) |
| 5 | `bc` is missing in Git Bash | upgrade wall time not captured | recorded as `no_timing`. Future timings use Python |
| 6 | The SHAs of P0–P2 changed with the rebase | rows before P1b name pre-rebase SHAs | mapping table in section 1 |
| 7 | PR #61 routes real-data chain calls to "none" unless ZDR is confirmed | explain timings could measure the template, not the LLM | a choice for P3 (section 6) |

Also added as rows 12–13 of the Problems and fixes table in `P0_setup.md`.
