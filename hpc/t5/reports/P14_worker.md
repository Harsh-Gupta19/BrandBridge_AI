# P14: worker freshness (flow B new creator, flow C new brand)

Hardware: **Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB
RAM, Windows 10, plugged in, High performance.** Code: base origin/main **9ec2b6d** (frozen), on
top of HEAD `552bc24`; Alembic 0021 (**no schema change, no migration**); encoder E5 **fd1525a9**.
Safety:
- synthetic fixtures only and the fake LLM;
- no Gemini, no Supabase, no Azure calls or configuration changes;
- clones of the throwaway database only;
- flows on the e5 template with the search and ingest flags off, so every matching check is
  **exact**.

**Every timing here is a smoke** (not idle-gated). The idle `after_worker` run (section 8) is the
measurement.

### Headline: flow B, new creator fully matchable

Derived from the spans already measured; no new runs.

| Row | Setting | wait 0 s | wait 150 s | wait 300 s (worst case) |
|---|---|---:|---:|---:|
| **(a) like-for-like before** | idle baseline (74.8 s) minus the 10.8 s of harness-only start-up (section 0); B6 and B7 counted as operator runs started right after the tick | **64.0** | 214.0 | 364.0 |
| **(b) deployable today** | the 5-minute Container Apps Job, with **one** fresh process per tick doing the tick plus the creator's search vector and clusters | **≈ 38** | ≈ 188 | ≈ 338 |
| **(c1) needs a deployment change** | a long-lived worker polling every 10 s (the CLI's default `--interval`) | ≈ 12 | – | **≈ 22** |
| **(c2) needs a deployment change** | W3, an event trigger on creator save (section 7) | ≈ 12–15 | – | ≈ 12–15 |

How row (b) is built, ≈ 38 s at wait 0:
- 3.9 s of in-request steps (idle baseline: 74.8 s minus the three ML steps);
- 13.2 s of fresh-process start-up (spawn + exit 2.0 s, production imports 11.2 s, idle);
- ≈ 16.6 s to load the Output01 model, the Output02/03 interpreters and the two encoders. This is
  the same-session smoke figure of 20.1 s (cold B4 + B6 + B7 work 24.4 s, minus the warm work
  4.4 s; the warm worker's first request confirms it: 24.4 − 4.4 = 20.0 s), scaled by the idle
  to smoke ratio of the cold work (20.2 / 24.4);
- **4.4 s of work** (warm tick plus search vector plus clusters, smoke).

Row (b) mixes idle and smoke figures, so it is an estimate. Rows (c) use the warm smoke's 11.7 s.

**W1 adds behaviour that production lacks.** It refreshes a new creator's search vector and
clusters automatically; today both are operator-only (section 0). The flag `T5_WORKER_WARM` is
off by default. Whether to turn it on, in row (b) or (c) form, is for the team to decide.

**Memory.** The worker's Container Apps Job is allocated **1 CPU and 2 GiB**
(`docs/content_intelligence/RUNBOOK.md` line 147 and the `az containerapp job create` at line
193: `--cpu 1 --memory 2Gi`). The runbook's own measured peaks per run are 1.53–1.72 GiB. The
warm worker peaked at **1,475 MB (1.44 GiB)**, with its Output02/03 child interpreters, on this
laptop: within the 2 GiB allocation.
- **Row (b) changes nothing:** memory is still released after each run.
- **Rows (c) keep it resident:** an always-on replica, billed continuously instead of per run.

| Sub-step | Flag | Gate | Outcome |
|---|---|---|---|
| Checks | `same_predictions.py` | old vs old **PASS**; one tampered label **FAIL**; one float moved by 1e-4 **FAIL** | committed, with a harness fixture fix (section 2) |
| **W1** warm worker | **`T5_WORKER_WARM=1`** (default off) | same_predictions **PASS** (warm vs the 5-event baseline reference: discrete exact, search vectors 5 / 5 bit-identical, floats max 5.7e-7 within the 1.11e-6 gate); the four matching checks **PASS (exact)** | **kept**: smoke flow B 98.3 → 11.7 s, flow C 50.6 → 3.7 s; see the headline for what is deployable |
| **W2** lazy imports | none | not built: nothing left to defer (section 5) | the paths that need no model already import no torch, sentence-transformers or sklearn |
| **W3** event trigger | design note only | – | section 7 |

## 0. How production runs these steps today, and what is harness-only

| Step | Production today | Reference |
|---|---|---|
| **B4** worker tick | An **Azure Container Apps Job every 5 minutes**. Each run is a fresh container process: `queue_count` (one COUNT, no model import); if there is work, `fetch_models` (download or a verified cache); then `exec python -m scripts.content_intelligence worker --watch --once` (one tick, then exit). | `backend/scripts/worker_job.sh` header (lines 1–21) and line 98; `scripts/content_intelligence.py` `watch()` (`--once` breaks after one tick) |
| **B6** creator search vector | **No automatic trigger.** `search_refresh.py` re-encodes only brands and campaigns after a save (its docstring). A creator's vector is written only by `python -m scripts.search_index rebuild`, an **operator** command behind a typed confirmation phrase. | `backend/app/services/search_refresh.py` lines 1–8; `backend/scripts/search_index.py` `confirm()` lines 55–60 and line 100 |
| **B7** creator clusters | **No automatic trigger.** `content_intelligence build-clusters` is an **operator** command ("Clusters are not rebuilt by the watch"). | `backend/scripts/content_intelligence.py` docstring line 20 |
| **C3b** guideline chunk vectors | `embed_pending` has no caller in the app (**operator**). | `app/services/knowledge.py` `embed_pending`; FLOW_MAP C3b |
| **C4** search rebuild | `scripts/search_index.py rebuild`, an **operator** command with a typed confirmation, over the whole corpus. | as B6 |

So in production a new creator's **search vector and clusters are only as fresh as the next
operator run**. Nothing schedules them, so their real-world freshness is unbounded. The harness
models them as operator runs started right after the tick (`hpc/t5/flows/run_flow.py` B6 and B7,
each `H.run_ml(...)`: a fresh process in the worker venv, `hpc/t5/flows/ml_step.py`).

**Where the ≈ 50 s of fresh-process start-up in flow B comes from** (idle baseline, 5 events,
median per step):

| Step | spawn + exit (s) | imports (s) | real work (s) | step (s) |
|---|---:|---:|---:|---:|
| B4 tick | 1.98 | 14.75 | 13.69 | 30.41 |
| B6 search vector | 2.22 | 14.77 | 3.98 | 20.97 |
| B7 clusters | 2.19 | 14.76 | 2.51 | 19.45 |
| **total** | **6.39** | **44.28** | 20.18 | 70.83 |

**Production-real vs harness-only imports.** Each harness ML process imports the whole API app
(`H.import_app` in `ml_step.py` `main()`, line 113: `app.main` with every router) before torch. The
production worker imports only the CLI and the worker services. Measured as standalone cold
imports in the worker venv (3 repeats, median):

| Import set | Seconds (median of 3) |
|---|---:|
| production-shaped: `scripts.content_intelligence`, `app.services.content_worker`, `torch`, `sentence_transformers` | **15.0** (13.7 / 15.0 / 16.7) |
| harness-shaped: the same + `app.main` | **19.8** (19.1 / 25.4 / 19.8) |
| **harness-only part** | **≈ 4.8 s (≈ 24 %)** |

Applied to the in-run 14.75 s per ML process: **≈ 11.2 s production-real** and ≈ 3.6 s
harness-only (estimate).

| Part of the ≈ 50.7 s | Seconds | Real in production? |
|---|---:|---|
| B4: spawn + exit + production imports | **≈ 13.2** | **yes, on every tick** (the */5 Job): **the production baseline cost** |
| B6 + B7: spawn + exit + production imports | ≈ 26.8 | only if an operator runs the scripts; nothing schedules them |
| all three: the API-app import | ≈ 10.8 | **no, harness-only** |

The production Job also starts `queue_count` and `fetch_models` processes before the tick
(`worker_job.sh`). Those are not measured here: the harness calls the tick directly.

**Do clusters really run in flow B?** The fixture has **20 posts per creator**
(`fixtures.POSTS_PER_CREATOR`), more than the 10 completed posts the cluster rule needs
(`content_policy.MIN_COMPLETED_POSTS`). Yet **B7 returns `too_few_posts` in every run**: the
Output01/02/03 models are **`candidate`, not active**, in the template (`model_versions`:
`output01_caption`, `output02_commercial_intent`, `output03_language` all `candidate`;
`match_ranker` active). This comes from the production dump. The cluster signals read only the
ACTIVE models (`content_signals.py` line 48), so every post signal is PENDING and
`plan_clusters` returns nothing (`app/ml/content/signals.py` line 218ff). This is a production
finding, not changed here.

**The cluster timing is not representative.** B7's real work here is the quick no-plan path
(2.5–3 s, `too_few_posts`); with active models it would build and encode cluster centroids. No
cluster rows exist to compare either; same_predictions still compares them for when the models
are active.

Verified read-only on 2026-11-30 (`SELECT task, status, is_active FROM model_versions`): both
templates, `bb_t5_throwaway` and `bb_t5_throwaway_e5`, hold `output01_caption`,
`output02_commercial_intent` and `output03_language` as `candidate` / not active, and only
`match_ranker` active.

The template's own 346 posts do carry COMPLETED / GATED predictions. Those were stored when the
models were last active. A new creator's posts would get predictions that matching cannot use
while the models stay candidate. Added to the team findings list (`flows_smoke.md` section 6).

## 1. Before and after: the process timeline

```mermaid
sequenceDiagram
  autonumber
  participant API as API process (flow steps)
  participant J as Fresh worker process (*/5 Job tick)
  participant O as Fresh operator process (B6, B7)
  participant W as Warm worker (T5_WORKER_WARM, one per run)
  Note over API,O: Before: three fresh processes per new creator
  API->>J: B4 spawn (2 s) + import (≈ 15 s)
  J->>J: Output01/02/03, summary (≈ 14 s, incl. starting the Output02/03 interpreters)
  J-->>API: exit
  API->>O: B6 spawn + import (≈ 17 s), search vector (≈ 4 s)
  API->>O: B7 spawn + import (≈ 17 s), clusters (≈ 2.5 s)
  Note over API,W: After: one long-lived worker, started once (≈ 19-29 s, then resident)
  API->>W: B4 request
  W->>W: tick (models and child interpreters loaded) + the creator's search vector + clusters
  W-->>API: ≈ 4 s
```

## 2. Checks: `hpc/t5/checks/same_predictions.py`

`dump` reads (READ ONLY) a flow run's new creators. Each run gives them new ids, so rows are keyed
by display name and post index. `run_flow.py` dumps every flow B run before its clone is dropped
(`T5_PREDICTIONS_DUMP=1`).

| Part | Compared | Rule |
|---|---|---|
| POST / Output01, 02, 03 | status, label, sublabel, error, decided_by, rule, taxonomy and model version, input hash, the result's structure | **exact** |
| SUMMARY | the creator's content analysis, topics and formats: structure, labels, counts | **exact** (topic lists in a canonical order; the topics tied at the cutoff masked, below) |
| CLUSTER | label, member posts, category ids, model and encoder revision | **exact** (none exist: see section 0) |
| floats | prediction scores, floats in results, summary shares, cluster shares | **gated: max abs diff ≤ max(1e-6, 2 × the baseline's own old-vs-old max)** = 1.11e-6 (decision 2026-11-30) |
| SEARCH | the creator's search vector | **bit-identical** (same_vectors; bit-identical in every run since the fixture fix) |
| CLUSTER centroids | cosine | reported (none exist here) |

**Why floats cannot be gated exactly** (found while testing, two identical baseline runs):
- **The worker reads a new creator's posts ordered by their random row ids**
  (`content_worker_repo.py` line 96, `items_with_platform`: `order_by(CreatorContentItem.id)`). Batch
  composition changes from run to run, and Output01 scores move in their last bits, by at most
  5.6e-7.
- **A summary's topics are `Counter.most_common(limit)`** (`signals.py` line 154). Among topics
  with equal counts, the ones that make the cut follow the same random post order. The check
  keeps the topics above the cutoff exact and compares the tied ones by number and share.
- **Harness fixture bug, fixed** (`fixtures.recorded_channel`): 3 of the 20 recorded posts shared
  a publish time, so the search text's caption sample (newest 10 posts) depended on the random
  ids. The fixture now makes times distinct (one second apart). After the fix the search vectors
  are bit-identical between runs.

All three are production behaviours (the first two). They are reported in this file and not
changed.

| Test | Result |
|---|---|
| old vs old (two 3-event baseline runs) | **PASS**: 186 rows, discrete fields identical, search vectors 3 / 3 bit-identical; floats max abs diff 5.6e-7 (14 rows), within 1.11e-6. This run defines the noise: 2 × 5.56e-7 = 1.11e-6 |
| one prediction label changed (`--tamper`) | **FAIL** (`label`, 1 row) |
| one prediction float moved by 1e-4 (`--tamper-float 1e-4`) | **FAIL** (floats max abs diff 1.0e-4 > 1.11e-6) |
| **warm vs baseline, 5 events** (`p14_smoke_b_warm5` vs `p14_ref_b`) | **PASS**: 310 rows, discrete identical, search vectors 5 / 5 bit-identical; floats max abs diff 5.7e-7 (29 rows), within 1.11e-6 and the same level as old vs old |
| warm vs baseline, 3 events (earlier dumps) | one SUMMARY row differs: Basil's topics tied at the cutoff. These dumps predate the skeleton column, so they cannot be re-evaluated under the tie rule. The 5-event pair above is the gate. |

**The four matching checks (exact)** with `T5_WORKER_WARM=1` in the environment:
same_scores, same_exclusions, same_opportunities and same_stored all **PASS**. The matching
code does not read the flag; the run shows the worker change leaves matching untouched.

## 3. W1: the warm worker (`T5_WORKER_WARM=1`)

- **`scripts/content_intelligence.py`** gets `tick()`, one watch tick. `watch()` now calls it, so
  the `--once` and long-lived paths are unchanged. With `T5_WORKER_WARM` the tick then refreshes
  every creator it completed in the **same process**:
  - their search vectors (`SearchIndexService.index` over their own documents, as the operator
    `search_index` would for them);
  - their clusters (`ContentClusterService.rebuild`, as `build-clusters --role passage`).
- Encoders are loaded once per process (`lru_cache`). `ContentAnalysisQueue` records the creators
  it completed. The default schedule is unchanged: the code runs only when the flag is set, and
  no Azure setting is touched.
- **Harness:** with `T5_WORKER_WARM=1`, `run_flow.py` starts one `ml_step.py --serve` process per
  run, before the first event (`harness.WarmWorker`). It keeps the content worker's runtimes
  (Output01 model, Output02/03 child interpreters) and the encoders loaded, and answers each ML
  step as a request over stdin. B6 and B7 are done inside the B4 tick.

**Flow B** (smoke, same session, 5 events):

| Run | fully matchable p50 (s) | B4 (s) | B6 (s) | B7 (s) | warm start, once per process (s) | peak RSS (MB) |
|---|---:|---:|---:|---:|---:|---:|
| idle baseline (`baseline_e_creator`, reference) | 74.8 | 30.4 | 21.0 | 19.5 | – | – |
| cold, smoke (`p14_ref_b`) | **98.3** | 41.4 | 26.2 | 24.3 | – | – |
| **warm, smoke** (`p14_smoke_b_warm5`) | **11.7** | **4.4** (tick + search vector + clusters) | in B4 | in B4 | **29.4** (import 28.3 under load; 18.8 in the 3-event run) | **1,475** (process 1,233 + Output02/03 children) |

![start-up vs work](../figures/p14_startup_work.png)

- **8.4× on fully matchable** against the same-session cold run.
- **The warm B4 work (4.4 s) is less than the cold B4 "real work" (16.6 s).** The cold tick's work
  includes starting the Output02/03 child interpreters and loading the Output01 model on every
  tick. The warm worker does that once: its first request took 24.4 s, the next ones 2.2–5.3 s.
- **Memory cost:** the warm worker stays resident with about **1.47 GB** (process plus children)
  between ticks. The */5 Job releases it after each tick.

**Flow C** (smoke, same session, 3 events): **50.6 → 3.7 s** fully matchable. C3b 25.4 → 0.17 s,
C4 25.1 → 2.95 s. Warm start 16.3 s, peak RSS 1,404 MB.
- **What this models:** an operator who keeps a warm worker for embed_pending and the search
  rebuild.
- **What it does not do in production:** C3b and C4 are operator steps with no caller in the app,
  so the warm worker does not make them run automatically. Brands' own vectors are already
  refreshed on save by the API (search_refresh, C2). Folding `embed_pending` (0.17 s warm) into
  the warm tick would be the next step. It is not built here.

## 4. Freshness for 0 / 150 / 300 s tick wait

| Run | wait 0 s | wait 150 s | wait 300 s (worst case, */5 schedule) |
|---|---:|---:|---:|
| idle baseline | 74.8 | 224.8 | 374.8 |
| cold, smoke | 98.3 | 248.3 | 398.3 |
| **warm, smoke** | **11.7** | **161.7** | **311.7** |

![freshness](../figures/p14_freshness.png)

**Measured vs the ~30 s target: not met with the default schedule kept (worst case 312 s).** W1
removes the fresh-process start-up, 98 → 12 s of the event's own time, but the 5-minute tick
wait dominates.

Two production truths:
1. Today the search vector and clusters need an operator run. Their worst case is unbounded, not
   374 s.
2. The 30 s target needs a shorter wait as well:
   - a long-lived watcher at the CLI's own default `--interval` of 10 s would project to about
     12 + 10 ≈ **22 s** worst case;
   - W3 (section 7) projects to about **12–15 s**.

Both are deployment changes. Neither is made here.

## 5. W2: lazy imports, not built (nothing left to defer)

`-X importtime` in the worker venv (full top 10 in `data/p14_smoke_tables.md`):

| Import | Total (s) | Top modules (cumulative s) |
|---|---:|---|
| worker CLI (`scripts.content_intelligence`) | **1.21** | sqlalchemy 0.57, app.models 0.37 |
| worker tick path (+ content_worker, search, clusters, encoder module) | **1.93** | app.services.search 0.38, content_worker 0.23 |
| API app (`app.main`) | 6.63 | app.api.v1.router 5.52, fastapi 1.05 |
| torch + sentence_transformers | **14.88** | sentence_transformers 9.64 (of it `cross_encoder.CrossEncoder` 8.45), torch 5.22 |

- **The paths that don't need a model already import none.** The `queue-count` path loads no
  torch, sentence-transformers or sklearn (`'torch' in sys.modules` is False), and neither does
  the API app.
- **The ≈ 15 s of torch and sentence-transformers is needed by the tick,** which loads the
  models. 8.45 s of it is `sentence_transformers/__init__` importing `CrossEncoder`, inside the
  library. Deferring that would mean patching the library.
- **With W1 these imports happen once per process anyway.** So W2 has no code change and no flag.

## 6. Smoke numbers and core-seconds

- **Per event:** flow B fully matchable, cold vs warm: 98.3 → 11.7 s (5 events); 85.5 / 93.6 →
  8.4 s (3 events).
- **Whole runs** (run_flow `total_s`, events plus overhead): flow B 5 events, cold 400 s
  (`p14_ref_b`) vs warm 105 s; flow C 3 events, cold 155 s vs warm 40 s.
- **Core-seconds:** the idle step records them, as step wall × mean system CPU % × 4 logical
  threads (the step sampler, so the whole machine including any background load).

## 7. W3, design note only: an event trigger on creator save

**Idea:** when a creator saves (B2d publish, or B3's run request), the API enqueues the creator.
A long-lived warm worker (W1) picks the event up at once, without waiting for the */5 tick.
- **Projected worst case:** 374 s (today, after operator runs) → **≈ 12–15 s**: the warm event
  time of 11.7 s plus queue latency.
- **The ~30 s target is met** with margin.

Trade-offs:
- **Duplicate events.** A creator who saves several times in a row would enqueue several runs.
  Keep one open request per creator (the existing `run_request` already does), debounce for a
  few seconds, and make the refresh idempotent: search and clusters skip unchanged inputs by
  version and source hash.
- **Back-pressure.** A burst of sign-ups must not queue unbounded work. Cap each pass
  (`--max-creators`), process oldest first, and report the queue depth (`queue-count`). The tick
  remains the safety net for anything missed.
- **Memory.** The worker runs as a Container Apps Job with 1 CPU and 2 GiB
  (`RUNBOOK.md` lines 147 and 193), not on the API's plan. The warm worker's 1,475 MB fits that
  allocation, but a long-lived worker holds it continuously (an always-on replica, billed all the
  time), where the Job releases it after each run. Starting the Output02/03 interpreters on
  demand would lower the resident set. That is a cost decision.
- **Failure isolation.** A crash in the long-lived process must not lose events. Requests stay
  in the database until closed, as today.

## 8. Idle step and the after-run

Step e now takes the `--env` flags (run_flow reads `T5_WORKER_WARM`):
- every flow B run dumps its worker outputs before the clone is dropped;
- the new step **`e_same_predictions`** compares each run (`<tag>_e_creator_r1..3`) with the
  5-event baseline-path reference (`checks/ref/predictions/p14_ref_b.parquet`, local). Discrete
  fields are exact, search vectors bit-identical, floats gated at max(1e-6, 2 × old-vs-old noise).

The `checks` group runs the four matching checks (exact). Dry-tested: `--dry-run --steps
e_creator,e_brand,e_same_predictions,checks` runs 11 steps.

```
cd /c/BrandBridgeAI2/BrandBridge_AI && T5ENV=/c/bb_t5_runtimes/t5env.sh bash hpc/t5/baseline/run_baseline.sh --tag after_worker --cpu-max 20 --steps e_creator,e_brand,e_same_predictions,checks --env "T5_WORKER_WARM=1"
```

Expected: about **17 minutes** (15–25 with idle-gate waits):
- pre-flight: about 1 minute;
- 3 flow B runs: about 2.5 minutes each (warm 5 events ≈ 105 s plus clone, imports and the
  warm start);
- 3 flow C runs: about 1.5 minutes each;
- `e_same_predictions`: under 1 minute;
- 4 checks: about 2 minutes.

The baseline's e_creator / e_brand steps took 386–437 s and 238–239 s each.

## 9. Unit tests, results rows, files

**Unit tests:** `backend/tests/unit/test_worker_warm.py`, 3 tests:
- with the flag, a warm tick refreshes exactly the creators it completed;
- without the flag the tick is unchanged;
- an empty tick refreshes nothing.

Full suite (Rule A, dead DATABASE_URL): **1,723 passed**, the same 5 known failures.

**Results rows:** `results.csv` gets 89 `p14_*` rows, flagged `smoke(not idle-gated)`:
- per run: fully matchable p50, and per ML step the step, spawn + exit, imports and real work;
- for the warm runs: the warm start and the peak RSS.

Tables: `data/p14_smoke_tables.md`; summary: `data/p14_smoke_summary.json`.

| File | What |
|---|---|
| `backend/scripts/content_intelligence.py` | `tick()`, `_refresh_creators()`, warm encoders |
| `backend/app/services/content_analysis_runs.py` | the queue records the creators it completed |
| `backend/app/core/config.py` | `t5_worker_warm` (off) |
| `backend/tests/unit/test_worker_warm.py` | 3 tests |
| `hpc/t5/checks/same_predictions.py` | the P14 check |
| `hpc/t5/flows/fixtures.py` | distinct publish times for the recorded posts |
| `hpc/t5/flows/ml_step.py`, `harness.py`, `run_flow.py` | `--serve` (warm worker), `WarmWorker`, predictions dump |
| `hpc/t5/baseline/run_baseline.sh` | step e takes the env; `e_same_predictions` |
| `hpc/t5/p14/flows_smoke.sh`, `flows_b.sh`, `make_p14_report.py` | smokes, tables, figures, rows |
