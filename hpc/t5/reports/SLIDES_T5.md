# Topic 5 slides: plan for the 7-minute group talk (Topic 5 share about 1.5–2 minutes)

Two slides. Every number is from `REPORT_T5.md` and `FINAL.md`, and all are idle runs.

## Slide 1: "Matching 7.4× faster, results bit-identical" (about 50 s)

**Figure:** `hpc/t5/figures/t5_cumulative.png`, both panels.
**Inset:** `hpc/t5/figures/compare_after_m1c_per_campaign.png`, the per-campaign 10 s deadline chart.

- **Measure, profile, change one thing behind a flag, check, re-measure.** Every change passes
  bit-identity checks on all 63,572 creator–campaign pairs.
- **generate-all: 368 → 167 → 71 → 51 s; final run with every flag on: 49.9 s (7.38×).**
  - Cache campaign-independent facts and the brief once (M1, 2.21×; L1, L4).
  - Vectorise the rules with NumPy and build evidence lazily (M1c, 2.34×; L5).
  - Score campaigns in 3 processes (M2, 1.40×; L3).
  - All flags together equal the sum of the parts (7.23× → 7.38×, within the 3.9 % CV).
- **Confirm request:** campaigns over the 10 s deadline went from **6 / 138 to 0 / 138**; p50
  7.79 → 1.29 s.
- **Hardware:** a 2-core / 4-thread laptop.

## Slide 2: "What parallelism and batching could and couldn't do" (about 60 s)

**Figure left:** `hpc/t5/figures/after_m2_karp_flatt.png`.
**Figure right:** `hpc/t5/figures/t5_pipelines.png`.

- **M2 missed S(2) ≥ 1.6, reaching 1.31×.** 27 % of the run stays serial: Amdahl caps S(2) at
  1.57. Karp-Flatt e rises 0.53 → 0.61, so overhead grows with p, and p = 4 on Hyper-Threading is
  slower than p = 3 (L7).
- **Batched encoding on CPU: search 1.21×, ingestion 1.62×, not the 5–10× and 3× expected.**
  Batching removed padding and call overhead, but real tokens cost the same on a CPU (L8). The
  final run measured 1.14× and 1.37×: the same work took more CPU-seconds that day (FINAL.md §4).
- **New creator fully matchable:** 63.6 s → ≈ 37 s deployable today → ≈ 7–8 s with a long-lived
  warm worker (final run 8.26 s; needs a deployment change; 1.5 GB resident).
- **Correctness:** 18 of 18 checks pass in the final run: exact everywhere, except a 1e-5
  tolerance on batch-rebuilt search indexes, where float summation order changes.

## Likely viva questions, short answers

1. **Why is S(2) only 1.31 on 2 cores?**
   About 20 s of the run is serial: worker start-up, one writer, building creator tops. That is
   27 % of T(1), so Amdahl caps S(2) at 1.57. The two workers also share the cores with the main
   process and Postgres, so the parallel part itself reaches only 1.48×.
2. **What does the rising Karp-Flatt e tell you?**
   With a fixed serial part, e would stay flat. It rises from 0.53 to 0.61, so overhead grows with
   p: contention, and Hyper-Threading at p = 4.
3. **Why is p = 4 slower than p = 3?**
   p = 4 means 4 workers on 2 physical cores. Two threads per core share the execution units, so
   each task takes 2.51 s instead of 1.89 s, and the main process's prefetch slows from 2.8 to
   17 s. We use p = 3 on the laptop and p = 1 in production (1 vCPU).
4. **How do you know the optimisations didn't change results?**
   - Every change is behind a flag and gated by bit identity on 63,572 pairs and four row-level
     checks.
   - Each check passes old vs old and fails on one tampered value.
   - Only batch-rebuilt search vectors use a documented 1e-5 tolerance, and that tolerance allows
     no rank change.
5. **Why did batching give 1.21× and not 5–10×?**
   On a CPU the encoder is arithmetic-bound. Batching removes per-call overhead and padding (36 %
   → 4 % in ingestion), but the real tokens still cost the same multiply-adds. A 5–10× gain would
   need a GPU or a smaller or quantised model.
6. **Why aren't batched vectors bit-identical?**
   The batch shape and the thread count change MKL's blocking, and so the order in which floats
   are summed. Even the baseline gives different bits at another thread count, for example on a
   1-vCPU server.
7. **What is "like-for-like" in the flow B numbers?**
   The harness started every ML step as a fresh process that also imported the whole API app:
   10.8 s production never pays. We removed that before comparing. Deployable today is about 37 s;
   7.4 s needs a long-lived worker.
8. **Why profile with py-spy and not perf or Scalene?**
   perf and memray don't run on Windows, and Scalene attributed 83 % of the CPU to its own sampling
   thread here. Our spans (about 70 µs each) plus py-spy, pyinstrument and cProfile gave
   consistent stage times. Windows `process_time` ticks every 15.6 ms, so short CPU spans are
   flagged as low precision.
9. **Why not use all cores?**
   Because the speed-up stops at the real cores.
   - **Our i5:** 2 physical cores. Hyper-Threads share a core's execution units, so 4 threads were
     only 11 % faster for 60 % more CPU.
   - **A teammate's M1:** 4 performance cores. batch16 peaks at 4 threads (2.07×); the slower
     efficiency cores add CPU, up to 93 %, but no speed. 7 threads (`cpu_count − 1`) give 1.91×
     for 61 % more CPU.

   So torch threads should equal the physical performance cores. Production has 1 vCPU, so it is
   unaffected.
