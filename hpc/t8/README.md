# HPC Topic 8 – Performance engineering of the BrandBridge API

This folder is the test bed behind the Topic 8 report. It measures the FastAPI backend under a
fixed load, profiles it, and compares one change at a time. Each change is a setting that is off
by default, so a "before" run and an "after" run use the same code.

- **Technical report (concise, about 10 pages):** [`reports/Final/Topic8_Technical_Report.docx`](reports/Final/Topic8_Technical_Report.docx)
- **Full experiment log:** [`reports/E8/Topic8_Report_Final.docx`](reports/E8/Topic8_Report_Final.docx)
- **Every setting, with its value in each experiment:** [`reports/1-Topic8 Parameters Reference.pdf`](reports/1-Topic8%20Parameters%20Reference.pdf)
- **One row per run (git SHA, flags, hardware, data hash):** [`parameters_ledger.csv`](parameters_ledger.csv)
- **One row per metric, step and route for every run:** [`results.csv`](results.csv)

## Results

All numbers are the same code with 1 worker and 3 repeats, comparing no change with every change
that was kept:

| | No change | All kept changes |
|---|---|---|
| Peak throughput | 6.5 req/s | 11.6 req/s (1.78×) |
| Peak goodput (requests within their target) | 1.0 req/s | 4.3 req/s (4.1×) |
| 64 users | p95 39.5 s, 4.2 % 5xx | p95 9.2 s, 0 % 5xx |

| Exp. | Setting | Change | Kept |
|---|---|---|---|
| E1 | `PERF_SEARCH_CORPUS_CACHE` | search corpus kept in memory | yes |
| E2 | `PERF_SHARED_ENCODER` | one encoder per process, query LRU | yes |
| E5 | `PERF_OPPORTUNITIES_BATCH` | Opportunities N+1 → one query each | yes |
| E4 | `--workers`, `PERF_THREADPOOL_LIMIT` | workers 1/2/4; threads = pool deadlocks | no (B1 has 1 vCPU) |
| E4c | `PERF_RELEASE_AUTH_CONNECTION` | sign-in check returns its DB connection | yes |
| E8 | `PERF_EXCL_ONCE` | exclusions suggestions in one scoring call | yes |

E3 (ONNX int8 encoder) and E10 were not done.

## Layout

| Path | What it is |
|---|---|
| `config.yaml` | load shape (1 → 64 users, 60 s warm-up, 180 s per step), API environment, mocks, DB names |
| `run.py` | one run end to end: clone DB, start mock LLM and API, sample, run Locust, stop, drop clone |
| `locustfile.py` | the mixed workload over every route group; `--tags` selects one group for a ramp |
| `mocks/mock_llm.py` | OpenAI-compatible endpoint that answers after 1.85 s, so no real LLM is called |
| `analyze.py`, `report.py` | per-run metrics into `results.csv`, USL fit, figures |
| `params.py` | captures every parameter of a run; `params.py diff <runA> <runB>` |
| `scripts/run_*.sh` | resumable batches per experiment (wait for AC power, validity check, retry) |
| `scripts/compare_*.py`, `scripts/build_*_report.py` | analysis, figures, Word report content |
| `scripts/probe_*.py`, `scripts/gate_e1e2.py` | correctness gates (same output before and after) |
| `runs/` | raw output of each run (git-ignored; `results.csv` and the ledger keep the numbers) |

## Set up (macOS or Linux)

1. **Python 3.12 venvs.**
   - Backend: `cd backend && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt`
   - Test bed: `python3.12 -m venv hpc/t8/.venv && hpc/t8/.venv/bin/pip install -r hpc/t8/requirements.txt`
   - Profiling runs also need `backend/.venv/bin/pip install -r hpc/t8/requirements-profiling.txt`.
2. **Local Postgres 16 with pgvector**, listening on the socket in `/tmp`.
3. **Template database `bb_t8`.**
   - `createdb -h /tmp bb_t8`.
   - Migrate it with `cd backend && DATABASE_URL='postgresql+psycopg:///bb_t8?host=/tmp' .venv/bin/alembic upgrade head`.
   - Copy the data: `python hpc/t8/scripts/snapshot_db.py --target "postgresql://$USER@/bb_t8?host=/tmp"`. This reads the shared database once, read-only, and writes `data_manifest.json`. Every run clones `bb_t8`, so all runs start from the same data.
4. **Fixtures:** `python hpc/t8/scripts/make_fixtures.py --db bb_t8`. This picks the users, campaigns and queries that the load uses.
5. **Encoder.** The pinned `intfloat/multilingual-e5-small` revision `fd1525a9…` goes under `.local/huggingface/`, at the path `SEARCH_MODEL_PATH` in `config.yaml` points to.

The run never writes to the shared database. External services are either mocks (the LLM) or blanked (the social platforms).

## Run

All commands run from the repository root.

```bash
# a 30 s check that everything starts
hpc/t8/.venv/bin/python hpc/t8/run.py --experiment E0 --shape smoke

# one mixed-load run with a setting on
hpc/t8/.venv/bin/python hpc/t8/run.py --experiment E8 --shape mixed --repeat 1 \
    --flag MATCHING_V2_ENABLED=true --flag PERF_EXCL_ONCE=true

# a whole experiment as in the report (resumable; progress in hpc/t8/e8_progress.log)
caffeinate -dimsu bash hpc/t8/scripts/run_e8.sh A B C
```

Each batch script lists its phases and flags at the top:

| Script | Experiment |
|---|---|
| `run_step1.sh` | E0 |
| `run_e1e2.sh` | E1/E2 |
| `run_e5.sh` | E5 |
| `run_e4.sh` | E4 |
| `run_e8.sh` | E8 and the final before/after |

A run counts only if `scripts/check_run.py` passes it. It rejects, for example, a run that spans a Mac sleep. Rejected runs move to `runs/_invalid/` with the reason.

## Rebuild the analysis and the report

```bash
hpc/t8/.venv/bin/python hpc/t8/scripts/compare_e8.py      # summary JSON + figures L1-L4
cd hpc/t8 && .venv/bin/python scripts/build_e8_report.py  # needs the E4 report content first
node docx/render_docx.js reports/E8/report_content.json reports/E8/Topic8_Report_Final.docx
hpc/t8/.venv/bin/python hpc/t8/scripts/params_pdf.py hpc/t8/runs/<a run folder>
```

The reports build on each other in order: E1E2 → E5 → E4 → E8. Each `build_*_report.py` reads the previous one's `report_content.json`. Rendering the Word file needs Node 22 with `docx/node_modules` installed.

## Comparing two runs

`hpc/t8/.venv/bin/python hpc/t8/params.py diff <runA> <runB>` lists every parameter that differs between two runs. Use it to check that only the intended setting changed.

The same machine was used throughout: an Apple M1 MacBook (8 cores, 16 GB memory). Absolute numbers on Azure B1 (1 vCPU, 1.75 GB) are lower; the report compares relative change on one machine.
