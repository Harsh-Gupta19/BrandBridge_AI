# M2: parallel campaigns in generate-all (T5_WORKERS)

Hardware: **Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB
RAM, Windows 10, plugged in, High performance.** Core-seconds use the 4 logical threads. Code:
base origin/main **9ec2b6d** (frozen), on top of M1c (`57e975f`); Alembic 0021; data manifest
`49291dad…`; encoder_revision fd1525a9. Every run uses all M1c flags (T5_BRIEF_ONCE,
T5_FACTS_ONCE, T5_KEYWORD_ONCE, T5_EVIDENCE_LAZY, T5_INPUTS_ONCE, T5_RULES_VEC).
`T5_WORKERS` defaults to **1 = the serial path**, unchanged.

**The measurement is the idle run `after_m2`** (section 3): `run_baseline.sh --tag after_m2
--cpu-max 20 --steps m2,checks`, HEAD `945f3f2`, clean tree, 2026-11-29 12:19–12:37 UTC, 3 repeats
per p, repeat-major. Sections 4–8 are the earlier **smoke** on a busy machine (58% CPU before any
job ran; p = 1 took 103 s there against 75 s idle). Those sections still show the design choices,
the start-up and memory costs reliably, but not the speed-up.

| | Result (idle, median of 3) |
|---|---|
| Correctness (idle run) | four checks **PASS at p = 4 and at p = 1**; `--apply` at p = 3 in 62.6 s; earlier gate: bits identical at p = 1 and 4 |
| Wall, generate-all dry run, 46 campaigns | p = 1 **75.12 s**, p = 2 57.35 s, p = 3 **51.60 s**, p = 4 53.27 s |
| S(p) vs p = 1 | p = 2 **1.31×**, p = 3 **1.46×**, p = 4 1.41× |
| **Target S(2) ≥ 1.6** | **NOT MET: 1.31×.** p = 2 would need ≤ 46.95 s; it took 57.35 s (10.4 s short) |
| Serial part, from spans | **20.3–22.2 s** at every p (27–30% of T(1)): start-up, single-writer tail, creator-top build |
| Amdahl ceiling for that serial part | S(2) ≤ **1.57** even with a perfect parallel part; S(∞) ≤ 3.7 |
| Karp-Flatt e | **0.527 → 0.530 → 0.612** for p = 2, 3, 4: rises with p |
| Hyper-Threading, p = 4 | **slower than p = 3** (+1.7 s); summed task time 2.0× that of p = 2 |
| Python core-seconds per campaign | 1.57 (p = 1) → 2.29 → 2.79 → 3.38 (p = 4: **+116%**) |
| Memory, peak total | 0.54 GB (p = 1) → 1.42 → 1.57 → 1.73 GB |
| **Recommendation** | **p = 3 as the default for generate-all on this laptop**; next fix M2b (prefetch on a background thread), not now |

## 1. Design

```mermaid
flowchart TD
  subgraph MAIN["main process (scripts/discovery.py generate-all, T5_WORKERS = p)"]
    S0["start p workers (spawn) and submit p no-op tasks<br/>(they import the app meanwhile)"]
    B["broadcast, once: run_state()<br/>config + creator facts cache + creator table + run inputs<br/>pickled once (12.2 MB), queued once per worker"]
    P["scatter: campaigns slowest first (LPT, after_m1c times)<br/>prefetch each campaign's rows (campaign facts, deals,<br/>competitor posts, campaign vector) and submit the task"]
    G["gather in campaign order: payload -> ONE writer<br/>(stored rows in db order, put_run / scores / summary)<br/>light tops candidates -> the run's creator tops"]
    F["final tops: send each worker its final-top pairs,<br/>receive their full results (phase 2)"]
    W["write_creator_tops (one writer), then the report"]
    S0 --> B --> P --> G --> F --> W
  end
  subgraph WK["worker k of p (spawn, 1 thread for OMP / MKL / OpenBLAS)"]
    I["initializer: import, take the broadcast (once),<br/>adopt it as run caches; no database (prefetch)"]
    T["task: score the campaign (rules, features, score: M1c code)<br/>payload: top-200 picks with full results + summary<br/>worker-local creator tops -> light candidates<br/>keep the scored campaign"]
    M["phase 2: full results of its final-top pairs<br/>(a barrier gives every worker exactly one)"]
    I --> T --> M
  end
  B -- "broadcast (once per worker)" --> I
  P -- "task + prefetched bundle" --> T
  T -- "TaskResult" --> G
  F -- "its final-top pairs" --> M
  M -- "full results" --> F
```

| Choice | What, and why |
|---|---|
| Processes, `spawn` | ProcessPoolExecutor with the spawn context (the only option on Windows). `if __name__ == "__main__"` guards the entry scripts; the pool module imports only the standard library at the top, so a worker's app import is timed inside its initializer |
| Broadcast once | `PairScoringService.run_state()` builds the M1b/M1c run caches once in main: facts cache, creator table, run inputs and config. It is pickled once (12.2 MB) and taken by each worker's initializer from a queue, which lets workers start (spawn + import) **while** main builds it. Workers adopt it as their own caches (`adopt_run_state`) |
| Campaign rows: prefetch vs engine | **prefetch**: main reads each campaign's rows (campaign facts, signed deals, competitor posts, campaign vector: `prefetch()` → `CampaignBundle`) and sends them with the task; a worker's session is unbound, so any query would fail, which proves workers read nothing. **engine**: each worker opens one read-only engine (`default_transaction_read_only=on`). Both were measured (section 5); prefetch is the default |
| Scatter | One campaign per task, slowest first by the after_m1c per-campaign seconds (`hpc/t5/m2/lpt_after_m1c.json`, median of 3 runs): longest processing time first (LPT) |
| Gather and one writer | Workers never write. Each returns the campaign's payload: the top-200 picks with full results, the summary counts, and (unless a dry run) the exclusion list and versions. Main writes every campaign in the usual order (`put_campaign`: the stored rows in the database's order, then put_run / replace_scores / replace_summary, one commit per campaign), then the creator tops. Output order is deterministic and the same for every p |
| Creator tops in two phases | A pair a worker leaves out of its own creator tops has ≥ `limit` better pairs in the same run, so it cannot be in the run's final top (unit-tested for any split). Workers send **light** candidates and keep the scored campaign. Main builds the run's tops from them (light keys are bit-identical, from M1c-1), then asks each worker for the **full** results of only its final-top pairs: 3,782, against 8,612 full results serially and 16,929 in the first design (section 6) |
| No oversubscription | OMP_NUM_THREADS = MKL_NUM_THREADS = OPENBLAS_NUM_THREADS = 1 in the workers (set before spawn and again in the initializer) |
| Confirm path | Unchanged: only generate-all calls `generate_parallel`. The confirm request scores one campaign serially, as before |
| Harness | `T5_WORKER_INIT=m2.worker_hook:setup`, set only by the harness. In each worker it freezes the clock like the main process, writes in-code spans to `profiles/spans/<run id>-w<pid>.jsonl`, and, for the checks, sends each scored set back (`capture()` collects it in campaign order). Cross-process timestamps use `time.perf_counter` (system-wide); `time.time` is frozen differently in each process under the harness |

Refactors that make this possible without changing the serial results:
- `EligibilityV4Service.campaign_parts` + `facts_from_parts`: the campaign-dependent reads are
  split from the database-free assembly.
- `campaign_payload` + `put_campaign`: `_write_campaign` is now these two in sequence (same
  rows, same order).
- `prime_run_cache` / `adopt_run_cache`, `run_state` / `adopt_run_state`, `prefetch` /
  `use_bundle`.

## 2. Correctness gate

| Gate (all M1c flags) | Bits vs flags off (63,572 pairs) | same_scores | same_exclusions | same_opportunities | same_stored | Unit suite (Rule A) |
|---|---|---|---|---|---|---|
| **p = 1** (T5_WORKERS=1, serial path after the refactors) | **0 differing**, sha `334067fa…` | PASS | PASS | PASS | PASS | 1,703 passed, the same 5 known failures |
| **p = 4**, prefetch (final code) | **0 differing**, sha `334067fa…` | PASS | PASS | PASS* | PASS | — |
| p = 4, engine | **0 differing**, sha `334067fa…` | — | — | — | — | — |

\* same_opportunities scores the creator refresh path (one creator against the live
campaigns), which generate-all and T5_WORKERS do not touch; it passes at any p.

same_stored compares every stored row, including the creator-top rows that phase 2 builds.
At p = 4, same_scores and same_exclusions read the scored sets the workers sent back. The
earlier failed attempt shows this path is real: it stopped inside worker start-up, before
the harness path fix. New unit tests (`tests/unit/test_parallel_discovery.py`, 9):
- the broadcast and a prefetched campaign, round-tripped through pickle into a worker with an
  **unbound** session, give the same results as the serial path (with and without
  T5_RULES_VEC);
- LPT order;
- imbalance;
- the worker-local tops plus one merge give the serial final tops for p = 1..4 and a random
  split;
- the final-top requests go to the owning workers.

## 3. Idle result (after_m2): speed-up, serial part, recommendation

All runs: generate-all dry run, 46 campaigns, prefetch, slowest first (LPT), all M1c flags,
`--proc-sample`. Idle gate 20% CPU. The four checks passed at p = 4 (`after_m2_m2_check_*`) and
at p = 1 (`after_m2_check_*`). `m2_apply` ran `--apply` at the best p, which was p = 3, in 62.6 s.

### 3.1 Speed-up: S(2) ≥ 1.6 is not met

| p | wall p50 (s) | min–max (s) | S(p) vs p = 1 | S vs serial after_m1c (71.8 s) | efficiency S/p | Karp-Flatt e | imbalance max/mean |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 75.12 | 74.73–75.49 | 1.00× | 0.96× | 1.00 | – | – |
| 2 | 57.35 | 56.96–57.61 | **1.31×** | 1.25× | 0.65 | 0.527 | 1.008 |
| 3 | **51.60** | 51.49–51.98 | **1.46×** | 1.39× | 0.49 | 0.530 | 1.021 |
| 4 | 53.27 | 52.15–53.93 | 1.41× | 1.35× | 0.35 | 0.612 | 1.024 |

![speed-up, idle](../figures/after_m2_speedup.png)

**The target S(2) ≥ 1.6 is not met: S(2) = 1.31×.** Reaching it would take p = 2 at
≤ 46.95 s; it took 57.35 s. There are two reasons, both quantified below:
1. A serial part of about 20 s caps S(2) at 1.57, even if the parallel part were perfect
   (section 3.3).
2. The parallel part itself reaches only about 1.48× on 2 cores (section 3.3).

The three repeats of each p lie within 1.8 s of each other, and the p = 3 and p = 4 ranges do
not overlap. The p = 1 run (the unchanged serial path) took 75.1 s, 4.6% more than after_m1c's
71.8 s. It is the same code, but this run also samples every process every 0.2 s
(`--proc-sample`), which is the likely cause. S(p) therefore uses the same-session p = 1.

### 3.2 The serial part, from the spans

`hpc/t5/m2/m2_serial.py` splits each run along the main process's critical path. It uses the
main span file (`profiles/spans/<run id>.jsonl`) and the workers' task times, which are relative
to the pool; the pool is created just before `m2.broadcast` starts. Only the campaign tasks run
in parallel. Everything else in the critical path is serial. Here is p = 3, median of 3 runs:

```mermaid
gantt
  title Critical path of generate-all at p = 3 (median of 3 idle runs, seconds)
  dateFormat x
  axisFormat %S
  section main process
  before pool (session, campaign list)              :a0, 0, 330
  worker start-up (main builds the broadcast)        :crit, a1, 330, 7310
  prefetch 46 campaigns (overlaps the tasks)         :a2, 7310, 8580
  gather in campaign order + single writer           :a3, 8580, 42030
  final tops, phase 2 (one request per worker)       :crit, a4, 42030, 45710
  write_creator_tops (one writer)                    :crit, a5, 45710, 51160
  section 3 workers
  spawn + import (overlaps the broadcast build)      :b0, 330, 4000
  campaign tasks (parallel)                          :active, b1, 7310, 37670
  single-writer tail (workers done, main writing)    :crit, b2, 37670, 42030
```

| p | wall p50 (s) | before pool (s) | worker start-up (s) | campaign tasks, parallel (s) | single-writer tail (s) | final tops, phase 2 (s) | write_creator_tops (s) | other (s) | **serial total (s)** | serial share of wall (%) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 74.45 | – | – | 69.66 (serial) | – | – | 4.31 | 0.47 | 74.45 | 100 |
| 2 | 56.70 | 0.32 | 5.89 | 36.60 | 4.62 | 3.92 | 5.19 | 0.21 | **20.27** | 36 |
| 3 | 50.98 | 0.33 | 6.98 | 30.36 | 4.36 | 3.68 | 5.45 | 0.20 | **20.78** | 41 |
| 4 | 52.64 | 0.35 | 8.14 | 30.41 | 4.66 | 3.60 | 5.40 | 0.22 | **22.23** | 42 |

The wall here is the `discovery.generate_all` span: 0.6 s less than the run's wall, without
process start and exit.

![where the wall time goes](../figures/after_m2_serial.png)

The five serial pieces, by name:

| p | facts cache build (s) | broadcast build, all caches (s) | main prefetch, 46 campaigns (s) | prefetch done at (s) | first write at (s) | worker ready after (s) | single writer, all campaigns (s) | creator-top build: phase 2 + write (s) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 2.56 | – | – | – | – | – | 9.61 | 4.31 |
| 2 | – | 4.26 | 2.16 | 7.13 | 8.89 | 5.90 | 5.54 | 9.11 |
| 3 | – | 5.04 | 2.79 | 8.58 | 10.55 | 6.98 | 5.68 | 9.13 |
| 4 | – | 6.06 | **16.99** | 23.87 | 23.87 | 8.13 | 6.64 | 9.00 |

- **Facts cache build: 2.56 s serially.** This is the first campaign's `match.load_facts` minus a
  normal campaign's. With workers, it is part of the broadcast build. That build (facts cache +
  creator table + run inputs, 4.3–6.1 s) overlaps the workers' spawn and import. It still sits on
  the critical path, because no task can start before the broadcast arrives.
- **Worker start-up: 5.9 / 7.0 / 8.1 s** until the first task starts. It grows with p because p
  new interpreters and the broadcast build share 2 cores.
- **Main-process prefetch: 2.2 / 2.8 / 17.0 s.** The main loop prefetches all 46 campaigns
  before it takes the first result, so nothing is written until the prefetch ends: at 8.9 / 10.6
  / **23.9 s**.
  - At p = 2 and 3, the prefetch stays ahead of the workers: each worker idles only 1.4–1.6 s
    inside the task phase.
  - At p = 4, the main process competes with 4 workers for 2 cores, and the same reads take 17 s
    instead of 2–3 s.
- **Single writer: 5.5–6.6 s in total, 4.4–4.7 s of it after the last task ends.** Main gathers
  in campaign order, which keeps the output deterministic. LPT finishes campaigns in another
  order, so the finished campaigns pile up for the writer at the end.
- **Creator-top build: 9.0–9.1 s, fully serial.** It is phase 2 (full results for the 3,782
  final-top pairs, 3.6–3.9 s) plus `write_creator_tops` (5.2–5.5 s, against 4.3 s serially). It
  is the largest single serial block.
- **In total, 20.3 / 20.8 / 22.2 s is serial: 27–30% of T(1) and 36–42% of the parallel wall.**

### 3.3 Karp-Flatt and the Amdahl ceiling

| p | S(p) vs p = 1 | Karp-Flatt e | span serial fraction f | Amdahl S(2) ceiling for f | Amdahl ceiling 1/f (p → ∞) | campaign tasks, summed (s) | task CPU, summed (s) | worker idle inside the task phase (s) | speed-up of the task phase |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1.00× | – | – | – | – | 57.25 | – | – | – |
| 2 | 1.31× | 0.523 | 0.272 | 1.57 | 3.67 | 69.59 | 69.45 | 1.63 | 1.48 |
| 3 | 1.46× | 0.527 | 0.279 | 1.56 | 3.58 | 86.79 | 85.95 | 1.43 | 1.77 |
| 4 | 1.41× | 0.609 | 0.299 | 1.54 | 3.35 | 115.53 | 106.20 | 1.47 | 1.72 |

Notes on the columns:
- S and e in this table use the span walls; section 3.1 uses the run walls (e 0.527 / 0.530 /
  0.612). They agree to 0.005.
- f is the serial seconds of section 3.2 divided by T(1).
- "Campaign tasks, summed" at p = 1 is the campaigns' scoring time on the serial path:
  `match.generate` minus the facts cache build and the writes.
- "Speed-up of the task phase" is (T(1) − serial seconds) / task phase.

![Karp-Flatt and Amdahl](../figures/after_m2_karp_flatt.png)

- **The Amdahl ceiling rules out S(2) ≥ 1.6 at this serial part.** With f = 0.27, even a perfect
  parallel part gives S(2) = 1 / (f + (1 − f)/2) = **1.57**, and S(∞) = 1/f = 3.7. Reaching
  S(2) = 1.6 needs f ≤ 0.25 (at most 18.6 s serial) **and** a perfect 2× on the tasks.
- **The parallel part is not 2× either.** The 46 tasks take 69.6 s summed at p = 2, against
  57.3 s on the serial path (+22%). Each worker runs slower because 2 workers share the 2 cores
  with the main process and Postgres. The main process uses 19.9 s of CPU at p = 2: broadcast,
  prefetch and writes. So the task phase speeds up only 1.48×.
- **Karp-Flatt e rises with p: 0.527 → 0.530 → 0.612.** e counts every inefficiency as serial,
  so it sits well above the measured serial fraction (0.27–0.30). The gap is the slowdown of the
  parallel part. The rise at p = 4 is Hyper-Threading (section 3.4). A fixed serial part would
  keep e flat. A rising e means overhead that grows with p.
- The fits agree:
  - an Amdahl fit over the walls gives f = 0.566, which counts all of that overhead as serial;
  - the USL gives α = 0.40 (contention) and β = 0.051 (coherency), with S peaking at
    **p ≈ 3.4**.

### 3.4 Hyper-Threading at p = 4

| p | wall p50 (s) | task phase (s) | campaign tasks, summed (s) | per campaign (s) | task CPU, summed (s) | worker CPU, all (s) | main prefetch (s) | worker start-up (s) | peak RSS total (MB) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 75.12 | – | 57.25 | 1.24 | – | – | – | – | 539 |
| 2 | 57.35 | 36.60 | 69.59 | 1.51 | 69.45 | 85.41 | 2.16 | 5.90 | 1,415 |
| 3 | **51.60** | **30.36** | 86.79 | 1.89 | 85.95 | 107.22 | 2.79 | 6.98 | 1,568 |
| 4 | 53.27 | 30.41 | 115.53 | **2.51** | 106.20 | 133.00 | **16.99** | 8.14 | 1,728 |

![tasks per worker, p = 4, idle](../figures/after_m2_timeline.png)

p = 3 and 4 run 3 or 4 threads on 2 physical cores, and two threads on one core share its
execution units.
- **From p = 3 to p = 4 the task phase does not shrink (30.4 s both).** Each task takes 2.51 s
  instead of 1.89 s, which cancels the extra worker.
- p = 4 then pays more for everything else:
  - start-up +1.2 s;
  - the prefetch takes 6× longer (17.0 s), because main gets less core time;
  - 24% more worker CPU;
  - 160 MB more memory.
- **Net: p = 4 is 1.7 s slower than p = 3.**
- The step from p = 2 to p = 3 still helps (task phase −17%). The third worker fills core time
  that the main process and the waits leave idle.

### 3.5 Core-seconds per campaign vs p

| p | main CPU (s) | workers CPU (s) | Docker VM CPU (s) | machine core-s | machine core-s per campaign | Python core-s per campaign | VM share (%) | peak RSS main (MB) | peak RSS per worker (MB) | peak RSS total (MB) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 72.02 | 0.00 | 3.83 | 84.28 | 1.832 | **1.566** | 4.5 | 539 | – | 539 |
| 2 | 19.88 | 85.41 | 3.86 | 118.19 | 2.569 | **2.288** | 3.3 | 592 | 497 | 1,415 |
| 3 | 21.53 | 107.22 | 3.20 | 144.61 | 3.144 | **2.794** | 2.2 | 571 | 386 | 1,568 |
| 4 | 22.55 | 133.00 | 3.36 | 169.22 | 3.679 | **3.381** | 2.0 | 588 | 331 | 1,728 |

![core-seconds per campaign, idle](../figures/after_m2_cores.png)

**Every step in p buys time with CPU.** Python core-seconds per campaign rise by +46% (p = 2),
+78% (p = 3) and **+116% (p = 4)** over the serial path. The machine as a whole goes from 1.83 to
3.68 core-seconds per campaign. On an idle machine these numbers are comparable between rows,
unlike in the smoke. Postgres (the Docker VM) stays at 3.2–3.9 s per run, 2–4.5% of the machine:
the job is CPU-bound in Python, not in the database.

### 3.6 Recommendation: p = 3 as the default

| | p = 2 | **p = 3** | p = 4 |
|---|---:|---:|---:|
| wall p50 (s) | 57.35 | **51.60** | 53.27 |
| S(p) vs p = 1 | 1.31× | **1.46×** | 1.41× |
| Python core-s per campaign | 2.288 | 2.794 | 3.381 |
| peak RSS total (MB) | 1,415 | 1,568 | 1,728 |

**Use `T5_WORKERS=3` for generate-all on this laptop:**
- It is the fastest: 51.6 s, with all three repeats faster than every p = 4 repeat.
- It is near the USL peak (p ≈ 3.4).
- It costs 17% less CPU per campaign and 160 MB less memory than p = 4.
- It leaves one logical thread for the main process and Postgres.
- The idle run's `m2_apply` step also picked p = 3.

The code default in `config.py` stays `t5_workers = 1` (the serial path; the confirm path never
uses workers).

**Production stays at p = 1.** The Azure B1 plan and the job have 1 CPU, where extra worker
processes only add start-up, memory and CPU. **p = 3 is the laptop setting**, used for all later
after-runs and the final run (`--env "... T5_WORKERS=3"`).

**Cumulative:** baseline 368.46 s → M1 166.59 s → M1c 71.18 s → M2 at p = 3 50.98 s, **7.23×**
overall (the `discovery.generate_all` span, p50 of 3 idle runs each). Against the projections,
the table and chart are in `compare_after_m1c.md` §7.

![cumulative](../figures/t5_cumulative.png)

### 3.7 Next fix (not in this step)

**M2b: move campaign prefetch to a background thread.** Today the main process prefetches all 46
campaigns before it takes the first result.
- A prefetch thread would feed the pool while the main thread gathers and writes. The prefetch is
  mostly database reads, which release the GIL.
- From the spans:
  - the 17 s of prefetch at p = 4 would stop delaying the first write, which comes at 23.9 s
    today;
  - the writer would start as soon as the first campaign in order is done.
- It does not touch worker start-up (6–8 s) or the creator-top build (9 s). So the S(2) ceiling
  stays near 1.6, and the target needs those cut as well.

## 4. Speed-up (smoke, 46 campaigns, 1 run each, busy machine)

| p | wall (s) | S(p) vs p = 1 | S vs serial after_m1c (71.8 s) | efficiency S/p | Karp-Flatt e | imbalance max/mean | tops candidates sent | full results, phase 2 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 103.45 | 1.00× | 0.69× | 1.00 | – | – | – | – |
| 2 | 69.57 | **1.49×** | 1.03× | 0.74 | 0.345 | 1.024 | 11,382 | 3,782 |
| 3 (HT) | 58.42 | 1.77× | 1.23× | 0.59 | 0.347 | 1.017 | 14,155 | 3,782 |
| 4 (HT) | 61.39 | 1.69× | 1.17× | 0.42 | 0.458 | 1.020 | 17,077 | 3,782 |

![speed-up](../figures/m2_smoke_speedup.png)

Reading:
- **p = 2 is 1.49× against the same-session p = 1**; the target is 1.6. p = 3 and p = 4 use
  Hyper-Threading: two threads share one core's execution units, so they add little.
- **Karp-Flatt e** (the experimentally determined serial fraction) is 0.35 at p = 2 and 3 and
  rises to 0.46 at p = 4. A rising e means overhead that grows with p, not only a fixed serial
  part: contention for 2 cores among 4 workers, the main process and Postgres.
- **Amdahl fit:** serial fraction **0.40**.
- **USL:** α = 0.16 (contention), β = 0.071 (coherency); S peaks at p ≈ 3.4.
- **Against the idle serial run** (71.8 s), the busy machine erased most of the gain.

The **serial part (fraction 0.40)** is mostly fixed work on the main process. The parts that
cannot overlap are:

| Serial piece (p = 2, smoke) | Seconds |
|---|---:|
| worker ready after pool start (≈ broadcast build 5.2 s + unpickle 0.9 s, overlapping spawn 1.4 + import 2.4 s) | 7.1 |
| final tops, phase 2 (≈ 1.2–1.5 s compute per worker + transfer + barrier) | 5.2 |
| write_creator_tops (one writer, after every campaign) | ≈ 4.5 |
| main write of the last campaigns after the last result | ≈ 1–2 |
| **total** | **≈ 18–19** of 69.6 |

The rest (≈ 50 s) is the campaign tasks on 2 workers. Serially they were ≈ 58 s on one core
(after_m1c: rules 17.5 + features 19.0 + score 6.2 + writes and tops ≈ 16, minus the cache
build); here ≈ 86 s of worker CPU, inflated by sharing 2 cores with the main process (22 s of
CPU) and the background load.

### LPT and load imbalance

![tasks per worker, p = 4](../figures/m2_smoke_timeline.png)

| p = 4 (prefetch) | wall (s) | imbalance max/mean | worker busy (s) |
|---|---:|---:|---|
| slowest first (LPT) | 61.39 | **1.020** | 35.5 / 34.1 / 34.4 / 35.3 |
| given order (no hint) | 60.56 | 1.030 | — |

LPT keeps the workers within 2% of each other. Here the given order is just as balanced,
because 46 short tasks (0.7–5 s serial) already balance well, and the 1 s difference is
noise. The timeline also shows a real gap at ≈ 25 s on three workers. At p = 4 the main
process prefetched slowly (19.0 s for 46 campaigns, against 2.7 s at p = 2) because it
competes with 4 workers for 2 cores, so the workers briefly ran ahead of the prefetch. **The
idle run confirms it:** prefetch still takes 17.0 s at p = 4 (2.2 s at p = 2), and nothing is
written before 23.9 s (section 3.2). Prefetching on a background thread is the next fix, M2b
(section 3.7).

## 5. prefetch vs engine (the two fetch modes)

| p | prefetch wall (s) | engine wall (s) | prefetch: main prefetch time (s) | engine: worker ready after (s) |
|---:|---:|---:|---:|---:|
| 2 | 69.57 | 70.07 | 2.73 | 7.44 |
| 4 | **61.39** | 69.47 | 19.01 | 9.45 |

Both modes give identical results. **prefetch wins at p = 4 and ties at p = 2**, so it is the
default (`T5_WORKER_FETCH=prefetch`). Other points for prefetch:
- no database connection per worker;
- workers are provably read-only (no bound session);
- Postgres sees the same few queries per campaign as serially.

Engine mode spreads the queries over p connections, but each worker also pays its own engine
setup and connection.

## 6. First design vs final design (why the tops go in two phases)

The first implementation had workers send **full** results for every pair that entered their
own creator tops (the same lazy rule as serially, but per worker). With fewer campaigns per
worker, those local tops let far more pairs in:

| p | first design: full results built and sent | final design: light candidates sent / full results (phase 2) | first design: worker CPU (s) | final: worker CPU (s) | first design: main CPU (s) | final: main CPU (s) |
|---:|---:|---:|---:|---:|---:|---:|
| 1 (serial) | 8,612 | 8,612 (serial path) | – | – | 86.5 | 87.5 |
| 2 | 11,268 | 11,382 / **3,782** | 103.8 | **86.0** | 27.1 | **22.3** |
| 4 | 16,929 | 17,077 / **3,782** | 162.4 | **131.1** | 32.0 | **24.6** |

The final design builds **3,782** full results in total, 2.3× fewer than the serial run,
because only the run's final top pairs need them. That saved **31 s of worker CPU at p = 4**.
The first design's smoke files are kept as `smoke_m2v1_*`; its worker start-up times are wrong
(they used the frozen `time.time`) and are not reported. Two further fixes came from the
smoke:
- **Harness hook:** it applied the full instrumentation in each worker, importing routes and LLM
  chains that workers never use. Now it only configures the span file:
  **3.5–6.8 s → 0.4–0.5 s per worker**.
- **Pool shutdown:** after success the pool is released without waiting for the workers to exit
  (−1.9 s at the end).

## 7. Start-up cost

| p | broadcast build (s) | broadcast (MB) | worker spawn (s) | worker import (s) | wait for broadcast (s) | unpickle (s) | services (s) | harness hook (s) | worker ready after (s) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2 | 5.18 | 12.2 | 1.36 | 2.43 | 1.97 | 0.91 | 0.09 | 0.39 | **7.14** |
| 3 | 6.18 | 12.2 | 1.64 | 3.06 | 2.37 | 1.15 | 0.12 | 0.49 | 8.88 |
| 4 | 6.55 | 12.2 | 1.73 | 3.28 | 2.05 | 0.92 | 0.08 | 0.53 | 8.55 |

![start-up](../figures/m2_smoke_startup.png)

Spawn + import (≈ 4–5 s) overlaps the main process building the broadcast (5–7 s). The workers
then wait 2 s for the broadcast and unpickle it in about 1 s. The broadcast build is not new
cost: it is the facts cache, inputs and table that the serial run builds on its first
campaign. Spawn and import are new cost: ≈ 4–5 s of CPU per worker.

## 8. CPU cost, memory and Postgres

| p | main CPU (s) | workers CPU (s) | Docker VM CPU (s) | machine core-s | Python core-s per campaign | VM share of machine (%) | peak RSS main (MB) | peak RSS per worker (MB) | peak RSS total (MB) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 87.53 | 0.00 | 5.56 | 251.07 | **1.903** | 2.2 | 536 | – | 536 |
| 2 | 22.28 | 85.97 | 3.61 | 201.33 | **2.353** | 1.8 | 587 | 496 | 1,417 |
| 3 | 24.23 | 111.44 | 4.61 | 178.20 | **2.949** | 2.6 | 599 | 397 | 1,556 |
| 4 | 24.55 | 131.09 | 3.53 | 204.15 | **3.383** | 1.7 | 579 | 330 | 1,722 |

![core-seconds per campaign](../figures/m2_smoke_cores.png)

**Parallel costs more CPU.** Python core-seconds per campaign rise from 1.90 (serial) to 2.35
(p = 2, +24%), 2.95 (p = 3) and 3.38 (p = 4, +78%). The causes:
- each worker's start-up (spawn, import, unpickle: ≈ 4–5 s of CPU each);
- pickling the tasks and results;
- per-worker pools and keyword tables;
- above all, Hyper-Threading: two threads on one core each run slower, so the same work takes
  more CPU-seconds.

The "machine core-s" column also includes the background load, which varied between runs, so
it is not comparable between rows. The Python columns are.

**Postgres (Docker VM) is 2–3% of the machine** at every p (3.5–5.6 core-seconds per run).
With the M1b/M1c caches, matching is CPU-bound in Python, not in the database. Postgres is not
the bottleneck for parallelism.

**Memory:** each worker holds the broadcast (12 MB pickled, ≈ 100 MB as objects) plus its
scored campaigns until phase 2. That is 330–500 MB per worker, and 1.4 GB at p = 2 or 1.7 GB at
p = 4 in total, against 0.54 GB serially. That fits in 15.9 GiB, but per-worker memory is the
limit for larger p on a bigger machine.

## 9. Idle-profile step `m2` (run_baseline.sh)

- `m2_p<p>_r<r>`: generate-all dry run with p = 1, 2, 3, 4 workers, 3 repeats, repeat-major
  (p = 1..4, then again), so drift spreads over every p. Slowest-first order, prefetch, with
  `--proc-sample` (per-process CPU and RSS every 0.2 s via psutil, the Docker VM's CPU, and the
  machine's).
- `m2_apply`: generate-all `--apply` once on a fresh clone, at the p with the lowest median
  dry-run wall, with the database statistics before and after (as step b).
- `m2_check_<4 checks>`: the four checks at p = 4.
- The plain `checks` group runs the four checks at p = 1.
- Dry-tested: `--dry-run --steps m2` runs the 12 + 1 + 4 steps in order.

```
cd /c/BrandBridgeAI2/BrandBridge_AI && T5ENV=/c/bb_t5_runtimes/t5env.sh bash hpc/t5/baseline/run_baseline.sh --tag after_m2 --cpu-max 20 --steps m2,checks --env "T5_BRIEF_ONCE=1 T5_FACTS_ONCE=1 T5_KEYWORD_ONCE=1 T5_EVIDENCE_LAZY=1 T5_INPUTS_ONCE=1 T5_RULES_VEC=1"
```

Expected: about **25 minutes** (20–30 with idle-gate waits):
- 12 dry runs of 40–75 s each, plus about 10 s of step overhead each: ≈ 13 min;
- the apply at the best p, with a clone and statistics: ≈ 2 min;
- 8 checks (4 at p = 4, 4 at p = 1): ≈ 5 min;
- pre-flight: ≈ 1 min.

**Ran on 2026-11-29, 12:19–12:37 UTC (18 min):** all 21 steps ok, HEAD `945f3f2`, clean tree,
plugged in, High performance. Mean machine CPU during the runs was 28–29% at p = 1, 49–50% at
p = 2, 64% at p = 3 and 73–74% at p = 4 (`data/after_m2_steps.tsv`); that is the job's own load.
Analysis:
- `make_m2_report.py --prefix after_m2_m2 --out after_m2`: sections 3.1, 3.5, figures
  `after_m2_{speedup,cores,timeline,startup}.png`;
- `m2_serial.py --prefix after_m2_m2 --out after_m2 --rows`: sections 3.2–3.4, figures
  `after_m2_{serial,karp_flatt}.png`, `data/after_m2_serial.json`.

## 10. Hardware limits

- **2 physical cores.** At most 2× for CPU-bound Python, before any serial part. The main
  process (writer, prefetch) and Postgres share the same 2 cores with the workers, so p = 2
  already oversubscribes slightly (2 workers + main).
- **Hyper-Threading (p = 3, 4).** Two threads per core share execution units. On this workload
  (pure Python, branchy) the gain is small. Idle: p = 3 is 1.46× against 1.31× at p = 2, at +22%
  CPU per campaign. p = 4 is slower than p = 3 (1.41×), at +48% CPU per campaign over p = 2
  (section 3.4).
- **Windows spawn.** No fork, so every worker starts a new interpreter and re-imports the app
  (≈ 1.5 s spawn + 2.5–3.5 s import) and must receive the broadcast by pickle. With fork (Linux)
  the caches would be shared copy-on-write at no cost.
- **Background load.** The smoke ran with the machine already at ~58% CPU. On 2 cores, every
  busy logical CPU taken by something else costs the parallel run directly; hence the idle
  profile.

## 11. Results rows

`results.csv` gets 62 rows: for each smoke run, `smoke_m2_{prefetch,engine,nolpt}_p<p>_r1_*`
and `smoke_m2v1_*` (first design). Per run they hold the wall, the Python CPU (main + workers),
the Docker VM CPU, the peak RSS in total, and (final design only) the worker ready-after time.
They are flagged `smoke`, `not_idle_gated`, with env = all M1c flags + T5_WORKERS, fetch mode
and order hint. Tables: `data/m2_smoke_tables.md`; summary: `data/m2_smoke_summary.json`.
The after_m1c idle run's data (the serial reference, 71.8 s) is committed with this report.

The idle run adds **103 rows**, all flagged `idle(cpu-max 20, 3 repeats, step m2)`, git
`945f3f2`:
- **57 rows `after_m2_m2_p<p>_r<r>_*`** (`m2_rows.py`): per run, the wall, the Python CPU, the
  Docker VM CPU, the peak RSS and the worker ready-after time.
- **46 rows `after_m2_m2_p<p>_serial_*`** (`m2_serial.py --rows`): the medians of the 3 repeats
  for each serial piece, the task phase, the serial total, the prefetch, the broadcast build,
  the single writer, worker idle and the summed task time and CPU. The run ids are in the
  `run_id` column.

## 12. Files

| File | What |
|---|---|
| `backend/app/services/parallel_discovery.py` | the pool: broadcast, scatter (LPT), gather, final tops in two phases, one writer |
| `backend/app/services/pair_scoring.py` | `RunState`, `CampaignBundle`, `run_state` / `adopt_run_state`, `prefetch` / `use_bundle` |
| `backend/app/services/eligibility_v4.py` | `CampaignParts`, `campaign_parts`, `facts_from_parts`, `prime_run_cache`, `adopt_run_cache` |
| `backend/app/services/discovery.py` | `CampaignPayload`, `campaign_payload`, `put_campaign`, `review_of`, `versions_of` |
| `backend/scripts/discovery.py` | T5_WORKERS > 1 → `generate_parallel` (needs T5_FACTS_ONCE and T5_INPUTS_ONCE) |
| `backend/app/core/config.py` | `t5_workers` (1), `t5_worker_fetch` (prefetch), `t5_order_hint` |
| `backend/tests/unit/test_parallel_discovery.py` | 9 tests |
| `hpc/t5/m2/worker_hook.py`, `checks/capture.py`, `checks/common.py` | the workers' clock, spans and captured scored sets |
| `hpc/t5/m2/proc_sampler.py`, `baseline/run_generate.py --proc-sample` | per-process CPU and RSS, Docker VM CPU |
| `hpc/t5/m2/make_lpt_hint.py`, `m2/lpt_after_m1c.json` | the slowest-first order |
| `hpc/t5/baseline/run_baseline.sh` | step `m2` |
| `hpc/t5/m2/make_m2_report.py`, `m2/m2_rows.py` | tables, fits, figures; results rows |
| `hpc/t5/m2/m2_serial.py` | the serial part from the spans (critical path), Karp-Flatt and Amdahl ceilings, Hyper-Threading table; figures and results rows |
| `hpc/t5/reports/data/after_m2_*`, `profiles/spans/after-m2-m2-*` | the idle run: per-run JSON, checks, apply, step log, spans |
