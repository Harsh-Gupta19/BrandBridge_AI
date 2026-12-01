# HPC Topic 7 – Reproducible, containerised training of the matching weights

This folder wraps the project's own training job, `backend/scripts/train_matching_weights.py`, without changing it. The job learns the matching weights (scoring-v2) from the AI-labelled train split. The wrapper makes the job a containerised workflow with version control, experiment tracking, resource scheduling and performance monitoring.

**Report:** [`reports/Topic7_Report.docx`](reports/Topic7_Report.docx). Every number in it comes from [`reports/t7_summary.json`](reports/t7_summary.json).

## Results

| | |
|---|---|
| Reproducibility | 38 runs on two images and the host gave one weights SHA (`194cd63d…`) and one NDCG@5 (0.9226) |
| Reproducible image | two builds with no cache give the same image ID |
| Slim image | 1195 → 509 MB (−57 %); cold build 85 → 26 s |
| One job, 1 → 4 CPUs | 1.02× (Karp–Flatt 0.97: the job is serial) |
| 1 → 4 jobs at once, 1 CPU each | 3.3× the jobs per hour (82 % efficiency) |
| Memory limit | 256 MB finishes; 160 MB is OOM-killed (exit 137) |
| Monitoring overhead | 5.2 % with a 1 s sampler |

## Files

| File | What it is |
|---|---|
| `Dockerfile.train` (+ `.dockerignore`) | training image: digest-pinned base, multi-stage, non-root; `LOCK` selects the lock file |
| `requirements.train.lock` | the whole backend, resolved inside the pinned base image |
| `requirements.train-slim.lock` | the 15 distributions training imports, at the same versions |
| `pipeline.py` | `env`, `train`, `sweep`, `concurrent`, `down`: database container, limits, monitoring, tracking |
| `build_bench.py` | full vs slim image: size, cold/warm build, start time, identical IDs |
| `analyze.py`, `build_report.py` | summary JSON, figures R1–R4, Word report |
| `check_drift.py` | one Alembic head and no CRLF in LF-only files (runs in CI) |
| `results.csv`, `concurrency.csv`, `builds.csv` | one row per run, per K, per build |
| `runs/` | per-run output: training JSON, `scoring-v2.yaml`, `monitor.csv` (git-ignored) |

## Reproduce

You need Docker Desktop and the local Postgres snapshot `bb_t8` from `hpc/t8`. Run everything from the repository root.

1. Create the two inputs. Both live under the git-ignored `.local/`; their SHA-256 is recorded with every run.
   ```bash
   createdb -h /tmp -T bb_t8 bb_t7
   (cd backend && DATABASE_URL='postgresql+psycopg:///bb_t7?host=/tmp' .venv/bin/alembic upgrade head)
   mkdir -p .local/t7 && pg_dump -h /tmp -Fc -Z 6 -f .local/t7/bb_t7.dump bb_t7
   mkdir -p .local/freeze_v2_data/splits
   docker cp freeze:/opt/brandbridge/data/splits/splits_v1.json .local/freeze_v2_data/splits/
   ```
   `freeze` is the `brandbridge-freeze:v1` container. The split file's SHA-256 must be `6a159db8…`; the training script refuses any other file.
2. Run the pipeline:
   ```bash
   make -f hpc/t7/Makefile env          # database container restored from the dump + slim image
   make -f hpc/t7/Makefile train CPUS=1 MEMORY=1g REPEATS=3
   make -f hpc/t7/Makefile sweep        # CPU limit 1/2/4 x 3, then a too-small memory limit
   make -f hpc/t7/Makefile concurrent   # K = 1/2/4 jobs at once
   make -f hpc/t7/Makefile builds       # full vs slim image
   make -f hpc/t7/Makefile report       # figures + Topic7_Report.docx (Node 22 for the docx)
   make -f hpc/t7/Makefile drift        # the CI drift guards, locally
   ```
3. Look at the tracked runs:
   ```bash
   docker exec t7-db psql -U bb -d bb_t7 -c "select run_name, model_version, metrics->>'wall_s' from experiment_runs"
   ```

The pipeline uses only local resources. The database is a container restored from a local dump, its credentials are throwaway, and the weights are recorded as runs only, never registered or activated as a model.
