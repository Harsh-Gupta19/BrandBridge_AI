# M2: parallel campaigns in generate-all (T5_WORKERS)

Hardware: **Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB
RAM, Windows 10, plugged in, High performance.** Core-seconds use the 4 logical threads. Code:
base origin/main **9ec2b6d** (frozen), on top of M1c (`57e975f`); Alembic 0021; data manifest
`49291dad…`; encoder_revision fd1525a9. Every run uses all M1c flags (T5_BRIEF_ONCE,
T5_FACTS_ONCE, T5_KEYWORD_ONCE, T5_EVIDENCE_LAZY, T5_INPUTS_ONCE, T5_RULES_VEC).
`T5_WORKERS` defaults to **1 = the serial path**, unchanged.

**Every timing here is smoke-grade, on a busy machine.** Before the runs, the laptop sat at
**58% CPU with none of these jobs running** (Defender, VS Code, Chrome). In the single-process
p = 1 run, the machine used 251 core-seconds while Python used 88. The p = 1 smoke took
**103 s, against 72 s** in the idle after_m1c run. So the smoke cannot show the real speed-up on
2 cores, and the idle `after_m2` run (section 8) is the measurement. What the smoke does show
reliably: correctness, the start-up costs, the extra CPU that parallelism costs, memory, and
where the serial time sits.

| | Result |
|---|---|
| Correctness gate (four checks + bit identity) | **p = 1 PASS, p = 4 PASS** (prefetch); p = 4 engine bit-identical |
| S(p) vs the p = 1 smoke (103.5 s), prefetch | p = 2 **1.49×**, p = 3 1.77×, p = 4 1.69× |
| S(p) vs the serial after_m1c idle run (71.8 s) | p = 2 1.03×, p = 3 1.23×, p = 4 1.17× |
| Target S(2) ≥ 1.6 | **not met in the smoke** (busy machine); to be judged on the idle run |
| Fit (prefetch) | Amdahl serial fraction **0.40**; USL α 0.16, β 0.071 (peak at p ≈ 3.4) |
| Fetch mode | **prefetch** (main reads each campaign's rows), the default; engine is equal at p = 2 and slower at p = 4 |
| Load imbalance, slowest-first (LPT) | max/mean worker busy **1.02** (p = 4) |
| Memory | 330–500 MB per worker; **1.7 GB in total at p = 4** (0.54 GB serial) |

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
| Campaign rows: prefetch vs engine | **prefetch**: main reads each campaign's rows (campaign facts, signed deals, competitor posts, campaign vector: `prefetch()` → `CampaignBundle`) and sends them with the task; a worker's session is unbound, so any query would fail, which proves workers read nothing. **engine**: each worker opens one read-only engine (`default_transaction_read_only=on`). Both were measured (section 4); prefetch is the default |
| Scatter | One campaign per task, slowest first by the after_m1c per-campaign seconds (`hpc/t5/m2/lpt_after_m1c.json`, median of 3 runs): longest processing time first (LPT) |
| Gather and one writer | Workers never write. Each returns the campaign's payload: the top-200 picks with full results, the summary counts, and (unless a dry run) the exclusion list and versions. Main writes every campaign in the usual order (`put_campaign`: the stored rows in the database's order, then put_run / replace_scores / replace_summary, one commit per campaign), then the creator tops. Output order is deterministic and the same for every p |
| Creator tops in two phases | A pair a worker leaves out of its own creator tops has ≥ `limit` better pairs in the same run, so it cannot be in the run's final top (unit-tested for any split). Workers send **light** candidates and keep the scored campaign. Main builds the run's tops from them (light keys are bit-identical, from M1c-1), then asks each worker for the **full** results of only its final-top pairs: 3,782, against 8,612 full results serially and 16,929 in the first design (section 5) |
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

## 3. Speed-up (smoke, 46 campaigns, 1 run each, busy machine)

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
competes with 4 workers for 2 cores, so the workers briefly ran ahead of the prefetch. On an
idle machine this gap should shrink; if not, prefetching on a thread (it is mostly database
wait) is the next step.

## 4. prefetch vs engine (the two fetch modes)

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

## 5. First design vs final design (why the tops go in two phases)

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

## 6. Start-up cost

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

## 7. CPU cost, memory and Postgres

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

## 8. Idle-profile step `m2` (run_baseline.sh)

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

After it, `make_m2_report.py --prefix after_m2_m2 --out after_m2` gives the idle tables and
figures, and `m2_rows.py` adds the rows.

## 9. Hardware limits

- **2 physical cores.** At most 2× for CPU-bound Python, before any serial part. The main
  process (writer, prefetch) and Postgres share the same 2 cores with the workers, so p = 2
  already oversubscribes slightly (2 workers + main).
- **Hyper-Threading (p = 3, 4).** Two threads per core share execution units; on this workload
  (pure Python, branchy) the gain is small: p = 4 is 1.69× vs 1.49× at p = 2 in the smoke, at
  +44% CPU per campaign.
- **Windows spawn.** No fork, so every worker starts a new interpreter and re-imports the app
  (≈ 1.5 s spawn + 2.5–3.5 s import) and must receive the broadcast by pickle. With fork (Linux)
  the caches would be shared copy-on-write at no cost.
- **Background load.** The smoke ran with the machine already at ~58% CPU. On 2 cores, every
  busy logical CPU taken by something else costs the parallel run directly; hence the idle
  profile.

## 10. Results rows

`results.csv` gets 62 rows: for each smoke run, `smoke_m2_{prefetch,engine,nolpt}_p<p>_r1_*`
and `smoke_m2v1_*` (first design). Per run they hold the wall, the Python CPU (main + workers),
the Docker VM CPU, the peak RSS in total, and (final design only) the worker ready-after time.
They are flagged `smoke`, `not_idle_gated`, with env = all M1c flags + T5_WORKERS, fetch mode
and order hint. Tables: `data/m2_smoke_tables.md`; summary: `data/m2_smoke_summary.json`.
The after_m1c idle run's data (the serial reference, 71.8 s) is committed with this report.

## 11. Files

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
