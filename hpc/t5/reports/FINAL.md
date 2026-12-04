# Topic 5 final run: every flag on together, against the baseline

**Hardware:** Intel i5-6300U, **2 physical cores / 4 logical threads** (Hyper-Threading), 15.9
GiB RAM, Windows 10, plugged in, High performance power plan. Postgres 16 + pgvector runs in
Docker on the same laptop (VM: 4 CPUs, 7.7 GiB).

**Core-seconds** = step wall × mean system CPU % (the step sampler, whole machine) × 4 logical
threads. They count background load too.

| | Baseline (`t5-baseline`, 78c7477) | Final (`t5-final`) |
|---|---|---|
| Code | base 9ec2b6d + T5 tooling, every flag off | **4299bae8c375**, tagged `t5-final`, on the **frozen base 9ec2b6d** (no rebase or sync with main; like-for-like with the baseline) |
| Flags | none | all 13: `T5_BRIEF_ONCE T5_FACTS_ONCE T5_KEYWORD_ONCE T5_EVIDENCE_LAZY T5_INPUTS_ONCE T5_RULES_VEC` = 1, `T5_WORKERS=3`, `T5_SEARCH_BATCH T5_SEARCH_BULKWRITE T5_INGEST_LINEAR_CHUNK T5_INGEST_BATCH T5_INGEST_BULKWRITE T5_WORKER_WARM` = 1, plus the slowest-first order hint (`lpt_after_m1c.json`) |
| Run | all steps, 2026-11-28 16:20–17:55Z | `run_final.sh` from a fresh clone at the SHA, 2026-12-03 19:46–20:34Z (48 min), 35 steps all `ok`, **`FINAL COMPLETE`** |
| Pre-flight | mean 1.66 %, max 4.2 % | mean **6.67 %**, max 31.4 %: **WARNING** (> 5 %); the 20 % gate passed (§6) |
| Workload | 46 pinned campaigns × 1,382 creators (63,572 pairs), frozen as_of 2026-11-28, manifest `49291dad…`; 1,924 search documents; 200 synthetic PDFs; flows A/B/C, 3 runs × 5 events | same |

Sources:
- **Numbers:** `data/compare_baseline_vs_final.{json,md}` (generate-all, apply, flows, cost) and
  `data/compare_baseline_vs_final_{search,ingest,flows}.{json,md}`. They are built by
  `hpc/t5/baseline/make_compare.py` (`--search`, `--ingest`, `--flows`) from
  `final_summary.json` and `final_parameters.json`.
- **Rows:** `hpc/t5/results.csv`: 82 rows tagged `final` (every row's flags carry
  `bg_cpu=6.67` and the warning).
- **Figures:** `t5_cumulative.png` and `t5_pipelines.png` (final series added),
  `compare_final_*.png` and `final_generate_*.png`.
- **Run log:** `data/final_run.log` and `data/final_steps.tsv`.

**Work vs step time.** Work comes from the spans:
- **generate-all:** the `discovery.generate_all` span;
- **search:** `search.rebuild`;
- **ingestion:** the product-docs load;
- **flows:** the per-event sum of step walls to "fully matchable".

Step time also holds the clone, imports and process exit, and is shown as a secondary column.

```mermaid
flowchart LR
  P["pre-flight<br/>6.67 % (warning)"] --> A["a: generate-all dry x3<br/>p = 3 workers"]
  A --> B["b: --apply on a clone"]
  B --> C["c: py-spy, pyinstrument, cProfile<br/>(T5_WORKERS = 1)"]
  C --> S["p2: search rebuild<br/>+ vectors, top10, 4 tolerance checks"]
  S --> G["g: ingest 200 PDFs<br/>+ same_chunks"]
  G --> E["e: flows A/B/C x3<br/>+ same_predictions"]
  E --> K["4 exact checks (original template)<br/>4 exact checks (e5 template)"]
  K --> H["h: pg_stat_statements after"]
```

## 1. Headline: baseline vs final

| Workload | Baseline | Final | Speed-up | Work or wall source |
|---|---:|---:|---:|---|
| **generate-all, dry run, 46 campaigns** (p50 of 3) | 368.46 s | **49.94 s** | **7.38×** | `discovery.generate_all` span |
| generate-all `--apply` on a clone | 380.70 s | **58.94 s** | **6.46×** | `discovery.generate_all` span |
| campaigns over the 10 s confirm deadline | 6 / 138 | **0 / 138** | – | per campaign: baseline `match.generate`, final `m2.task` in the pool (§2) |
| flow A confirm requests over 10 s | 0 / 15 | 0 / 15 | – | flow A, in the API process |
| **search rebuild, 1,924 documents** | 1,227.7 s | **1,078.4 s** | **1.14×** | `search.rebuild` span (commits 1,924 → 11) |
| **ingestion, 200 PDFs** | 216.8 s | **158.8 s** | **1.37×** | ingest work, spans |
| flow A, new campaign, fully matchable p50 | 6.17 s | 5.35 s | 1.15× | flow spans |
| **flow B, new creator, fully matchable** | 63.6 s like-for-like | **≈ 36.9 s** deployable today / **8.26 s** long-lived warm worker | **1.7× / 7.7×** | flow spans (§3) |
| **flow C, new brand, fully matchable** (operator steps) | 37.0 s like-for-like | **3.30 s** | **11.2×** | flow spans |

**Results are unchanged.** All 18 checks pass (§7): the four matching checks are exact on both
templates, and the search-index checks pass within the agreed tolerance.

## 2. generate-all, per campaign and per stage

| Measure | Baseline | Final | Speed-up |
|---|---:|---:|---:|
| run wall p50 / p95 / p99 (s) | 368.46 / 370.06 / 370.20 | **49.94** / 52.78 / 53.03 | **7.38×** / 7.01× / 6.98× |
| runs (s) | 366.94, 368.46, 370.23 | 53.09, 49.94, 49.45 | |
| CV of run wall | 0.45 % | 3.89 % | |
| throughput (campaigns/s, pairs/s) | 0.125, 172.5 | 0.921, 1,273.0 | 7.38× |
| per-campaign p50 / p95 / p99 (s) | 7.79 / 9.65 / 10.22 | 1.79 / 2.67 / 2.97 | 4.36× / 3.62× / 3.44× |
| campaigns over 10 s | 6 / 138 (4.3 %) | **0 / 138** | |

**Per campaign is not the same measure on both sides.** In the baseline it is `match.generate`,
one campaign at a time. In the final run it is `m2.task`: one campaign scored in a worker while
the other 2 workers share the 2 cores. A single confirm request scores in the API process, not
the pool. Its serial time is the after_m1c figure, p50 1.29 s and p99 4.93 s (REPORT_T5.md §3.2),
because those flags are the same here. Flow A's 15 confirm requests in this run all stayed under
10 s.

**Stages, from the spans.** In the pool, the `match.*` stages are work summed over the 3 workers.
Their sum (≈ 92 s) is more than the run wall (49.9 s), because the workers overlap. "other" is
the main process's own work: broadcast 5.2–5.9 s, prefetch 2.6–2.8 s, final tops 3.0–4.0 s and
glue, plus the pool's task overhead. It excludes the time the main process waits for the workers.

| Stage | Baseline p50 (s, serial) | Final p50 (s, work summed over workers) | SQL statements, baseline → final |
|---|---:|---:|---|
| match.load_facts | 157.29 | 1.77 | 552 → 0 (facts broadcast once) |
| match.rules | 84.43 | 31.12 | 0 → 0 |
| match.features | 29.02 | 32.82 | 138 → 0 |
| match.score | 84.68 | 10.00 | 0 → 0 |
| match.write | 5.41 | 5.50 | 44 → 44 |
| match.write_creator_tops | 4.66 | 5.26 | 3 → 3 |
| other (main process + pool overhead) | 3.12 | 21.71 | – |
| **run wall (discovery.generate_all)** | **368.46** | **49.94** | 737 → 47 (client spans) |

![stages](../figures/compare_final_stages.png)
![per campaign](../figures/compare_final_per_campaign.png)

**Why the run wall's CV is 3.9 %:** r1 (53.09 s) is 3.2 s slower than r2 and r3. The extra time
is spread over several stages:

| r1 vs r2 (s) | load_facts | features | write_creator_tops |
|---|---:|---:|---:|
| extra time in r1 | +1.5 | +2.9 | +1.6 |

r1 is the first run after the pre-flight burst and the first in a fresh clone. The spans don't say
which of the two caused it.

**Apply.** 380.70 → 58.94 s (6.46×). Rows written: 8,331 on both sides; 37.1 MB; WAL 41.7 →
37.7 MB.

## 3. Search, ingestion and flows

| Workload | Measure | Baseline | Final | Speed-up |
|---|---|---:|---:|---:|
| search rebuild | `search.rebuild` span (s) | 1,227.69 | **1,078.40** | 1.14× |
| | encode / write / other (s) | 1,173.1 / 51.7 / 2.8 | 1,069.8 / 6.1 / 2.5 | 1.10× / 8.4× / – |
| | commits | 1,924 | 11 | |
| | texts/s | 1.640 | 1.798 | |
| | step (s, secondary) | 1,290 | 1,147 | |
| ingestion | ingest work (s) | 216.8 | **158.8** | 1.37× |
| | extract / chunk / embed / write / other (s) | 14.1 / 12.4 / 172.6 / 5.3 / 9.3 | 11.3 / 4.0 / 133.9 / 2.5 / 4.5 | |
| | encode calls, texts per call, batch fill | 200, 4.63, 7.2 % | 60, 15.43, 96.5 % | |
| | commits | 201 | 5 | |
| | step (s, secondary) | 245 | 185 | |
| flow A (campaign) | user waits p50 / p95 (s) | 18.13 / 23.48 | 16.28 / 22.22 | 1.11× |
| | fully matchable p50 / p95 (s) | 6.17 / 7.98 | 5.35 / 6.03 | 1.15× |
| flow B (creator) | like-for-like before → deployable today (s) | 63.63 | **36.94** | 1.7× |
| | → long-lived warm worker, p50 / p95 / p99 (s) | 74.43 / 92.55 / 114.71 (harness) | **8.26** / 30.62 / 41.47 | 7.7× like-for-like |
| | worst case: 300 s tick wait → warm worker polling every 10 s (s) | 363.6 | 336.9 → **18.3** | |
| flow C (brand) | fully matchable p50 / p95 (s) | 37.0 like-for-like (44.16 harness) | **3.30** / 12.87 | 11.2× |

The flows use the like-for-like framing of `compare_after_worker.md`. "Before" drops the 3.6 s of
harness-only start-up per fresh ML process. "Deployable today" is one fresh process per 5-minute
tick: in-request 4.0 + spawn and exit 2.0 + production imports 11.1 + model load 16.1 + work 3.8
s.

## 4. All flags together vs the sum of the parts

Each after-run measured one change on its own. The final run turns all of them on at once.

| Workload | After-step run (each change alone) | Final (all flags) | Final vs after-step | Read |
|---|---:|---:|---:|---|
| generate-all dry p50 | after_m2, p = 3: 50.98 s | 49.94 s | **−2.0 %** | the same; within the final run's CV (3.9 %) |
| generate-all `--apply` | after_m2: 62.63 s | 58.94 s | −5.9 % | the same or better |
| per campaign task in the pool, p = 3 (mean) | after_m2: 1.89 s | 1.80 s | −4.8 % | the same |
| search rebuild (span) | after_p2a: 1,004.4 / 1,030.4 s (mean 1,017.4) | 1,078.4 s | **+6.0 %** | slower; see below |
| search step (secondary) | 1,033 / 1,059 s | 1,147 s | +8.3 % | |
| ingest work | after_ingest: 132.3 / 135.7 s (mean 134.0) | 158.8 s | **+18.5 %** | slower; see below |
| ingest step (secondary) | 188 / 160 s | 185 s | within | |
| flow A fully matchable p50 | after_m1c: 5.37 s | 5.35 s | −0.4 % | the same |
| flow B warm worker p50 | after_worker: 7.35 s | 8.26 s | +12 % | slower; see below |
| flow B deployable today | after_worker: 37.43 s | 36.94 s | −1.3 % | the same |
| flow C p50 | after_worker: 3.17 s | 3.30 s | +4 % | about the same |

**Interactions: none found in generate-all or flow A,** and none is possible in search or
ingestion. The search and ingest steps run alone, one after another, and only their own flags
touch that code. The matching flags and `T5_WORKERS` do not run there.

**Search rebuild: 1,078 s, against after_p2a's 1,004 and 1,030 s.** From the spans and samplers:

| | after_p2a r1 | after_p2a r2 | final |
|---|---:|---:|---:|
| import before the rebuild (s) | 15.1 | 15.3 | **52.1** |
| first 60 s of the step: mean system CPU (%) | 54.7 | 54.2 | **34.6** |
| encode (s) | 996.0 | 1,021.4 | 1,069.8 |
| process CPU during the rebuild (s) | 2,950.8 | 3,021.0 | 3,159.3 |
| CPU-s per encode-s (3 torch threads) | 2.965 | 2.961 | 2.956 |
| steady-state system CPU (%), seconds ≥ 90 % | 77.6, 3.7 % | 77.9, 4.6 % | 76.5, 4.9 % |
| creator / campaign / brand texts/s | 1.63 / 2.18 / 6.58 | 1.59 / 2.14 / 6.14 | 1.51 / 2.11 / 6.08 |

Of the 88–114 s step gap, two parts explain it:
- **The import, +37 s: a cold start.** `p2_rebuild_r1` is the first process of the final run to
  load torch and the encoder. Its import took 52.1 s while the machine sat at 35 % CPU, waiting on
  disk. after_ingest r1 showed the same cold-file-cache pattern (+28 s).
- **The encode, +48–74 s: the spans can't say why.** The same 1,924 documents took 4.6–7.1 % more
  CPU-seconds, at the same 3 threads and the same batches. There was no background burst during
  the step: the system CPU (76.5 %) and the share of seconds at ≥ 90 % match after_p2a. More CPU
  for the same work means each core did less per second, through a lower clock (thermal or turbo)
  or memory pressure. Neither is recorded, so the cause is open.

**Ingestion: 158.8 s of work, against after_ingest's 132.3 and 135.7 s.**

| | after_ingest r1 | after_ingest r2 | final |
|---|---:|---:|---:|
| extract / chunk / embed / write (s) | 9.2 / 3.3 / 107.4 / 2.2 | 9.4 / 3.3 / 113.8 / 2.3 | 11.3 / 4.0 / 133.9 / 2.5 |
| process CPU (s) | 334 | 354 | 417 |
| step CPU mean, steady (%) | 71.2 | 73.4 | 71.7 |
| step − work (start-up and exit, s) | 56 | 24 | 26 |

- **Not a cold cache:** the start-up (26 s) matches the warm after_ingest r2.
- **Not the flags:** only the ingest flags run in this step, as in after_ingest.
- **Not visible contention:** the steady system CPU matches.
- **What the spans show:** every stage is 9–25 % slower, the single-threaded Python extract and
  chunk stages included, and the step uses 18–25 % more process CPU. The machine did less work
  per CPU-second, as in the search step. The run log gives no reason (the pre-flight burst was 28
  minutes earlier). Thermal state after 19 minutes of encoding at 75 % CPU is a possibility the
  data can't confirm. So: **not a cold cache and not the flags; the spans can't tell more.**

**Flow B warm worker: 8.26 s, against after_worker's 7.35 s.** The gap is in B5 and B5b, which
match the new creator against the campaigns:
- **B5 / B5b p50:** 1.55 / 1.52 s, against 1.25 / 1.23 s.
- **`match.score`:** 9.5 CPU-s per 10 calls, against 7.0 (+35 %).

after_worker ran with only `T5_WORKER_WARM=1`; the final run also has the matching flags on. So
this is **a possible interaction (the M1c matching flags in the per-creator path)**, but the same
run also shows a machine slowdown (+18–25 % CPU per unit of work in ingestion). The spans can't
separate the two. A run with `T5_WORKER_WARM=1` alone against all flags, on the same day, would.

## 5. Profiles after vs before, cost, memory

**Profiles** (10 campaigns, `T5_WORKERS=1`, so serial and comparable):

| Profiler | Baseline | Final | Top of the final profile |
|---|---:|---:|---|
| py-spy (10 campaigns, wall) | 91.85 s | 36.76 s | flame graph: `profiles/pyspy/c_pyspy_after.svg` (baseline `profiles/pyspy/baseline_c_pyspy.svg`) |
| pyinstrument (10 campaigns, wall) | 88.56 s | 30.72 s | self time: `score` 9.4 %, `__init__` 8.8 %, `normalise_category` 5.8 %. Baseline: `Pattern.search` **49 %** (the keyword regex, removed by M1c-0). Page: `profiles/pyinstrument/c_pyinstrument_after.html` (ignored by git, kept locally) |
| cProfile (1 campaign, profiled total) | 20.42 s | 16.81 s | `profiles/cprofile/c_cprofile_after.prof`; summary in `data/final_c_cprofile_summary_top30.txt` |

**pg_stat_statements:**

| Workload | Baseline | Final | Top statements, final |
|---|---|---|---|
| generate-all dry r1 | 72 statements, 751 calls, 31,798 ms, 2.60 M rows | 29 statements, 346 calls, **2,044 ms**, 157 k rows | `social_accounts` 1 call 613 ms (baseline: 46 calls 14,621 ms); `creator_representations` 274 ms; `creator_profiles` 207 ms (baseline 46 calls 3,748 ms); `creator_availability` 192 ms (baseline 46 calls 6,208 ms) |
| generate-all `--apply` | 84 statements, 9,546 calls, 35,401 ms | 41 statements, 9,141 calls, **4,838 ms** | the per-campaign facts loads are gone; the write statements remain |

Sources: `data/final_a_dry_r1_pgss.json` and `final_b_apply_pgss.json`, against the
`baseline_*_pgss.json` files.

**Computational cost** (from `final_parameters.json`; core-seconds as defined at the top):

| Unit | Wall (s) | Process CPU (s) | Core-seconds | SQL statements | Peak RSS (MB) |
|---|---|---|---|---|---|
| generate-all dry, per run of 46 | 368.5 → **50.8** | 335.8 → 19.7 (main only) | 480.1 → **131.4** | 739 → 334 | main 564.7 → 602.8; **+ 3 workers ≈ 360–390 each, ≈ 1,715 total** |
| generate-all dry, per campaign | 8.01 → 1.10 | – | 10.44 → **2.86** | 16.1 → 7.3 | |
| generate-all `--apply`, per run | 380.7 → 58.9 | – | 499.5 → 144.5 | 1,204 → 799 | 561.7 → 602.0 (main) |
| search rebuild, per run of 1,924 | 1,290 → 1,147 (step) | – → 3,162 | 3,880 → 3,400 | – | – → 1,183 |
| search, per document | | | 2.02 → 1.77 | | |
| ingestion, per 1,000 PDFs | 1,078.6 → 788.6 | 3,070 → 2,083 | 3,059 → **2,041** | 9,035 → 4,175 | – → 1,186 |
| flow A, per event | 18.85 → 17.37 | 10.26 → 8.66 | 23.11 → 19.24 | 319 → 319 | 348 → 352 (API) |
| flow B, per event | 77.70 → 12.62 | 52.20 → 2.78 | 91.84 → **18.97** | 475 → 214 | warm worker tree ≈ 1,476 |
| flow C, per event | 44.89 → 5.16 | 33.45 → 0.52 | 53.75 → **7.72** | 85 → 71 | |

The pool's memory is the price of p = 3: about 1.7 GB in total against 0.6 GB serial. The warm
worker holds about 1.5 GB. Production (1 vCPU) keeps `T5_WORKERS=1`. Process CPU in the pool
counts the main process only; the workers' CPU is in the core-seconds.

**CV:**
- **generate-all:** 0.45 % → 3.89 % (§2);
- **flows (CV of run means):** creator 6.7 % → 19 % (the first warm request of each run takes
  19.5–39.3 s), brand 0.0 % → 1 %;
- **search and ingestion:** one run each in final mode, so no CV.

## 6. The pre-flight warning (flagged, run accepted)

**What happened:**
- **The numbers:** mean **6.67 %** (> 5 % warning), max **31.4 %**; the 20 % gate passed.
- **Where:** of the 30 one-second samples, the high ones were samples 6 (20.5 %), 22–24 (12.8,
  31.4, 20.3 %) and 28–29 (23.6, 10.5 %). The rest were ≤ 8.8 %.
- **The top 5 processes** were all ≤ 1.2 % when sampled at the end: `python.exe` 1.2 %, `vmmem`
  0.2 %, `com.docker.backend.exe` 0.1 %, `System`, idle.

**Reading:** short bursts that had ended before the run started, the same pattern as after_ingest
(6.45 %, a 3-second burst). The run is accepted.

**How it is flagged:**
- in `final_run_env.json` and `final_preflight.json`;
- in every `final` row of `results.csv` (`bg_cpu=6.67`, `preflight_warning=…`);
- in the cumulative figure's footer.

**What it can explain** is at most r1's +3.2 s in generate-all (§2). It does not explain the
search and ingest gaps: those steps started 7 and 28 minutes after the pre-flight, and their own
samplers show no extra load.

## 7. Checks (all 18 pass)

| Check | Template | Mode | Result |
|---|---|---|---|
| same_scores, same_exclusions, same_opportunities, same_stored | original | exact | **PASS** ×4 (max abs diff 0) |
| same_scores, same_exclusions, same_opportunities, same_stored | e5 | exact (`T5_CHECK_STABLE_IDS=1`) | **PASS** ×4 (max abs diff 0) |
| same_scores, same_exclusions, same_opportunities, same_stored | e5, index rebuilt with `T5_SEARCH_BATCH=1` | tolerance 1e-5, no rank change | **PASS** ×4: max abs diff 1.0e-5 (sb, semantic); same_stored 1,680 rows, 0 beyond tolerance, **0 rank changes** |
| same_vectors | rebuilt index vs reference | cosine ≥ 0.9999 | **PASS**: min cosine 0.99999988, max abs diff 6.7e-8 |
| same_top10 | rebuilt index | top-10 sets | **PASS** |
| same_chunks | ingestion | documents and chunks exact; vectors cosine ≥ 0.9999 | **PASS** |
| same_predictions r1, r2, r3 | flow B worker outputs | discrete exact; floats within the P14 rule | **PASS** ×3 |

## 8. Summary

- **generate-all is 7.38× faster** (368.5 → 49.9 s) with every flag on. This matches the after_m2
  run (7.23×), so combining the flags lost nothing there. No campaign misses the 10 s deadline.
- **Search (1.14×) and ingestion (1.37×) are slower in this run than in their own after-runs**
  (1.21×, 1.62×). For search, a cold import explains about a third of the step gap. The rest, and
  the ingestion gap, is more CPU per unit of identical work, with no visible background load.
  The spans can't tell whether that was the clock, thermal state or memory, and the flags can't
  interact in those steps.
- **Flows:**
  - **B:** 1.7× deployable today; 7.7× with a long-lived warm worker, +0.9 s against after_worker,
    a possible interaction with the matching flags left open (§4).
  - **C:** 11.2×.
  - **A:** 1.15×.
- **Every check passes:** 18 of 18.
