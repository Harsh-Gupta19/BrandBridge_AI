# BrandBridge AI

**An AI-powered creator–brand collaboration platform, and an HPC study of how to make it fast.**

BrandBridge AI is an IIT Bombay capstone project. Brands describe a campaign; the platform finds,
ranks and explains matching creators; creators discover opportunities, send proposals and agree
terms. It is a FastAPI + PostgreSQL/pgvector modular monolith with a React frontend, ML matching,
semantic search, RAG over brand documents and LangGraph workflows with human approval.

> **This branch (`releaseHPC`) is the HPC capstone submission.** Its main subject is the
> high-performance-computing work done on the application: **Topic 2** (LLM inference and serving),
> **Topic 5** (performance of the matching, search and ingestion pipelines), **Topic 7**
> (reproducible, containerised training) and **Topic 8** (performance engineering of the API).
> They are summarised in [HPC work](#1-hpc-work-on-this-branch) first; the rest of this README
> explains the application, how to set it up, run it, use it and test it.

## Contents

1. [HPC work on this branch](#1-hpc-work-on-this-branch)
   - [Topic 2: LLM inference and serving](#topic-2-high-performance-llm-inference-and-serving)
   - [Topic 5: Matching, search and ingestion pipelines](#topic-5-performance-of-the-matching-search-and-ingestion-pipelines)
   - [Topic 7: Reproducible containerised training](#topic-7-reproducible-and-automated-training-pipeline)
   - [Topic 8: Performance engineering of the API](#topic-8-performance-engineering-of-the-api)
   - [How every HPC change was made safe](#how-every-hpc-change-was-made-safe)
2. [The application](#2-the-application)
3. [Repository structure and key files](#3-repository-structure-and-key-files)
4. [Dependencies and environment setup](#4-dependencies-and-environment-setup)
5. [Running the code](#5-running-the-code)
6. [Using the application](#6-using-the-application)
7. [Testing](#7-testing)
8. [Reports and further documentation](#8-reports-and-further-documentation)

---

## 1. HPC work on this branch

Every experiment follows the same course loop: **model the expected result → measure → classify
the bottleneck (compute, memory, I/O, synchronisation) → change one thing → re-measure**, and keep
the change only if it beats the run-to-run spread and passes a correctness gate (same output as
before). Every change is a **setting that is off by default**, so each before/after pair runs the
same code.

### At a glance

| Topic | Question | Headline result | Folder | Main report |
|---|---|---|---|---|
| **2** LLM inference and serving | How fast can we serve an open-source LLM, and where does an LLM request's time go in the app? | vLLM continuous batching: **19.3 → 102.2 tokens/s (5.3×)** on a T4; LangGraph match start **9.34 → 1.90 s (4.9×)** | [`hpc/t2/`](hpc/t2/) | [`HPC_Topic2_Report.pdf`](hpc/t2/pdf_report/HPC_Topic2_Report.pdf) |
| **5** Pipeline performance | Can matching, search indexing, document ingestion and onboarding run faster on a laptop without changing any result? | generate-all **368 → 49.9 s (7.38×)**; campaigns over the 10 s deadline **6/138 → 0/138**; all 18 exactness checks pass | [`hpc/t5/`](hpc/t5/) | [`REPORT_T5.md`](hpc/t5/reports/REPORT_T5.md), [`FINAL.md`](hpc/t5/reports/FINAL.md) |
| **7** Reproducible training | Can the matching-weights training job be containerised, tracked, scheduled and monitored, and give the same result every time? | 38 runs → **one weights SHA, one NDCG@5 (0.9226)**; byte-identical image rebuilds; image **1195 → 509 MB** | [`hpc/t7/`](hpc/t7/) | [`Topic7_Report.docx`](hpc/t7/reports/Topic7_Report.docx) |
| **8** API performance engineering | Where does the API spend its time under load, and how far can one worker go? | peak throughput **6.5 → 11.6 req/s (1.78×)**, goodput **4.1×**, 5xx at 64 users **4.2 % → 0 %** | [`hpc/t8/`](hpc/t8/) | [`Topic8_Technical_Report.docx`](hpc/t8/reports/Final/Topic8_Technical_Report.docx) |

Topics 2, 7 and 8 are also combined in one document:
[`hpc/final/HPC_Consolidated_Report_Topics_2_7_8.docx`](hpc/final/HPC_Consolidated_Report_Topics_2_7_8.docx)
(content in [`report_content.json`](hpc/final/report_content.json), built by
[`build_main_report.py`](hpc/final/build_main_report.py)).

### Hardware and test bed

**Topics 7 and 8, and the app-side half of Topic 2, were run on one Apple Silicon Mac:**

| Item | Value |
|---|---|
| Machine | MacBook Pro 13-inch, M1 (`MacBookPro17,1`) |
| Chip | Apple M1, 8 CPU cores: **4 performance + 4 efficiency** |
| Memory | 16 GB unified memory |
| Operating system | macOS (native arm64 Python 3.12 virtual environments) |
| Database | PostgreSQL 16 + pgvector, local (Unix socket in `/tmp`) |
| Containers (Topic 7) | Docker Desktop with all 8 CPUs; `python:3.12.16-slim-bookworm` and `pgvector:pg16` images, both pinned by digest |
| Topic 8 data | local snapshot (525 MB; 1,382 creators, 216 campaigns), cloned per run; Locust load generator on the same machine |
| Topic 7 data | `pg_dump` of the local snapshot (104 MB, SHA-256 recorded) and a pinned split file |
| Run discipline | on AC power; runs that span a sleep are rejected (`hpc/t8/scripts/check_run.py`, `caffeinate`); the same machine for every before/after pair |

Every Topic 8 run records the CPU (`Apple M1`) and core count (8) in
[`hpc/t8/parameters_ledger.csv`](hpc/t8/parameters_ledger.csv), and every Topic 7 run records the
host CPU, cores and Docker CPU count in [`hpc/t7/results.csv`](hpc/t7/results.csv).

**The other test beds:**

| Topic | Hardware |
|---|---|
| 2, GPU work | Kaggle, 2× NVIDIA Tesla T4 (16 GB, 320 GB/s, compute capability 7.5; one used); vLLM 0.9.2, torch 2.7.0 |
| 5 | Intel i5-6300U, 2 physical cores / 4 threads, 16 GB, Windows 10; PostgreSQL 16 in Docker (4 vCPU VM) |
| Production (reference only) | Azure App Service B1: 1 vCPU, 1.75 GB |

The M1 is much faster than the production B1, so the reports compare *relative* change on fixed
hardware rather than absolute numbers.

**Course concepts applied** (full mapping in §1 of the consolidated report): timing discipline
(warm-up, repeats, spread), sampling and instrumenting profilers, bottleneck classification,
memory-bandwidth (roofline-style) bounds, batching, quantisation, KV-cache memory management,
TTFT/TPOT/p95/p99/goodput, queueing, Amdahl's law, strong and weak scaling, Karp–Flatt, the
Universal Scalability Law, caching, shared memory, replicas, synchronisation and deadlock, cost per
request, containers, resource scheduling, monitoring overhead, and reproducibility.

---

### Topic 2: High-performance LLM inference and serving

**Objective.** Deploy and optimise an open-source LLM with batching, quantisation and efficient
memory management, and measure latency, throughput and concurrent-user performance. In production
the app calls hosted models (Groq, Gemini), so the topic has two halves: **our own vLLM server** for
the inference work, and **the app's serving path** around the model call.

**Main areas implemented**

| Area | What we did | Result |
|---|---|---|
| Where the time goes (P0–P7) | Own nested step timer (wall + CPU, self time) in the RAG answer, LangChain chains and LangGraph flow; mock LLM with realistic timing; load tester; pyinstrument, py-spy, memray, cProfile | **Decode is 69–91 % of every LLM path; our own code is under 0.1 %** |
| Deploy an open-source LLM (P8) | vLLM 0.9.2 OpenAI-compatible server on a Tesla T4: Qwen2.5-1.5B, 3B (fp16) and 7B AWQ (int4) | all three served; 240/240 chain requests answered |
| Batching (A1 vs A2) | Continuous batching at 1–32 concurrent requests vs Hugging Face one at a time | 3B: **19.3 → 102.2 tokens/s (5.3×)**; USL fit R² = 0.998, peak N* ≈ 30 users |
| Memory-bandwidth bound | Bytes read per decoded token | 6.2 GB per token in 39 ms ≈ 160 GB/s: one stream is bandwidth-bound, so only batching helps |
| KV-cache memory (A5) | `--gpu-memory-utilization` 0.60 / 0.75 / 0.90 | 2,726 → 10,679 KV blocks, **zero preemptions**: the KV cache is not our limit |
| Quantisation (A3) | 7B AWQ int4 vs 3B and 1.5B fp16; cost per 1,000 answers | int4 saves memory but is slower per token on the T4 (48 vs 39 ms); 1.5B is cheapest ($0.041) |
| Structured output (A7) | Guided JSON: outlines (CPU grammar) → llguidance | CPU-bound ~90 s/request → 240/240 answered |
| Prefix caching (A4) | Tried; the kernel does not compile on the T4 (needs Ampere) | static prompt share measured instead (48–83 %) |

**Serving-path optimisations in the app (P9, each a setting, off by default)**

| Setting | Technique | Before → after |
|---|---|---|
| `AI_CLIENT_CACHE` (O1) | reuse the chat client, warm up at startup | first call 3.5–4.3 s → **1.85 s** |
| `AI_PARALLEL_EXPLAIN_WORKERS` (O2) | overlap 5 independent model calls | LangGraph start 9.34 s → **1.90 s (4.9×)** |
| `AI_CHAIN_TOTAL_BUDGET_SECONDS` (O3) | one deadline for the whole chain run | provider-outage p95 9.38 s → **4.43 s** |
| `AI_STRUCTURED_MODE` (O4) | fixed structured-output method per endpoint | fresh process 2 calls → **1 call** (−315 ms) |
| `AI_MAX_TOKENS_BY_PROMPT` (O5) | token cap per prompt | runaway reply p95 41.9 s → **23.5 s** |
| `RAG_FUSED_SQL`, `RAG_RETRIEVAL_CACHE` (O6) | fewer round trips, cache | RAG search at 20 ms RTT 184 → **110 ms** (cache hit 51 ms) |
| `AI_REPAIR_INVALID_JSON` (O7) | repair retry for broken JSON | 16/20 → **20/20** valid answers |

**Where it is in the code**

- Step timer: [`backend/app/observability/steps.py`](backend/app/observability/steps.py) (plus `llm.py`, `db.py`, `asgi.py`)
- Parallel explain calls (O2): [`backend/app/ai/parallel.py`](backend/app/ai/parallel.py), [`backend/app/services/match_explanation.py`](backend/app/services/match_explanation.py)
- Chain deadline (O3): [`backend/app/ai/chains/base.py`](backend/app/ai/chains/base.py)
- All settings: [`backend/app/core/config.py`](backend/app/core/config.py)
- Test bed: [`hpc/t2/`](hpc/t2/): `mock_llm/server.py` (OpenAI-compatible mock), `bench.py` (load client, writes [`hpc/results.csv`](hpc/results.csv)), `scenarios.py` (the app's real RAG/chain/LangGraph code against the mock), `report.py`, `profile.sh`, `notebooks/vllm_t4.ipynb` (Kaggle T4 notebook)
- Diary of every step: [`hpc/t2/LEARNING_REPORT.md`](hpc/t2/LEARNING_REPORT.md); profiling guide: [`hpc/t2/PROFILING.md`](hpc/t2/PROFILING.md); LLM call map: [`hpc/t2/call_map.md`](hpc/t2/call_map.md)

**Reproduce (app side, laptop).** From the repository root, with the backend virtualenv:

```bash
# 1. the mock LLM (loopback only)
backend/.venv/bin/python hpc/t2/mock_llm/server.py --port 8001

# 2. in another shell: a load sweep against it (one row per concurrency level -> hpc/results.csv)
backend/.venv/bin/python hpc/t2/bench.py --file hpc/t2/prompts/rag_prompts.jsonl \
    --base-url http://127.0.0.1:8001/v1 --item A0 --setting mock-300ms \
    --concurrency 1,4,8,16 --n 40
```

To point the app itself at the mock, export (in your shell, never in a committed file)
`LLM_PROVIDER=openai_compatible`, `LLM_BASE_URL=http://127.0.0.1:8001/v1`, `LLM_MODEL=mock-llm`,
`LLM_API_KEY=mock-key`. The GPU experiments run in
[`hpc/t2/notebooks/vllm_t4.ipynb`](hpc/t2/notebooks/vllm_t4.ipynb) on Kaggle (2× T4, one used).

---

### Topic 5: Performance of the matching, search and ingestion pipelines

**Objective.** Make BrandBridge's heavy batch work faster on one 2-core laptop **without changing
any result**: scoring every creator against every campaign (generate-all), rebuilding the search
index, ingesting brand documents for RAG, and the onboarding flows (new campaign, creator, brand
until "fully matchable").

**Workload.** A frozen copy of the database: 46 campaigns × 1,382 creators (63,572 pairs), 1,924
search documents, 200 synthetic PDFs, flows A/B/C × 3 runs × 5 events.

**Main areas implemented**

| Milestone | Technique | Result |
|---|---|---|
| M1: brief and facts once | cache campaign-independent facts and the parsed brief (`T5_BRIEF_ONCE`, `T5_FACTS_ONCE`, `T5_KEYWORD_ONCE`, `T5_INPUTS_ONCE`) | generate-all **2.21×** |
| M1c: vectorise | rules evaluated with NumPy, evidence built lazily (`T5_RULES_VEC`, `T5_EVIDENCE_LAZY`) | a further **2.34×** |
| M2: parallel | score campaigns in 3 worker processes, slowest first (`T5_WORKERS=3`, `T5_ORDER_HINT`) | a further **1.40×**; Amdahl caps S(2) at 1.57 (27 % serial); Karp–Flatt shows overhead growing with p |
| P2: search | batched encoding, bulk writes (`T5_SEARCH_BATCH`, `T5_SEARCH_BULKWRITE`) | rebuild 1,227.7 → 1,078.4 s; commits 1,924 → 11 |
| P13: ingestion | linear chunking, batched encoding, `COPY` writes (`T5_INGEST_*`) | 200 PDFs 216.8 → 158.8 s (**1.37×**) |
| P14: warm worker | keep models loaded between jobs (`T5_WORKER_WARM`) | flow B (new creator) 63.6 → 36.9 s today, **8.26 s** with a long-lived worker |

**Final run, every flag on, against the baseline** ([`FINAL.md`](hpc/t5/reports/FINAL.md), tag `t5-final`)

| Workload | Baseline | Final | Speed-up |
|---|---:|---:|---:|
| generate-all, 46 campaigns (p50 of 3) | 368.46 s | **49.94 s** | **7.38×** |
| generate-all `--apply` | 380.70 s | 58.94 s | 6.46× |
| campaigns over the 10 s confirm deadline | 6 / 138 | **0 / 138** | – |
| search rebuild, 1,924 documents | 1,227.7 s | 1,078.4 s | 1.14× |
| ingestion, 200 PDFs | 216.8 s | 158.8 s | 1.37× |
| flow C, new brand, fully matchable | 37.0 s | 3.30 s | 11.2× |

The four matching checks are **bit-identical** on all 63,572 pairs, and the search-index checks
pass within the agreed tolerance (18/18 checks).

**Where it is in the code**

- Flags: `t5_*` in [`backend/app/core/config.py`](backend/app/core/config.py); used in
  [`discovery.py`](backend/app/services/discovery.py), [`parallel_discovery.py`](backend/app/services/parallel_discovery.py),
  [`pair_scoring.py`](backend/app/services/pair_scoring.py), [`pair_engine.py`](backend/app/services/pair_engine.py),
  [`eligibility_v4.py`](backend/app/services/eligibility_v4.py), [`search.py`](backend/app/services/search.py),
  [`knowledge.py`](backend/app/services/knowledge.py), [`search_encoder.py`](backend/app/ai/embeddings/search_encoder.py)
- Span timer (off unless `PIPELINE_TIMERS=1`, ~70 µs per span): [`hpc/profiling/spans.py`](hpc/profiling/spans.py)
- Test bed: [`hpc/t5/`](hpc/t5/): `baseline/` (pre-flight idle gate, runners, comparisons), `checks/` (exactness checks against reference parquet files), `flows/` (onboarding flows A/B/C with synthetic fixtures), `m1/`, `m2/`, `p13/`, `p14/` (per-milestone analysis), `fake_llm.py` (fixed 1.85 s reply), `db/guard.py` (refuses any non-local database), `results.csv`, `figures/`
- Reports: [`hpc/t5/reports/`](hpc/t5/reports/) (one per milestone, plus `BASELINE.md`, `REPORT_T5.md`, `FINAL.md`, `SLIDES_T5.md`)

**Reproduce.** See [`hpc/t5/REPRODUCE.md`](hpc/t5/REPRODUCE.md). The timed runs need the frozen
database copy, which holds personal data and is never shared; without it you can still run the
unit tests and the synthetic flows. The final run is
`T5ENV=<connection file> bash hpc/t5/final/run_final.sh` (`--quick` for a smoke run).
**Never point a Topic 5 script at Supabase or any shared database.**

---

### Topic 7: Reproducible and automated training pipeline

**Objective.** A containerised ML training workflow with version control, experiment tracking,
resource scheduling and performance monitoring. The job is the project's own
[`backend/scripts/train_matching_weights.py`](backend/scripts/train_matching_weights.py) (learns the
scoring-v2 matching weights), wrapped by `hpc/t7` without changing it.

**Main areas implemented**

| Requirement | How it is met | Result |
|---|---|---|
| Containerised | digest-pinned base image, multi-stage, non-root, packages only from a lock file; DB is a digest-pinned pgvector container restored from a dump | slim lock (15 packages): image **1195 → 509 MB**, cold build 85 → 26 s, same weights |
| Version control / reproducibility | git SHA, SHA-256 of dump, split file and lock, image ID and base digests recorded per run; BuildKit provenance off, `SOURCE_DATE_EPOCH` fixed | 38 runs → **one weights SHA** (`194cd63d…`), NDCG@5 **0.9226**; two no-cache builds give the **same image ID** |
| Experiment tracking | one row per run in the project's `experiment_runs` table and `results.csv` | every pin and metric per run |
| Resource scheduling | `docker --cpus` / `--memory` per run; K jobs side by side | 1 → 4 CPUs: **1.02×** (Karp–Flatt 0.97, the job is serial); 1 → 4 jobs of 1 CPU: **3.3×** jobs/hour; 160 MB → OOM kill (exit 137) |
| Monitoring | `docker stats` every second | load phase I/O-bound (~60 % CPU), fit compute-bound (100 % of one core); sampler overhead 5.2 % |
| Automation / CI | `make` targets for every step; CI drift guards and an identical-rebuild check | a planted second Alembic head and a CRLF file both fail the guard |

**Key files:** [`hpc/t7/Dockerfile.train`](hpc/t7/Dockerfile.train), [`pipeline.py`](hpc/t7/pipeline.py)
(`env`, `train`, `sweep`, `concurrent`, `down`), [`Makefile`](hpc/t7/Makefile),
[`build_bench.py`](hpc/t7/build_bench.py), [`check_drift.py`](hpc/t7/check_drift.py),
`requirements.train.lock` / `requirements.train-slim.lock`, `results.csv`, `concurrency.csv`,
`builds.csv`; CI jobs in [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

**Reproduce** (Docker Desktop and the local `bb_t8` snapshot from Topic 8; full steps in
[`hpc/t7/README.md`](hpc/t7/README.md)):

```bash
make -f hpc/t7/Makefile env          # database container restored from the dump + slim image
make -f hpc/t7/Makefile train CPUS=1 MEMORY=1g REPEATS=3
make -f hpc/t7/Makefile sweep        # CPU limit 1/2/4 x 3, then a too-small memory limit
make -f hpc/t7/Makefile concurrent   # K = 1/2/4 jobs at once
make -f hpc/t7/Makefile builds       # full vs slim image
make -f hpc/t7/Makefile report       # figures + Topic7_Report.docx
make -f hpc/t7/Makefile drift        # the CI drift guards, locally
```

---

### Topic 8: Performance engineering of the API

**Objective.** Profile the FastAPI backend under a fixed mixed load (1 → 64 users), classify its
bottlenecks and fix each with the matching course technique, on one worker (what Azure B1 runs).

**Baseline (E0).** Peak 5.7–6.5 req/s at about 25–32 users; beyond that throughput fell (USL
contention) and at 64 users requests failed with database-pool time-outs. Three profilers (stack
sampler with flame graphs, yappi, `pg_stat_statements`) agreed on four bottlenecks:

| Bottleneck | Class | Evidence | Fixed by |
|---|---|---|---|
| Search rebuilt a ~46k-row corpus and re-encoded on every request | I/O + compute | 49 % of CPU; 10 SQL per search | E1, E2 |
| Opportunities loaded requirements and brand per campaign (N+1) | I/O | ~92 SQL per request, 68 from the N+1 | E5 |
| 40 threads share 15 DB connections | synchronisation | pool time-outs at 64 users | E4, E4c |
| Exclusions suggestions re-scored the campaign once per rule | compute + I/O | 144 scoring calls, 54 SQL | E8 |

**Main areas implemented**

| Exp. | Setting | Technique | Result | Kept |
|---|---|---|---|---|
| E1 | `PERF_SEARCH_CORPUS_CACHE` | search corpus (vector matrix, keyword tokens) cached in process memory with version + TTL | search p95 **9.54 s → 170 ms**; 800/800 identical results | yes |
| E2 | `PERF_SHARED_ENCODER` | one encoder per process (shared memory) + query-vector LRU | peak memory 1834 → 1488 MB | yes |
| E5 | `PERF_OPPORTUNITIES_BATCH` | batch the N+1 into 2 queries | SQL/request **91.9 → 25.9** (predicted 25.9); Opportunities p95 3.34 s → 741 ms (4.5×) | yes |
| E4 | `--workers`, `PERF_THREADPOOL_LIMIT` | replicas: 1/2/4 uvicorn workers | strong scaling 1.75× at 2 workers; Karp–Flatt 0.14–0.28; weak-scaling efficiency 94–103 % | no (memory exceeds B1) |
| E4b/E4c | `PERF_RELEASE_AUTH_CONNECTION` | found a hold-and-wait **deadlock** (sign-in held a DB connection while the endpoint waited for a thread) and removed it | 5xx at 64 users removed | yes |
| E8 | `PERF_EXCL_ONCE` | one scoring call with every rule relaxed instead of one per rule | calls 144 → 47, SQL 54 → 21; p95 at 1 user 4.58 → 3.04 s; 47/47 identical | yes |

**Final result: no change vs every kept change, same code, 1 worker, 3 repeats**

| Users | req/s | p95 | p99 | goodput req/s | 5xx % |
|---:|---|---|---|---|---|
| 8 | 2.9 → 3.4 | 3.16 s → 2.65 s | 5.18 s → 4.89 s | 0.8 → 1.7 | 0 → 0 |
| 16 | 5.0 → 6.6 | 4.35 s → 2.78 s | 6.34 s → 4.77 s | 1.0 → 3.4 | 0 → 0 |
| 32 | 6.5 → 11.4 | 8.55 s → 3.71 s | 12.15 s → 6.97 s | 0.4 → 4.3 | 0 → 0 |
| 64 | 2.6 → 11.6 | 39.48 s → 9.24 s | 47.25 s → 12.21 s | 0.0 → 0.8 | 4.2 → 0.0 |

Peak throughput **1.78×**, peak goodput **4.1×**, USL coherency κ 0.0016 → 0.0004 (peak N* 25 → 51),
cost **$4.79 → $1.17 per million requests** on Azure B1. Every whole-application gain fell at or
below its Amdahl bound.

**Where it is in the code**

- Settings: `perf_*` in [`backend/app/core/config.py`](backend/app/core/config.py)
- Timing middleware and SQL hooks (only with `PERF_INSTRUMENTATION`): [`backend/app/core/perf.py`](backend/app/core/perf.py)
- E1 corpus cache: [`backend/app/services/search_cache.py`](backend/app/services/search_cache.py); E2 shared encoder: [`backend/app/ai/embeddings/search_encoder.py`](backend/app/ai/embeddings/search_encoder.py)
- E5 batching: [`backend/app/services/discovery.py`](backend/app/services/discovery.py), [`backend/app/repositories/campaign_repo.py`](backend/app/repositories/campaign_repo.py)
- E4c connection release: [`backend/app/api/deps.py`](backend/app/api/deps.py), [`backend/app/services/auth_service.py`](backend/app/services/auth_service.py); thread limit: [`backend/app/main.py`](backend/app/main.py)
- E8 one scoring call: [`backend/app/services/discovery.py`](backend/app/services/discovery.py), [`backend/app/services/pair_scoring.py`](backend/app/services/pair_scoring.py)
- Test bed: [`hpc/t8/`](hpc/t8/): `run.py` (one run end to end: clone DB, start mock LLM and API, sample, run Locust, stop, drop clone), `locustfile.py` (mixed workload), `config.yaml` (load shape), `mocks/mock_llm.py`, `analyze.py` / `report.py` (metrics, USL fit, figures), `params.py` (`diff` two runs), `scripts/run_*.sh` (resumable batches), `scripts/gate_*.py` / `probe_*.py` (correctness gates), `parameters_ledger.csv`, `results.csv`

**Reproduce** (local Postgres 16 + pgvector and the `bb_t8` template database; full set-up in
[`hpc/t8/README.md`](hpc/t8/README.md)):

```bash
hpc/t8/.venv/bin/python hpc/t8/run.py --experiment E0 --shape smoke        # 30 s check
hpc/t8/.venv/bin/python hpc/t8/run.py --experiment E8 --shape mixed --repeat 1 \
    --flag MATCHING_V2_ENABLED=true --flag PERF_EXCL_ONCE=true             # one run, one setting on
caffeinate -dimsu bash hpc/t8/scripts/run_e8.sh A B C                      # a whole experiment
hpc/t8/.venv/bin/python hpc/t8/params.py diff <runA> <runB>                # what differs between two runs
```

---

### How every HPC change was made safe

- **Off by default.** Each optimisation is a setting in `backend/app/core/config.py`
  (`AI_*`/`RAG_*` for Topic 2, `T5_*` for Topic 5, `PERF_*` for Topic 8). With nothing set, the
  application behaves exactly as before.
- **Correctness gates.** Before a change is kept, a gate compares its output with the old path:
  identical search results (Topic 8 E1/E2), identical responses (E5, E8), bit-identical scores on
  all 63,572 pairs (Topic 5), identical weights SHA (Topic 7).
- **No shared data touched.** Load tests and pipelines run on local clones of a snapshot; scripts
  refuse non-local databases; the LLM is a local mock; social platforms are blanked.
- **Honest numbers.** Warm-up, repeats and spread are reported; no best-of-N; refuted predictions
  and changes that did not help (E4 workers on B1, O6 on the laptop, prefix caching on the T4) are
  reported as such.

---

## 2. The application

### What it does

| For brands | For creators | Shared |
|---|---|---|
| Company profile, products, values, connected accounts | Profile set-up with connected YouTube / Instagram / Bluesky accounts, content, rates | Sign-up, sign-in, roles (brand, creator) |
| Create a campaign from a brief (AI-parsed into requirements) | Discover open opportunities ranked for them | Collaborations and proposals with versioned terms |
| Discover, review and invite ranked creators, with explanations ("Why this match?") and exclusions | Apply to a campaign, draft a proposal (LangGraph flow with human approval) | Knowledge assistant: questions answered from brand guidelines and briefs (RAG) |
| Recommendations and search | Recommendations and search | Community wall (posts, comments, follows) |

Every important collaboration action needs a person's approval; the AI drafts and explains, it
does not act on its own.

### Architecture

```text
React + TypeScript (Vite)                     frontend/
        │ REST (JSON, JWT)
        ▼
FastAPI modular monolith                      backend/app/
  api/v1/endpoints  → services → repositories → PostgreSQL + pgvector (Supabase in the shared setup)
                         │
                         ├── ml/          matching features, scoring, training, evaluation
                         ├── ai/          LLM client, LangChain chains, LangGraph agents, RAG, embeddings
                         ├── adapters/    YouTube, Instagram, Bluesky data adapters
                         └── integrations/ social OAuth (tokens encrypted with AES-256-GCM)
```

- **Routes** translate HTTP and call one service method; **services** hold the business rules and
  own the transaction; **repositories** hold all SQL; **schemas** are Pydantic.
- **PostgreSQL** is the source of truth; pgvector stores embeddings; RAG is used only for
  unstructured documents.
- The schema changes only through **Alembic** migrations (`backend/alembic/versions`, `0001`–`0022`
  on this branch).

### Technology stack

| Layer | Technologies |
|---|---|
| Frontend | React 18, TypeScript, Vite 5, React Router, TanStack Query, react-hook-form, SCSS modules, Radix UI, Vitest, ESLint, Prettier |
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, psycopg 3, pytest, Ruff |
| Database | PostgreSQL 16 with pgvector |
| ML / AI | pandas, NumPy, scikit-learn, XGBoost, sentence-transformers (`multilingual-e5-small`), LangChain, LangGraph; LLMs via Groq / Gemini (OpenAI-compatible) |
| HPC tooling | vLLM, Locust, py-spy, pyinstrument, yappi, memray, cProfile, `pg_stat_statements`, Docker Buildx, matplotlib |
| Infrastructure | Docker, Docker Compose, GitHub Actions, Azure (App Service B1, Static Web Apps) |

---

## 3. Repository structure and key files

```text
BrandBridge_AI/
├── backend/                FastAPI modular monolith
│   ├── app/
│   │   ├── main.py         application entry point (routers, middleware, start-up)
│   │   ├── api/v1/endpoints/  HTTP routes: auth, creators, brands, campaigns, matching, search,
│   │   │                   proposals, collaborations, knowledge, documents, wall, integrations, ai…
│   │   ├── services/       business rules (discovery, pair_scoring, eligibility, search,
│   │   │                   search_cache, knowledge_answer, match_explanation, creator_setup…)
│   │   ├── repositories/   all SQL (SQLAlchemy 2 style), never commits
│   │   ├── schemas/        Pydantic request/response models
│   │   ├── models/         SQLAlchemy models (one file per table)
│   │   ├── core/           config.py (every setting, incl. HPC flags), perf.py, profiling.py,
│   │   │                   security.py, errors.py, matching/, taxonomy/
│   │   ├── ai/             llm/, chains/, agents/ (LangGraph), rag/, embeddings/, prompts/,
│   │   │                   parallel.py, routing.py
│   │   ├── ml/             features, training, inference, evaluation, content models
│   │   ├── observability/  step timer (steps.py) and LLM/DB/ASGI hooks (Topic 2)
│   │   ├── adapters/       youtube/, instagram/, bluesky/ social data adapters
│   │   ├── integrations/   social OAuth (token_crypto.py) and platform clients
│   │   └── database/       engine, sessions
│   ├── alembic/versions/   database migrations 0001 … 0022
│   ├── scripts/            CLI jobs: train_matching_weights.py, search_index.py,
│   │                       content_intelligence.py, load_product_docs.py, set_test_password.py…
│   ├── tests/unit/         fast tests (in-memory SQLite)
│   ├── tests/integration/  PostgreSQL + pgvector tests (TEST_DATABASE_URL)
│   ├── requirements*.txt   runtime, dev, ML and worker dependencies
│   └── Dockerfile          API image (Dockerfile.worker for the content worker)
├── frontend/               React + TypeScript (Vite)
│   ├── src/app/            routes (paths.ts, navigation.tsx, matchingRoutes.tsx), query client
│   ├── src/pages/          login, register, forgot-password, dashboard
│   ├── src/features/       auth, creators, brands, campaigns, matching, proposals,
│   │                       recommendations, knowledge, ai, taxonomy, theme
│   ├── src/services/       API client calls
│   ├── .env.example        VITE_* settings (API URL, feature flags)
│   └── package.json        scripts: dev, build, lint, test
├── hpc/                    ★ HPC capstone work (this branch's focus)
│   ├── t2/                 Topic 2: mock LLM, bench, scenarios, profiling, Kaggle vLLM notebook, report
│   ├── t5/                 Topic 5: baseline, checks, flows, milestones, figures, reports, REPRODUCE.md
│   ├── t7/                 Topic 7: Dockerfile.train, pipeline.py, Makefile, drift guard, reports
│   ├── t8/                 Topic 8: run.py, locustfile, mocks, analysis, scripts, reports
│   ├── profiling/          shared span timer (spans.py) used by Topic 5
│   ├── final/              consolidated report for Topics 2, 7 and 8
│   └── results.csv         Topic 2 load-test rows
├── docs/                   architecture, API, ML, RAG, matching, deployment, decisions (ADRs)
├── experiments/            frozen content-model code loaded by the runtimes (no weights)
├── notebooks/              exploratory analysis (kept out of production code)
├── data/                   development-only samples and synthetic data
├── scripts/                local utilities (restore_work_db, seed_data, local_search, deploy_api)
├── infra/                  deployment and Docker notes
├── .github/workflows/      ci.yml (backend lint + tests + drift guard, reproducible-image check,
│                           frontend lint + build); Azure Static Web Apps deploy
├── docker-compose.yml      local stack: Postgres + pgvector, backend, frontend
├── .env.example            every backend setting with comments (copy to .env)
├── AGENTS.md, CLAUDE.md    rules for contributors and AI assistants
├── CONTRIBUTING.md         branch / PR workflow
└── TESTING.md              detailed test commands (social connections, content intelligence)
```

A folder-by-folder explanation for newcomers is in
[`docs/project-structure.md`](docs/project-structure.md).

---

## 4. Dependencies and environment setup

### Prerequisites

| Tool | Version | Needed for |
|---|---|---|
| Python | 3.12 | backend, HPC scripts |
| Node.js + npm | 20 (CI) or newer | frontend |
| PostgreSQL + pgvector | 16 | database (local Docker, a local server, or the shared Supabase database) |
| Docker Desktop | recent | Docker Compose stack; Topic 7 pipeline |
| Git | any | – |

Optional: a Groq or Gemini API key for live AI features; Google / Meta OAuth apps for connecting
YouTube / Instagram (the base application works without them).

### 1. Clone and select this branch

```bash
git clone https://github.com/Harsh-Gupta19/BrandBridge_AI.git
cd BrandBridge_AI
git checkout releaseHPC
```

### 2. Environment variables

```bash
cp .env.example .env                                   # backend settings (read from the repo root)
cp frontend/.env.example frontend/.env.development.local   # frontend settings
```

Secrets are never committed; `.env` stays local. The settings you need first:

| Variable | Meaning |
|---|---|
| `DATABASE_URL` | PostgreSQL URL, e.g. `postgresql+psycopg://brandbridge:brandbridge@localhost:5432/brandbridge` |
| `JWT_SECRET` | any long random string for signing tokens |
| `CORS_ORIGINS` | the frontend origin, e.g. `http://localhost:5173` |
| `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | the LLM (or the mock LLM, see Topic 2) |
| `SEARCH_MODEL_PATH` | local folder of the `intfloat/multilingual-e5-small` encoder for semantic search |
| `SOCIAL_TOKEN_ENCRYPTION_KEY` | key for encrypting OAuth tokens (only if you connect social accounts) |
| `GOOGLE_*`, `YOUTUBE_*`, `INSTAGRAM_*`, `META_*` | social connections (optional) |
| feature flags | `AI_CHAINS_ENABLED`, `AI_WORKFLOW_ENABLED`, `RAG_ENABLED`, `MATCHING_V2_ENABLED`… (off by default) |
| HPC flags | `AI_*` / `RAG_*` (Topic 2), `T5_*` (Topic 5), `PERF_*` (Topic 8); off by default |

`.env.example` documents every variable. Frontend: `VITE_API_BASE_URL` (backend origin, default
`http://localhost:8000`) and `VITE_*_ENABLED` flags that match the backend flags.

### 3. Backend dependencies

```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt -c requirements-lock.txt   # runtime + test + lint, tested versions
pip install -r requirements-ml.txt -c requirements-lock.txt    # optional: sentence-transformers / torch (large download)
```

Always pass `-c requirements-lock.txt`. The requirements files are not pinned, and a fresh
install without the lock picks up newer releases (FastAPI, Starlette, Pydantic, httpx) that break
about 275 unit tests. The lock only fixes versions; it does not install anything extra.

### 4. Database

Either use the Docker Compose Postgres (see below), a local PostgreSQL 16 with the `vector`
extension, or the team's shared database. Then create the schema:

```bash
cd backend
alembic upgrade head
```

Never run migrations or test scripts against the shared database unless that is what you intend;
the HPC test beds always work on local clones.

### 5. Frontend dependencies

```bash
cd frontend
npm install
```

### 6. HPC tooling (only for reproducing the experiments)

| Topic | Extra set-up |
|---|---|
| 2 | `pip install -r hpc/t2/requirements-profiling.txt` into the backend venv; the vLLM work runs on Kaggle |
| 5 | `backend/.venv` + `hpc/t5/requirements-t5-app.txt`; tools venv from `hpc/t5/requirements-t5.txt` |
| 7 | Docker Desktop with Buildx |
| 8 | `python3.12 -m venv hpc/t8/.venv && hpc/t8/.venv/bin/pip install -r hpc/t8/requirements.txt` (+ `requirements-profiling.txt` in the backend venv for profiling runs) |

---

## 5. Running the code

### Option A: Docker Compose (everything in containers)

```bash
docker compose up --build
```

| Service | URL |
|---|---|
| Frontend | http://localhost:5173 |
| Backend API | http://localhost:8000 (interactive docs at http://localhost:8000/docs) |
| PostgreSQL + pgvector | localhost:5432 (user / password / db: `brandbridge`) |

Run the migrations once inside the backend container:
`docker compose exec backend alembic upgrade head`.

### Option B: run backend and frontend locally

Terminal 1, backend:

```bash
cd backend
source .venv/bin/activate
uvicorn app.main:app --reload --port 8000
```

Terminal 2, frontend:

```bash
cd frontend
npm run dev                            # http://localhost:5173
```

Check that the API is up:

```bash
curl http://localhost:8000/health            # {"status":"ok", ...}
curl http://localhost:8000/api/v1/health
```

`/health` also reports `work_db` and `freeze_db`; these are the optional local model-development
databases and show `down` when they are not configured. The application does not need them.

### Running with HPC optimisations on

Each optimisation is an environment variable, so turn them on for one run without editing files:

```bash
# Topic 8: every kept API change
PERF_SEARCH_CORPUS_CACHE=true PERF_SHARED_ENCODER=true PERF_OPPORTUNITIES_BATCH=true \
PERF_RELEASE_AUTH_CONNECTION=true PERF_EXCL_ONCE=true \
uvicorn app.main:app --port 8000

# Topic 2: serving-path changes
AI_CLIENT_CACHE=true AI_PARALLEL_EXPLAIN_WORKERS=5 AI_CHAIN_TOTAL_BUDGET_SECONDS=8 \
uvicorn app.main:app --port 8000
```

The Topic 5 `T5_*` flags apply to the batch jobs (generate-all, search rebuild, ingestion); see
[`hpc/t5/REPRODUCE.md`](hpc/t5/REPRODUCE.md).

### Useful batch jobs (from `backend/`)

```bash
python -m scripts.search_index --help              # build / refresh the search index
python -m scripts.discovery --help                 # generate matches for campaigns
python -m scripts.train_matching_weights --help    # train the matching weights (Topic 7's job)
python -m scripts.load_product_docs --help         # ingest brand documents for RAG
```

---

## 6. Using the application

Open http://localhost:5173.

1. **Register** (`/register`) as a **brand** or a **creator**, then sign in (`/login`).
   For a demo database, `python -m scripts.set_test_password --email <x>@example.com --apply`
   gives imported example creators (only `@example.com` accounts) a password you choose.
2. **Creator set-up** (`/dashboard/setup/creator`): connect at least one social account
   (YouTube, Instagram or Bluesky) first, then fill in basics, content and rates. Progress and the
   next step are computed by the server.
3. **Brand set-up** (`/dashboard/setup/brand`): company, products, values and accounts.
4. **Create a campaign** (brand, `Campaigns → New`): write the brief; the AI parses it into
   requirements you review on the *Describe* step.
5. **Discover creators** (`Campaigns → <campaign> → Discovery`): ranked creators with match scores,
   "Why this match?" explanations, exclusions (with the rule that excluded each creator) and
   review. **Invite** a creator; the invite needs your confirmation.
6. **Opportunities** (creator, `/dashboard/opportunities`): open campaigns ranked for you;
   **apply** and **draft a proposal** (the AI drafts, you edit and approve).
7. **Proposals and collaborations**: both sides review versioned terms and accept or counter.
8. **Knowledge assistant** (`/dashboard/knowledge`, needs `RAG_ENABLED=true` and
   `VITE_RAG_ENABLED=true`): ask questions answered from brand guidelines and briefs, with citations.
9. **Search**, **Recommendations** and the **Wall** (community posts) are in the dashboard menu.

The API itself can be explored and tried at http://localhost:8000/docs (sign in with
`POST /api/v1/auth/login` and use the returned token with *Authorize*).

---

## 7. Testing

### Backend

```bash
cd backend
source .venv/bin/activate
pytest                     # unit tests (in-memory SQLite; no database needed)
ruff check .               # lint
python ../hpc/t7/check_drift.py   # one Alembic head, no CRLF line endings (also in CI)
```

Integration tests need an **empty** PostgreSQL + pgvector database:

```bash
TEST_DATABASE_URL=postgresql+psycopg://<user>:<password>@127.0.0.1:<port>/<db> pytest tests/integration -q
```

### Frontend

```bash
cd frontend
npm run lint
npm test                   # Vitest
npm run build              # type-check + production build
```

### HPC test beds

```bash
# from the repository root, with the backend venv
backend/.venv/bin/python -m pytest hpc/t2/tests hpc/t5/tests -q
```

These cover the mock LLM, the load-test report, the Kaggle helpers, the span timer, the
exactness checks, the fake LLM and the database guard. The Topic 7 and Topic 8 correctness gates
run as part of their pipelines (`make -f hpc/t7/Makefile drift`,
`hpc/t8/scripts/gate_e1e2.py`, `hpc/t8/scripts/probe_*.py`), and `hpc/t8/scripts/check_run.py`
rejects invalid load-test runs (for example one that spans a laptop sleep).

### Continuous integration

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on every push and pull request:
backend lint, drift guards and tests; a **reproducible-image check** (the Topic 7 training image is
built twice without cache and the image IDs must match); frontend lint and build.

More test procedures (social connections, content intelligence, migrations against models) are in
[`TESTING.md`](TESTING.md).

---

## 8. Reports and further documentation

| Document | Content |
|---|---|
| [`hpc/final/HPC_Consolidated_Report_Topics_2_7_8.docx`](hpc/final/HPC_Consolidated_Report_Topics_2_7_8.docx) | Topics 2, 7 and 8: course concepts, what was built, parameters, challenges, results |
| [`hpc/t2/pdf_report/HPC_Topic2_Report.pdf`](hpc/t2/pdf_report/HPC_Topic2_Report.pdf), [`hpc/t2/LEARNING_REPORT.md`](hpc/t2/LEARNING_REPORT.md) | Topic 2 report and step-by-step diary |
| [`hpc/t5/reports/REPORT_T5.md`](hpc/t5/reports/REPORT_T5.md), [`FINAL.md`](hpc/t5/reports/FINAL.md), [`REPRODUCE.md`](hpc/t5/REPRODUCE.md) | Topic 5 report, final run, reproduction guide |
| [`hpc/t7/reports/Topic7_Report.docx`](hpc/t7/reports/Topic7_Report.docx), [`hpc/t7/README.md`](hpc/t7/README.md) | Topic 7 report and guide |
| [`hpc/t8/reports/Final/Topic8_Technical_Report.docx`](hpc/t8/reports/Final/Topic8_Technical_Report.docx), [`hpc/t8/reports/E8/Topic8_Report_Final.docx`](hpc/t8/reports/E8/Topic8_Report_Final.docx), [`Parameters Reference`](hpc/t8/reports/1-Topic8%20Parameters%20Reference.pdf), [`hpc/t8/README.md`](hpc/t8/README.md) | Topic 8 concise report, full experiment log, every parameter, guide |
| [`docs/`](docs/) | architecture, API, matching, ML, RAG, content intelligence, deployment, ADRs |
| [`CONTRIBUTING.md`](CONTRIBUTING.md), [`AGENTS.md`](AGENTS.md) | contribution workflow and coding rules |

**Limitations** (from the reports): GPU results come from one Kaggle T4 and synthetic prompts; the
app-side and Topic 8 work used a mock LLM; the load generator shared the machine with the API;
the database delay was fixed; absolute numbers will differ on Azure B1. Next steps include prefix
caching and tensor parallelism on an Ampere GPU and an ONNX int8 encoder (Topic 8 E3, planned).
