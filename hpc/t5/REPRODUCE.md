# Reproducing the Topic 5 measurements

This explains how to rerun the Topic 5 baseline and the final run, which checks must pass, and
how to compare the results. The numbers in `reports/REPORT_T5.md` come from these commands on
the hardware below.

**Hardware of the reported runs:** Intel i5-6300U, 2 physical cores / 4 logical threads, 15.9 GiB
RAM, Windows 10, plugged in, High performance power plan, VS Code closed. Another machine will
give other times. The checks must pass on any machine.

## 1. What you need

### Data: the real dump is not shared

The timed workloads run on a **frozen copy of the shared database**: 46 campaigns × 1,382
creators, with the date pinned at 2026-11-28. That copy holds personal data, so:
- **it is never committed, copied into the repository or shared;**
- `reports/P0_setup.md` records how the throwaway database was built from it;
- `/c/bb_dumps/*_full.json` holds the database manifest, also local only. The public part is in
  `reports/data/*_manifest*.json`.

**Without the dump you can still:**
- run the unit tests (`backend/tests/unit`, `hpc/t5/tests`);
- run the onboarding flows' **synthetic fixtures**: flows A/B/C create synthetic campaigns,
  creators and brands (`hpc/t5/flows/fixtures.py`), and ingestion uses 200 **synthetic PDFs**;
- use the **fake LLM** (`hpc/t5/fake_llm.py`: fixed 1.85 s reply), so no Gemini or Azure call is
  ever made.

The generate-all, search and checks numbers need the frozen copy.

### Runtimes (Python 3.12, Windows)

| Runtime | Path | Used for |
|---|---|---|
| API environment | `backend/.venv` (`backend/requirements*.txt` plus `hpc/t5/requirements-t5-app.txt`) | generate-all, flows, checks |
| T5 tools | `hpc/t5/.venv` (`hpc/t5/requirements-t5.txt`: py-spy, pyinstrument, matplotlib, psutil) | sampler, profiles, figures |
| Worker | `C:\bb_t5_runtimes\worker_py312` (worker pins plus `sentence-transformers` 3.4.1; `worker_requirements_win.txt`) | E5 search encoder (`fd1525a9`), Output01, ingestion |
| Output02 / Output03 | `C:\bb_t5_runtimes\output02_py312`, `output03_py312` (frozen lists beside them) | the content worker's model subprocesses |

### Database: Docker, Postgres 16 with pgvector

- **Container:** `bb-t5-throwaway`, listening on `127.0.0.1:56450` only, with `pg_stat_statements`
  loaded. It must be the only container running during an idle run.
- **Databases:**
  - `bb_t5_throwaway`: the frozen copy;
  - `bb_t5_throwaway_e5`: the same copy after the baseline's search rebuild with E5 `fd1525a9`
    (baseline step `d_search`). It is the second template, used by flows B/C and the e5 checks.
- **Connection file:** `T5ENV` names a shell file, kept outside the repository (for example
  `C:\bb_t5_runtimes\t5env.sh`). Sourced with a database name, it exports `DATABASE_URL` for that
  database on 127.0.0.1:56450. Every step also passes the URL through `hpc/t5/db/guard.py`, which
  refuses any host other than localhost, and the protected local copy.
- **Never point a T5 script at Supabase or any shared database.**

### Check references (git-ignored, local)

These were made once from the flags-off code with `python hpc/t5/checks/<check>.py dump`
(`P3_checks.md`):
- `hpc/t5/checks/ref/*.parquet`: the original template;
- `hpc/t5/checks/ref/e5/*.parquet`, including `same_stored_tol.parquet`: the e5 template;
- `hpc/t5/checks/ref/ingest/same_chunks.parquet`;
- `hpc/t5/checks/ref/predictions/p14_ref_b.parquet`.

The final mode copies them into its clone.

## 2. Commands

Run every command from the repository root in Git Bash, with VS Code closed.

### Final run (all passing flags), for 2 December

```bash
T5ENV=/c/bb_t5_runtimes/t5env.sh bash hpc/t5/final/run_final.sh --sha <commit> --cpu-max 20
bash hpc/t5/final/run_final.sh --collect --sha <commit>   # copy the outputs back, commit nothing
```

**Setup:**
- **Clone:** a fresh clone at `<commit>` in `C:\bb_t5_final\<sha12>` (detached, LF endings).
- **Local assets:** the two venvs and `.local/models` (the pinned model bundle, including E5
  `fd1525a9`) are linked as junctions, and the check references are copied in. The `.env` file is
  not copied: every runner isolates its settings from `.env`, as the flow harness does.
- **Flags:** `T5_BRIEF_ONCE T5_FACTS_ONCE T5_KEYWORD_ONCE T5_EVIDENCE_LAZY T5_INPUTS_ONCE
  T5_RULES_VEC T5_WORKERS=3 T5_SEARCH_BATCH T5_SEARCH_BULKWRITE T5_INGEST_LINEAR_CHUNK
  T5_INGEST_BATCH T5_INGEST_BULKWRITE T5_WORKER_WARM`, plus `T5_ORDER_HINT`, which starts the
  slowest campaigns first.
- **Resumable:** run the same command again after a stop. Finished steps are skipped
  (`reports/data/final_done/<step>.done`).
- **Removing a clone:** `rm -rf C:/bb_t5_final/<sha12>` removes the junctions, not the venvs they
  point to (checked on 2026-12-01).

**Pre-flight:**
- HEAD is `<commit>`, and the clone has no tracked change;
- CPU mean ≤ 20 % over 30 s, the same idle gate as the baseline (5 retries, 2 min apart);
- only `bb-t5-throwaway` is running in Docker, and no other heavy job;
- the top 5 CPU processes are logged, with a warning above 5 %.

**Sequence, about 47 minutes idle (allow 40–60 min):**

| Steps | What | Expected (idle) |
|---|---|---|
| pre-flight | gate, as above | ~1 min |
| `a_dry_r1..3` | generate-all dry run, 46 campaigns, p = 3 | ~1 min each |
| `b_apply` | generate-all `--apply` on a clone | ~1.5 min |
| `c_pyspy`, `c_pyinstrument`, `c_cprofile` | after-profiles, serial (`T5_WORKERS=1`), copied to `<step>_after.*` | ~2 min |
| `p2_rebuild_r1` | full search rebuild on a clone of the original template | ~17.5 min |
| `p2_same_vectors`, `p2_same_top10`, `p2_check_<4>` | the rebuilt index: cosine ≥ 0.9999, top-10, matching checks in **tolerance mode** | ~2 min |
| `g_ingest`, `g_same_chunks` | 200 synthetic PDFs; chunks exact, vectors cosine | ~3 min |
| `e_{campaign,creator,brand}_r1..3`, `e_same_predictions` | flows A/B/C, 5 events per run | ~12.5 min |
| `check_<4>` | exact, original template | ~1.5 min |
| `e5_check_<4>` | exact, e5 template | ~2 min |
| `h_after_pgss` | `pg_stat_statements` dumps kept as `*_pgss_after.json` | seconds |

**Smoke** (no timings): `--quick`, tag `final_quick`.
- **Workload:** 3 campaigns, 1 repeat, 1 event per flow, 10 PDFs, and a 60-document encode-only
  search subset. The CPU gate is off.
- **Checks:** the exact checks run. The comparisons that need the full workload are skipped
  (rebuilt-index checks, `same_chunks`, `same_predictions`).
- **Duration:** about 15–20 minutes.

### Baseline (flags off), for reference

```bash
git checkout t5-baseline        # in a separate clone, never in the Topic 5 folder
T5ENV=/c/bb_t5_runtimes/t5env.sh bash hpc/t5/baseline/run_baseline.sh --tag baseline --cpu-max 20
```

## 3. Expected outputs

- **Last log line:** `FINAL COMPLETE (final mode at <sha12>)` in `reports/data/final_run.log`. A
  failed run ends with `FINAL STOPPED at <step>: <reason>` instead.
- **Every step's record:**
  - a row in `reports/data/final_steps.tsv`: start, end, seconds, status, CPU mean and max;
  - its output in `reports/data/final_<step>.out`, with connection strings masked;
  - its spans in `profiles/spans/<run_id>.jsonl`.
- **Profiles:**
  - `profiles/pyspy/c_pyspy_after.svg`;
  - `profiles/pyinstrument/c_pyinstrument_after.html`;
  - `profiles/cprofile/c_cprofile_after.prof`;
  - `reports/data/final_*_pgss_after.json`.
- **Timings:** values within normal run-to-run variance of the after-runs. The exact-check steps
  print their own pass or fail.

| Item (idle, after-runs) | Value to expect | Source |
|---|---:|---|
| generate-all dry run, p = 3 | ≈ 51 s | M2_parallel.md §3.1 |
| per-campaign p50 / p99 | ≈ 1.3 / ≈ 4.9 s, 0 over 10 s | compare_after_m1c.md §4 |
| search rebuild | ≈ 1,017 s | compare_after_p2a.md |
| ingestion, 200 PDFs | ≈ 134 s | compare_after_ingest.md |
| flow B / C, fully matchable p50 | ≈ 7.4 / ≈ 3.2 s | compare_after_worker.md |

All flags are on together for the first time in this run, so interactions may show. For example,
3 campaign workers and the warm worker are never active at the same moment, but they share the
2 cores in between.

## 4. Checks: what must pass

| Check | Where | Mode |
|---|---|---|
| `check_same_scores`, `_exclusions`, `_opportunities`, `_stored` | original template | **exact**, vs `ref/*.parquet` |
| `e5_check_<same 4>` | e5 template | **exact**, vs `ref/e5/*.parquet`; representation row ids masked (`T5_CHECK_STABLE_IDS=1`) as in those references, every value compared exactly |
| `p2_check_same_scores`, `p2_check_same_stored` | the index rebuilt with `T5_SEARCH_BATCH=1` | **tolerance** `T5_CHECK_TOL=1e-5`, no rank change (WORKING_RULES.md, decision 2026-11-30) |
| `p2_check_same_exclusions`, `p2_check_same_opportunities` | rebuilt index | exact |
| `p2_same_vectors`, `p2_same_top10` | rebuilt index | cosine ≥ 0.9999; top-10 of 200 queries |
| `g_same_chunks` | ingested clone | documents and chunks exact; vectors cosine (batched) |
| `e_same_predictions` | flow B runs | discrete fields exact, search vector bit-identical, floats ≤ 1.11e-6 |

**Tolerance is allowed only for the rebuilt index.** A tolerance pass anywhere else is a failure.

## 5. Comparing with the baseline

After `--collect`, build the summary and compare from the repository root:

```bash
export PYTHONIOENCODING=utf-8 PY=hpc/t5/.venv/Scripts/python
$PY hpc/t5/baseline/make_baseline.py --tag final                              # final_summary.json, figures
$PY hpc/t5/baseline/make_compare.py --base baseline --after final             # generate-all, latency, deadline
$PY hpc/t5/baseline/make_compare.py --base baseline --after final --flows     # flows B and C
$PY hpc/t5/baseline/make_compare.py --base after_p2 --after final --search    # search rebuild
$PY hpc/t5/baseline/make_compare.py --base baseline --after final --ingest    # ingestion
```

**Recording the results:**
- Write the rows into `hpc/t5/results.csv` (C1 columns; flags: `final`, the idle profile, the
  env flags).
- Write a report, `hpc/t5/reports/compare_final.md`, with tables (units in headers), PNG figures
  in `hpc/t5/figures/`, and the checks.

**Script gaps:**
- The report scripts were written for each after-run's step names. The final run names its search
  and ingest steps `p2_rebuild_r1` and `g_ingest` (one run each).
- If a script expects a second repeat (`_r2`), pass the final tag's single run; that change is
  part of the 2 December work.
