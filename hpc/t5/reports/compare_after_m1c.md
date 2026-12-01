# After M1c vs the baseline and vs after M1

Hardware: **Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB
RAM, Windows 10, plugged in, High performance.** Core-seconds use the 4 logical threads.

| | Baseline (`t5-baseline`, 78c7477) | After M1 (`t5-after-m1`) | After M1c (`t5-after-m1c`) |
|---|---|---|---|
| Code | base 9ec2b6d + T5 tooling, flags off | HEAD 47df7fc, `T5_BRIEF_ONCE=1 T5_FACTS_ONCE=1` | HEAD **57e975f**, all M1c flags: `T5_BRIEF_ONCE T5_FACTS_ONCE T5_KEYWORD_ONCE T5_EVIDENCE_LAZY T5_INPUTS_ONCE T5_RULES_VEC` = 1 |
| Profile | idle, CPU gate ≤ 20%; pre-flight mean 1.66%, max 4.2% | idle; pre-flight mean 7.27%, max 21.2% | idle; pre-flight mean **2.7%**, max 8.9% |
| Run | all steps, 2026-11-28 16:20–17:55Z | `--steps a,b,e_campaign,checks`, 2026-11-28 20:12–20:31Z | `--steps a,b,e_campaign,checks`, 2026-11-29 05:37–05:50Z, `AFTER_M1C COMPLETE` |
| Workload | 46 pinned campaigns × 1,382 creators (63,572 pairs), frozen as_of 2026-11-28, manifest `49291dad…` | same | same |

Sources:
- the numbers: `data/compare_baseline_vs_after_m1c.{json,md}` and
  `data/compare_after_m1_vs_after_m1c.{json,md}`, built by `hpc/t5/baseline/make_compare.py`
  from the `*_summary.json` and `*_parameters.json` files of each tag;
- the cumulative chart: `hpc/t5/baseline/make_cumulative.py`.

Every run wall below is the `discovery.generate_all` span. The process wall is 0.3–0.6 s more,
because it includes process start and exit.

```mermaid
flowchart LR
  B["baseline<br/>368.46 s"] -- "M1a brief once<br/>M1b facts once<br/>2.21×" --> M1["after_m1<br/>166.59 s"]
  M1 -- "M1c-0 keyword table, M1c-1 lazy evidence,<br/>M1c-2 rule arrays, inputs once<br/>2.34×" --> M1C["after_m1c<br/>71.18 s"]
  M1C -- "M2 parallel campaigns, p = 3<br/>1.40×" --> M2["after_m2 (p = 3)<br/>50.98 s"]
```

## 1. Speed-up per workload

| Workload | Baseline | After M1 | After M1c | M1c vs after_m1 | M1c vs baseline |
|---|---:|---:|---:|---:|---:|
| **generate-all dry run, 46 campaigns** (run wall p50, s) | 368.46 | 166.59 | **71.18** | **2.34×** | **5.18×** |
| generate-all with writes (`--apply`, one run, s) | 380.70 | 170.33 | 82.10 | 2.07× | 4.64× |
| flow A, user waits per new campaign (p50, s) | 18.13 | 17.09 | 16.11 | 1.06× | 1.13× |
| flow A, user waits (p95, s) | 23.48 | 23.29 | 21.63 | 1.08× | 1.09× |
| flow A, fully matchable (p50 / p95, s) | 6.17 / 7.98 | 5.66 / 5.99 | 5.37 / 5.90 | 1.05× / 1.02× | 1.15× / 1.35× |
| throughput (pairs/s, dry run) | 172.5 | 381.6 | **893.1** | 2.34× | 5.18× |

The flows gain little. A new campaign's wait is mostly the 3 LLM calls (fixed 1.85 s each with
the fake LLM) and one campaign's scoring. M1c speeds up the scoring part.

## 2. Measured vs projected (M1c)

The projection in `M1c_vectorise.md` used the after_m1 stages with bench and smoke factors
(`data/m1c_amdahl.json`). It gave **93.98 s (1.77×), conservative, to 81.30 s (2.05×),
optimistic**. The run measured **71.18 s (2.34×)**, better than the optimistic case:

| Stage | after_m1 (s) | Projected, conservative (s) | Projected, optimistic (s) | Measured after_m1c (s) |
|---|---:|---:|---:|---:|
| match.rules | 87.27 | 17.46 | 17.46 | **17.85** |
| match.features | 29.09 | 29.09 | 22.09 | **19.45** |
| score + write + other | 39.21 | 36.40 | 30.73 | **23.68** |
| load_facts + write_creator_tops | 11.02 | 11.02 | 11.02 | 10.25 |
| **total** | **166.59** | **93.98** | **81.30** | **71.18** |

The projection counted after_m1's "other" as 3.74 s, against 2.40 s in the comparison (section
3), so its score + write + other is 39.21 s instead of 37.87 s. The measured stages add up to
71.23 s, against the run's 71.18 s; the 0.05 s difference is rounding of "other".

Stage by stage:
- **Rules** landed on the bench factor: 5.00× projected, 4.89× measured.
- **Features** beat the smoke factor (1.50× against 1.32×). The keyword table and the shared
  inputs also cut its SQL: 138 → 48 statements and 4,443 → 364 ms.
- **The lazy full results** moved less work than the projection assumed.

## 3. Per stage (dry run, p50 over 3 repeats)

| Stage | Baseline (s) | After M1 (s) | After M1c (s) | M1c vs after_m1 | M1c vs baseline | SQL statements (base → M1 → M1c) |
|---|---:|---:|---:|---:|---:|---|
| match.load_facts | 157.29 | 6.05 | 5.99 | 1.01× | 26.25× | 552 → 237 → 237 |
| match.rules | 84.43 | 87.27 | **17.85** | **4.89×** | 4.73× | 0 → 0 → 0 |
| match.features | 29.02 | 29.09 | **19.45** | **1.50×** | 1.49× | 138 → 138 → 48 |
| match.score | 84.68 | 30.30 | **6.41** | **4.73×** | 13.21× | 0 → 0 → 0 |
| match.write | 5.41 | 5.17 | 9.26 | 0.56× | 0.58× | 44 → 44 → 44 |
| match.write_creator_tops | 4.66 | 4.97 | 4.26 | 1.17× | 1.10× | 3 → 3 → 3 |
| other (generate_all self + glue) | 3.12 | 2.40 | 8.01 | 0.30× | 0.39× | – |
| **total** | **368.46** | **166.59** | **71.18** | **2.34×** | **5.18×** | **737 → 422 → 332** |

![stages, after_m1 vs after_m1c](../figures/compare_after_m1_vs_after_m1c_stages.png)

![stages, baseline vs after_m1c](../figures/compare_after_m1c_stages.png)

**Write and "other" grow on purpose.** With `T5_EVIDENCE_LAZY`, score no longer builds components
and evidence for every pair. The full result is built only where it is needed:
- in `match.write`, for the stored top-200 picks: +4.1 s;
- in `match.offer_tops`, for the creator-top entries. That span is a child of `match.generate`
  but is not one of the listed stages, so it falls into "other". It took **7.11 s** (median of
  the 3 after_m1c span files). Without it, "other" is 0.90 s.

Score + write + other went from 37.87 s (after_m1) to 23.68 s, so the move is a net gain of
14.2 s. After M1c the largest stages are **features (27%) and rules (25%)**: the scoring work is
now spread evenly, which is what makes parallel campaigns (M2) the next step.

## 4. Latency per campaign and deadline misses (`match.generate`, 138 samples)

| Percentile | Baseline (s) | After M1 (s) | After M1c (s) | M1c vs baseline |
|---|---:|---:|---:|---:|
| p50 | 7.79 | 3.43 | **1.29** | 6.05× |
| p95 | 9.65 | 4.89 | **2.12** | 4.55× |
| p99 | 10.22 | 6.38 | 4.93 | 2.07× |
| campaigns over 10 s | 6 / 138 (4.3%) | 0 / 138 | **0 / 138** | |

![per campaign, after_m1 vs after_m1c](../figures/compare_after_m1_vs_after_m1c_per_campaign.png)

![per campaign, baseline vs after_m1c](../figures/compare_after_m1c_per_campaign.png)

The p99 (4.93 s) is the first campaign of each run. It builds the run caches (facts cache,
inputs, keyword table) that every later campaign reuses.

## 5. Computational cost

| Unit | Baseline | After M1 | After M1c |
|---|---:|---:|---:|
| generate-all dry run: core-seconds (4 logical threads) | 480.10 | 207.54 | **81.43** |
| generate-all dry run: process CPU (s) | 335.80 | 160.05 | 68.61 |
| core-seconds per campaign | 10.44 | 4.51 | **1.77** |
| SQL statements per campaign (client spans) | 16.1 | 9.2 | 7.3 |
| SQL ms per campaign (client spans) | 842 | 170 | 76 |
| peak RSS, generate-all dry (MB) | 564.7 | 468.6 | 441.6 |
| `--apply`: rows / MB / WAL MB written | 8,331 / 37.14 / 41.69 | 8,331 / 37.13 / 37.82 | 8,331 / 37.14 / 37.87 |

The same 8,331 rows are written by every version. The four checks confirm that the outputs are
unchanged.

## 6. Checks

| Check | Baseline | After M1 | After M1c |
|---|---|---|---|
| same_scores | PASS | PASS | PASS |
| same_exclusions | PASS | PASS | PASS |
| same_opportunities | PASS | PASS | PASS |
| same_stored | PASS | PASS | PASS |

The bit identity of M1c with all flags against flags off (63,572 pairs, sha `334067fa…`) is in
`M1c_vectorise.md`.

## 7. Cumulative: baseline → M1 → M1c → M2 (p = 3) against the projections

| Step | Measured wall p50 (s) | Step speed-up | Cumulative vs baseline | Projected wall (s) | Projected cumulative | Projection basis |
|---|---:|---:|---:|---:|---:|---|
| baseline | **368.46** | – | **1.00×** | – | – | – |
| M1 (M1a + M1b) | **166.59** | 2.21× | **2.21×** | 173.80 | 2.12× | Amdahl from baseline stages (`M1_brief_facts.md` §5) |
| M1c (all M1c flags) | **71.18** | 2.34× | **5.18×** | 81.30–93.98 | 3.92–4.53× | bench + smoke factors on after_m1 stages (`M1c_vectorise.md`) |
| M2, p = 3 | **50.98** | 1.40× | **7.23×** | 44.49 | 8.28× | target S(2) ≥ 1.6 on the measured after_m1c wall |

![cumulative](../figures/t5_cumulative.png)

**M1 and M1c beat their projections. M2 falls short of its target:**
- **M1:** 2.21× measured against 2.12× projected.
- **M1c:** 2.34× measured against 1.77–2.05× projected.
- **M2:** 1.40× over after_m1c (1.46× against its own same-session p = 1) against the 1.6 target.
  Its serial part of about 20 s caps S(2) at 1.57 on this laptop (`M2_parallel.md` §3.3).

**Overall: 368.46 → 50.98 s, 7.23×, with identical outputs.**

Notes:
- The M2 point is the p = 3 median of the idle `after_m2` run (HEAD 945f3f2,
  `data/after_m2_serial.json`). p = 3 is the laptop setting for all later after-runs and the
  final run. Production stays at p = 1.
- The M2 step speed-up (1.40×) compares two idle sessions. The after_m2 run also sampled every
  process every 0.2 s, and its p = 1 took 74.45 s against after_m1c's 71.18 s.

## 8. Results rows

`results.csv` gets 10 new rows:
- **6 rows `after_m1c_generate_match.*`:** the stage p50 and p95 over 3 repeats, git `57e975f`,
  flagged like the after_m1 rows (idle, pre-flight 2.7% / 8.9%, all M1c flags);
- **4 rows `t5_cumulative_<tag>_wall`:** the cumulative chart's measured points, with their run
  ids.

## 9. Files

| File | What |
|---|---|
| `hpc/t5/baseline/make_compare.py` | baseline vs an after-run. Figures are named `compare_<after>_*` against the baseline, and `compare_<base>_vs_<after>_*` against another base (new) |
| `hpc/t5/baseline/make_cumulative.py` | the cumulative table, chart and rows |
| `data/after_m1c_summary.json`, `data/after_m1c_parameters.json` | the after_m1c summary (`make_baseline.py`, `make_parameters.py --tag after_m1c`) |
| `data/compare_baseline_vs_after_m1c.*`, `data/compare_after_m1_vs_after_m1c.*`, `data/t5_cumulative.json` | the comparisons |
| `figures/compare_after_m1c_*.png`, `figures/compare_after_m1_vs_after_m1c_*.png`, `figures/after_m1c_*.png`, `figures/t5_cumulative.png` | figures |
