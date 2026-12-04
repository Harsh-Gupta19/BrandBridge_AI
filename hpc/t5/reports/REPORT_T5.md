# Topic 5: HPC performance of BrandBridge AI (course report section)

This section summarises the Topic 5 work: making BrandBridge AI's matching, search, document
ingestion and onboarding flows faster on one laptop, without changing any result.
- **Every number** comes from a committed report in `hpc/t5/reports/` (given in brackets) or a
  row of `hpc/t5/results.csv`.
- **All values are from idle runs** unless marked *smoke* (a run on a busy machine, used only
  to choose between options).
- **The pre-build estimates** of the Topic 5 scope document are listed with their measured
  outcomes in `SCOPE_ESTIMATES.md`; each estimate quoted here gives its item number there.

## 1. Hardware and measurement method

**Machine.** Intel i5-6300U, **2 physical cores / 4 logical threads** (Hyper-Threading), 15.9 GiB
RAM, Windows 10, plugged in, High performance power plan. Postgres 16 runs in Docker (a 4-vCPU,
7.7 GiB VM) on the same laptop.

**Idle profile.** Every before-and-after measurement runs unattended:
- through one script (`hpc/t5/baseline/run_baseline.sh`), with VS Code closed;
- each run starts with a pre-flight: CPU mean ≤ 20 % over 30 s, git clean, base commit frozen,
  only the throwaway database container running;
- the pre-flight logs the top 5 CPU processes and warns above 5 % background.

[BASELINE.md §1; compare_after_p2.md §4]

**Units.**
- **Core-seconds** = step wall (s) × mean system CPU % (sampled once per second) × 4 logical
  threads. This is whole-machine cost, including any background.
- **Process CPU** is Python's `time.process_time()`. On Windows it ticks every **15.6 ms**, even
  though it reports 1e-7 s resolution, so short spans are flagged as low-precision. [P2_spans.md §5]

**Profilers.**
- In-code spans (`hpc/profiling/spans.py`, about 70 µs each) time every stage.
- **perf and memray do not run on Windows.**
- **Scalene** runs, but attributes 83 % of CPU to its own sampling thread on Windows, so it was not
  trusted.
- **py-spy** (sampling, native stacks), **pyinstrument** and **cProfile** were used instead.

[P2_spans.md §1; M1c_vectorise.md §8]

**Data.**
- A frozen copy of the shared database in a throwaway Postgres. Supabase was never contacted.
- 46 pinned campaigns × 1,382 creators = **63,572 creator–campaign pairs**, with the date frozen
  at 2026-11-28.
- Synthetic PDFs, and a fake LLM with a fixed 1.85 s reply.

[P0_setup.md; BASELINE.md §1]

## 2. Approach (4b)

**Method, the same loop for every change:**
1. **Measure** the idle baseline.
2. **Profile** to find where the time goes: spans first, then py-spy or pyinstrument for the
   hottest stage.
3. Make **one change behind a flag** (`T5_*`, off by default, so production behaviour is unchanged
   until someone turns it on).
4. **Check** that the results are unchanged.
5. **Re-measure** on the idle profile and compare with the baseline and with the estimate made
   before building.

**The correctness checks** (`hpc/t5/checks/`; old-vs-old must pass and a one-value tamper must
fail, for every check) [P3_checks.md]:

| Check | What must not change |
|---|---|
| `same_scores` | every pair's status and its brand-side, creator-side and reciprocal scores (5 dp), and the rank |
| `same_exclusions` | every rule outcome of every excluded pair |
| `same_opportunities` | a creator's opportunity list |
| `same_stored` | every row `generate-all --apply` writes |
| bit identity | all 63,572 pair results, byte for byte (sha256 `334067fa…`) |
| `same_vectors` / `same_top10` | search vectors (cosine ≥ 0.9999) and the top-10 of 200 fixed queries |
| `same_chunks` | ingested documents and chunks (exact) and their vectors |
| `same_predictions` | the content worker's outputs for a new creator |

**Lecture key.**
- L1 fundamentals · L2 MPI introduction · L3 collectives · L4 profiling
- L5 OpenMP and parallel ML kernels · L6 MPI for distributed ML
- L7 performance analysis (Amdahl, Karp-Flatt, USL) · L8 high-performance inference
- L9 Kubernetes

| Optimisation | Problem (measured) | Root cause | HPC technique (lecture) | Result (idle) | Check |
|---|---|---|---|---|---|
| **M1a** brief once (`T5_BRIEF_ONCE`) | `match.score` 84.7 s of a 368.5 s run | the campaign brief was re-parsed by regex for every one of 63,572 pairs: 52 % of score time (pyinstrument) | hoist loop-invariant work, measured with a sampling profiler (L4, L1) | with M1b: score 84.7 → 30.3 s | bit identity, 4 checks |
| **M1b** facts once (`T5_FACTS_ONCE`) | `match.load_facts` 157.3 s (43 %) | creator facts re-read for each of 46 campaigns: 552 SQL statements | cache shared data once per run (L1) | load_facts 157.3 → 6.05 s (26×); run **2.21×** (368.5 → 166.6 s) | bit identity, 4 checks [compare_after_m1.md §1–2] |
| **M1c** vectorise (keyword table, lazy evidence, rule arrays, inputs once) | rules 87.3 s (52 % after M1) | per-pair Python loops; components and evidence built for pairs never stored | data-parallel arrays over creators (NumPy), lazy evaluation (L5) | rules 87.3 → 17.9 s, score 30.3 → 6.4 s; run **2.34×** (166.6 → 71.2 s) | bit identity, 4 checks [compare_after_m1c.md §3] |
| **M2** parallel campaigns (`T5_WORKERS=3`) | 71.2 s of serial campaign scoring on 1 of 2 cores | one process | process pool (spawn), broadcast once, scatter campaigns longest-first (LPT), gather in order, one writer: the collectives pattern (L2, L3, L6) | 75.1 → 51.6 s at p = 3 (**1.46×**) | bit identity at p = 1 and 4, 4 checks [M2_parallel.md §3] |
| **P2b** bulk search writes (`T5_SEARCH_BULKWRITE`) | 1,924 commits, 51.7 s of writes in the search rebuild | one save and commit per document | batch I/O: set-based INSERT, one commit per 200 (L1) | writes 51.7 → 6.2–6.6 s, commits 1,924 → 11 | same_vectors bit-identical, same_top10, 4 checks [compare_after_p2.md §1] |
| **P2a** batched encoding (`T5_SEARCH_BATCH`) | encoding 95.5 % of a 1,229 s rebuild; one encoder call per document | tiny model calls (about 2 pieces each): overhead and thin matrix multiplies | length-sorted batching of inference, 16 per call (L8, L5) | rebuild **1.21×** with P2b (1,227.7 → 1,017.4 s) | same_vectors (cosine), same_top10, tolerance-mode same_scores and same_stored [compare_after_p2a.md] |
| **P2c** 4 torch threads | – | – | thread count vs physical cores (L5) | **rejected**: 11 % faster, 60 % more CPU on Hyper-Threading, and it changes vector bits | [P2_search.md §6] |
| **P2d** incremental rebuild | – | – | skip unchanged inputs by content hash (L1) | **already in the code**: one changed creator = 3.6 s of work | – [P2_search.md §8] |
| **B1** linear chunker (`T5_INGEST_LINEAR_CHUNK`) | chunking re-tokenised each growing chunk: about n²/2 sentences per chunk | quadratic loop | memoise sub-results (L1) | chunk stage 12.4 → 3.3 s; the token estimate was off by 0 tokens on 258,819 windows | same_chunks exact [P13_ingest.md §3] |
| **B2** batched ingest embedding (`T5_INGEST_BATCH`) | embedding 81 % of ingestion; 4.6 texts per encoder call, 36 % padding | per-document encoder calls padded to the longest chunk | length-sorted batching across documents (L8) | embed 172.6 → 107–114 s; padding 4 % | same_chunks rows exact, vectors cosine ≥ 0.9999 |
| **B4** grouped ingest writes (`T5_INGEST_BULKWRITE`) | 201 commits | one commit per document | COPY into a temporary staging table, one commit per 50 documents (L1) | commits 201 → 5; ingestion **1.62×** with B1 and B2 (216.8 → 134.0 s) | same_chunks exact [compare_after_ingest.md] |
| **W1** warm worker (`T5_WORKER_WARM`) | new creator: 3 fresh processes (tick, search vector, clusters), each ≈ 15 s of imports | cold start per step | keep models resident, model serving (L8) | flow B like-for-like 63.6 → 7.35 s with a long-lived worker (section 5.4) | same_predictions, 4 checks exact [compare_after_worker.md] |
| **W2** lazy imports | – | – | – | **not needed**: paths without a model already import no torch [P14_worker.md §5] | – |
| **W3** event trigger | 5-minute tick wait dominates freshness | scheduled job | event-driven worker, autoscaling deployment (L9) | design note: ≈ 7.4 s + event latency [P14_worker.md §7] | – |

## 3. Performance analysis

### 3.1 generate-all: cumulative speed-up

| Step | generate-all wall p50 (s) | Step | Cumulative | Projected before building |
|---|---:|---:|---:|---|
| baseline | 368.46 | – | 1.00× | – |
| M1 (M1a + M1b) | 166.59 | 2.21× | 2.21× | 2.12× (Amdahl) |
| M1c | 71.18 | 2.34× | **5.18×** | 3.92–4.53× |
| M2, p = 3 | 50.98 | 1.40× | **7.23×** | 8.28× (if S(2) ≥ 1.6) |
| **final run, all flags together** (`t5-final`) | **49.94** | 1.02× | **7.38×** | 7.23× (sum of the parts) |
| **combined** | | | **7.38×** | **~6×** (scope projection, SCOPE_ESTIMATES.md) |

[compare_after_m1c.md §7; FINAL.md §1, §4; results.csv `t5_cumulative_*`; the
`discovery.generate_all` span, p50 of 3 idle runs; the scope estimates per item are in
SCOPE_ESTIMATES.md, items 1–4]

**The final run** turned every flag on at once, at `t5-final` (4299bae8) on the frozen base
9ec2b6d. generate-all took 49.94 s, the same as after_m2 within the run's 3.9 % CV, so combining
the flags lost nothing here. Its pre-flight warned (background 6.67 % > 5 %, a short burst before
the run); the run is accepted and flagged [FINAL.md §6].

![cumulative speed-up](../figures/t5_cumulative.png)

### 3.2 Per-campaign latency and the 10 s confirm deadline

When a brand confirms a campaign, its matches are generated inside the request with a **10 s
deadline**.

| `match.generate` per campaign (138 samples) | Baseline | After M1c |
|---|---:|---:|
| p50 (s) | 7.79 | **1.29** |
| p95 (s) | 9.65 | **2.12** |
| p99 (s) | 10.22 | **4.93** |
| over 10 s | **6 / 138** | **0 / 138** |

The p99 is each run's first campaign, which builds the run caches. The scope's target was 0 %
misses (SCOPE_ESTIMATES.md #5): met. [compare_after_m1c.md §4]

### 3.3 Amdahl, Karp-Flatt and USL (M2, idle, 3 runs per p)

| p | wall p50 (s) | S(p) | efficiency | Karp-Flatt e | Python core-s per campaign |
|---:|---:|---:|---:|---:|---:|
| 1 | 75.12 | 1.00× | 1.00 | – | 1.57 |
| 2 | 57.35 | **1.31×** | 0.65 | 0.527 | 2.29 |
| 3 | **51.60** | **1.46×** | 0.49 | 0.530 | 2.79 |
| 4 | 53.27 | 1.41× | 0.35 | **0.612** | 3.38 |

[M2_parallel.md §3.1, §3.5]

**Amdahl.** The spans show **20.3–22.2 s of serial work at every p, 27 % of T(1)**:
- worker start-up 5.9–8.1 s;
- a single-writer tail 4.4–4.7 s;
- the creator-top build 9.0 s.

With f = 0.27, even a perfect parallel part gives **S(2) ≤ 1 / (0.27 + 0.73 / 2) = 1.57**, and
S(∞) ≤ 3.7. [M2_parallel.md §3.2–3.3]

**Karp-Flatt.** e is 0.527 → 0.530 → **0.612**. A fixed serial part would keep e flat; e rising
with p means overhead that grows with p:
- 2 workers share 2 cores with the main process and Postgres;
- at p = 4, Hyper-Threading.

**USL.** The fit gives α = 0.40 (contention) and β = 0.051 (coherency), with the peak at
p ≈ 3.4. [M2_parallel.md §3.3]

**Hyper-Threading.** p = 4 is **slower than p = 3** (53.3 against 51.6 s):
- each task takes 2.51 s instead of 1.89 s, because two threads share one core's execution units;
- the main process's prefetch slows from 2.8 to 17.0 s.

p = 3 is the laptop setting. Production (one vCPU) stays at p = 1. The same effect is why P2c's 4
torch threads were rejected: +11 % speed for +60 % CPU. [M2_parallel.md §3.4, §3.6; P2_search.md
§6]

**Thread scaling on a second laptop.** A teammate ran the portable encoder benchmark on an
Apple M1 (4 performance + 4 efficiency cores, no SMT). It was a loaded run, with 22.7 % background
CPU.
- **Best settings:** batch16 peaks at 4 threads, **2.07×** over 1 thread (2.66× over per_doc with
  1 thread); per_doc peaks at 3 threads (1.81×).
- **Past 4 threads:** the efficiency cores push CPU up to 93 % without more speed. Karp-Flatt rises
  from about 0.3 to 0.43–0.63.
- **Same shape on both laptops:** the speed-up stops at the number of real (performance) cores. So
  torch threads should equal physical performance cores, not `cpu_count − 1`: on the M1, 7 threads
  give 1.91× for 61 % more CPU than 4. Production (1 vCPU) is unaffected.

[P2_search.md §13.5]

![encoder speed-up vs threads, two laptops](../figures/encode_threads_two_laptops.png)

### 3.4 Pipelines

| Pipeline (idle) | Before | After (this change alone) | Speed-up | Final run (all flags) | Speed-up |
|---|---:|---:|---:|---:|---:|
| search-index rebuild, 1,924 documents (P2a + P2b) | 1,227.7 s | 1,017.4 s | **1.21×** | 1,078.4 s | 1.14× |
| ingestion, 200 PDFs (B1 + B2 + B4) | 216.8 s | 134.0 s | **1.62×** | 158.8 s | 1.37× |
| flow B new creator, fully matchable (like-for-like, section 5.4) | 63.6 s | 37.4 s deployable today / 7.35 s with a long-lived worker | **1.7× / 8.7×** | 36.9 s / 8.26 s | 1.7× / 7.7× |
| flow C new brand, fully matchable (operator uses the warm worker) | 37.0 s | 3.17 s | **11.7×** | 3.30 s | 11.2× |

[t5_pipelines.png; compare_after_p2a.md; compare_after_ingest.md; compare_after_worker.md;
FINAL.md §3, §4]

**Why the final run's search and ingestion are slower than their own after-runs.** Neither step
can interact with the other flags: each runs alone, and only its own flags touch its code.
- **Search:** a cold first torch import (+37 s) explains about a third of the step gap.
- **The rest of search, and ingestion:** the same work took 5–7 % (search) and 18–25 %
  (ingestion) more CPU-seconds, with no visible background load. The spans can't tell whether
  the clock, thermal state or memory caused it.

Flow B's warm-worker gap (+0.9 s, in `match.score`) may be the matching flags in the
per-creator path; the spans can't separate that from the same slowdown [FINAL.md §4].

![pipelines](../figures/t5_pipelines.png)

## 4. Results that did not meet the target, and why

| Target or estimate | Measured | Why |
|---|---|---|
| M2: S(2) ≥ 1.6 (scope: S(2) 1.6–1.8, S(4) 1.9–2.2; SCOPE_ESTIMATES.md #4) | **1.31×** | 27 % serial (Amdahl ceiling 1.57), and the parallel part reaches only 1.48× on 2 shared cores [M2_parallel.md §3.1] |
| search: 5–10× on encode from batching (SCOPE_ESTIMATES.md #6) | **1.21×** (encode 1.16×) | CPU encoding is arithmetic-bound. A batch of 16 cuts call overhead and padding, but the real tokens cost the same; the encode stage gained 1.16×. The 300-document sweep's 1.61× was overstated by a loaded reference. A 5–10× gain needs a GPU or a smaller model [P2_search.md §4, §9; compare_after_p2a.md §1] |
| ingestion: ≥ 3× (SCOPE_ESTIMATES.md #7) | **1.62×** | embedding is 81 % of the run and only its padding (36 %) could be removed; estimated 1.4–1.6× before building [P13_ingest.md §1, §6] |
| P2a bit-identical vectors | not possible | batch shape and thread count change the float summation order (MKL blocking); the baseline itself is thread-dependent, and a 1-vCPU host gives other bits anyway [P2_search.md §5] |

**The tolerance rule.** Only a search index rebuilt with `T5_SEARCH_BATCH=1` may be gated with
tolerance:
- `same_scores` and `same_stored` within 1e-5, with **no rank change**;
- after_p2a passed with a max difference of 1e-5 and 0 rank changes;
- exact mode stays the gate for everything else, and for the final run.

[WORKING_RULES.md; compare_after_p2a.md §3]

**`same_predictions` and baseline non-determinism.** The content worker reads a new creator's
posts in random row-id order, so its float scores move by up to 5.6e-7 between two identical
baseline runs.
- **Gate:** discrete fields exact, the search vector bit-identical, floats ≤ max(1e-6, 2 × the
  baseline's own noise) = 1.11e-6.
- **A harness fixture bug, fixed:** tied post timestamps had also made the search text depend on
  random ids.

[P14_worker.md §2]

**Not built: M3 (writes).** M3 was optional and dropped for time. In the `--apply` runs, the write
stage is **12.9 s of 380.7 s (3.4 %) at baseline and 14.4 s of 82.1 s (17.6 %) after M1c**. In the
dry runs it is 5.4 s of 368.5 s (1.5 %) → 9.3 s of 71.2 s (13 %). It is listed as future work.

This is Amdahl again: shrinking the large stages raised the share of the small ones. The scope
PDF's 3.3 % is the baseline apply-run figure, consistent with the measured 3.4 %.

Why the apply-run write stage grew (12.9 → 14.4 s): `match.write` has no child spans, but its SQL is unchanged (503 statements, 4.96 → 4.75 s) while its process CPU rose 10.41 → 11.92 s. The extra time is Python work inside the write: with lazy evidence (M1c-1, `T5_EVIDENCE_LAZY`) the stored pairs' components and evidence are now built at write time instead of in `match.score` (M1c_vectorise.md §1, §5).
[SCOPE_ESTIMATES.md #11; baseline_summary.json and after_m1c_summary.json, apply stage tables]

## 5. Trade-offs

### 5.1 Flags, defaults and memory
- Every change is behind a flag that is **off by default**. Production behaviour is unchanged
  until the team turns a flag on.
- `T5_WORKERS` defaults to 1; production has 1 vCPU.
- **The warm worker holds 1,495 MB**, with its Output02/03 interpreters: 73 % of the worker Job's
  2 GiB allocation (RUNBOOK.md), held continuously when it is long-lived.
- **M2 uses more memory:** 1.4–1.7 GB at p = 2–4 against 0.54 GB serially. [compare_after_worker.md
  §3; M2_parallel.md §3.5]

### 5.2 CPU cost of speed

| Change | Effect on CPU |
|---|---|
| M2 | Python core-seconds per campaign rise **+46 % to +116 %** with p (parallelism costs CPU) |
| P2a (batched search encoding) | process CPU **−17 %** |
| B2 (batched ingest embedding) | process CPU **−44 %** in the smoke |

[M2_parallel.md §3.5; compare_after_p2a.md §2; P13_ingest.md §6]

### 5.3 Correctness strictness vs speed
- **Exact bit identity** for matching (M1, M1c, M2) and for writes (P2b, B4).
- **Cosine ≥ 0.9999 plus a scoped 1e-5 tolerance** only where batching made exactness impossible
  (P2a, B2).

### 5.4 Flow B: three different answers to "how fast is a new creator matchable?"

The harness baseline (74.4 s) includes 10.8 s of start-up that production never pays: each harness
ML process imports the whole API app.

| Setting | wait 0 s | worst case (5-minute tick) |
|---|---:|---:|
| like-for-like before | **63.6 s** | 363.6 s |
| deployable today: one fresh process per 5-minute tick doing tick + search vector + clusters | **≈ 37.4 s (1.7×)** | ≈ 337.4 s |
| needs a deployment change: long-lived warm worker polling every 10 s | **≈ 7.4 s (8.7×)** | ≈ 17.4 s |

[compare_after_worker.md §1]

The scope expected 74 s → ~30 s, and ~30 s worst case with a trigger (SCOPE_ESTIMATES.md #8).
That is reachable only with a deployment change.

W1 also adds behaviour production lacks today: the creator's search vector and clusters are
refreshed automatically. Today they are refreshed only by operator scripts.

### 5.5 Windows-specific problems met

| Problem | Effect and fix | Source |
|---|---|---|
| no `fork`, only `spawn` | every M2 worker re-imports the app and receives the run caches by pickle | M2_parallel.md §9 |
| `process_time` ticks every 15.6 ms | short spans flagged as low precision | P2_spans.md |
| a venv's `python.exe` is a launcher | psutil saw the launcher, not the interpreter | P1b_sync_main.md |
| Git Bash rewrites `/tmp` paths for `docker.exe` | wrapped with `MSYS_NO_PATHCONV=1` | P0_setup.md |
| importing torch under a frozen clock overflows the native stack (`0xC00000FD`) | import torch before the clock is frozen | flows_smoke.md |
| Output02/03 runtimes: `select()` on pipes, missing `SYSTEMROOT`; Output01 checks backslash paths | harness compatibility shim (`win_compat`) | flows_smoke.md |
| perf and memray unavailable; Scalene misattributes CPU | py-spy, pyinstrument and cProfile used instead | M1c_vectorise.md |

## 6. Team findings (outside Topic 5; reported, not changed)

| Finding | Evidence |
|---|---|
| The exclusions page reloads facts and re-scores about 3–4 times per call (**E8**: not built in Topic 5, belongs to Topic 8, Harshit) | flow A: `campaign.exclusions` 5.30 s of 5.59 s [flows_smoke.md §6; SCOPE_ESTIMATES.md #9] |
| The LLM client's start-up costs about 7.2 s on the first call per process (**A8**: not built in Topic 5, belongs to Topic 2) | flow A, A6 [flows_smoke.md §6; SCOPE_ESTIMATES.md #10] |
| `embed_pending()` is never called: guideline chunks uploaded through the API keep no vector; it also embeds unsorted slices of 64 | flow C; P13_ingest.md §0 |
| Worker pins and `Dockerfile.worker` lack `sentence-transformers` (and `pillow`), which the encoder imports | flows_smoke.md §6 (probable; to verify on the real image) |
| Shared search vectors are E5 `614241f6`, not the pinned `fd1525a9`: the first rebuild re-encodes every document | flows_smoke.md §6 (the copy; Supabase not contacted) |
| Output01/02/03 are `candidate`, not active, in the production dump: post signals may be PENDING and clusters never form | P14_worker.md §0 (verified read-only) |
| No `scoring-v2` ranker in production: the dump had no `match_ranker` row; T5 registered it only in the throwaway | P0_setup.md §5 |
| The search refresh on save has no encoder in the API image ("Search model unavailable") | flows_smoke.md §6 |
