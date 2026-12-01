# Reusable prompt: HPC Topic 8 (Performance Engineering of an Enterprise AI Application)

Paste everything below the line into a new Claude Code session opened at the repo root
(`BrandBridge_AI`). Update the "Current state" section first if things have moved on.

---

You are continuing my HPC capstone work: **Topic 8, Performance Engineering of an Enterprise AI
Application**, done on the BrandBridge AI codebase (FastAPI + SQLAlchemy 2 + Postgres/pgvector,
React/Vite frontend). Read `CLAUDE.md`, `AGENTS.md`, `hpc/t8/HANDOFF_PROMPT.md` (this file) and
`hpc/t8/config.yaml` before doing anything.

## Goal and grading

Prove that the BrandBridge API serves more users, faster, on the same small server (target: Azure
B1, 1 vCPU, 1.75 GB), by measuring a baseline, finding each bottleneck with profilers, changing one
thing at a time, and showing before/after evidence.

- Plan of record: `~/Downloads/hpc/6_Topic8_v3_App_Performance_Workflow.pdf` (experiments E0-E10,
  steps 1-14, figures F1-F8, tables T1-T4). Scope/owners: `~/Downloads/hpc/2_Scope_of_Work_v3.pdf`.
- Course rules: `~/Documents/IIT Bombay/Semester 3/HPC/HPC Capstone – Submission Guidelines and
  Evaluation Criteria/`. Presentation **6 Dec 2026** (7 min + 3 min viva) = 60 %; report + code
  = 40 %. Graded on **depth of analysis**, not absolute numbers; hardware differences are allowed.
  Report sections: objective, baseline, hardware, approaches, performance analysis, results,
  conclusion. Results freeze **2 Dec 2026**.

## Rules (always)

1. Never touch Supabase or Azure. Load tests use only the local Postgres snapshot. Never print
   secrets (the repo `.env` has real keys); parameters files store secrets as `<set>/<empty>`.
2. Run `pytest` with a dead DB URL:
   `cd backend && DATABASE_URL=postgresql+psycopg://nobody:x@127.0.0.1:1/none .venv/bin/python -m pytest -q`
   and `ruff check` before finishing a change.
3. Every performance change goes in new code behind a setting that defaults **off**
   (e.g. `PERF_OPPORTUNITIES_BATCH`), so before and after run from the same commit.
4. One change at a time. Each kept change needs: a correctness gate (same results), a timing
   comparison, and `python3 hpc/t8/params.py diff <E0 run> <after run>` showing only the intended
   parameter changed.
5. Do not commit or push unless I ask. Never commit `.env`, `.env_mki_bkp` or anything under
   `hpc/t8/runs/`. Follow the repo's backend layering rules.
6. Explain in plain language; give the "why" behind each number. Don't claim things you have not
   verified (e.g. what Azure runs) — say what a statement is based on.

## Course alignment (check every step against this)

Source: the merged course PDF `~/Documents/IIT Bombay/Semester 3/HPC/HPC Capstone Project – Submission
& Evaluation Guidelines-merged.pdf` (guidelines + Week 1/3/4/5 + profiling, MPI, inference,
Kubernetes slides). Every experiment must use the course methods and say which one:
- The loop: model the expected bound -> measure -> classify (compute / memory / I/O / sync) ->
  change ONE thing -> re-measure; keep it only if it beats the run-to-run spread.
- Timing: warm-up excluded, many samples, repeats (>= 3), median/mean with spread, no best-of-N,
  absolute numbers next to every speed-up, hardware + software stack stated ("how to fool the
  masses" rules).
- Profiling: sampling (stack sampler), instrumentation (yappi), counters (pg_stat_statements);
  profile the smallest and largest configurations, not only 8 users.
- Scaling: USL (sigma, kappa, N*) for load vs users; for E4 (threads 8/16/40, workers 1/2) state
  strong scaling explicitly and add Amdahl / Karp-Flatt serial fraction and efficiency plots.
- Serving metrics: p50/p95/p99, throughput, **goodput** (req/s within target), cache hit rates;
  cost per million requests on B1 at the target (goodput, not peak) for the final report.
- Roofline / arithmetic intensity: use for the encoder and the search matrix-vector product
  (E2/E3); E3 ONNX int8 = post-training quantisation with a correctness gate (recall@5).
- Batching raises intensity: E5 (N+1 -> batched queries) and encoder micro-batching are the
  course's batching lever; replicas + load balancing = E4 workers.
- MPI only where it fits (batch precompute), Kubernetes not used (no microservices rule).

## Environment facts (this Mac)

- Apple M1, 8 cores, 16 GB, macOS. Repo: `~/Documents/IIT Bombay/Semester 3/AI-ML in Practice/
  capstone_guidelines/Project_code/BrandBridge_AI`, branch **`hpc/topic8`** (from `releaseHPC`,
  remote `upstream` = Harsh-Gupta19/BrandBridge_AI, fetch over HTTPS). Backup of the earlier work:
  branch `backup/t8-stash-2026-11-29`.
- Node: Homebrew `/usr/local/bin/node` is broken (ICU). Use
  `export PATH=/opt/homebrew/opt/node@22/bin:$PATH` (Node 22; Node 26 breaks the frontend tests).
- Backend venv `backend/.venv` (Python 3.12 arm64). Test-bed venv `hpc/t8/.venv` (Locust, pandas,
  matplotlib, scipy, py-spy, reportlab). `yappi` is installed in `backend/.venv` for profiling only
  (`hpc/t8/requirements-profiling.txt`). Word rendering: `hpc/t8/docx/` (npm `docx`).
- Local Postgres 16 (Homebrew, **x86_64 under Rosetta** — a recorded confound) on socket `/tmp`.
  Template DB `bb_t8` (snapshot at alembic `0021_image_url_text`, 525 MB, pgvector,
  pg_stat_statements). Each run clones it to `bb_t8_run` and drops it.
  `shared_preload_libraries = 'pg_stat_statements, auto_explain'` with tracking `none` by default;
  only `run.py --pg-stats` switches them on per connection. Server log:
  `/usr/local/var/log/postgresql@16.log`. Undo: `ALTER SYSTEM RESET ALL` + `brew services restart postgresql@16`.
- `.env` must have `SEARCH_MODEL_PATH=…/.local/huggingface/models--intfloat--multilingual-e5-small/snapshots/fd1525a9fd15316a2d503bf26ab031a61d056e98`
  (the pinned encoder revision; any other folder makes Search/Opportunities return 503).
- The encoder picks the Apple GPU (`mps`) automatically; Azure B1 is CPU-only (a confound).
- **Sleep:** on battery macOS sleeps even under `caffeinate`, which invalidates runs. Keep the
  charger in and the lid open during load tests.

## Test bed (hpc/t8)

| File | Purpose |
|---|---|
| `backend/app/core/perf.py` (+ hooks in `config.py`, `main.py`) | `PERF_INSTRUMENTATION`: one JSON line per request (ttfb, SQL count/ms, threads busy, loop lag) + `PERF_DB_DELAY_MS` (30 ms per SQL statement = remote DB stand-in) |
| `config.yaml` | API env for runs (mock LLM, blank social keys), flags, load shape (steps 1→64, 60 s warm-up, 180 s/step, think 1-3 s, seed 20261129), soak 8 users × 20 min |
| `locustfile.py` | BrandUser / CreatorUser, weighted tasks with tags (auth, search, opportunities, refresh, discover, exclusions, generate, ai, deals, wall, knowledge, profile, polling) |
| `run.py` | One run end to end: clone DB, mock LLM (1.85 s), API (1 uvicorn worker), sampler, Locust; `--shape mixed|ramp|soak|smoke`, `--tags`, `--flag NAME=v`, `--repeat`, `--workers`, `--profile yappi-cpu|yappi-wall`, `--pg-stats`; env overrides `T8_STEP_S`, `T8_WARMUP_S`, `T8_STEPS`, `T8_SOAK_S`; writes `runs/<id>/` (meta.json, requests.jsonl, locust_*.csv, process.csv, api.log, parameters.json, profiles/, pg_stat_statements.csv, auto_explain.log) |
| `analyze.py` | run → rows in `results.csv` (per step and route group: p50-p99, rps, 5xx %, SQL/request, threads busy; process CPU/RSS) |
| `scripts/capture_params.py` | `parameters.json`: every resolved setting, pool, threadpool, encoder, load, Postgres, versions (auto-run by run.py) |
| `params.py` | `ledger` → `parameters_ledger.csv`; `diff A B` → changed parameters |
| `scripts/check_run.py` | validity gate (finished, planned duration ±10 %, no history gap > 5 s) |
| `scripts/run_step1.sh` | resumable Step 1 batch (phases A profiling, B repeats, C ramps 90 s/step, D soak); waits for AC power, validates, retries, moves invalid runs to `runs/_invalid/` (reasons in `REASONS.csv`). Run: `caffeinate -dimsu bash hpc/t8/scripts/run_step1.sh A B C D`; progress `hpc/t8/step1_progress.log` |
| `scripts/yappi_serve.py` | API under yappi; SIGUSR1/SIGUSR2 bracket the load window → `profiles/yappi_<clock>_top.txt`, `.pstat`, `.callgrind` |
| `scripts/stack_sampler.py` (`run.py --profile stacks`) | in-process stack sampler → `flame_busy.svg`, `stacks_*.folded` (speedscope). Replaces py-spy, which cannot attach to the hardened python.org interpreter even with sudo (`pyspy_8u.sh` now only explains this) |
| `report.py` | figures F1 (p95 by group), F2 (throughput + USL fit, p95, 5xx), F6 (SQL/request), F7 (CPU, threads, RSS) + `summary.json` |
| `scripts/build_report.py` + `docx/render_docx.js` | editable Word report with data-driven interpretation |
| `scripts/params_pdf.py` | parameters reference PDF |

Rebuild a report (from `hpc/t8`):
```
.venv/bin/python report.py --off <run> --on <run> --out reports/<name>
.venv/bin/python scripts/build_report.py --off <run> --on <run> --dir reports/<name>
/opt/homebrew/opt/node@22/bin/node docx/render_docx.js reports/<name>/report_content.json reports/<name>/Report.docx
```

## What MATCHING_V2 means

`MATCHING_V2_ENABLED` switches the API between the old matching (off, the default) and Matching
v3.1 (on: stored pair scores, eligibility-v4, discover/exclusions/generate/explain routes, the
new Opportunities path, search keyword fallback, scoring on campaign confirm). Every E0 scenario
runs with both. "Off = what Azure runs today" is only **inferred** from the plan, the code default
and the runbook — not verified on Azure (ask Harshit to check App Service configuration).

## Current state (1 Dec 2026, 15:30 IST — update before reuse)

### Git
- Branch `hpc/topic8`, pushed to `origin` (mdsanghi/BrandBridge_AI_MKI). Last commit **b38f06d**
  "Topic 8 E4: worker scaling, threadpool cap and auth connection release" (E0-E5 and E4).
- **Uncommitted** since b38f06d: E8 code, tests, scripts and reports (list below).
  Commit only when I ask; never add `.env`, `.env_mki_bkp`, `hpc/t8/runs/` or Word lock files
  (`~$*.docx`).

### Experiments: status

| Exp | What | Setting(s) (default off) | Status |
|---|---|---|---|
| E0 | Baseline, MATCHING_V2 off and on | none | **Done**: 25 valid runs, report chapters 2-5 |
| E1 | Search corpus kept in memory | `PERF_SEARCH_CORPUS_CACHE`, `PERF_SEARCH_CORPUS_TTL_S`=60 | **Done**, kept on |
| E2 | One shared encoder + query LRU | `PERF_SHARED_ENCODER`, `PERF_QUERY_CACHE_SIZE`=512 | **Done**, kept on |
| E5 | Opportunities N+1 → one query each | `PERF_OPPORTUNITIES_BATCH` | **Done**, kept on (report chapter 7) |
| E4 | Workers 1/2/4 (E4a), threads 15 = pool (E4b) | `--workers`, `PERF_THREADPOOL_LIMIT` | **Done** 1 Dec: 2 workers 1.75x, 4 workers 2.18x (lower bounds); 15 threads deadlocks; E4c release kept (+36 % at 64 users) |
| E8 | Exclusions suggestions: one score_campaign call per campaign | `PERF_EXCL_ONCE` | **Done** 1 Dec, kept: 47/47 identical; cold p95 1.5x faster at 1-8 users; capacity unchanged (CPU) |
| Final | Every change off vs on, same code | all of the above | **Done** 1 Dec: peak 6.5 -> 11.6 req/s (1.78x), goodput 1.0 -> 4.3 (4.1x) |
| E3 | ONNX int8 encoder + roofline | new flag | **Skipped** (decision 1 Dec: close HPC by 2 Dec 7 AM) |

### E0 baseline (done; details in the report chapters 2-5)
- Mixed load peaks: flag off 7.4 req/s at 32 users, flag on 5.7 req/s; past ~25 users throughput
  falls (USL kappa dominates). 5xx at 64 users from DB pool timeouts (40 threads vs 5+10
  connections) → E4.
- Profiles (yappi, stack sampler, pg_stat_statements + auto_explain) agree: search rebuilt a ~46k-row
  corpus per request (→ E1); Opportunities ~88-100 SQL per request (N+1 → E5); exclusions re-score
  per rule (→ E8); `get_current_user` 8 % of in-progress time (candidate cache).
- Analysis: `scripts/step1_analysis.py` (E0 runs only) → `reports/E0_baseline/`.

### E1 + E2 (done 30 Nov; report chapter 6)
- Code: `backend/app/services/search_cache.py` (corpus cache, version counter + TTL,
  single-flight lock), `search.py` `_search_cached`, `ai/embeddings/search_encoder.py`
  `shared_encoder()` / `process_encoder()` + query LRU (used by search, search_refresh, knowledge),
  `search_refresh` invalidates the cache after saving vectors. Tests:
  `backend/tests/unit/test_search_perf_cache.py` (16).
- Gate `scripts/gate_e1e2.py` → `reports/E1E2/gate.json`: 800 searches, 0 mismatches.
- Batch `scripts/run_e1e2.sh A B C D E` (log `e1e2_progress.log`): 14 runs, all valid.
- Analysis `scripts/compare_e1e2.py` → `reports/E1E2/e1e2_summary.json`, figures G1-G6.
  Report `scripts/build_e1e2_report.py` → **`reports/E1E2/Topic8_Report_E0_E1E2.docx`**
  (= E0 report + chapter 6; Limitations → 7, Next steps → 8).
- Results (flag on unless stated): search p95 at 16 users 9.54 s → 170 ms (56x; plan gate 5x
  met), peak 2.4 → 29.8 req/s, SQL/search 10 → 2. Mixed peak off 7.4 → 32.7, on 5.7 → 8.6 req/s.
  Amdahl: search was 49 % of CPU → bound 1.95x, measured 1.52x. Goodput off 1.59 → 23.5, on
  0.94 → 2.33 req/s. Peak RSS 1834 → 1488 MB (E2 alone, gate ≥ 300 MB met) → 1074 MB (E1 + E2).
  After E1 + E2 `score_campaign` is 83 % of profiled CPU. **E1 + E2 is the new baseline.**
- Honest notes already in the report: 1-user p95 noise (2 TTL rebuilds in ~40 requests), USL N*
  718 for flag off is an extrapolation, E0 mixed r1 ran before the Postgres profiling extensions
  were preloaded (parameter diff uses r3), deals at 8 users rose (route mix, not E1/E2).

### E5 (done 30 Nov; report chapter 7)
- Evidence: `scripts/probe_opportunities.py` (read-only, local snapshot) groups every SQL
  statement of `DiscoveryService.opportunities_for_user`: 91.9 per warm request, of which 34
  `campaign_requirements` + 34 `brand_profiles` look-ups (one per live campaign) = N+1.
- Model-first estimate: 91.9 x 30 ms ≈ 2.76 s of round trips → 25.9 statements ≈ 0.78 s (3.55x).
- Change: `PERF_OPPORTUNITIES_BATCH` (config.py); `discovery.py` uses
  `CampaignRepository.requirements_for` + new `BrandRepository.get_many` when on. MATCHING_V2 on
  only (flag off = OpportunityService, untouched).
- Gate: 200/200 identical responses (416 cards), statements 91.9 → 25.9 (estimate 25.9).
  Tests `backend/tests/unit/test_opportunities_batch.py` (3); full suite 1833 passed; ruff clean.
- Batch `scripts/run_e5.sh A B C` (log `e5_progress.log`): 6 runs, all valid (Opportunities ramp
  E1E2 baseline + E5, mixed r1-r3 E5, yappi CPU). Analysis `scripts/compare_e5.py` →
  `reports/E5/e5_summary.json` + figures H1-H4. Report `scripts/build_e5_report.py` (reads the
  E1E2 report_content.json, so run build_e1e2_report.py first) →
  **`reports/E5/Topic8_Report_E0_E1E2_E5.docx`** (chapter 7; Limitations → 8, Next steps → 9).
- Results (vs E1 + E2): Opportunities ramp p95 at 8 users 3.34 s → 741 ms (4.5x), peak 4.9 → 11.8
  req/s, users within the 1 s target 0 → 32, SQL/request 82.7 → 16.4 (API removed 66.3 statements,
  same as the probe's 66.0). One request at 2 users 3.07 s → 673 ms (round trips 5.1x, Python
  458 → 127 ms). Mixed (3 repeats): peak 8.6 → 10.4 req/s (+20 %, ranges at 32 users 8.5-8.9 vs
  9.7-10.9 do not overlap), p95 at 32 users 6.93 → 4.96 s, at 64 users 3.3 → 6.6 req/s and 5xx
  1.8 → 0.7 %, USL N* 28 → 35, goodput 2.33 → 3.10 req/s. Versus E0: 5.7 → 10.4 req/s.
- Amdahl: Opportunities was 34 % of request time (8 users) → bound 1.51x; with its own speed-up
  4.55x Amdahl predicts 1.36x; measured 1.20x because the CPU became the limit.
- **Bottleneck moved to CPU:** at 32 users the API process uses 81 → 84 % of one core (GIL);
  generate got slower at 32 users (10.8 → 12.7 s, outside the spread) — more concurrent CPU work
  competing. yappi: score_campaign 74 % of CPU (exclusions + recovery_suggestions) → E4 / E8.
- Parameters PDF `reports/1-Topic8 Parameters Reference.pdf` rebuilt from the E5 run
  (`scripts/params_pdf.py runs/20261130T142723Z_E5_v2_true_mixed_r3`): new section 8 lists every
  setting per experiment (E0, E1, E2, E1+E2, E5) with its result; `parameters_ledger.csv` has all runs.
- Honest notes in the report: 1-user p95 rose (small sample, ~65 requests), the probe and the API
  count different "other" statements (not investigated; the removed count matches).

### E4 (done, 1 Dec 2026)
- Code: `PERF_THREADPOOL_LIMIT` (config.py, unset = AnyIO 40) applied in `main.py` lifespan;
  tests `backend/tests/unit/test_perf_threadpool.py` (3). `capture_params.py` records it.
  **Sampler fix** (`scripts/sampler.py`): one psutil.Process per worker pid (multi-worker CPU read
  0 before; 1-worker runs unaffected).
- Batch `scripts/run_e4.sh A B C` (log `e4_progress.log`), MATCHING_V2 on, base E1+E2+E5, 3 repeats,
  12 runs all VALID (+6 in phase D): A `w2`/`w4` (`--workers`), B `t15` (`PERF_THREADPOOL_LIMIT=15`),
  **C `w1` = 1-worker control on the same commit**. Needed because the E4 runs are on dc6bde3
  (merge of main: matching pair/suggestion caches, AI routing, ...) and the E5 runs on dd1cef9;
  E5 runs now only a grey reference. Merge alone: 1-worker peak 10.4 -> 11.2 req/s.
- Results (vs control, peak req/s): 1 w 11.2 @32; 2 w 19.7 @64 (S 1.75x, E 87 %); 4 w 24.5 @64
  (S 2.18x, E 55 %). Peaks at 64 users = largest load tested, so S are **lower bounds**; 64 users
  offer at most ~28 req/s (closed loop), so the rising Karp-Flatt (0.14 -> 0.28) cannot be
  separated from the test ceiling. Weak scaling 94-103 %. Amdahl f 0.26 (upper bound). RSS
  1.5 / 2.6 / 3.4 GB: only 1 worker fits B1.
- **E4b refuted the model-first prediction:** 15 threads = 15 connections deadlocks at 64 users
  (5xx 0.2 -> 54 %, CPU 4 %, 126-140 QueuePool time-outs per run, all 3 repeats). Cause:
  `get_current_user` (sync dependency, own thread) reads the user and its session keeps the
  connection while the endpoint waits for a second thread -> hold-and-wait. Not kept. Candidate
  fix: release the connection after the sign-in check.
- **E4c (`PERF_RELEASE_AUTH_CONNECTION`, off by default):** `AuthService.get_user(..., end_read=True)`
  expunges the user, rolls back, re-adds it (connection back to the pool, no extra query, skipped
  if the session has changes); `deps.get_current_user` passes the flag. Tests
  `backend/tests/unit/test_perf_release_auth_connection.py` (4, count pool checkouts). Batch phase D
  (`c15_v2_true` vs t15, `c40_v2_true` vs w1; 6 runs VALID). 40 threads: 64 users 8.6 -> 11.7 req/s
  (outside spread), p95 19.5 -> 8.9 s, 5xx 0.2 -> 0 %, 0 pool time-outs -> **kept**. 15 threads:
  5xx 54 -> 1.4 %, 30-42 time-outs left; likely second cycle = FastAPI validates a sync endpoint's
  response in the threadpool while the session still holds the connection (not tested yet).
- Outputs: `reports/E4/e4_summary.json`, figures K1-K5, **`reports/E4/Topic8_Report_E0_to_E4.docx`**
  (latest full report, chapter 8; Limitations 9, Next steps 10); parameters PDF rebuilt from
  `runs/20261130T215647Z_E4_w1_v2_true_mixed_r3` (section 8 has E4 rows).
- pytest: 2063 passed, 1 known failure (`test_worker_job.py::test_a_failed_download...`); ruff clean.

### E8 and the final before/after (done, 1 Dec 2026)
- Evidence: `scripts/probe_exclusions.py` (read-only local snapshot, 30 ms per statement, cache
  cleared, all 47 fixture campaigns): recovery_suggestions called score_campaign once per relaxable
  rule (144 calls, 3.1 per campaign), 54 SQL, 5.03 s median; cProfile: 84 % per-call input loading.
- Change: `PERF_EXCL_ONCE` (config.py, off by default). `pair_scoring.relax` accepts several codes
  (a pair whose single FAIL is any of them); `DiscoveryService._shadow_rankings` makes one
  score_campaign call for all rules and splits the ranking by rule (lists disjoint, pairs
  independent, so identical). Tests `backend/tests/unit/test_perf_excl_once.py` (4).
- Gate: 47/47 identical suggestions (53 suggestions); calls 144 -> 47, SQL 54 -> 21, 5.03 -> 3.68 s.
  Files `reports/E8/probe_{before,after}.{json,suggestions.json,profile.txt}`.
- Batch `scripts/run_e8.sh A B C` (log `e8_progress.log`), 12 runs all VALID: A exclusions ramp with
  `MATCHING_SUGGESTIONS_CACHE_SECONDS=0`, `x0` (off) vs `x1` (on) r1-r3 interleaved; B `all_v2_true`
  mixed = E1+E2+E5+E4c+E8 (control: E4 `c40`); C `none_v2_true` mixed = no Topic 8 setting, same code.
- E8 results: ramp p95 4.58 -> 3.04 s at 1 user, beyond spread at 1-8 users; >= 16 users no change
  (peak 0.59 -> 0.62 req/s): removed work was mostly I/O wait, capacity is CPU (GIL). Mixed vs c40:
  exclusions p95 lower at every load (32 users 10.9 -> 7.9 s), whole-app throughput within spread
  (Amdahl bound 1.007x, exclusions 4.9 % of time). Kept. Target p95 < 300 ms cold not met: needs
  suggestions stored at generate time (next step).
- **Final (none vs all, 1 worker, 3 repeats):** peak 6.53 -> 11.60 req/s (1.78x); 64 users 2.6 -> 11.6
  req/s, p95 39.5 -> 9.2 s, 5xx 4.2 -> 0 %; 32 users p95 8.55 -> 3.71 s; peak goodput 1.04 -> 4.26
  req/s (4.1x); USL N* 25 -> 51; throughput beats spread at 2-64 users (1 user within spread, p95
  2.42 -> 2.88 s on ~65 requests). Cost per million requests on B1 (~$13.14/month, East US) at the
  goodput peak $4.79 -> $1.17.
- Outputs: `scripts/compare_e8.py` -> `reports/E8/e8_summary.json`, figures L1-L4;
  `scripts/build_e8_report.py` (reads the E4 report_content.json) then
  `node docx/render_docx.js reports/E8/report_content.json reports/E8/Topic8_Report_Final.docx`
  -> **`reports/E8/Topic8_Report_Final.docx`** (latest full report: chapter 9 E8, chapter 10 final,
  Limitations 11, Next steps 12). Parameters PDF rebuilt from `runs/*_E8_all_v2_true_mixed_r3`.
- pytest: 2067 passed (+ the known `test_worker_job` failure, deselected); ruff clean.

### Uncommitted files since b38f06d
- Backend: `app/core/config.py`, `app/services/pair_scoring.py`, `app/services/discovery.py`,
  `tests/unit/test_perf_excl_once.py`.
- Test bed: `scripts/{probe_exclusions,compare_e8,build_e8_report}.py`, `run_e8.sh`,
  `compare_e1e2.py`, `params_pdf.py`, `.gitignore`, `results.csv`, `parameters_ledger.csv`,
  `reports/E8/`, the parameters PDF, this file.

### Committed earlier (in b38f06d and before)
- Backend: `app/core/config.py`, `app/services/{search,search_cache,search_refresh,knowledge,discovery}.py`,
  `app/ai/embeddings/search_encoder.py`, `app/api/v1/endpoints/search.py`,
  `app/repositories/brand_repo.py`, `tests/unit/test_search_perf_cache.py`,
  `tests/unit/test_opportunities_batch.py`; E4 (after e1da566): `config.py`, `main.py`,
  `tests/unit/test_perf_threadpool.py`, `app/api/deps.py`, `app/services/auth_service.py`,
  `tests/unit/test_perf_release_auth_connection.py`.
- Test bed: `hpc/t8/scripts/{gate_e1e2,compare_e1e2,build_e1e2_report,probe_opportunities}.py`,
  `compare_e5.py`, `build_e5_report.py`, `run_e1e2.sh`, `run_e5.sh`, `compare_e4.py`,
  `build_e4_report.py`, `run_e4.sh`, `sampler.py`, `capture_params.py`, `params_pdf.py`, `step1_analysis.py` (E0 filter), `.gitignore`, `results.csv`,
  `parameters_ledger.csv`, `reports/E1E2/`, `reports/E5/`, this file.

### Scripts added after Step 1 (from the repo root unless stated)
| Script | Purpose |
|---|---|
| `hpc/t8/scripts/gate_e1e2.py` | E1/E2 correctness gate (run in `backend/` with `DATABASE_URL=postgresql+psycopg:///bb_t8?host=/tmp`) |
| `hpc/t8/scripts/run_e1e2.sh`, `run_e5.sh` | resumable batches (same AC wait / validity / retry as run_step1.sh); `caffeinate -dimsu bash hpc/t8/scripts/run_e5.sh A B C` |
| `hpc/t8/.venv/bin/python hpc/t8/scripts/compare_e1e2.py` | E1/E2 figures + summary (needs the test-bed venv for matplotlib) |
| `hpc/t8/scripts/build_e1e2_report.py` then `node docx/render_docx.js reports/E1E2/report_content.json reports/E1E2/Topic8_Report_E0_E1E2.docx` (from `hpc/t8`, Node 22) | merged Word report |
| `hpc/t8/.venv/bin/python hpc/t8/scripts/compare_e5.py`, then (from `hpc/t8`) `scripts/build_e5_report.py` and `node docx/render_docx.js reports/E5/report_content.json reports/E5/Topic8_Report_E0_E1E2_E5.docx` | E5 figures, summary and the latest full report |
| `hpc/t8/scripts/probe_opportunities.py` | SQL per Opportunities request + response dump (E5 evidence and gate; `MATCHING_V2_ENABLED=true`, `PERF_OPPORTUNITIES_BATCH=false|true`) |

No LibreOffice on this Mac: check a Word report's text with `pandoc -t plain` and open it in Word.

## Next steps

0. Done 1 Dec evening: `hpc/t8/README.md` (reproduce the test bed) and the concise technical
   report `reports/Final/Topic8_Technical_Report.docx` (~2,240 words, 9 figures; builder
   `scripts/build_concise_report.py`, numbers for the final comparison read from e8_summary).
1. Phase 4 deliverables (HPC closes 2 Dec, 7 AM): final report from
   `reports/E8/Topic8_Report_Final.docx` and the 7-minute deck (presentation 6 Dec): before/after
   (L3), p95 by group (L4), goodput and cost per million, E5 batching, E4 scaling and the E4b
   deadlock story, E8 latency vs capacity (classify the bottleneck), Amdahl checks.
2. Future work (in the report, not done): suggestions stored at generate time (exclusions cold
   < 300 ms), vectorised pair scoring, per-process pool cache, ending the read transaction before
   response serialization (safe thread cap), E3 ONNX int8.
3. Topic 7 (reproducible, containerised training) done 1 Dec: `hpc/t7/` (README, pipeline,
   38 tracked runs, one weights SHA 194cd63d…, slim image 509 MB, byte-identical rebuilds,
   CI drift guards + rebuild check) and `hpc/t7/reports/Topic7_Report.docx`. Inputs it needs
   (`.local/t7/bb_t7.dump`, `.local/freeze_v2_data/splits/splits_v1.json`) are local only.

Start by telling me the state of the work (latest batch log in `hpc/t8/`, latest report
`reports/E8/Topic8_Report_Final.docx`) and what you propose to do next.
