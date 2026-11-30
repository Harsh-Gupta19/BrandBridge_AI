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
   (e.g. `PERF_OPP_BATCH`), so before and after run from the same commit.
4. One change at a time. Each kept change needs: a correctness gate (same results), a timing
   comparison, and `python3 hpc/t8/params.py diff <E0 run> <after run>` showing only the intended
   parameter changed.
5. Do not commit or push unless I ask. Never commit `.env`, `.env_mki_bkp` or anything under
   `hpc/t8/runs/`. Follow the repo's backend layering rules.
6. Explain in plain language; give the "why" behind each number. Don't claim things you have not
   verified (e.g. what Azure runs) — say what a statement is based on.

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

## Current state (30 Nov 2026, morning — update before reuse)

- Step 0 (test bed restore, tests, smoke runs) done. Nothing committed yet: working tree on
  `hpc/topic8` has `backend/app/core/{config.py,main.py}` modified and `perf.py`,
  `tests/unit/test_perf_instrumentation.py`, `hpc/` untracked (`.env_mki_bkp` must never be added).
- **Step 1 batch finished** at 02:20 on 30 Nov: all 25 runs valid (mixed r1-r3 off/on, 5
  profiling runs, 10 ramps, 2 soaks, 2 smoke). Analysis: `scripts/step1_analysis.py` →
  `reports/E0_baseline/step1_summary.json` + figures F2b, F8-F12; the Word report includes them. Check `hpc/t8/step1_progress.log` (look for `STEP 1 BATCH FINISHED`,
  `INVALID`, `GIVING UP`, `waiting for AC`). If it was interrupted, re-run the same command: it
  skips runs that already have a valid result. Validate any run with
  `python3 hpc/t8/scripts/check_run.py hpc/t8/runs/<id>`.
- Valid runs so far (all in `results.csv`):
  - mixed r1: `20261129T133238Z_E0_v2_false_mixed_r1`, `20261129T135525Z_E0_v2_true_mixed_r1`
  - mixed r2/r3: `…163823Z/…172340Z_E0_v2_false_mixed_r2/r3`, `…170056Z/…174619Z_E0_v2_true_mixed_r2/r3`
  - profiling (8 users, 240 s): `…153500Z_E0_prof_cpu_v2_true`, `…162036Z_E0_prof_cpu_v2_false`,
    `…162505Z_E0_prof_wall_v2_true` (yappi, `profiles/`), `…162934Z_E0_sql_v2_true`,
    `…163359Z_E0_sql_v2_false` (`pg_stat_statements.csv`, `auto_explain.log`)
  - ramps (90 s steps): search, opportunities, refresh, auth × off/on; exclusions, generate on
    (refresh off = all 404, n/a); soak 20 min off/on; stack-sampling run (flame graph). List all with `ls hpc/t8/runs`.
    exclusions, generate on); soak 20 min off/on.
- 10 runs are quarantined in `hpc/t8/runs/_invalid/` (reasons in `REASONS.csv`): this morning's
  runs without meta.json, and runs hit by a Mac sleep (on battery, caffeinate does not prevent
  it; a sleep stops Locust's clock, so the run stretches and its latencies are invalid).
- Flame graphs done without sudo: `…20261130T041745Z_E0_stacks_v2_true_soak_r1` (figure F4 in the report).
- Reports: `hpc/t8/reports/E0_baseline/Topic8_E0_Report.docx` (r1 only so far, editable; a rebuild
  overwrites it), parameters PDF in `hpc/t8/reports/`.

Findings so far (r1 + profiling):
- Throughput: flag off peaks 7.5 req/s at 32 users (USL optimum ~27), flag on 6.0 req/s (~25);
  past the optimum throughput falls (κ dominates, σ ≈ 0). p95 at 1→8→64 users: off
  1.7→2.5→32.7 s, on 2.5→4.6→38.8 s; 5xx at 64 users 2.8 % / 4.0 %, all from SQLAlchemy
  `QueuePool limit` timeouts (40 threads vs 5+10 connections) → E4.
- At 64 users the API uses ~50-60 % of one core while ~39 of 40 threads are busy: requests wait
  (pool, SQL round trips, LLM), they do not compute → contention-bound on this machine.
- yappi CPU (flag on, 8 users): `SearchService.search` 49 % of app CPU, of which
  `SearchRepository.documents` 30 % (corpus reloaded per call → E1); `PairScoringService.score_campaign`
  38 % (mostly `campaign_inputs`); `/exclusions` 19 % from 4 calls (re-scoring per rule → E8).
- pg_stat_statements + auto_explain (flag on and off): the costliest statement is the search
  corpus query in `SearchRepository.documents` (backend/app/repositories/search_repo.py:140-166):
  every discoverable creator's posts with a row_number() window, 10 captions each — a
  sequential scan returning ~46k rows (~30 % of creator_content_items) per search request, mean
  390 ms, up to 1.7 s. A seq scan is the right plan for that much data, so an index does not fix
  it; the fix is not rebuilding the corpus per request (**E1**). CPU profile and SQL statistics
  agree on this root cause. (The missing index on `creator_content_items.social_account_id` is a
  separate issue behind the post count of `/creators/me`, seen on Supabase; optional E11.)
- Opportunities with the flag on: ~88-100 SQL statements per request (N+1 → E5).
- Flame graph (stack sampler): Opportunities 26 % and search 19 % of in-progress time;
  `get_current_user` 8 % (user + roles loaded from the DB on every request → candidate cache);
  top of stacks: 61 % emulated round trip, 20 % psycopg, 9 % LLM mock. About 69-77 % of request
  time is database work across three methods.
- Deals, wall, profile miss their 300 ms target even at 1 user: 6-18 statements × 30 ms (I/O by
  statement count, then contention). Only auth (crosses at 8 users) and knowledge (at 32) are
  pure contention cases.
- With the flag off, the load does not call discover/exclusions/generate/ai, and
  `POST /creators/me/opportunities/refresh` returns 404 (route belongs to matching v3.1), so the
  "refresh, flag off" ramp measures nothing — report it as not applicable.
- Confounds to state: encoder on MPS (Azure is CPU-only), no 1-CPU cap and Locust on the same
  machine, Postgres x86_64 under Rosetta, 30 ms delay is a sleep model, Mac sleep (handled by the
  validity gate), single repeat in r1 (r2/r3 add error bars).

## Next steps

1. (Done 30 Nov) Validate all runs, write the
   **bottleneck note** (plan Step 7) from the yappi CPU/wall profiles, pg_stat_statements top 20
   and the auto_explain plans (confirm the seq scan on creator_content_items), classifying each
   route as CPU / I/O / memory / contention; extend the Word report with repeats (mean ± spread
   over r1-r3), ramps (per-route capacity), soak (memory growth over 20 min) and the profiling
   evidence. Tag the baseline commit `t8-baseline` only if I ask.
2. Phase 3, one change at a time, each behind a flag, gated and compared with E0:
   E1/E2 search corpus cache + one encoder (most evidence) → E5 Opportunities batching (≤ 4 queries, same lists) → E4 process model (threadpool 40/16/8,
   pool 5/10/20, 1 vs 2 workers, USL fit) → E8 exclusions from stored outcomes → E3 ONNX int8 encoder (recall@5
   within 0.005). Stretch: E9 lean responses, E10 generate in the background, E6 polling, E7 bundle.
3. Phase 4: final runs (all changes off vs all kept on, 3 repeats), regenerate figures, final
   report and a 7-minute deck (F4 flame graphs, F5 encoder, F1 p95 before/after).

Start by telling me the state of the Step 1 batch and what you propose to do next.
