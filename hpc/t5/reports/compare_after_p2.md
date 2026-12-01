# After P2 (bulk write) vs the baseline: search rebuild

Hardware: **Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB
RAM, Windows 10, plugged in, High performance.** Core-seconds use the 4 logical threads.

| | Baseline (`t5-baseline`, 78c7477) | After P2 (`t5-after-p2`) |
|---|---|---|
| Code | base 9ec2b6d + T5 tooling, flags off | HEAD **bb36c22**, `T5_SEARCH_BULKWRITE=1` (write mode insert, group 200); encoding unchanged (3 torch threads, one encoder call per document) |
| Run | step `d_search`, 2026-11-28 16:49–17:11Z | step `p2`, 2026-11-29 18:45–19:31Z, `AFTER_P2 COMPLETE` |
| Pre-flight background CPU | mean **1.66 %**, max 4.2 % | mean **11.73 %**, max 40.8 % (gate ≤ 20 %: passed) |
| Rebuilds | 1 | 2 (r1, r2), each on a fresh clone of the original template |
| Workload | 1,924 documents (326 brands, 216 campaigns, 1,382 creators), E5 fd1525a9 | same |

Numbers: `data/compare_baseline_vs_after_p2_search.{json,md}`, built by
`hpc/t5/baseline/make_compare.py --search`. The full-summary mode needs an all-steps run; this
mode reads `baseline_d_search.json`, `after_p2_p2_rebuild_r*.json`, both runs' span files and
`*_steps.tsv`.

```mermaid
flowchart LR
  P["pre-flight<br/>gate 20 %, background 11.7 %"] --> R1["p2_rebuild_r1<br/>fresh clone, full rebuild"]
  R1 --> R2["p2_rebuild_r2<br/>fresh clone, full rebuild (kept)"]
  R2 --> V["same_vectors"] --> T["same_top10"] --> M["4 matching checks<br/>(ref/e5, stable ids)"]
  R1 -. "encode | write | other" .-> S["stage split<br/>(harness timers + search.rebuild span)"]
  R2 -. "encode | write | other" .-> S
```

## 1. Stages (the P2b result)

| Measure | Baseline | after_p2 r1 | after_p2 r2 | after (mean) |
|---|---:|---:|---:|---:|
| **write = save + commit (s)** | **51.72** | 7.63 | 6.04 | **6.84** |
| save (s) | 39.11 | 5.95 | 5.94 | 5.94 |
| commit (s) | 12.60 | 1.69 | 0.11 | 0.90 |
| **commits** | **1,924** | **11** | **11** | **11** |
| SQL ms in the rebuild (span) | 27,017 | 5,693 | 5,604 | 5,649 |
| encode (s) | 1,173.14 | 1,202.99 | 1,221.74 | 1,212.37 |
| texts/s (encode) | 1.640 | 1.599 | 1.575 | 1.587 |
| other (s) | 2.83 | 2.36 | 2.35 | 2.36 |
| rebuild, `search.rebuild` span (s) | 1,227.69 | 1,212.98 | 1,230.13 | *not comparable: background load* |

![stages before and after](../figures/compare_after_p2_search.png)

**P2b, measured in the idle run:**
- The write stage went from **51.7 s to 7.6 / 6.0 s**, about 7.6× (the smoke said 45.9 → 5.8 s).
- Commits went from **1,924 to 11**: one per group of up to 200 documents of one kind.
- SQL time inside the rebuild went from 27.0 to 5.6 s.

The stage split comes from the harness timers around `encode`, `save`/`save_many` and `commit`.
"other" is the rest of the `search.rebuild` span.

**Encode is 2.5 % (r1) and 4.1 % (r2) slower, from CPU contention, not from P2b.**
- P2b does not touch encoding: the same encoder calls, and same_vectors found 1,924 / 1,924
  vectors bit-identical.
- The encoder runs 3 torch threads on a 4-logical-thread CPU, which leaves one logical thread
  for everything else.
- The pre-flight saw about 12 % background load, about half a logical thread, against 1.7 % at
  baseline. Whatever else runs competes with the encoder's threads for the 2 physical cores.
- The step sampler agrees: mean system CPU during the rebuild was 77.4 / 75.3 %, against 75.2 %
  at baseline, so more CPU was in use for the same encoding work.

**The whole-rebuild wall is not comparable** with the baseline (background load). No
speed-up or slow-down is claimed from it.

Note on the numbers in the brief: 1,280 / 1,284 s are the *step* times. They include the clone,
47 / 38 s of imports and the model load. The baseline step was 1,290 s. The rebuild spans,
1,213 / 1,230 s against 1,228 s, are the like-for-like figures, and they are not comparable
either.

## 2. What the pre-flight saw

| Pre-flight | Baseline | after_p2 |
|---|---:|---:|
| CPU mean over 30 s (%) | 1.66 | **11.73** |
| CPU max (%) | 4.2 | 40.8 |
| samples above 30 % | 0 | 7 (the last 7 s of the 30 s window: 36.8, 33.3, 38.3, 37.0, 33.5, …) |
| top processes | not recorded | **not recorded** |

- **Top processes were not recorded.** `preflight.py` listed them only when the CPU gate
  failed, and 11.73 % is within the 20 % gate. Fixed for later runs (section 4).
- The first launch of this run stopped at the pre-flight three times, at 18:34–18:40Z. The CPU
  was fine (2.78 / 1.91 / 4.56 %), but `only_throwaway_container` failed: another Docker
  container was running. The run was relaunched at 18:44Z with only `bb-t5-throwaway` running.
- The burst at the end of the 30 s window suggests a process starting up, perhaps Docker or an
  indexer, just before the run.

## 3. Cost, memory, repeatability and checks

| Measure | Baseline | after_p2 r1 | after_p2 r2 |
|---|---:|---:|---:|
| step wall (s) | 1,290 | 1,280 | 1,284 |
| step mean system CPU (%) | 75.2 | 77.4 | 75.3 |
| **core-seconds** = step wall × mean system CPU % × 4 logical threads | 3,880 | 3,963 | 3,867 |
| process CPU, all threads (s) | not recorded by the harness | 3,549 | 3,652 |
| peak RSS (MB) | not recorded (no psutil in the worker venv then) | 1,068 | 1,086 |

Core-seconds here are the whole machine's, background included: the step sampler measures
system CPU, not the process. Process CPU is `time.process_time()` and peak RSS is the Windows
peak working set. The harness has recorded both since P2.

| Repeatability of the 2 rebuilds | CV (stdev / mean) |
|---|---:|
| rebuild span | 0.99 % |
| encode | 1.09 % |
| write | 16.4 % (7.6 vs 6.0 s: r1's commits took 1.7 s against 0.1 s) |

| Check (on r2's index) | Result |
|---|---|
| same_vectors (vs `bb_t5_throwaway_e5`, cosine ≥ 0.9999) | **PASS**: 1,924 / 1,924 bit-identical |
| same_top10 (200 queries) | **PASS**: 200 same, 0 tie-order, 0 different |
| same_scores (ref/e5) | **PASS** |
| same_exclusions (ref/e5) | **PASS** |
| same_opportunities (ref/e5) | **PASS** |
| same_stored (ref/e5, stable ids) | **PASS** |

## 4. Pre-flight change (for later runs)

`run_baseline.sh` and `preflight.py` now:
- always record and log the **top 5 CPU processes** (name and % of the machine), not only on a
  failed gate;
- log a **WARNING** when the pre-flight mean is above **5 %**. It is not a stop: the gate stays
  20 %, the idle profile of the baseline;
- write the pre-flight mean, max, warning and top processes into `<tag>_run_env.json`, the run
  summary, and print the mean on the `<TAG> COMPLETE` line.

## 5. Results rows and tag

- **results.csv:** 18 rows `after_p2_p2_rebuild_r{1,2}_*`: rebuild span, encode, write, other,
  commits, texts/s, core-seconds, process CPU and peak RSS. They carry git `bb36c22`, env
  `T5_SEARCH_BULKWRITE=1`, `bg_cpu=11.7` and "wall not comparable to baseline (background
  load)" in the flags.
- **Tag:** `t5-after-p2` on `bb36c22`, the commit the run used.
