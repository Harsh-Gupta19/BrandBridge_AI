# After P14 (warm worker) vs the baseline: flows B and C

Hardware: **Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB
RAM, Windows 10, plugged in, High performance.** Core-seconds = step wall × mean system CPU %
(the step sampler, whole machine) × 4 logical threads.

| | Baseline (`t5-baseline`, 78c7477) | After P14 (`t5-after-worker`) |
|---|---|---|
| Code | flags off: every ML step a fresh worker-venv process | HEAD **fe6548d**, `T5_WORKER_WARM=1`: one warm worker per flow run; B6 and B7 inside the B4 tick |
| Run | steps `e_creator_r1..3`, `e_brand_r1..3`, 2026-11-28 | steps `e_creator_r1..3`, `e_brand_r1..3`, `e_same_predictions`, `check_*` (4), 2026-11-30 17:39–17:49Z, `AFTER_WORKER COMPLETE` |
| Pre-flight | mean 1.66 %, max 4.2 % | mean **3.05 %**, max 8.6 %, no warning |
| Workload | 3 runs × 5 events per flow, e5 template, search and ingest flags off | same |

Numbers: `data/compare_baseline_vs_after_worker_flows.json`
(`hpc/t5/baseline/make_compare.py --flows`). **Fully matchable** is the per-event sum of step
walls from the first step to B5b (flow B) or C4 (flow C), from the spans; step time per run is a
secondary column.

## 1. Headline: flow B, new creator fully matchable

Derived from this run's spans; no new runs.

| Row | Setting | wait 0 s | vs (a) | wait 150 s | wait 300 s (worst case) | worst case vs (a) |
|---|---|---:|---:|---:|---:|---:|
| **(a) like-for-like before** | idle baseline p50 74.4 s minus the 10.8 s of harness-only start-up (P14_worker.md §0); B6 and B7 counted as operator runs right after the tick | **63.6** | – | 213.6 | **363.6** | – |
| **(b) deployable today** | the 5-minute Container Apps Job, with **one** fresh process per tick doing the tick plus the creator's search vector and clusters | **≈ 37.4** | **1.7×** | ≈ 187.4 | **≈ 337.4** | 1.08× |
| **(c1) needs a deployment change** | a long-lived warm worker polling every 10 s | **≈ 7.4** | **8.7×** | – | **≈ 17.4** | 20.9× |
| **(c2) needs a deployment change** | W3, an event trigger on creator save | ≈ 7.4 + event latency | ≈ 8.7× | – | ≈ 7.4 | ≈ 49× |

Use these rows, not the harness figure "74.4 → 7.4 s (10.1×)". The harness's 74.4 s includes
10.8 s of start-up that production never pays.
- **Wait 0:** 63.6 s → ≈ 37.4 s (deployable today) → ≈ 7.4 s (needs a deployment change).
- **Worst case:** 363.6 s → ≈ 337.4 s → ≈ 17.4 s (polling every 10 s).
- **Rounding:** 8.7× is 63.63 / 7.35; with the inputs rounded first (63.6 / 7.4) it reads 8.6×.

![pipelines](../figures/t5_pipelines.png)

The chart's footnote: smoke = busy machine; all values idle unless marked; flows: p50 of 3 runs ×
5 events.

How row (b) is built:
- **in-request steps, 4.0 s:** baseline p50 minus the B4, B6 and B7 step p50s;
- **spawn + exit, 2.0 s;**
- **production imports, 11.1 s:** the baseline's 14.7 s × 15.0 / 19.8, the production-shaped
  import ratio (P14 §0);
- **model and runtime load, 16.8 s:** the warm worker's first request minus its later requests,
  median of r2 and r3;
- **work, 3.6 s:** the warm B4 tick with search vector and clusters, p50.

Rows (c) are the steady state. The first event after a worker starts also pays the model load
(19–39 s, section 3). **W1 adds behaviour that production lacks:** automatic search-vector and
cluster refresh for new creators, which is operator-only today. The flag is off by default, for
the team to decide.

## 2. Measured vs smoke vs estimated

| Flow | Before, like-for-like p50 (s) | After p50 (s) | Measured | Harness only, not for slides | Smoke (P14, harness) |
|---|---:|---:|---:|---|---|
| **B, new creator**, deployable today (fresh process per 5-minute tick) | 63.6 | ≈ 37.4 | **1.7×** | – | – |
| **B, new creator**, needs a deployment change (long-lived warm worker) | 63.6 | 7.35 | **8.7×** | 74.4 → 7.35 s (10.1×) | 98.3 → 11.7 s (8.4×) |
| **C, new brand**, when the operator uses the warm worker | 37.0 | 3.17 | **11.7×** | 44.2 → 3.17 s (13.9×) | 50.6 → 3.7 s (13.7×) |

**Flow C, the same framing.** The before value removes the harness-only start-up of its two ML
processes: 2 × 3.6 s = 7.2 s, giving 44.16 → 37.0 s. Flow C's ML steps (C3b embed_pending, C4
search rebuild) are **operator-only in production**: nothing calls them. So the warm gain applies
only when the operator runs them through the warm worker. No "deployable today" row applies: the
same operator commands, each a fresh process, are the before.

| Flow B, fully matchable (s) | p50 | p95 | p99 | mean | CV of run means |
|---|---:|---:|---:|---:|---:|
| baseline (15 events) | 74.43 | 92.55 | 114.71 | 77.70 | 6.7 % |
| after (15 events) | **7.35** | 30.84 | 40.80 | 11.86 | 17.5 % |

| Flow C, fully matchable (s) | p50 | p95 | p99 | mean | CV of run means |
|---|---:|---:|---:|---:|---:|
| baseline (15 events) | 44.16 | 47.27 | 47.30 | 44.89 | 0.2 % |
| after (15 events) | **3.17** | 12.14 | 12.18 | 4.96 | 1.9 % |

The after p95 / p99 and the higher CV come from **the first event of each run**, which pays the
warm worker's first model load. Every later event is warm.

## 3. Per step, start-up vs work, and the warm worker

| Step (p50 over 15 events, s) | step | spawn + exit | imports | work |
|---|---:|---:|---:|---:|
| baseline B4 tick | 30.42 | 1.96 | 14.70 | 13.75 |
| baseline B6 search vector | 20.86 | 2.23 | 14.73 | 3.90 |
| baseline B7 clusters | 19.15 | 1.95 | 14.70 | 2.50 |
| **after B4** (tick + search vector + clusters) | **3.56** | 0 | 0 | 3.56 |
| baseline C3b embed_pending | 21.53 | 2.42 | 14.68 | 4.43 |
| baseline C4 search rebuild | 22.09 | 2.20 | 14.74 | 5.15 |
| **after C3b / C4** | **0.14 / 2.36** | 0 | 0 | 0.14 / 2.36 |

![flows](../figures/compare_after_worker_flows.png)

B7 is the quick `too_few_posts` path (Output01/02/03 are `candidate` in the template), so the
cluster timing is not representative (P14_worker.md §0).

| Warm worker, per run | creator r1 | creator r2 | creator r3 | brand r1 / r2 / r3 |
|---|---:|---:|---:|---:|
| start: spawn + import (s) | 15.36 | 15.21 | 15.32 | 15.55 / 15.32 / 15.38 |
| first request: model and runtime load + work (s) | **38.98** | 19.39 | 21.19 | 7.20 / 7.26 / 7.33 |
| later requests, p50 (s) | 3.37 | 3.49 | 3.57 | 2.14 / 2.11 / 2.22 |
| **peak RSS, process + Output02/03 children (MB)** | **1,495** | 1,491 | 1,491 | 1,409 / 1,408 / 1,408 |
| peak RSS, process only (MB) | 1,236 | 1,233 | 1,233 | 1,406 / 1,405 / 1,405 |
| step (s) | 107 | 84 | 86 | 58 / 57 / 55 |
| core-seconds | 152 | 132 | 134 | 84 / 83 / 84 |

**r1 vs r2 / r3, the cold start.**
- **The import start is the same** (15.2–15.4 s).
- **The first request differs:** 39.0 s in r1 against 19.4 / 21.2 s. r1 is the session's first
  process to load the Output01 model, start the Output02/03 interpreters and read the encoders'
  weights. The OS file cache was cold for those files: the previous idle run (after_ingest) had
  used only the E5 encoder.
- That adds about 18–20 s to r1's run (90.7 s against 70.3 / 72.4 s).
- **Flow C** loads only the E5 encoder, so its first request is the same in all three runs
  (≈ 7.2 s).

**Memory.** The worker's Container Apps Job is allocated **2 GiB** (2,048 MiB; RUNBOOK.md lines
147 and 193). The warm worker's peak is **1,495 MB (73 %)**.
- **The 5-minute Job (row b)** releases the memory after each run.
- **A long-lived worker (rows c)** holds it all the time: an always-on replica, billed
  continuously.

## 4. Cost and pre-flight

| Core-seconds per event (step wall × CPU % × 4 / 5 events, incl. the runner's clone and imports) | Baseline | After |
|---|---:|---:|
| flow B | 95.6 | **27.8** (−71 %) |
| flow C | 57.1 | **16.7** (−71 %) |

Pre-flight: mean 3.05 %, max 8.6 %, no warning.

| Top 5 CPU processes at pre-flight | % |
|---|---:|
| MsMpEng.exe | 3.9 |
| svchost.exe | 3.2 |
| WmiPrvSE.exe | 1.8 |
| sppsvc.exe | 1.8 |
| python.exe | 1.4 |

## 5. Checks

| Check | Result |
|---|---|
| same_predictions r1, r2, r3 (each vs the 5-event baseline reference; discrete exact, search vector bit-identical, floats ≤ 1.11e-6) | **PASS ×3**: 310 rows each; float max abs diff 4.9e-7 / 5.7e-7 / 5.4e-7; search vectors 5 / 5 bit-identical |
| same_scores (exact) | **PASS** (8,292 rows) |
| same_exclusions (exact) | **PASS** (53,976 rows) |
| same_opportunities (exact) | **PASS** (230 rows) |
| same_stored (exact) | **PASS** (1,680 rows) |

## 6. Results rows

`after_worker_e_{creator,brand}_*` (fully matchable p50 / p95 / p99, core-seconds per event), per
run (p50, core-seconds, warm start, first request, peak RSS), and `after_worker_headline_*` (rows
a, b, c and the parts of b). Flags: idle, pre-flight 3.05 / 8.6 %, env `T5_WORKER_WARM=1`.
