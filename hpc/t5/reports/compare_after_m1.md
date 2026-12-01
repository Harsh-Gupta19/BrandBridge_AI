# After M1 (M1a + M1b) vs the idle baseline

Hardware: **Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB
RAM, Windows 10, plugged in, High performance.** Core-seconds use the 4 logical threads.

| | Baseline (`t5-baseline`, 78c7477) | After M1 (`after_m1`) |
|---|---|---|
| Code | base 9ec2b6d + T5 tooling, flags off | HEAD **47df7fc** (M1a 73494f5, M1b bdcee77), `T5_BRIEF_ONCE=1 T5_FACTS_ONCE=1` |
| Profile | idle, CPU gate <= 20%; pre-flight mean 1.66%, max 4.2% | idle, CPU gate <= 20%; pre-flight mean **7.27%**, max 21.2% |
| Run | all steps, 2026-11-28 16:20–17:55Z | `--steps a,b,e_campaign,checks`, 2026-11-28 20:12–20:31Z, `AFTER_M1 COMPLETE` |
| Workload | 46 pinned campaigns × 1,382 creators, frozen as_of 2026-11-28, data manifest `49291dad…` | same |

Numbers come from `data/compare_baseline_vs_after_m1.{json,md}` (built by
`hpc/t5/baseline/make_compare.py` from `baseline_*` and `after_m1_*` summaries and parameters).

## 1. Speed-up per workload

| Workload | Baseline | After M1 | Speed-up |
|---|---|---|---|
| **generate-all dry run, 46 campaigns** (run wall p50) | 368.46 s | **166.59 s** | **2.21×** |
| generate-all with writes (`--apply`, one run) | 380.70 s | 170.33 s | **2.24×** |
| flow A, user waits per new campaign (p50) | 18.13 s | 17.09 s | **1.06×** |
| flow A, fully matchable (p50 / p95) | 6.17 / 7.98 s | 5.66 / 5.99 s | 1.09× / 1.33× |
| flows B, C, search rebuild, ingestion | – | not run (M1 does not touch them) | – |

**Measured vs estimated:** the Amdahl estimate in `M1_brief_facts.md` was **2.12×** (ceiling 2.21×
if load_facts and the brief re-reads were free). The run measured **2.21×**: load_facts came in a
little under its projection (6.05 vs 6.95 s) and match.score well under it (30.30 vs 40.21 s; the
profile share of 52.5% was conservative, the smoke had shown ~60%).

## 2. Per stage (dry run, p50 over 3 repeats)

| Stage | Baseline (s) | After (s) | Speed-up | SQL statements | SQL ms (client) |
|---|---|---|---|---|---|
| match.load_facts | 157.29 | **6.05** | **25.98×** | 552 → 237 | 32,898 → 1,718 |
| match.rules | 84.43 | 87.27 | 0.97× | 0 → 0 | 0 → 0 |
| match.features | 29.02 | 29.09 | 1.00× | 138 → 138 | 4,309 → 4,443 |
| match.score | 84.68 | **30.30** | **2.79×** | 0 → 0 | 0 → 0 |
| match.write | 5.41 | 5.17 | 1.05× | 44 → 44 | 721 → 725 |
| match.write_creator_tops | 4.66 | 4.97 | 0.94× | 3 → 3 | 692 → 721 |
| other (generate_all self + glue) | 3.12 | 2.40 | 1.30× | – | – |
| **total** | **368.46** | **166.59** | **2.21×** | **737 → 422** | **38,619 → 7,607** |

Stages M1 does not touch (rules, features, writes) stay within ±6% (the after-run's background
CPU was higher: 7.3% vs 1.7% at pre-flight). After M1, **rules is the largest stage (52% of the
run)**: the next targets are M1c (vectorise rules and features) and M2 (parallel campaigns).

![stages side by side](../figures/compare_after_m1_stages.png)

**match.score split** (median of 3 runs, s): excluded pairs **37.98 → 3.36**, features
**29.78 → 7.28**, rules 10.65 → 12.30, weighted sum 6.18 → 7.13. The per-pair brief parsing had
been timed inside "excluded" and "features" (BASELINE.md §4); with M1a it is gone, and every
rule outcome is unchanged (same_exclusions PASS).

## 3. Latency distribution and deadline misses (per campaign, `match.generate`, 138 samples)

| Percentile | Baseline (s) | After (s) | Speed-up |
|---|---|---|---|
| p50 | 7.79 | **3.43** | 2.27× |
| p95 | 9.65 | 4.89 | 1.98× |
| p99 | 10.22 | 6.38 | 1.60× |
| max | 10.33 | 7.54 | |
| over 10 s | **6 / 138 (4.3%)** | **0 / 138 (0.0%)** | |

The slowest campaign of every after-run repeat is its **first** one (6.44, 7.54, 6.27 s): it
builds the creator-facts cache (~4.5 s); the other 45 campaigns run at 2.2–5.3 s. That is why
p99 improves less than p50.

The 10 s line is the **confirm request's** deadline. In generate-all the cache applies; the
confirm request itself is flow A's A3 (section 5): 15 / 15 generated in the request both times,
A3 p95 7.77 → 5.77 s.

![per-campaign distribution](../figures/compare_after_m1_per_campaign.png)

## 4. Cost per unit, SQL, memory, variance

| Unit | Wall (s) | Process CPU\* (s) | Core-s | SQL statements | SQL (ms) | Peak RSS (MB) |
|---|---|---|---|---|---|---|
| generate-all dry, per run (46) | 368.5 → **166.7** | 335.8 → 160.0 | 480.1 → **207.5** | 739 → 424 | 38,718 → 7,820 | 564.7 → **468.6** |
| generate-all dry, **per campaign** | 8.01 → **3.62** | 7.30 → 3.48 | 10.44 → **4.51** | 16.1 → **9.2** | 842 → **170** | 564.7 → 468.6 |
| generate-all with writes, per run (46) | 380.7 → 170.3 | 343.2 → 160.3 | 499.5 → 204.4 | 1,204 → 889 | 44,640 → 14,003 | 561.7 → 469.3 |
| generate-all with writes, per campaign | 8.28 → 3.70 | 7.46 → 3.48 | 10.86 → 4.44 | 26.2 → 19.3 | 970 → 304 | 561.7 → 469.3 |
| flow A, per new-campaign event | 18.85 → 17.93 | 10.26 → 9.09 | 23.11 → 19.37 | 319 → 319 | 3,069 → 3,008 | 347.6 → 344.9 |
| flow A, per 100 events | 1,885 → 1,793 | 1,026 → 909 | 2,311 → 1,937 | 31,900 → 31,900 | 306,944 → 300,798 | 347.6 → 344.9 |

\* `time.process_time()`, low precision on Windows (~15.6 ms ticks). Core-seconds = wall × mean
system CPU % of the step × 4 logical threads; core-hours per generate-all run 0.133 → **0.058**.

| Measure | Baseline | After |
|---|---|---|
| Rows / MB written / WAL MB (with writes) | 8,331 / 37.14 / 41.69 | 8,331 / 37.13 / 37.82 (same rows) |
| SQL per campaign, pg_stat_statements calls / execution ms | 16.3 / 693 | 9.5 / 105 |
| CPU split, dry run: total core-s / Python process / Postgres + other (derived) | 480 / 336 / 144 | 208 / 160 / 47 |
| LLM calls per flow A event | 3.0 | 3.0 |
| Encoder batch fill | not in this run's workloads (search, ingestion) | – |
| **CV of run wall across the 3 repeats** | **0.45%** (368.5 / 366.9 / 370.2 s) | **2.09%** (166.6 / 170.2 / 163.2 s) |

The CV is higher after M1 because the runs are shorter and the background was busier (7.3% vs
1.7% at pre-flight); a 3–7 s spread on 167 s is still small. Peak RSS fell by **96 MB**: the
cache's frozen tuples replace 46 rounds of ORM rows.

## 5. Why flow A gains only ~1.06×

| Step (p50, s) | Baseline | After | Speed-up | What M1 does there |
|---|---|---|---|---|
| A1 create | 0.13 | 0.12 | 1.01× | nothing (no scoring) |
| A2 save | 0.10 | 0.10 | 1.01× | nothing |
| **A3 confirm (generate in the request)** | 5.94 | **5.34** | **1.11×** | M1a only: the brief's intents read once in `score_campaign`. **M1b cannot apply**: the confirm request scores one campaign with its own request-scoped service, so there is no second campaign to reuse facts for, and no cross-request cache by design. load_facts (~3.4 s) and rules (~1.8 s) stay as they were |
| A5 first view (recommendations + exclusions) | 5.24 | 4.86 | 1.08× | M1a in the exclusions call's `score_campaign` (its re-scoring, E8, is still there) |
| A6 explain, production (3 calls) | 0.47 | 0.48 | 0.99× | nothing (templates) |
| A6 explain, LLM path (3 calls) | 6.11 | 6.15 | 0.99× | nothing: fake LLM 1.85 s per call plus the client start-up on the first call (A8) |
| **user waits per event** | **18.13** | **17.09** | **1.06×** | |

Amdahl for the flow: the part M1 can reach is the brief parsing inside A3 and A5's scoring,
~1 s of the ~18 s the user waits (~6%), so ~1.06× is the expected ceiling for M1 here. The flow's
remaining time sits in the single-campaign load_facts and rules (A3), the exclusions re-scoring
(A5, **E8**) and the LLM path (A6, **A8**). A per-request speed-up needs those items, not M1b.

![flow A by step](../figures/compare_after_m1_flow_a.png)

## 6. Checks (after-run, both flags on, against the baseline references)

| Check | Baseline | After M1 |
|---|---|---|
| same_scores | PASS | **PASS** |
| same_exclusions | PASS | **PASS** |
| same_opportunities | PASS | **PASS** |
| same_stored | PASS | **PASS** |

## 7. Results rows and files

- `results.csv`: 12 rows `after_m1_*` (8 stages including total, per campaign, with writes, flow A
  in-request, flow A fully matchable), flags `after_m1;profile=idle;cpu_gate<=20.0%;
  preflight_cpu_mean=7.27%;…;env=T5_BRIEF_ONCE=1+T5_FACTS_ONCE=1` plus each step's CPU mean/max.
- Data: `data/after_m1_*` (run log, steps.tsv, step JSON/.out, pg_stat_statements, summary,
  parameters), `data/compare_baseline_vs_after_m1.{json,md}`.
- Figures: `figures/compare_after_m1_stages.png`, `compare_after_m1_per_campaign.png`,
  `compare_after_m1_flow_a.png` (`hpc/t5/m1/make_flow_a_compare.py`), `after_m1_*.png`.
- Tooling fix in this step: `make_parameters.py` placed the cost-figure bars before filtering the
  units of a partial run (crashed on `after_m1`); the baseline output is unchanged.
