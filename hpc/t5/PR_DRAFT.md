# Topic 5: HPC performance, all changes behind flags that are off by default

**Branch:** `Manjusha-Data-pipeline-workflow` → **`releaseHPC`**. The test-merge with releaseHPC
has 2 conflicting files (`.gitignore`, `backend/scripts/content_intelligence.py`); see "Merging"
below for the suggested resolutions.

## Summary

Topic 5 makes matching, search, document ingestion and the onboarding worker faster on one
2-core laptop, without changing any result.
- Every change is behind a `T5_*` flag that is **off by default**. Production behaviour is
  unchanged until the team turns a flag on.
- Every change passed bit-identity or row-level checks against the flags-off code.
- There is no new migration and no new dependency in the API image. Profiling tools live in
  `hpc/t5/.venv` only.

**What changes in the code:**
- **Matching:**
  - campaign-independent creator facts, the brief and the inputs are loaded once per run
    (`T5_FACTS_ONCE`, `T5_BRIEF_ONCE`, `T5_INPUTS_ONCE`);
  - the rules are vectorised with NumPy, and evidence is built only for stored pairs
    (`T5_KEYWORD_ONCE`, `T5_RULES_VEC`, `T5_EVIDENCE_LAZY`);
  - campaigns are scored in a process pool (`T5_WORKERS`; production stays at 1 with one vCPU).
- **Search rebuild:** length-sorted batched encoding (`T5_SEARCH_BATCH`) and set-based writes with
  one commit per 200 documents (`T5_SEARCH_BULKWRITE`).
- **Ingestion:** a linear-time chunker, batched embedding across documents, and COPY-staged writes
  (`T5_INGEST_LINEAR_CHUNK`, `T5_INGEST_BATCH`, `T5_INGEST_BULKWRITE`).
- **Content worker:** a warm worker that keeps the models loaded and also refreshes a new
  creator's search vector and clusters (`T5_WORKER_WARM`).
- **Tooling, all under `hpc/`:**
  - spans (`hpc/profiling/spans.py`, inactive unless `PIPELINE_TIMERS=1`);
  - the run scripts, checks, reports and figures in `hpc/t5/`.

## Results (idle runs, Intel i5-6300U, 2 physical / 4 logical, Windows 10)

| Workload | Before | After | Speed-up |
|---|---:|---:|---:|
| generate-all, 46 campaigns × 1,382 creators (dry run p50) | 368.5 s | 51.0 s | **7.23×** |
| per-campaign p50 / p99 (confirm request) | 7.79 / 10.22 s | 1.29 / 4.93 s | campaigns over the 10 s deadline: **6 / 138 → 0 / 138** |
| search-index rebuild, 1,924 documents | 1,227.7 s | 1,017.4 s | **1.21×** (commits 1,924 → 11) |
| ingestion, 200 PDFs | 216.8 s | 134.0 s | **1.62×** |
| new creator fully matchable (flow B, like-for-like) | 63.6 s | ≈ 37.4 s deployable today / ≈ 7.4 s with a long-lived worker | **1.7× / 8.7×** |
| new brand fully matchable (flow C, operator steps) | 37.0 s | 3.17 s | **11.7×** |

**Targets not met, with reasons, in `hpc/t5/reports/REPORT_T5.md` §4:**
- S(2) ≥ 1.6: got 1.31×, because 27 % of the run is serial;
- 5–10× from batching on a CPU: got 1.21×;
- ingestion ≥ 3×: got 1.62×.

The pre-build estimates are compared with the measured outcomes in
`hpc/t5/reports/SCOPE_ESTIMATES.md`.

## Checks

| Check | Result |
|---|---|
| bit identity, all 63,572 creator–campaign pair results (sha256) | identical with M1, M1c and M2 (p = 1 and 4) |
| `same_scores`, `same_exclusions`, `same_opportunities`, `same_stored` | **exact PASS** after every change, on both templates |
| search rebuilt with `T5_SEARCH_BATCH=1` | `same_vectors` cosine ≥ 0.9999, `same_top10` PASS; `same_scores` and `same_stored` within 1e-5 with **0 rank changes** (tolerance only for a batch-rebuilt index, decision 2026-11-30) |
| ingestion (`same_chunks`) | documents and chunks exact; vectors cosine ≥ 0.9999 when batched |
| content worker (`same_predictions`) | discrete fields exact, search vector bit-identical, floats ≤ 1.11e-6 (the baseline itself varies by 5.6e-7) |
| unit tests (2026-12-01, `DATABASE_URL` pointed at a dead local port) | `hpc/t5/tests`: 65 passed, 1 skipped. `backend/tests/unit`: 1,723 passed, 5 failed, 38 skipped. The 5 failures also fail on plain `origin/main` in the same environment (LLM client timeout and warm-up tests, Output02/03 feature tests). They are not caused by Topic 5. |

Each check passes old vs old and fails on one tampered value (`hpc/t5/reports/P3_checks.md`).

## Flags (all default off)

| Flag | Default | Turn on when |
|---|---|---|
| `T5_FACTS_ONCE`, `T5_BRIEF_ONCE`, `T5_INPUTS_ONCE`, `T5_KEYWORD_ONCE`, `T5_RULES_VEC`, `T5_EVIDENCE_LAZY` | off | after a check run on the target environment; identical results |
| `T5_WORKERS` | 1 | only on a host with ≥ 2 vCPUs (the laptop uses 3) |
| `T5_SEARCH_BATCH`, `T5_SEARCH_BULKWRITE` | off | the next full rebuild; vectors equal within cosine 0.9999, not bit-identical |
| `T5_INGEST_LINEAR_CHUNK`, `T5_INGEST_BATCH`, `T5_INGEST_BULKWRITE` | off | after `same_chunks` on the target |
| `T5_WORKER_WARM` | off | a deployment decision: a long-lived worker holds about 1.5 GB of the 2 GiB worker Job |

## How to reproduce

Follow `hpc/t5/REPRODUCE.md`:
- **What you need:** the runtimes, the pgvector container on 127.0.0.1, and the frozen data copy.
  The copy is not shared; flows use synthetic fixtures.
- **Final run:** `T5ENV=… bash hpc/t5/final/run_final.sh --sha <commit> --cpu-max 20`, from a fresh
  clone, resumable, about 47 min.
- **Smoke:** `--quick`, which takes no timings.

## Team findings (outside Topic 5; reported, not changed)

- **Exclusions page:** it reloads facts and re-scores about 3–4 times per call; the first view
  takes 5.3 s of 5.6 s (E8, Topic 8).
- **LLM client start-up:** about 7.2 s on the first call per process (A8, Topic 2).
- **`embed_pending()` is never called:** guideline chunks uploaded through the API keep no vector.
- **Worker pins and `Dockerfile.worker`:** they lack `sentence-transformers` (and `pillow`), which
  the encoder imports. To verify on the real image.
- **Shared search vectors:** they are E5 `614241f6`, not the pinned `fd1525a9`, so the first rebuild
  re-encodes everything.
- **Output01/02/03:** they are `candidate`, not active, in the production data, so clusters never
  form.
- **No `scoring-v2` ranker row in production.**
- **The search refresh on save** has no encoder in the API image.

Details: `hpc/t5/reports/REPORT_T5.md` §6.

## Merging (test-merge on 2026-12-01, not committed)

**Where the branch stands:** 62 commits ahead. It is 40 behind `origin/main` (b911974) and 7
behind `origin/releaseHPC` (de8cbc9). The merge base with both is 9ec2b6d.

| Target | Conflicting files | Alembic |
|---|---|---|
| `origin/main` | `.gitignore` (1 hunk), `backend/app/services/discovery.py` (1), `backend/scripts/content_intelligence.py` (2) | single head `0022_content_account_index` |
| `origin/releaseHPC` | `.gitignore` (1), `backend/scripts/content_intelligence.py` (2) | single head `0021_image_url_text` |

The branch adds no migration.

**Unit tests after the test-merge** (conflicts resolved for testing only: `.gitignore` and
`discovery.py` keep both sides; `content_intelligence.py` takes main's call and keeps both sides'
helpers):

| Tree | `backend/tests/unit` | `hpc/t5/tests` |
|---|---|---|
| plain `origin/main` | 2,016 passed, **10 failed**, 38 skipped | – |
| branch + `origin/main` | 2,056 passed, **10 failed** (the same 10), 38 skipped | 65 passed, 1 skipped |
| branch + `origin/releaseHPC` | 1,802 passed, **10 failed** (the same 10), 38 skipped | – |

**The merge adds no failing test.** The 10 failures already fail on `origin/main` alone:
- 5 in `test_content_shadow.py`, LoRA and peft;
- 3 in the LLM timeout and warm-up tests;
- 2 in the Output02/03 feature tests.

**Suggested resolutions:**
- **`.gitignore`:** keep both blocks.
- **`discovery.py`:** keep both. T5's `use_run_facts_cache` / `use_run_inputs_cache` and main's
  `purge_ended` are independent methods.
- **`content_intelligence.py`:** main and releaseHPC now rebuild a creator's clusters after every
  completed run (`after_run=_cluster_rebuilder`). Keep that. Reduce W1 (`T5_WORKER_WARM`) to the
  search-vector refresh only, so clusters are not built twice. This needs a small code change and
  a `same_predictions` rerun after the merge.
- **Overlap to check:** main added its own "per-run caches" (A3). After the merge, check that T5's
  `T5_FACTS_ONCE` / `T5_INPUTS_ONCE` and main's caches don't both apply. Then rerun the four
  exact checks.
- **A future T5 migration** would be `0023` with `down_revision` `0022_content_account_index`, not
  0021.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
