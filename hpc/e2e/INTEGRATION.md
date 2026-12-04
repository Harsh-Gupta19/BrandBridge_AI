# End-to-end integration run: releaseHPC with Topics 2, 5, 7 and 8 merged

**What this is:** whole-system numbers on the merged code, every performance flag off vs every
flag on. **Topic 5's official numbers are in [hpc/t5/reports/FINAL.md](../t5/reports/FINAL.md)**:
they were measured on the frozen base 9ec2b6d (no main changes), like-for-like with Topic 5's
baseline. The numbers here also contain everything main added since then, so they do not replace
FINAL.md.

| | |
|---|---|
| Code | `origin/releaseHPC` **9319ddad** (2026-12-04), worktree `C:\bb_e2e`, branch `Manjusha-e2e-integration`; timings at **9e22158c** (= 9319ddad + the tooling in `hpc/e2e/` + a 3-line harness change, below) |
| Hardware | i5-6300U, 2 physical / 4 logical, 15.9 GiB, Windows 10; AC power, High performance scheme |
| Database | throwaway copies only, Postgres 16 + pgvector in Docker `bb-t5-throwaway` (127.0.0.1:56450): `bb_e2e_throwaway` (from `bb_t5_throwaway`, manifest 49291dad) and `bb_e2e_throwaway_e5` (from `bb_t5_throwaway_e5`), both migrated to **0022_content_account_index** (single head). The Topic 5 templates were not changed. No Supabase, no Azure |
| LLM | the shared fake LLM (hpc/t5/fake_llm.py, 1.85 s per call); no Gemini or Groq call possible (LLM guard, §3) |
| Data | synthetic fixtures only; encoder fd1525a9; 46 pinned campaigns × 1,382 creators, as_of 2026-11-28; 1,924 search documents; 200 synthetic PDFs; flows A/B/C × 5 events |
| Timing run | 2026-12-04 15:26–17:37 IST (2 h 11 min), idle profile, pre-flight CPU mean **2.91 %** (max 21.8 %, gate ≤ 20 %, no warning), 28 steps, all rc 0 |

## 1. What was merged

| Topic | Pull request | Merge commit | What it brings |
|---|---|---|---|
| 2: LLM and RAG | #83 | 7ccd365c | AI_* and RAG_* flags, hpc/t2 profiling and tests |
| 8: API serving | #84, #89 | d3397eb3, 8875da48 | PERF_* flags (E1, E2, E4c, E5, E8), hpc/t8; #89 also carries the hpc/t7 reports |
| 7: containerised training | #97 | 2c194902 | hpc/t7 (Dockerfile, pipeline, drift check); no application code |
| fix | #99 | 4f346cc9 | CI lint fixes, migration 0022 (index on `creator_content_items.social_account_id`) |
| 5: batch pipelines | #88, #121 | bbff4c1b, 9319ddad | T5_* flags and tooling; final results (FINAL.md, tag t5-final) |

`origin/main` (31856c03) is an ancestor of releaseHPC, so the merged code also contains main's
features since Topic 5's frozen base (matching explanations, per-run caches A3, cluster rebuild
after each worker run, content models v1.1, Groq-first provider order).

```mermaid
flowchart LR
  main[origin/main 31856c03] --> R[releaseHPC 9319ddad]
  T2[Topic 2 #83] --> R
  T8[Topic 8 #84 #89] --> R
  T7[Topic 7 #97] --> R
  F[fix #99: migration 0022] --> R
  T5[Topic 5 #88 #121] --> R
  R --> E[Manjusha-e2e-integration: hpc/e2e tooling]
  E --> C[correctness: off refs, on compares]
  E --> T[timings: off x1, on x3]
```

## 2. Flags ([FLAGS.md](FLAGS.md))

"All off" = every default. "All on" = each owner's kept value
([flags_on.env](flags_on.env)): Topic 5's 14 (T5_*_ONCE, T5_RULES_VEC, T5_WORKERS=3 with the LPT
order hint, search and ingest batching and bulk writes, T5_WORKER_WARM), Topic 2's 7 (client
cache, 5 parallel explain workers, json_schema mode, per-prompt token limits, JSON repair, fused
RAG SQL, RAG retrieval cache), Topic 8's 5 (corpus cache, shared encoder, opportunities batch,
release auth connection, exclusions once; PERF_THREADPOOL_LIMIT stays unset because it can
deadlock). **Topic 7 has no flag.** Always on in both runs, so they cannot show up as an off-vs-on
difference: migration 0022, the matching run caches (A3), Groq-first provider order, the 12 s
chain budget, the cluster rebuild after each worker run.

**Coverage:** the five pipelines exercise Topic 5's flags fully. They exercise Topic 8's
opportunities batch and exclusions-once only through flow API steps, and Topic 2's chain flags
only through flow A's 3 fake-LLM calls per run. RAG is off in the flow harness (RAG_* flags not
exercised), and the harness login override bypasses auth (PERF_RELEASE_AUTH_CONNECTION not
exercised). Topic 8's own gates (§4) cover E1, E2, E5 and E8 directly.

## 3. Correctness: all flags off vs all flags on

The off pass dumped every reference on the merged code; the on pass compared against it
([run_e2e.sh](run_e2e.sh); reports in [reports/](reports/)). Exact mode everywhere except where
the search index was rebuilt with batching (T5_CHECK_TOL=1e-5, no rank change allowed, as
hpc/t5/WORKING_RULES.md allows); same_predictions with the float gate. **Off pass: 20 / 20 steps
ok. On pass: 23 / 23 steps ok, every check PASS.**

| Check | Where | Mode | Rows compared | Result |
|---|---|---|---:|---|
| same_scores | original copy, 46 campaigns | exact | 127,144 | **PASS**, max diff 0 |
| same_exclusions | original copy, 46 campaigns | exact | 827,556 | **PASS** |
| same_opportunities | original copy | exact | 230 | **PASS**, max diff 0 |
| same_stored (apply on a fresh clone) | original copy, 46 campaigns | exact | 8,330 | **PASS**, max diff 0 |
| same_scores / exclusions / opportunities / stored | e5 copy, 3 pinned campaigns | exact | 8,292 / 53,976 / 230 / 1,680 | **PASS** ×4, max diff 0 |
| same_vectors | search rebuilt (batched) vs rebuilt (off) | cosine ≥ 0.9999 | 1,924 docs | **PASS**, min cosine 0.99999988, max abs 6.7e-8 |
| same_top10 | 200 fixed queries | ids | 200 | **PASS**: 200 same, 0 tie-order, 0 different |
| same_scores | rebuilt index | tolerance 1e-5 | 8,292 | **PASS**, Sb max 1e-5 (one 5th-decimal step), Sr 0 |
| same_exclusions / opportunities | rebuilt index | exact | 53,976 / 230 | **PASS** |
| same_stored | rebuilt index | tolerance 1e-5 | 1,680 | **PASS**: 0 rows beyond tolerance, **0 rank changes** |
| same_chunks | ingest, 200 PDFs | exact; vectors by cosine (batched) | 5,997 | **PASS** |
| same_predictions | flow B worker outputs | discrete exact, float gate | 310 | **PASS**, max float diff 4.9e-7 ≤ gate 1.1e-6 |

**LLM guard** ([llm_guard.py](llm_guard.py), run before each pass and before the timings): in
generate-all, apply and the checks, every LLM slot is unset (key unset, "not configured",
AI_CHAINS_ENABLED false); in flows, search rebuild and ingest, LLM and LLM_FALLBACK carry only the
harness's fake key and point at 127.0.0.1, LLM_FALLBACK2 unset; no other *_API_KEY set; no root
.env in the worktree. Result every time: "no real provider can be called". No log line names a
Google, Groq or OpenAI host.

## 4. Tests

Run on the merged code with a dead DATABASE_URL (Rule A); every failure was checked on plain
`origin/main` (31856c03) or on the topic's own merge commit.

| Suite | Merged code | Fails also on main / the topic's merge? |
|---|---|---|
| backend unit (`backend/tests/unit`) | 10 failed, 2,193 passed, 38 skipped | **yes, all 10** (main: 11 failed): content_shadow ×5 (LoRA/peft), knowledge_answer ×1, output02 ×1, output03 ×1, rag_warm_up ×2 |
| frontend (`npm test`, vitest) | 1 failed, 250 passed | **yes** (main: 5 failed): authPages "can deselect a profile…" times out at 5 s, also alone |
| Topic 5 (`hpc/t5/tests`) | 65 passed, 1 skipped | – |
| Topic 2 (`hpc/t2/tests`) | 7 failed, 60 passed | **3 yes** (also at 7ccd365c: two Kaggle helper tests need Linux `os.killpg`, one timing assertion); **4 no**, below |
| Topic 8 gates (`gate_e1e2`, `probe_exclusions`, `probe_opportunities`, off vs on) | 800 searches 0 mismatches, cached query vectors identical; exclusion suggestions 46 / 46 equal (score_campaign calls 141 → 46); opportunities 20 / 20 equal (SQL per request 59 → 25) | – |
| Topic 7 (`check_drift.py`) | passed: 1 Alembic head, 0 CRLF files | – |

**The 4 Topic 2 failures that are new on the merged code** are all in
`test_chain_profile_mock.py`: test_happy_path_is_one_call, test_422_switches_method_on_the_same_provider,
test_timeout_falls_back_to_the_other_provider, test_sdk_retries_hide_inside_one_attempt. They pass
at Topic 2's merge (7ccd365c), and the whole file passes on the merged code with
`AI_PROVIDER_ORDER=gemini_first`. Cause: main's Task C made **groq_first** the default
(`backend/app/ai/chains/base.py`), so the chain now starts on the fallback slot; the tests were
written for the old order (they expect `mock-primary` first and two client inits). This is an
interaction between Topic 2's tests and a main default, not a change in what the code computes.
**Recorded, not fixed**; the one-line fix (pin `ai_provider_order="gemini_first"` in the test's
`providers` fixture) is Topic 2's owner's call.

## 5. Timings: all flags off (1 run) vs all flags on (3 runs)

Work time comes from the spans, with Topic 5's own functions (make_baseline.generate,
flows_report, compare_pipelines), so each measure means what it means in FINAL.md. Step time is
the whole process (start-up and exit included). **Core-seconds = step wall × mean system CPU % ×
4 logical threads** (1 s samples of the whole machine). Peak RSS: see the note under the table.
Flows B and C off are **like-for-like** (harness-only start-up removed: 3.6 s per fresh ML
process, 3 in flow B, 2 in flow C, as in FINAL.md); on uses the warm worker.
Script: [make_e2e.py](make_e2e.py); all numbers: [e2e_summary.json](e2e_summary.json),
[results.csv](results.csv) (Topic 5's C1 columns).

![off vs on](e2e_off_vs_on.png)

| Pipeline | Measure | Off (s) | On p50 (s) | On runs (s) | CV on | Speed-up | Step off / on p50 (s) | Core-s off / on | Mean system CPU off / on (%) | Peak RSS off / on (MB) |
|---|---|---:|---:|---|---:|---:|---:|---:|---:|---:|
| generate-all dry, 46 campaigns | discovery.generate_all span | 389.56 | **52.56** | 49.36, 52.56, 53.49 | 4.2 % | **7.41×** | 397.6 / 57.4 | 546 / 149 | 34.3 / 64.7 | – / 1,100 |
| generate-all --apply, 46 campaigns | discovery.generate_all span | 389.95 | **61.59** | 60.00, 62.10, 61.59 | 1.8 % | **6.33×** | 403.9 / 70.1 | 543 / 175 | 33.6 / 62.5 | – / 1,553 |
| search rebuild, 1,924 documents | search.rebuild span | 1,209.66 | **1,021.01** | 1,008.17, 1,021.01, 1,028.32 | 1.0 % | **1.18×** | 1,265.7 / 1,045.7 | 3,774 / 3,195 | 74.5 / 76.4 | 1,083 / 1,187 |
| ingestion, 200 PDFs | ingest work (spans) | 226.81 | **149.35** | 149.53, 148.89, 149.35 | 0.2 % | **1.52×** | 250.9 / 171.4 | 710 / 440 | 70.8 / 64.2 | 1,124 / 1,193 |
| flow A, new campaign (fully matchable p50) | flow spans | 6.35 | **5.56** | 5.59, 5.56, 5.51 | 0.7 % | **1.14×** | 86.0 / 78.2 | 116 / 108 | 33.8 / 34.5 | – / – |
| flow B, new creator (fully matchable p50) | flow spans, like-for-like | 65.87 | **9.64** | 9.55, 9.67, 9.64 | 0.7 % | **6.83×** | 416.5 / 93.3 | 494 / 141 | 29.6 / 37.8 | 1,488 / 1,817 |
| flow C, new brand (fully matchable p50) | flow spans, like-for-like | 37.51 | **3.27** | 3.34, 3.27, 3.26 | 1.2 % | **11.46×** | 237.3 / 57.1 | 286 / 82 | 30.1 / 35.9 | 1,122 / 1,410 |

| generate-all | per-campaign p50 / p95 / p99 off (s) | p50 / p95 / p99 on, p50 of 3 (s) | campaigns over 10 s, off | over 10 s, on (3 runs) |
|---|---:|---:|---:|---:|
| dry | 8.23 / 10.31 / 11.06 | 1.89 / 2.81 / 3.05 | 5/46 | 0/138 |
| apply | 8.14 / 10.17 / 10.43 | 1.96 / 2.82 / 3.10 | 3/46 | 0/138 |

**Peak RSS:** search and ingest report the process's own peak (from run_search.py and run_ingest.py).
The other rows come from [proc_sampler.py](proc_sampler.py), which only counts python processes
started after it took its first snapshot. That sometimes missed the step's main process, which
can start first, so those rows are the **worker or child processes only**: the generate-all pool
workers, flow B/C ML processes or the warm worker. "–" means not measured (the off dry run and
flow A run in one process). Postgres in Docker is never included. A defect of the e2e tooling,
recorded here; the timings are not affected.

Flow B, Topic 5's other measures with compare_pipelines' own formula: like-for-like before
**65.87 s**, deployable today (fresh process per 5-min tick) **39.69 s**, long-lived warm worker
p50 / p95 / p99 **9.64 / 27.00 / 27.32 s** (FINAL.md: 63.6, 36.94, 8.26 / 30.62 / 41.47).

Flow A, every step present in both runs (like-for-like rows), p50 per event:

| Step | What | Kind | Off p50 (s) | On p50 of 3 runs (s) |
|---|---|---|---:|---:|
| A1 | POST /campaigns: create + rules brief parse | in_request | 0.12 | 0.12 |
| A2 | PUT /campaigns/{id}: save describe step | in_request | 0.09 | 0.09 |
| A3 | PUT confirm: check + generate in request (10 s deadline) | in_request | 6.02 | 5.37 |
| A5 | GET recommendations + exclusions (first view) | in_request | 5.17 | 4.88 |
| A6.production | POST explain (production mode) | in_request | 0.61 | 0.48 |
| A6.llm | POST explain (llm mode) | in_request | 0.60 | 0.48 |

Flow B, every step present in both runs (like-for-like rows), p50 per event:

| Step | What | Kind | Off p50 (s) | On p50 of 3 runs (s) |
|---|---|---|---:|---:|
| B1 | POST /auth/register (creator) | in_request | 0.28 | 0.29 |
| B2a | POST youtube connection (OAuth start) | in_request | 0.04 | 0.04 |
| B2a' | POST oauth/complete (+ BackgroundTask read: recorded posts) | in_request | 0.20 | 0.20 |
| B2c | POST /creators: import account + posts | in_request | 0.29 | 0.28 |
| B2d | PUT /creators: basics, content, rates + publish | in_request | 0.35 | 0.33 |
| B3 | POST content-analysis/run (open request) | in_request | 0.04 | 0.04 |
| B5 | POST opportunities/refresh (before analysis) | in_request | 1.27 | 1.53 |
| B4 | worker tick (cron */5): models, Output01/02/03, summary | batch | 35.11 | 5.36 |
| B6 | search vector for this creator (operator; scoped rebuild) | operator | 18.15 | 0.00 |
| B7 | build-clusters for this creator (operator) | operator | 19.59 | 0.00 |
| B5b | POST opportunities/refresh (fully matchable) | in_request | 1.26 | 1.53 |

Flow C, every step present in both runs (like-for-like rows), p50 per event:

| Step | What | Kind | Off p50 (s) | On p50 of 3 runs (s) |
|---|---|---|---:|---:|
| C1 | POST /auth/register (brand) | in_request | 0.30 | 0.37 |
| C2 | POST/PUT /brands: company, products + publish (+ BackgroundTask search refresh) | in_request | 0.20 | 0.19 |
| C3a | POST guideline PDF (+ BackgroundTask ingest) | in_request | 0.14 | 0.14 |
| C3b | embed pending guideline chunks (operator; no caller in the app) | operator | 21.76 | 0.15 |
| C4 | search vector via the script path (operator; whole corpus) | operator | 22.37 | 2.46 |

## 6. Which topic's flags give each gain

| Pipeline | Gain off → on | From | Evidence in the spans |
|---|---|---|---|
| generate-all dry / apply | 7.41× / 6.33× | **Topic 5** | load_facts 165.7 → 3.3 s, score 84.5 → 9.8 s, SQL 739 → 49 statements, 3 pool workers. No Topic 2 or 8 flag is on this path (PERF_EXCL_ONCE and PERF_OPPORTUNITIES_BATCH act on API calls, not generate-all) |
| per campaign | p95 10.31 → 2.81 s; over 10 s: 5 / 46 → 0 / 138 | **Topic 5** | m2.task per campaign in the pool |
| search rebuild | 1.18× | **Topic 5** (T5_SEARCH_BATCH, T5_SEARCH_BULKWRITE) | encode 1,155.6 → 1,012.3 s, write 51.2 → 6.1 s, commits 1,924 → 11. Topic 8's shared encoder is for API search, not this script |
| ingestion | 1.52× | **Topic 5** (T5_INGEST_*) | embed 179.9 → 125.5 s, chunk 12.8 → 3.7 s, encode calls 200 → 60, commits 201 → 5 |
| flow A | 1.14× | **Topic 5**, mostly; Topic 8 cannot be separated | A3 (confirm + generate in the request, Topic 5's matching flags) 6.02 → 5.37 s. A5 (recommendations + exclusions) 5.17 → 4.88 s: both Topic 5's matching flags and Topic 8's PERF_EXCL_ONCE act inside this one step, and the spans don't split them |
| flow B | 6.83× | **Topic 5's warm worker** (T5_WORKER_WARM) | B4 35.11 → 5.36 s, B6 18.15 → 0, B7 19.59 → 0 (the warm worker does this work in its own requests). Topic 7 has no code in the flow. Topic 8's PERF_OPPORTUNITIES_BATCH is on B5/B5b, which got **slower** (next section) |
| flow C | 11.46× | **Topic 5's warm worker** | C3b 21.76 → 0.15 s, C4 22.37 → 2.46 s |
| Topic 2 (LLM) | none visible | – | flow A makes 3 fake-LLM calls per run with flags off and on alike (FINAL.md's runs: 15; main now caches explanations), at a fixed 1.85 s. The client cache and structured mode save milliseconds; parallel explain needs several explanations at once. Topic 2's own report measures these |

### Off-vs-on difference the spans cannot attribute

**Flow B, B5 / B5b (POST opportunities/refresh): 1.27 → 1.53 s and 1.26 → 1.53 s with flags on
(+0.26 s, +21 %).** Inside `creator.opportunities.refresh` the whole difference is in
`match.score` (1.110 → 1.372 s p50), with the same SQL (24 statements, 12 in load_facts). The
spans carry no score split on this path, so they cannot tell which flag causes it. Candidates:
Topic 5's per-campaign scoring flags on the single-creator path (T5_RULES_VEC, T5_EVIDENCE_LAZY),
or the warm worker's process sharing the 4 threads. Topic 8's PERF_OPPORTUNITIES_BATCH is on the
same request but reduces SQL, and the SQL count is unchanged here. The result is correct
(same_opportunities and same_predictions pass); it is recorded as a possible interaction between
topics, **not fixed**. One run per flag would settle it.

## 7. Against Topic 5's baseline and FINAL.md

**Flags-off dry run vs Topic 5's baseline.** Step time 397.6 s here vs 378 s (baseline p50).
Work time (discovery.generate_all span) **389.56 s vs 368.46 s: +21.1 s (+5.7 %)**. Start-up and
exit take about the same in both (8.0 s vs 9.5 s), so the gap is in the work:

| Stage | Baseline (s) | e2e off (s) | Δ (s) | SQL statements | SQL time (s) |
|---|---:|---:|---:|---|---|
| match.load_facts | 157.59 | 165.67 | +8.08 | 552 → 552 | 32.8 → 35.6 |
| match.rules | 84.43 | 90.21 | +5.78 | 0 | – |
| match.features | 29.02 | 35.32 | +6.30 | 138 → 138 | 4.34 → 4.46 |
| match.score | 84.12 | 84.48 | +0.36 | 0 | – |
| match.write + write_creator_tops + other | 13.29 | 13.88 | +0.59 | 47 → 49 | |

- **The rules code has no change since the frozen base** (backend/app/core/matching is identical
  to t5-final), yet the rules stage is +6.8 %. Score, also pure Python, is +0.4 %. Load_facts runs
  the same 552 statements, and their SQL time is +2.8 s (+8.5 %). So part of the gap is the same
  code running slower in this single off run, on a different day (battery at 53 % and charging vs
  100 %). The spans cannot say why.
- **Features (+6.3 s, +21.7 %) is the outlier.** Its input path did change on main:
  pair_scoring.py now drops the clusters of categories a creator removed (bfd3be5f). The spans
  cannot separate that change from the machine state.
- match.write_creator_tops runs 5 statements instead of 3: main's A1 (e438e8c2) checks
  that a creator's top campaigns are still live. Small (+0.02 s).

The off apply is +2.4 % against the baseline (389.95 vs 380.70 s), ingest +4.6 % (embed 179.9 vs
172.6 s) and search −1.5 % (1,209.7 vs 1,227.7 s). That pattern fits run-to-run machine state more
than a code change.

**Flags on vs FINAL.md.**

| Workload | FINAL.md (frozen base) | e2e on, p50 of 3 | Δ | Why, from the spans |
|---|---:|---:|---:|---|
| generate-all dry | 49.94 s | 52.56 s | +5.2 % | stages (FINAL p50 → e2e on r1): rules 31.1 → 29.7, features 32.8 → 32.7, load_facts 1.8 → 3.3, "other" (main process + pool) 21.7 → 21.4 s; per campaign p50 1.79 → 1.89 s. The run CV is 4.2 % (49.36 – 53.49 s); FINAL's r3 was 49.45 s, so r1 here (49.36 s) matches it |
| generate-all apply | 58.94 s | 61.59 s | +4.5 % | match.write 13.5 s (r1); otherwise the same pattern as the dry run |
| search rebuild | 1,078.4 s | **1,021.0 s** | **−5.3 %** | FINAL's run had a slow start (import 52.1 s, encode 1,069.8 s). Here import is 15.5 s and encode 1,012 s, matching Topic 5's after-step runs (encode 996 – 1,021 s). FINAL.md §4 calls its own number slower than expected for this reason |
| ingestion | 158.8 s | **149.35 s** | −6.0 % | embed 125.5 vs 133.9 s; between FINAL and the after-step runs (132 – 136 s work) |
| flow A fully matchable | 5.35 s | 5.56 s | +3.9 % | A3 5.03 → 5.37 s (generate in the request), the per-campaign gap above |
| flow B warm worker | 8.26 s | **9.64 s** | **+16.7 %** | B4 (worker tick) 3.77 → 5.36 s per event. Two main changes that are not in the frozen base run inside the tick: the **cluster rebuild after each completed run** (c46db70a; it has no span of its own and shows as `worker.tick` self time, 0.18 → 8.67 s per 5-event run), and a slower **creator summary refresh** (`worker.summary` 0.40 → 4.91 s per run, bfd3be5f). worker.predict is 6.5 s per run faster. Always on, so the same in the off run |
| flow C | 3.30 s | 3.27 s | −0.9 % | the same |

## 8. Failures and interactions (recorded, not fixed)

1. **Topic 2 tests × main's groq_first default**: 4 tests (§4). One-line test fixture fix for
   Topic 2's owner to agree.
2. **Flow B B5/B5b +0.26 s with flags on** (§6): the spans place it in match.score; the flag is not
   identified. Correctness unaffected.
3. **Flow B's worker tick is slower than in FINAL.md** because of main's always-on cluster rebuild
   and summary refresh (§7). Not caused by any flag, but it erodes Topic 5's warm-worker gain:
   8.26 → 9.64 s.
4. **Tooling:** peak RSS of the main process was missed for some steps (§5 note). In the
   `C:\bb_main` folder (a temporary main checkout, no longer a git worktree), Windows still holds
   a file open, so the folder could not be deleted. Delete it by hand.
5. **Pre-existing failures** shared with origin/main (backend 10, frontend 1) are listed in §4.

## 9. How to reproduce

```bash
cd /c/bb_e2e
bash hpc/e2e/run_e2e.sh off && bash hpc/e2e/run_e2e.sh on   # correctness (about 2.5 h + 1.5 h)
bash hpc/e2e/run_t8_gates.sh                                 # Topic 8's own gates
bash hpc/e2e/run_timings.sh                                  # timings, idle laptop (about 3 h)
hpc/t5/.venv/Scripts/python hpc/e2e/make_e2e.py && hpc/t5/.venv/Scripts/python hpc/e2e/make_e2e.py --report
```

Harness change, in this branch only: `hpc/t5/flows/harness.py` takes the clone template from
`T5_TEMPLATE` (default `bb_t5_throwaway`, so Topic 5's own runs are unchanged) and keeps
`AI_MAX_TOKENS_BY_PROMPT`, a Topic 2 flag whose name contains "TOKEN", which the secret filter
would otherwise remove.
