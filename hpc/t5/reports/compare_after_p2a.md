# After P2a + P2b (batched search rebuild) vs the baseline

Hardware: **Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB
RAM, Windows 10, plugged in, High performance.** Core-seconds = step wall × mean system CPU %
(the step sampler, whole machine) × 4 logical threads.

| | Baseline (`t5-baseline`, 78c7477) | After P2a + P2b (`t5-after-p2a`) |
|---|---|---|
| Code | flags off; one encoder call and one commit per document | HEAD **fe6548d**, `T5_SEARCH_BATCH=1 T5_SEARCH_BULKWRITE=1` (batch 16, groups of 200, 3 torch threads = the app default) |
| Run | step `d_search`, 2026-11-28 16:49–17:11Z | step `p2`, 2026-11-30 17:50–18:28Z, `AFTER_P2A COMPLETE` |
| Pre-flight | mean 1.66 %, max 4.2 % | mean **1.71 %**, max 4.2 %: a clean idle run |
| Workload | 1,924 documents, full rebuild on a fresh clone of `bb_t5_throwaway`, E5 fd1525a9 | same, two rebuilds |

Numbers: `data/compare_baseline_vs_after_p2a_search.{json,md}`
(`hpc/t5/baseline/make_compare.py --search`). **Rebuild** is the `search.rebuild` span; step
time is shown as a secondary column.

## 1. Measured vs smoke vs estimated

| | Rebuild (s) | Speed-up vs baseline |
|---|---:|---:|
| Amdahl estimate (P2_search.md §9: encode 1.11×, write 8.5×) | – | 1.16× |
| smoke, one rebuild with both flags (busy laptop) | 1,068.4 | 1.15× |
| **measured, idle, mean of r1 and r2** | **1,017.4** | **1.21×** (r1 1.22×, r2 1.19×) |

The idle run beats the smoke. The smoke ran with 25–39 % background; this run had 1.7 %.

## 2. Per stage, throughput and cost

| Measure | Baseline | after_p2a r1 | after_p2a r2 |
|---|---:|---:|---:|
| **rebuild (s)** | **1,227.7** | **1,004.4** | **1,030.4** |
| encode (s) | 1,173.1 | 996.0 | 1,021.4 |
| write = save + commit (s) | 51.7 | 6.2 | 6.6 |
| other (s) | 2.8 | 2.3 | 2.4 |
| texts/s (all) | 1.640 | 1.932 | 1.884 |
| texts/s: creator / brand / campaign | 1.39 / 6.20 / 1.71 | 1.63 / 6.58 / 2.18 | 1.59 / 6.14 / 2.14 |
| encode calls | 1,924 | 268 | 268 |
| batch fill / padding waste (%) | – | 98.9 / 2.1 | 98.9 / 2.1 |
| commits | 1,924 | 11 | 11 |
| SQL ms in the rebuild | 27,017 | 5,754 | 6,260 |
| step (s) | 1,290 | 1,033 | 1,059 |
| step CPU mean (%) | 75.2 | 76.1 | 76.4 |
| **core-seconds** | 3,880 | 3,144 | 3,236 |
| core-seconds per 1,000 documents | 2,017 | 1,634 | 1,682 |
| process CPU, all threads (s) | not recorded | 2,954 | 3,024 |
| peak RSS (MB) | not recorded | 1,181 | 1,181 |

![stages](../figures/compare_after_p2a_search.png)

- **Encode** is 1.16× faster at the same 3 threads. Every kind gains; campaigns gain most (1.27×).
- **Write** is 8.1× faster: P2b, as in `compare_after_p2.md`.
- **Cost per document** is down 18 %. Process CPU is **2,954–3,024 s against 3,549–3,652 s** for
  the per-document encoder in after_p2 (−17 %).
- **CV** of the two rebuilds: rebuild 1.8 %, encode 1.8 %, write 5.1 %.
- **p50 / p95 / p99:** not relevant, one rebuild per run.

## 3. Checks (on r2's index)

| Check | Mode | Result |
|---|---|---|
| same_vectors (vs `bb_t5_throwaway_e5`) | cosine ≥ 0.9999 | **PASS**: min cosine 0.99999988, max abs diff 6.7e-8, 50 / 1,924 bit-identical |
| same_top10 (200 queries) | exact ids | **PASS**: 200 same, 0 tie-order, 0 different |
| same_exclusions | exact | **PASS** (53,976 rows) |
| same_opportunities | exact | **PASS** (230 rows) |
| **same_scores** | **tolerance 1e-5** (Sb, Sr; Sc, status and rank exact) | **PASS**: 8,292 rows; max abs diff **Sb 1.0e-5**, Sr 0; **0 rank changes** |
| **same_stored** | **tolerance 1e-5 + stable ids** | **PASS**: 1,680 rows compared, 1,677 differing only in the listed fields, 0 beyond 1e-5, max abs diff **1.0e-5** (Sb, semantic), raw cosines ≤ 2.6e-8; **0 rank changes**; top scores identical |

Tolerance mode applies only to an index rebuilt with `T5_SEARCH_BATCH=1`
(`hpc/t5/WORKING_RULES.md`). Exact mode stays the gate for the final run.

## 4. Pre-flight

Mean 1.71 %, max 4.2 %, no warning.

| Top 5 CPU processes at pre-flight | % |
|---|---:|
| python.exe | 1.0 |
| System | 0.1 |
| mintty.exe | 0.1 |
| vmmem | 0.1 |
| (unnamed) | 0.0 |

## 5. Results rows

`after_p2a_p2_rebuild_r{1,2}_*` (14 rows): rebuild, encode, write, commits, texts/s, core-seconds,
process CPU. Flags: idle, pre-flight 1.71 / 4.2 %, env = both flags.
