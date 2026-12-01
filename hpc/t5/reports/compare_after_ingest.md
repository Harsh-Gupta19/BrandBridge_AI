# After P13 (ingestion) vs the baseline: step g

Hardware: **Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB
RAM, Windows 10, plugged in, High performance.** Core-seconds = step wall × mean system CPU %
(the step sampler, whole machine) × 4 logical threads.

| | Baseline (`t5-baseline`, 78c7477) | After P13 (`t5-after-ingest`) |
|---|---|---|
| Code | flags off | HEAD **fe6548d**, `T5_INGEST_LINEAR_CHUNK=1 T5_INGEST_BATCH=1 T5_INGEST_BULKWRITE=1` (batch 16, COPY, groups of 50) |
| Run | step `g_ingest`, 2026-11-28 17:49–17:53Z | steps `g_ingest`, `g_ingest_r2`, `g_same_chunks`, 2026-11-30 17:32–17:39Z, `AFTER_INGEST COMPLETE` |
| Pre-flight | mean 1.66 %, max 4.2 % | mean **6.45 %**, max **38.4 %**, **WARNING** (> 5 %; gate 20 % passed) |
| Workload | 200 synthetic product-sheet PDFs (926 chunks), fresh clone of `bb_t5_throwaway` | same, a fresh clone per run |

Numbers: `data/compare_baseline_vs_after_ingest_ingest.{json,md}`
(`hpc/t5/baseline/make_compare.py --ingest`). **Ingest work** is the product-docs load, from the
spans. Step time also holds the clone, the imports and the process exit; it is shown as a
secondary column.

## 1. Measured vs smoke vs estimated

| | Speed-up |
|---|---:|
| estimated before building (from chunk lengths, P13_ingest.md §1) | 1.4–1.6× |
| Amdahl from the smokes (P13_ingest.md §6) | 1.61× |
| smoke, back to back (229.3 → 136.8 s) | 1.68× |
| **measured, idle: ingest work 216.8 → 134.0 s (mean of r1, r2)** | **1.62×** (r1 1.64×, r2 1.60×) |

## 2. Per stage, throughput and cost

| Run | ingest work (s) | step (s) | extract (s) | chunk (s) | embed (s) | write (s) | status + commits (s) | PDFs/s | chunks/s | encode calls | texts/call | batch fill (%) | padding waste (%) | commits | step CPU mean (%) | core-s | core-s per 1,000 PDFs | process CPU (s) | peak RSS (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | **216.8** | 245 | 14.1 | 12.4 | 172.6 | 5.3 | 9.3 | 0.922 | 4.27 | 200 | 4.63 | 7.2 (of 64) | ≈ 36 (estimate) | 201 | 70.9 | 695 | 3,474 | not recorded | not recorded |
| after r1 | **132.3** | 188 | 9.2 | 3.3 | 107.4 | 2.2 | 4.3 | 1.512 | 7.00 | 60 | 15.43 | 96.5 | 4.2 | 5 | 55.7 | 419 | 2,094 | 334 | 1,192 |
| after r2 | **135.7** | 160 | 9.4 | 3.3 | 113.8 | 2.3 | 4.3 | 1.473 | 6.82 | 60 | 15.43 | 96.5 | 4.2 | 5 | 64.6 | 413 | 2,067 | 354 | 1,193 |

![stages](../figures/compare_after_ingest_ingest.png)

Per stage, against the mean of r1 and r2:

| Stage | Change | Why |
|---|---|---|
| embed | 1.56× | batched, length-sorted (B2): 60 calls instead of 200, padding 36 % → 4 % |
| chunk | 3.8× | the linear chunker (B1) |
| write + status + commits | 2.2× | grouped COPY (B4): 5 commits instead of 201 |
| extract | 1.5× | the code is unchanged; extraction runs back to back in a group, the same effect as in the smoke, reported and not claimed |

- **Cost per 1,000 PDFs** fell from 3,474 to about 2,080 core-seconds (−40 %).
- **CV** of the ingest work over the two runs is **1.8 %**.
- **Per-document latency** (p50 / p95 / p99) does not apply: grouped ingestion has no
  per-document span (one span per group of 50).

## 3. Pre-flight warning, and the r1 / r2 gap

**Pre-flight warning (flagged).** The mean was **6.45 %** with a max of 38.4 %. The 30 one-second
samples show a **3-second burst** (26.8, 38.4, 21.9 %, samples 18–20); the rest were ≤ 9.8 %.

| Top 5 CPU processes at pre-flight | % of the machine |
|---|---:|
| python.exe | 1.2 |
| csrss.exe | 0.1 |
| dwm.exe | 0.1 |
| mintty.exe | 0.1 |
| com.docker.backend.exe | 0.1 |

All five were ≤ 1.2 % when the processes were sampled, so the burst had ended before the run
started. The gate stays 20 %; the warning is recorded in `after_ingest_run_env.json`.

**The r1 / r2 gap is in the start-up, not in the work** (from the spans and the run log):

| | r1 | r2 |
|---|---:|---:|
| step (s) | 188 | 160 |
| step start → spans configured: clone (≈ 3–4 s) + imports (s) | **48** | **20** |
| ingest work (s) | 132.3 | 135.7 |
| after the work: counts, clone drop, exit (s) | 7.7 | 4.3 |

- **r1 is the first ML process of the session.** Importing torch, sentence-transformers and the
  model files came from a cold OS file cache, about **28 s more than r2**.
- **The work itself is within 2.6 %, and r2 is the slower one** (embed +6.4 s). The burst before
  r1 left no trace in r1's work.
- **r1's lower step CPU mean** (55.7 % against 64.6 %) is the same cold start: time waiting on
  disk.
- **The final run re-measures ingestion,** so this pair is the after-P13 measurement, not the
  last word.

## 4. Checks

| Check | Result |
|---|---|
| same_chunks: document and chunk rows (5,997), exact | **PASS** |
| same_chunks: chunk vectors (T5_INGEST_BATCH=1, cosine ≥ 0.9999) | **PASS**: min cosine 0.99999988, max abs diff 7.5e-8, 4,077 / 4,911 bit-identical |

No matching check applies: matching and search never read `document_chunks` (P13_ingest.md).

## 5. Results rows

`after_ingest_g_ingest_r{1,2}_*` (28 rows):
- work, PDFs/s, chunks/s, commits, encode calls, fill, padding, core-seconds, process CPU;
- each stage.

Flags: idle, pre-flight 6.45 / 38.4 %, env = the three flags.
