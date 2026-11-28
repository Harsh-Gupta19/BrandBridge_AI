# Resync onto origin/main e59f042 (PR #63), then freeze the base

Machine: **i5-6300U, 2 cores / 4 threads, Windows 10** (this laptop). Throwaway DB
`bb_t5_throwaway` only; `encoder_revision` stays `fd1525a9`. Done 2026-11-28, local only: no merge
commit, no push.

> **The base is now frozen at e59f042.** No further resyncs until the final run. Any later change
> on main is out of scope and is noted here, not merged.

## 1. Rebase

| Step | Result |
|---|---|
| Backup ref (local) | `t5-backup-pre-pr63` → old tip `ea41268` |
| `git rebase origin/main` (e59f042) | 7 of 7 commits replayed, **no conflicts** |
| New tip | `7608f7e` Split scoring time into rules, features and weighted-sum sub-timers |

| Old sha | New sha | Commit |
|---|---|---|
| 34451e6 | 1c1685c | Add safe local DB guard and read-only Supabase throwaway for profiling |
| e1f84ba | 0fa4298 | Map campaign, creator and brand flows to code with workload counts |
| 35dca73 | f8431f9 | Add span timer with SQL/LLM counters, report tool and waterfall charts |
| 9f8f12a | 7d9b116 | Pin profiling workload to 28 Nov and record Alembic 0020 storage change |
| 955a8bf | 01eedad | Add matching correctness checks with fixed as-of date for before/after runs |
| 95c8afc | 85fc29b | Instrument matching, search and ingestion stages with profiling spans |
| ea41268 | 7608f7e | Split scoring time into rules, features and weighted-sum sub-timers |

```mermaid
gitGraph
  commit id: "a9f14a0 (#62)"
  branch t5_old
  commit id: "1c..ea41268 (7, old)"
  checkout main
  commit id: "5935dbd 0021"
  commit id: "53357a6 bundle"
  commit id: "dcde782 D04"
  commit id: "e59f042 (#63)"
  branch Manjusha-Data-pipeline-workflow
  commit id: "1c1685c..7608f7e (7, rebased)"
```

## 2. What PR #63 changes (read-only summary)

PR #63 = 3 commits, 30 backend files, +512 / −56.

| Area | Change | Effect on matching |
|---|---|---|
| **Alembic 0021** `0021_image_url_text` | `brand_profiles.logo_uri` and `creator_profiles.profile_image_url`: `VARCHAR(500)` → `TEXT` (downgrade cuts to 500) | none: matching reads neither column |
| `app/core/content_types.py` | new deliverables `INSTAGRAM_CAROUSEL`, `YOUTUBE_LIVE`; `rate_card_key()`: `YOUTUBE_LIVE` → rate card `(YOUTUBE, OTHER)`, others unchanged | rules R-rates/R-budget (`eligibility_v4.rate_key`) and price lines (`discovery.py`) now go through `rate_card_key`. **Only campaigns asking for `YOUTUBE_LIVE` can score differently**; the pinned workload has none (the checks show 0 differences) |
| `brief_reader.py` | "carousel" → `INSTAGRAM_CAROUSEL` (was `INSTAGRAM_POST`); "long video" → `YOUTUBE_VIDEO`; "live stream / youtube live" → `YOUTUBE_LIVE` | flow A1 (rules parse) of **new** campaigns; stored campaigns are not re-read |
| `campaign.py` service + schema | D07 bundle: `describe.deliverables` sets `content_formats` and the requirement deliverables | flow A1–A3 bodies; no change to confirm/generate |
| **`search_refresh.py` (new)** + `config.search_refresh_on_save=True` | `POST/PUT /campaigns` and `PUT /brands/{id}` schedule a **BackgroundTask** that re-encodes that campaign's / brand's search vector (E5, changed rows only) | flows A and C: the search vector is no longer "manual until an operator runs E"; it is **background after each save**. FLOW_MAP section 4 is updated in the flow-harness step |
| `search.py` | `rebuild()` split into `documents_for()` + `index()` | allows indexing one entity (used by the harness for B6) |
| Instagram adapter, proposal, schemas | picture URLs, bundle fields | none for matching |

## 3. Throwaway upgraded (guard first)

| Step | Result |
|---|---|
| `hpc/t5/db/guard.py` | `guard: safe 127.0.0.1:56450/bb_t5_throwaway` |
| `alembic current` before / after | `0020_match_storage_slim` / **`0021_image_url_text (head)`** |
| Upgrade wall time (Python timer, includes alembic start-up) | **4.14 s** (contended) |
| Data manifest SHA (rows + max ids) | `49291dad…786c` → **`49291dad…786c` (unchanged)** |
| Why unchanged | 0021 only changes two column types; the data manifest hashes row counts and max ids, so no row moved |
| Schema fingerprint (new; sha256 over `information_schema.columns`: table, column, type, length, nullable; 618 columns) | 0020 (`bb_t5_checks` clone before recreation) **`0ed43afd…3f8f95`** → 0021 **`e0d47096…1b858c`** |
| Files | counts: `reports/data/sync_pr63_manifest.json`; the full manifest is outside the repo: `C:\bb_dumps\sync_pr63_manifest_full.json` |

From here on a run is identified by **data manifest `49291dad…` + schema `e0d47096…`** (+ git sha).

## 4. Tests (Rule A: dead local `DATABASE_URL`)

| Suite | Before (old base) | After (new base 7608f7e) |
|---|---|---|
| backend `tests/` | 1,570 passed, 127 skipped, 2 failed | **1,582 passed**, 127 skipped, 2 failed (+12 = 2 sub-timer tests + 10 from PR #63) |
| the 2 failures | Output02 `₹499` pattern, Output03 round trip | the same 2 (already failing before T5; not touched) |
| `hpc/t5/tests` (backend venv) | 62 passed, 1 skipped | 62 passed, 1 skipped |
| `hpc/t5/tests` (t5 venv) | 43 passed, 2 skipped | 43 passed, 2 skipped |

Log: `reports/data/sync_pr63_backend_pytest.txt`.

## 5. Effect on rows and scores, and the new references

First the **new code + 0021 against the pre-PR63 references** (backed up to
`C:\bb_dumps\refs_pre_pr63\`), then new references, then old vs old on the new base. The
`same_stored` clone `bb_t5_checks` was recreated from the 0021 throwaway before each pass.

| Check | Rows | New base vs pre-PR63 ref | Max abs diff | New ref vs itself | Build (s, contended) |
|---|---|---|---|---|---|
| `same_scores` | 8,292 | **PASS** (0 mismatches) | Sb 0, Sc 0, Sr 0 | **PASS** | 62.3 / 38.1 |
| `same_exclusions` | 53,976 | **PASS** (0) | – (exact) | **PASS** | 51.6 / 45.2 |
| `same_opportunities` | 230 | **PASS** (0) | 0 | **PASS** | 12.2 / 8.8 |
| `same_stored` | 1,680 | **PASS** (0) | Sb, Sc, Sr, structured, semantic 0 | **PASS** | 52.2 / 39.1 |

**PR #63 changes no score, exclusion, opportunity or stored row on the pinned subset.**

| Reference | parquet sha256 before | after | Data equal? |
|---|---|---|---|
| same_scores | `53046c0b…` | `1c368589…` | yes |
| same_exclusions | `07fbf2a2…` | `f17737b5…` | yes |
| same_opportunities | `ed6f4729…` | `6ef1c599…` | yes |
| same_stored | `6cd1de20…` | `6ec0f348…` | yes |

The file hashes differ only because each parquet embeds its run metadata (git sha, per-campaign
seconds); with the metadata removed the tables are equal (`Table.equals`, checked for
same_scores, and the compares above show 0 differences for all four). The JSON metadata files in
`hpc/t5/checks/ref/` are updated; the parquet files stay git-ignored.

## 6. Smoke run on the new base

Run `generate-smoke-20261128T101639Z-6518`: 3 pinned campaigns, dry run, `PIPELINE_TIMERS=1`.
**30.40 s** (old base, idle: 31.08 s). Coverage gaps 1.2 / 0.4 / 1.1 / 0.4% (limit 5%, all OK).
Flagged **contended?**: a guideline evaluation job from a second checkout was running at 10:08Z
and was gone by 10:17Z. I could not tell whether it overlapped this 30 s run, so the flag is set
to be safe.

| Stage | Old base (s) | New base (s) | Change |
|---|---|---|---|
| match.load_facts | 9.87 | 9.91 | +0.4% |
| match.rules | 8.33 | 7.02 | −16% (noise level for 1 repeat; rules code is unchanged except `rate_key`) |
| match.features | 2.45 | 2.60 | +6% |
| match.score | 7.47 | 7.58 | +1% |
| match.write | 0.44 | 0.46 | +5% |
| match.write_creator_tops | 2.00 | 2.32 | +16% |
| other (parents' self time) | 0.51 | 0.52 | – |
| **generate_all** | **31.08** | **30.40** | −2% |

![stages before vs after](../figures/sync_pr63_smoke_stages.png)

Sub-timers on the new base (`match.score`, 3 campaigns): rules 1.40 s, features 1.89 s, weighted sum
0.44 s, **excluded 3.82 s (50%)**: the finding in `subtimers.md` holds.

Single repeats: these are smoke numbers, and the differences in the table are within run-to-run
noise. The idle baseline (P4) will use repeats.

## 7. Results rows

10 rows in `results.csv`: `sync_pr63_alembic_0021_throwaway`, 8 × `sync_pr63_check_*`
(new_vs_old_ref, old_vs_old), and `sync_pr63_smoke_generate_all`. All are flagged contended.

## 8. Problems and fixes

| # | Problem | Effect | Fix |
|---|---|---|---|
| 1 | The data manifest SHA did not change after 0021 | it could not tell 0020 from 0021 | added a schema fingerprint (`information_schema.columns`); 0020 `0ed43afd…`, 0021 `e0d47096…` |
| 2 | Reference parquet hashes changed although the data is equal | could look like a score change | checked: only the embedded metadata differs; all compares are 0-difference |
| 3 | First `alembic upgrade` call from Python failed (`FileNotFoundError`, `alembic` without `.exe`) | nothing ran; `alembic current` still 0020 | called `alembic.exe`; upgrade OK |
| 4 | A guideline evaluation job and my own test suite / pip install ran during the checks | timings contended | flagged on every row; correctness unaffected |

## 9. How to run

```bash
git branch -f t5-backup-pre-pr63 HEAD && git rebase origin/main          # local only
cd backend && export DATABASE_URL=<throwaway URL>                         # never printed
.venv/Scripts/python ../hpc/t5/db/guard.py && .venv/Scripts/alembic.exe upgrade head
.venv/Scripts/python ../hpc/t5/db/manifest.py --out C:\bb_dumps\sync_pr63_manifest_full.json --public-out ../hpc/t5/reports/data/sync_pr63_manifest.json --source "..."
cd .. && bash hpc/t5/checks/make_checks_db.sh                            # clone for same_stored
# per check: compare (vs old refs) -> dump -> compare (old vs old)
PIPELINE_TIMERS=1 backend/.venv/Scripts/python hpc/t5/smoke_generate.py --campaigns 3 --out hpc/t5/reports/data/sync_pr63_smoke.json
hpc/t5/.venv/Scripts/python hpc/t5/figures/make_sync_pr63_figures.py
```
