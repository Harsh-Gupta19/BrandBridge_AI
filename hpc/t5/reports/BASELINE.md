# Idle baseline: matching, search, ingestion and the three user flows

**idle profile: VS Code closed, Docker Desktop running, background CPU ~15%, gate <=20%**
(measured at this run's pre-flight: mean 1.66%, max 4.2%). Every after-run uses the same profile and gate
(`run_baseline.sh --cpu-max 20`; the script refuses another gate).

Hardware: **Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB
RAM, Windows 10, plugged in, High performance.** Core-seconds in this report use the 4 logical
threads. Docker VM: 4 CPUs / 7.7 GiB. Run: `BASELINE COMPLETE` at 2026-11-28T17:55:40Z,
25 steps, all ok, all four checks PASS. Every number below comes from
`hpc/t5/reports/data/baseline_*` (summary: `baseline_summary.json`); rows in `results.csv` start
with `baseline_` and carry the gate, the pre-flight CPU and their step's CPU in `flags`.

## 1. Environment and pre-flight

| Check (2026-11-28T16:20:23Z) | Result |
|---|---|
| Branch / HEAD | `Manjusha-Data-pipeline-workflow` at **10ea28f** (unchanged before and after every step) |
| Base | origin/main **9ec2b6d** (PR #64), frozen until the final run (`sync_main_pr64.md`) |
| Other heavy jobs (python: generate-all, guideline, RAG eval, pytest, …) | none |
| Docker | only `bb-t5-throwaway` running (`bb-az5-local`, `brandbridge-rag-work`, `freeze` stopped, with the user's approval) |
| git working tree | clean (only the baseline's own outputs untracked) |
| CPU over 30 s, 1 s samples (%) | **mean 1.66, max 4.2** → within the gate **<= 20** |
| Power | AC, battery 100 %, Windows plan **High performance** |
| Python (API / tools) | 3.13.5 (`backend/.venv`); worker steps 3.12.10 (`C:\bb_t5_runtimes\worker_py312`) |
| pg_stat_statements | on (container-wide; extension in the `postgres` database only, reset before every step) |

## 2. What was frozen

| Item | Value |
|---|---|
| Code | HEAD `10ea28f4bc3d…` on base 9ec2b6d; Alembic **0021** |
| Data manifest (template `bb_t5_throwaway`) | `49291dadb51f00aba4f0c7016ee0b04e5f67f6599615c24e976127b1a251786c` |
| Schema fingerprint (`information_schema.columns`, 618 columns) | `e0d47096f5e1651b154666a7c9e48b3f6b63944eb0cdbd2fc60481e3f11b858c` |
| Workload pin (`flows/workload_pin.json`) | sha256 `3ab50a759ec13283469e5fce8b986be9cbf56b6fe770e1c16b780df1c770160b`; as_of **2026-11-28**; 46 campaigns × 1,382 creators = 63,572 pairs |
| Second template `bb_t5_throwaway_e5` (step d: same data, search index rebuilt on E5 fd1525a9) | manifest `e5a034df915214d2d2352f9fb45e474f7234ce3c8720c39f19e569518601e17a` |
| Encoder | E5 `fd1525a9` (local copy) |
| Worker venv freeze | `bdfc3202…5f` (exact `requirements-worker.txt` pins + sentence-transformers 3.4.1, pillow 11.1.0) |
| Fake LLM | fixed 1.85 s, schema-valid JSON, no digits |
| References | `hpc/t5/checks/ref/*` (made on PR #63's base; same_* PASS on 9ec2b6d and after this run) |

## 3. Run order

```mermaid
flowchart TD
  P["pre-flight: branch + HEAD, base 9ec2b6d,<br/>no other job, only bb-t5-throwaway,<br/>git clean, CPU mean <= 20% over 30 s"] --> A["a: generate-all dry run<br/>46 campaigns x 3 (template)"]
  A --> B["b: generate-all --apply<br/>clone bb_t5_base_apply (dropped)"]
  B --> C["c: profiles on 10 campaigns<br/>py-spy, pyinstrument (match.score),<br/>cProfile (1 campaign)"]
  C --> D["d: full search rebuild E5 fd1525a9<br/>clone -> template bb_t5_throwaway_e5"]
  D --> E["e: flows x 3 runs, 5 events each, cold<br/>A from bb_t5_throwaway; B, C from _e5"]
  E --> F["f: worker import cost<br/>(-X importtime)"]
  F --> G["g: B0 ingestion, 200 PDFs<br/>clone bb_t5_base_ingest (dropped)"]
  G --> K["checks: same_scores, same_exclusions,<br/>same_opportunities, same_stored"]
  K --> Z["BASELINE COMPLETE"]
  S["every step: DONE marker, branch/HEAD check,<br/>jobs gate, guard, CPU 1/s, pg_stat_statements reset"] -.-> A
```

## 4. generate-all (dry run, 46 pinned campaigns, 3 repeats)

| Stage | p50 (s) | p95 (s) | % of total | SQL n | SQL (ms) |
|---|---|---|---|---|---|
| match.load_facts | **157.29** | 157.56 | **42.7%** | 552 | 32,898 |
| match.rules | 84.43 | 84.91 | 22.9% | 0 | 0 |
| match.features | 29.02 | 29.27 | 7.9% | 138 | 4,309 |
| match.score | **84.68** | 85.39 | **23.0%** | 0 | 0 |
| match.write (dry: computes the rows, no insert) | 5.41 | 5.52 | 1.5% | 44 | 721 |
| match.write_creator_tops | 4.66 | 4.71 | 1.3% | 3 | 692 |
| other (generate_all self + glue) | 3.12 | 3.24 | 0.8% | 0 | 0 |
| **total (discovery.generate_all)** | **368.46** | **370.06** | 100% | 737 | 38,619 |

Repeats: 368.5 / 366.9 / 370.2 s (spread 0.9%). Each repeat is a fresh process (imports
included in the step, not in the totals above).

![generate-all by stage](../figures/baseline_generate_stages.png)

**Per campaign** (`match.generate`, the work the confirm request does inside its 10 s deadline):

| Run | p50 (s) | p95 (s) | max (s) | Campaigns over 10 s |
|---|---|---|---|---|
| dry 1 | 7.71 | 9.55 | 10.33 | 2 of 46 |
| dry 2 | 7.86 | 9.45 | 10.17 | 2 of 46 |
| dry 3 | 7.83 | 9.65 | 10.25 | 2 of 46 |
| --apply | – | – | – | 3 of 46 |

**Deadline hits: 6 of 138** dry-run campaign generations (4.3%) and 3 of 46 with writes would
miss the 10 s confirm deadline on this laptop. In flow A (15 confirms) all 15 generated in the
request (A3 p50 5.94 s, p95 7.77 s): the flow briefs are smaller than the heaviest pinned ones.

![per-campaign generate time](../figures/baseline_generate_per_campaign.png)

### match.score split (idle, median of 3 runs)

| Bucket | Seconds | Share | Pairs |
|---|---|---|---|
| rules (all pairs) | 10.65 | 13% | 63,572 |
| features (scored pairs) | 29.78 | 35% | 22,709 |
| weighted sum (scored pairs) | 6.18 | 7% | 22,709 |
| excluded pairs (until the rule outcome is returned) | 37.98 | **45%** | 40,863 |
| **total** | **84.59** | 100% | |

![match.score split](../figures/baseline_score_split.png)

**What the profiles add (new):** in `pair_engine.score`, `_intent()` runs after the rules lap and
before the excluded/features laps, and calls `wanted_intents()` → `brief_reader.read_intents()`
**for every pair**: the campaign brief's regexes run 1,382 times per campaign on the same text.
pyinstrument (10 campaigns): **52%** of `match.score` (13.6 of 25.8 s, mostly `re.Pattern.search`);
cProfile (1 campaign): `read_intents` 2.24 s of `pair_engine.score`'s 3.85 s, 1,382 calls
(259,779 regex searches in the whole process). So most of the "excluded 45%" (and part of "features") is this per-pair
brief parsing, not rule evaluation. Reading the brief once per campaign keeps every rule outcome
(the earlier constraint: `same_exclusions` must pass).

## 5. Profiles (10-campaign subset; each its own run)

pyinstrument on every `match.score` span (combined session, 25.8 s, 23,380 samples; HTML
`profiles/pyinstrument/baseline_c_pyinstrument.html`, 12 MB, kept locally and not committed):

| # | Frame | Self (s) | Share of match.score |
|---|---|---|---|
| 1 | `re.Pattern.search` (from `brief_reader.read_intents`) | 12.64 | 49.0% |
| 2 | pydantic `BaseModel.__init__` (main.py:270) | 1.52 | 5.9% |
| 3 | `SchemaValidator.validate_python` | 0.94 | 3.6% |
| 4 | `pair_engine.score` (pair_engine.py:297) | 0.70 | 2.7% |
| 5 | `add` (pair_engine.py:262) | 0.67 | 2.6% |
| 6 | `brief_reader.read_intents` (brief_reader.py:216) | 0.62 | 2.4% |
| 7 | `by_outcome` (eligibility_v4.py:1084) | 0.58 | 2.3% |
| 8 | `uuid.uuid5` | 0.53 | 2.0% |
| 9 | `str.translate` | 0.49 | 1.9% |
| 10 | `re._compile` | 0.49 | 1.9% |

cProfile, one campaign (20.4 s under the profiler; 609 scored + 773 excluded pairs = 1,382;
`profiles/cprofile/baseline_c_cprofile.prof`, text top 30 in `data/baseline_c_cprofile_summary_top30.txt`):

| # | Function | Calls | Cumulative (s) |
|---|---|---|---|
| 1 | `discovery.generate_all` | 1 | 14.95 |
| 2 | `discovery.generate_both` | 1 | 12.88 |
| 3 | `pair_scoring.score_campaign` | 1 | 12.47 |
| 4 | `pair_scoring.campaign_inputs` (facts for the pool) | 1 | 8.59 |
| 5 | `pair_engine.score` | 1,382 | 3.85 |
| 6 | `eligibility_v4.creator_facts` | 1 | 3.52 |
| 7 | `re.Pattern.search` | 259,779 | 3.51 |
| 8 | `eligibility_v4.evaluate_all` | 1 | 3.21 |
| 9 | `pair_engine._intent` → `wanted_intents` → `read_intents` | 1,382 each | 2.27 / 2.26 / 2.24 |
| 10 | `loading.chunks` | 35 | 2.18 |

(Process start-up in the same profile: ~5 s of imports and 4 s for the harness's instrumentation;
excluded from the tables above.)

py-spy flame graph (whole process, `--idle --subprocesses --rate 250`, 24,159 samples, 0 errors):
[`profiles/pyspy/baseline_c_pyspy.svg`](../../../profiles/pyspy/baseline_c_pyspy.svg).

## 6. Apply vs dry run (writes)

| | Dry run (p50) | --apply (clone) | Difference |
|---|---|---|---|
| Total (s) | 368.46 | 380.66 | +12.2 s (+3.3%) |
| match.write (s) | 5.41 | 12.90 | +7.5 |
| match.write_creator_tops (s) | 4.66 | 8.80 | +4.1 |
| Write share of the run | 2.7% | **5.7%** | |
| Rows written | 0 | **8,331** (match_scores 8,284, match_campaign_summaries 46, match_runs 1) | |
| Size written (`pg_total_relation_size`) | 0 | **37.1 MB** (match_scores 35.6 MB) | |
| WAL | – | **41.7 MB** | |

The template's match tables start empty, so this is a first write. Writes are not the problem:
~95% of the run is reading and computing.

## 7. Search rebuild (E5 fd1525a9, clone → `bb_t5_throwaway_e5`)

1,924 documents, **1,229 s** (20.5 min), 1,924 encoder calls (one per document), 1,924 commits,
torch 3 threads, model load 2.1 s, imports 47 s (separate). Encoding is 95.5% of the time.

| Document type | Documents | Encode (s) | Save (s) | Commit (s) | s per document | Texts / s |
|---|---|---|---|---|---|---|
| brand | 326 | 52.6 | 5.9 | 1.7 | 0.185 | 6.20 |
| campaign | 216 | 126.0 | 4.1 | 1.4 | 0.609 | 1.71 |
| creator | 1,382 | 994.5 | 29.1 | 9.5 | 0.748 | 1.39 |
| **all** | **1,924** | **1,173.1** | 39.1 | 12.6 | 0.639 | **1.64** |

Creator texts are the longest (~2,790 characters each on average) and take 85% of the encode time.

## 8. Flows A/B/C (3 runs × 5 events, cold; A from the original template, B and C from `_e5`)

| Flow | User waits, in-request p50 / p95 (s) | Background p50 / p95 (s) | Fully matchable, measured p50 / p95 (s) | + modelled tick wait 0 / 150 / 300 s (p50, s) |
|---|---|---|---|---|
| A new campaign | **18.13** / 23.48 | 0.07 / 0.07 | 6.17 / 7.98 (generated in the confirm request) | 6.2 (no wait) |
| B new creator | 3.74 / 4.17 | 0.13 / 0.17 | **74.43** / 92.55 | **74 / 224 / 374** |
| C new brand | 0.53 / 0.91 | 0.08 / 0.13 | 44.16 / 47.27 | 44 / 194 / 344 *(if C3b/C4 ran on a */5 schedule; today nothing schedules them)* |

![flows](../figures/baseline_flows.png)

| Step | p50 (s) | p95 (s) | Note |
|---|---|---|---|
| A3 confirm (generate in request) | 5.94 | 7.77 | 15 / 15 generated, 0 deadline hits |
| A5 first view (recommendations + exclusions) | 5.24 | 5.67 | mostly the exclusions call (E8) |
| A6 explain, production (3 calls) | 0.47 | 0.64 | 45 / 45 `template` |
| A6 explain, LLM path (3 calls) | 6.11 | 11.31 | 45 / 45 `ai`; the first call per process carries the client start-up (A8) |
| B4 worker tick | 30.42 | 48.16 | process 28.5 s = imports 14.7 + work 13.8; spawn/exit 2.0 |
| B6 search vector (one creator) | 20.86 | 21.17 | imports 14.7 + work 3.9; spawn/exit 2.2 |
| B7 clusters (one creator) | 19.15 | 19.70 | imports 14.7 + work 2.5; spawn/exit 2.0 |
| C3b embed pending chunks | 21.53 | 24.05 | imports 14.7 + work 4.4 |
| C4 search rebuild (incremental on `_e5`) | 22.09 | 22.97 | imports 14.7 + work 5.2 |

In flows B and C, **~50 s of B's 74 s and ~34 s of C's 44 s is process start-up** (imports +
spawn/exit of the three and two fresh worker-venv processes), against ~20 s and ~10 s of real
work.

## 9. Worker import cost (`-X importtime`, the tick's modules, worker venv)

11.08 s of import self time over 3,993 modules (the flows measure ~14.7 s per process, which also
includes the app import and settings checks).

| # | Package | Self (s) | Modules |
|---|---|---|---|
| 1 | torch | 3.72 | 1,016 |
| 2 | transformers | 1.51 | 387 |
| 3 | scipy | 0.98 | 477 |
| 4 | sympy | 0.87 | – |
| 5 | pandas | 0.59 | – |
| 6 | sqlalchemy | 0.51 | – |
| 7 | app (BrandBridge) | 0.32 | – |
| 8 | numpy | 0.32 | – |
| 9 | huggingface_hub | 0.28 | – |
| 10 | sklearn | 0.27 | – |

The longest single chain is `sentence_transformers.cross_encoder` (6.2 s cumulative, pulling
transformers' auto classes and torch.distributed / torch._dynamo), which the tick never uses.
Module counts beyond the top 3 are in `baseline_summary.json` (`import_packages`).

## 10. Ingestion B0 (200 product-sheet PDFs, 9.3 MB, on a clone)

The template already held all 1,086 sheets as READY; on the clone the first 200 manifest entries
were deleted first, then loaded from scratch with `load_product_docs` (local files only).

| Stage (sum over 200 documents) | Seconds | Share | SQL n / ms |
|---|---|---|---|
| ingest.embed (E5, 926 chunks) | **172.6** | **80%** | 0 / 0 |
| ingest.extract (pypdf) | 14.1 | 7% | 0 / 0 |
| ingest.chunk | 12.4 | 6% | 0 / 0 |
| ingest.write | 5.3 | 2% | 600 / 3,968 |
| other (document rows, status) | 9.3 | 4% | 1,000 / 2,014 |
| loader set-up outside the documents (manifest, PDF hashes, lookups) | 2.0 | 1% | 207 / 454 |
| **total (`baseline.ingest_b0`)** | **215.7** (wall 216.8) | 100% | 1,807 / 6,436 |

200 / 200 READY, 926 / 926 chunks embedded: **0.92 documents/s, 4.27 chunks/s**.

## 11. CPU per step (system-wide, 1 s samples; 4 logical CPUs)

| Step | Seconds | CPU mean (%) | CPU max (%) |
|---|---|---|---|
| a_dry_r1 / r2 / r3 | 380 / 374 / 378 | 32.9 / 32.2 / 32.6 | 82.6 / 61.6 / 73.6 |
| b_apply | 396 | 32.8 | 63.7 |
| c_pyspy / c_pyinstrument / c_cprofile | 101 / 98 / 25 | 32.9 / 33.2 / 33.2 | 60.7 / 95.3 / 55.2 |
| d_search | 1,290 | **75.2** | 100.0 |
| d_e5_manifest | 3 | 29.8 | 30.8 |
| e_campaign r1 / r2 / r3 | 120 / 111 / 108 | 36.6 / 28.1 / 26.7 | 77.2 / 56.8 / 55.5 |
| e_creator r1 / r2 / r3 | 437 / 390 / 386 | 30.0 / 28.9 / 29.7 | 75.9 / 74.0 / 67.8 |
| e_brand r1 / r2 / r3 | 239 / 238 / 238 | 29.6 / 29.6 / 30.6 | 77.4 / 83.5 / 82.9 |
| f_importtime | 15 | 26.7 | 28.3 |
| g_ingest | 245 | **70.9** | 99.6 |
| check_same_scores / exclusions / opportunities / stored | 35 / 31 / 9 / 32 | 33.1 / 36.6 / 37.5 / 33.7 | 67.3 / 63.4 / 51.8 / 70.4 |

**generate-all averages ~33% CPU, i.e. about one of the 4 logical CPUs (plus a little Postgres):
it is single-threaded.** Only the E5 steps (search rebuild, ingestion) use more than one CPU
(torch, 3 threads). The 2 cores are mostly idle during matching, which leaves room for the planned
parallel steps.

## 12. Parameters

From the frozen outputs only (no new runs); full values in `data/baseline_parameters.json`,
built by `hpc/t5/baseline/make_parameters.py`. "not recorded" means the run did not measure it.

| Parameter | Value |
|---|---|
| Per-campaign latency, `match.generate` (138 dry-run samples) p50 / p95 / **p99** / max (s) | 7.79 / 9.65 / **10.22** / 10.33 |
| Campaigns over the 10 s deadline (dry runs) | 6 of 138 (**4.3%**); with writes 3 of 46 |
| Flow A confirms (A3, generate in the request): deadline misses | **0 of 15** (all `generated`) |
| Peak RSS, generate-all dry run / with writes (MB) | **564.7** / 561.7 |
| Peak RSS per stage, generate-all (MB) | load_facts 559.1 · rules 559.1 · features **564.7** · score 559.1 · write 559.1 · write_creator_tops 559.6 (the process holds the pool from the first campaign on) |
| Peak RSS, flow API process A / B / C (MB) | 347.6 / 229.7 / 172.4 |
| Peak RSS, search rebuild, ingestion, flow ML steps (worker venv) | not recorded (no psutil in the worker venv) |
| SQL per campaign, client spans: statements / ms (mean; p50) | 16.1 / 842 (16 / 807) |
| SQL per campaign, pg_stat_statements: calls / execution ms | 16.3 / 693 |
| SQL per campaign with writes, client spans: statements / ms | 26.2 / 970 |
| SQL per flow event, client spans: statements / ms (A / B / C) | 319 / 3,069 · 475 / 2,361 · 85 / 1,172 |
| SQL per flow event, pg_stat_statements | not recorded (each flow's clone is dropped before the dump, so its statements no longer join `pg_database`) |
| Encoder texts per call / batch fill, search rebuild | 1 document per call (1,924 calls); batch 32; fill not recorded (each document's token chunks are not counted) |
| Encoder texts per call / batch fill, ingestion B0 | 4.63 chunks per call (926 / 200); batch 32 → **14.5%** fill |
| Encoder calls / texts per flow event (B / C) | 7 / 119 · 4 / 10.4 |
| Commits per run | search rebuild **1,924** (one per document); generate-all, ingestion, flows: not recorded (pg_stat_statements kept the top 25 statements only) |
| CPU split, generate-all dry run (per run of 46) | 480 core-s in total (368.5 s × 32.6% × 4); Python process **335.8 s (70%)**; Postgres + other **144 core-s (30%, derived)**; pg_stat_statements execution 31.9 s (lower bound for Postgres) |
| CPU split, other workloads | not recorded (system CPU was sampled machine-wide, not per process) |

## 13. Computational cost

Core-seconds = wall × mean system CPU % of the step × **4 logical threads** (the i5-6300U has 2
physical cores with Hyper-Threading, so 4 logical threads; a fully busy machine is 4 core-s per
second). Process CPU (\*) is `time.process_time()` of the Python process (plus its worker-venv
child processes for flow ML steps), low precision on Windows (~15.6 ms ticks); it can exceed wall
when torch uses 3 threads. Flow units use the sum of the event's step walls (in-request +
background + worker + operator steps; prep excluded).

| Workload / unit | Wall (s) | Process CPU\* (s) | Core-s | Core-h | SQL statements | SQL (ms) | Rows | MB written | WAL (MB) | LLM calls | Encoder texts | Peak RSS (MB) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| generate-all dry, per run (46 campaigns) | 368.5 | 335.8 | 480.1 | 0.133 | 739 | 38,718 | 0 | 0 | not recorded | 0 | 0 | 564.7 |
| generate-all dry, **per campaign** | **8.01** | 7.30 | **10.44** | 0.0029 | 16.1 | 842 | 0 | 0 | not recorded | 0 | 0 | 564.7 |
| generate-all with writes, per run (46) | 380.7 | 343.2 | 499.5 | 0.139 | 1,204 | 44,640 | 8,331 | 37.1 | 41.7 | 0 | 0 | 561.7 |
| generate-all with writes, per campaign | 8.28 | 7.46 | 10.86 | 0.0030 | 26.2 | 970 | 181 | 0.81 | 0.91 | 0 | 0 | 561.7 |
| search rebuild, per run (1,924 docs) | 1,227.7 | 3,589.0 | 3,692.9 | 1.026 | 7,704 | 27,017 | 1,924 | not recorded | not recorded | 0 | 1,924 | not recorded |
| search rebuild, **per 1,000 docs** | **638.1** | 1,865.4 | **1,919.4** | 0.533 | 4,004 | 14,042 | 1,000 | not recorded | not recorded | 0 | 1,000 | not recorded |
| ingestion B0, per run (200 PDFs) | 215.7 | 614.1 | 611.8 | 0.170 | 1,807 | 6,436 | 1,126 | not recorded (36 MB `document_chunks` table after) | not recorded | 0 | 926 | not recorded |
| ingestion B0, **per 1,000 PDFs** | **1,078.5** | 3,070.4 | **3,058.8** | 0.850 | 9,035 | 32,178 | 5,630 | not recorded | not recorded | 0 | 4,630 | not recorded |
| flow A, **per new-campaign event** | **18.85** | 10.26 | **23.11** | 0.0064 | 319 | 3,069 | 202 | not recorded | not recorded | 3 | 0 | 347.6 (API) |
| flow A, per 100 events | 1,885 | 1,026 | 2,311 | 0.642 | 31,900 | 306,944 | 20,200 | not recorded | not recorded | 300 | 0 | 347.6 (API) |
| flow B, **per new-creator event** | **77.70** | 52.20 | **91.84** | 0.0255 | 475 | 2,361 | 110 | not recorded | not recorded | 0 | 119 | 229.7 (API); worker not recorded |
| flow B, per 100 events | 7,770 | 5,220 | 9,184 | 2.551 | 47,500 | 236,079 | 11,000 | not recorded | not recorded | 0 | 11,900 | 229.7 (API) |
| flow C, **per new-brand event** | **44.89** | 33.45 | **53.75** | 0.0149 | 85 | 1,172 | 3 | not recorded | not recorded | 0 | 10.4 | 172.4 (API); worker not recorded |
| flow C, per 100 events | 4,489 | 3,345 | 5,375 | 1.493 | 8,500 | 117,249 | 300 | not recorded | not recorded | 0 | 1,040 | 172.4 (API) |

Reading: one campaign costs ~10.4 core-s (one logical thread busy, plus Postgres); a new creator
costs ~9× a new campaign in core-seconds, almost all of it in worker-venv process start-up and
E5; the search rebuild is the single most expensive job per run (1.03 core-hours).

![computational cost per unit](../figures/baseline_cost_per_unit.png)

## 14. Top 3 targets

| # | Step | Seconds | % of its pipeline / flow | Likely cause | Planned fix | Gating check |
|---|---|---|---|---|---|---|
| 1 | `match.load_facts` (generate-all) | **157.3** per 46 campaigns (3.4 s per campaign) | **42.7%** of generate-all | the same 1,382-creator pool's facts are loaded and rebuilt for every campaign (552 queries, 32.9 s SQL; ~124 s Python: `campaign_inputs` → `creator_facts`) | **M1b**: build the campaign-independent creator facts once per generate-all run (not across confirm requests) | same_scores, same_exclusions, same_opportunities, same_stored |
| 2 | brief intents inside `match.score` | **~44** per 46 campaigns (52% of match.score's 84.7 s) | ~12% of generate-all; ~10–12% of each confirm | `read_intents()` (regex over the brief) runs once **per pair** (1,382× per campaign) instead of once per campaign; shows up as "excluded" and "features" time | **M1a**: read the campaign brief (`read_intents`) once per campaign and pass the intents to pair scoring; keep every rule evaluation | same_scores, **same_exclusions** (every rule outcome kept), same_stored |
| 3 | search rebuild (operator, C4/E) | **1,229** for 1,924 documents | 100% of the rebuild; C4 is 50% of flow C's fully-matchable time | one encoder call and one commit per document (batch size 1), long creator texts | **P2**: batch documents per encoder call and per commit | vectors equal to `bb_t5_throwaway_e5` within tolerance (new check `same_search`, to add before P2) |

Next in line (measured above): **M1c** vectorise rules and features (later); **M2** parallel
campaigns (later; generate-all keeps one of 4 logical threads busy); **M3** COPY writes (low
priority: writes are 5.7% with `--apply`); **M4** dropped (writes ~3% of the run). Outside
matching: worker freshness in flow B, where three fresh processes pay ~15 s of imports each
(**W-items**: do B6/B7 inside the tick that already has the model, slimmer imports); ingestion
embedding at 80% of B0 (**B1/B4**: batch chunks across documents); the exclusions page
re-scoring (**E8**, A5 p50 5.24 s); the LLM client start-up on the first explain (**A8**).

## 15. Checks after the run

| Check | Result |
|---|---|
| same_scores | **PASS** |
| same_exclusions | **PASS** |
| same_opportunities | **PASS** |
| same_stored | **PASS** |

These references are the baseline references for every after-run.

## 16. Files

- Run: `data/baseline_run.log`, `data/baseline_steps.tsv`, `data/baseline_<step>.out` (connection
  strings masked), `data/baseline_<step>.json`, `data/baseline_<step>_pgss.json`
  (pg_stat_statements top 25 per step), `data/baseline_preflight.json`, `data/baseline_summary.json`,
  `data/baseline_parameters.json` (sections 12–13, from `hpc/t5/baseline/make_parameters.py`).
- Spans: `profiles/spans/baseline-*.jsonl` and `flow-*.jsonl`; profiles: `profiles/pyspy/`
  (SVG), `profiles/cprofile/` (.prof); the 12 MB pyinstrument HTML stays local (its top frames
  are in section 5 and `baseline_summary.json`).
- Figures: `figures/baseline_generate_stages.png`, `baseline_generate_per_campaign.png`,
  `baseline_score_split.png`, `baseline_flows.png`, `baseline_cost_per_unit.png`.
- Rebuild the numbers: `hpc/t5/.venv/Scripts/python hpc/t5/baseline/make_baseline.py`; re-run the
  profile: `bash hpc/t5/baseline/run_baseline.sh --tag <after_x> --cpu-max 20`.
