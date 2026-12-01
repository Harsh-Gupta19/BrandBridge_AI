# T5 P2: span timer and report

Status (28 Nov 2026): the span timer, report tool, demo and benchmark are written and tested
(40/40 tests pass, ruff is clean). No database is used. Topic 5, owner Manjusha, branch
`Manjusha-Data-pipeline-workflow`.

| Machine (every P2 number) | Value |
|---|---|
| CPU | Intel Core i5-6300U @ 2.40 GHz, 2 cores / 4 threads (laptop, on AC, frequency not pinned) |
| RAM / OS | 15.9 GiB, Windows 10 Pro 19045 |
| Python | 3.13.5, venv `hpc/t5/.venv` (`hpc/t5/requirements-t5.txt`) |
| Clocks | `perf_counter`: QueryPerformanceCounter, 1e-07 s. `process_time`: GetProcessTimes, **reported** 1e-07 s, **measured tick 15.625 ms** |

## 1. Files

| File | What it does |
|---|---|
| `hpc/profiling/spans.py` | `span(name, **attrs)` context manager, `@spanned` decorator (sync + async), helpers `count_rows`, `llm_attempt`, `encode_call`, `mark_idle`, SQLAlchemy listeners, JSONL writer, optional pyinstrument |
| `hpc/profiling/report.py` | merges `<run_id>.jsonl` + `<run_id>.<pid>.jsonl`, prints the span tree, appends C1 rows to `hpc/t5/results.csv`, draws one waterfall PNG per flow |
| `hpc/profiling/demo_synthetic.py` | SYNTHETIC run: fixed sleeps + in-memory SQLite, the shape of the campaign flow |
| `hpc/profiling/bench_overhead.py` | cost per span, disabled and enabled; appends C1 rows |
| `hpc/t5/tests/test_spans.py` | 15 test functions (22 cases with parameters) for P2; the dead `DATABASE_URL` (Rule A) and an in-memory SQLite engine only |
| `hpc/t5/requirements-t5.txt` | dev only: pyinstrument, py-spy, scalene, memray (not on Windows), snakeviz, psutil, pytest, SQLAlchemy |
| `profiles/spans/P2-synthetic-20261128T052633Z-fbc6.jsonl` | the synthetic run's spans (joined to results.csv on `run_id`) |

Switches (environment):

| Variable | Effect |
|---|---|
| `PIPELINE_TIMERS=1` | turns spans on. Unset means a shared no-op object, with no file and no listener cost |
| `PIPELINE_PROFILE=<span name>` | also runs that span under pyinstrument, writing `profiles/pyinstrument/<span>_<run_id>.html`. The span gets `attrs.profiled=true` because its times include profiler overhead |
| `PIPELINE_RUN_ID` | the run id. It is set on first use and inherited by child processes, which write `<run_id>.<pid>.jsonl` |
| `PIPELINE_PROFILES_DIR` | output root (default `<repo>/profiles`) |
| `PIPELINE_PARENT_SPAN`, `PIPELINE_PARENT_SPAN_ID` | optional: a parent may set these for a child process so that its root spans attach to the parent's tree |

## 2. Fields per span (one JSON line each)

Times are stored with 6 decimals (µs). Printed trees and tables show ms below 1 s (for example
"2.35 ms") and s otherwise (for example "1.85 s").

| Field | Meaning | Unit |
|---|---|---|
| `run_id` | run identifier (join key to `results.csv`) | text |
| `flow` | first part of the root span name, or `flow=` given on the root | text |
| `span` | span name, `<flow>.<step>` | text |
| `parent` / `parent_id` | parent span name / id (`pid:n`); null for a root | text |
| `span_id`, `depth`, `pid` | own id, nesting depth (root 0), process id | text / count / id |
| `ts_start` | wall-clock start (`time.time()`), used to align processes | s since epoch |
| `wall_s` | elapsed time (`perf_counter`) | s |
| `self_s` | `wall_s` minus the children's `wall_s` | s |
| `cpu_s` | process CPU time (`process_time`, all threads of the process) | s (low precision on Windows, see 5) |
| `rss_mb` | resident set size at exit (psutil) | MiB |
| `d_rss_mb` | RSS at exit minus RSS at entry | MiB |
| `sql_n` / `sql_ms` | cursor executions and their time (an executemany counts once) **inclusive** | count / ms |
| `rows` | rows handled, from `count_rows(n)`, in **this span only** (no roll-up) | count |
| `llm_n` / `llm_ms` / `llm` | LLM HTTP attempts (retries count separately), their time, and counts per `provider:outcome` + `retries`, **inclusive** | count / ms / map |
| `enc_n` / `enc_texts` / `enc_ms` | encoder batches, texts in them, and their time, **inclusive** | count / count / ms |
| `idle_s` | waiting time reported with `mark_idle` (sleep, backoff, queue), **inclusive** | s |
| `attrs` | free attributes from `span(name, **attrs)`, plus `error` (exception class) and `profiled` | map |

Each file starts with one `meta` line: run id, pid/ppid, start time (UTC), Python, OS, CPU model,
physical and logical cores, `process_time_resolution_s` (reported), `process_time_tick_measured_s`,
`perf_counter_resolution_s`, `cpu_low_precision`, `env_lock_hash` (sha256 of the sorted
`name==version` list of the running interpreter, which goes into the `lock_hash` column) and
`profile_span`.

## 3. How spans nest and where the numbers go

```mermaid
flowchart TD
  subgraph PROC["one process (contextvars: the innermost open span)"]
    R["campaign.synthetic (root, depth 0)"]
    P["campaign.parse (depth 1)"]
    G["campaign.generate (depth 1)"]
    L["campaign.generate.load_facts (depth 2)"]
    S["campaign.generate.score (depth 2)"]
    X["campaign.explain (depth 1)"]
    R --> P
    R --> G
    G --> L
    G --> S
    R --> X
  end
  SQL["SQLAlchemy before/after_cursor_execute"] -->|"sql_n, sql_ms to every open span"| L
  SQL -.->|"inclusive"| G
  SQL -.->|"inclusive"| R
  ENC["encode_call(n, ms)"] -->|"enc_* to every open span"| S
  LLM["llm_attempt(provider, attempt, ms, outcome)"] -->|"llm_* to every open span"| P
  ROWS["count_rows(n)"] -->|"innermost span only"| L
  R -->|"root closes: flush"| J[("profiles/spans/run_id.jsonl")]
  CH["child process (inherits PIPELINE_RUN_ID)"] --> J2[("profiles/spans/run_id.pid.jsonl")]
  J --> REP["report.py: tree, C1 rows, waterfall PNG"]
  J2 --> REP
  REP --> CSV[("hpc/t5/results.csv")]
  REP --> PNG[("hpc/t5/figures/*_waterfall_*.png")]
```

Rules: `self_s` is exclusive. `sql_*`, `llm_*`, `enc_*` and `idle_s` are inclusive, so a parent
always holds at least the sum of its children. `rows` is exclusive. Spans are buffered in memory and
written when their root closes and at exit, so no file I/O happens inside a timed child span.
FastAPI runs sync routes and BackgroundTasks in a threadpool through anyio, which copies the
contextvars, so spans opened there nest under the request's span (inferred from anyio behaviour, to be
confirmed in P3).

## 4. SYNTHETIC demo: tree and waterfall

**SYNTHETIC.** Every duration is a `time.sleep`. The SQL is in-memory SQLite. The LLM and encoder
figures are passed to the helpers by hand, with the shared fake LLM's fixed 1.85 s scaled to 0.185 s.
It shows how the tool works, not how BrandBridge performs. Run `P2-synthetic-20261128T052633Z-fbc6`:

```
span                                                 wall       self       cpu*            sql           llm           enc       idle   rows
campaign.synthetic                              539.73 ms    0.63 ms    0.00 ms    3/  0.34 ms   3/390.00 ms   2/ 24.60 ms   10.00 ms      0
|- campaign.parse                               217.35 ms  217.35 ms    0.00 ms    0/  0.00 ms   2/205.00 ms   0/  0.00 ms   10.00 ms      0
|- campaign.generate                            136.22 ms    0.74 ms    0.00 ms    3/  0.34 ms   0/  0.00 ms   2/ 24.60 ms    0.00 ms      0
|  |- campaign.generate.load_facts               31.77 ms   31.77 ms    0.00 ms    1/  0.06 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms    200
|  |- campaign.generate.eligibility              15.20 ms   15.20 ms    0.00 ms    0/  0.00 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms    180
|  |- campaign.generate.score                    61.60 ms   61.60 ms    0.00 ms    0/  0.00 ms   0/  0.00 ms   2/ 24.60 ms    0.00 ms    180
|  `- campaign.generate.replace_scores           26.91 ms   26.91 ms    0.00 ms    2/  0.27 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms    180
`- campaign.explain                             185.53 ms  185.53 ms    0.00 ms    0/  0.00 ms   1/185.00 ms   0/  0.00 ms    0.00 ms      0
* cpu: low precision (process_time() ticks above 1 ms on this machine)
```

Reading it: the root's self time is 0.63 ms (the time between children). The planned sleeps match
the measured spans within about 2 ms (for example load_facts 30 ms of sleep plus a SELECT = 31.77 ms).
All cpu values are 0 because sleeping uses no CPU and the Windows CPU clock moves in 15.625 ms steps.

![SYNTHETIC span waterfall](../figures/P2_campaign_waterfall_P2-synthetic-20261128T052633Z-fbc6.png)

results.csv row: `P2_synthetic_demo`, wall_s 0.539725, flags `synthetic;cpu_low_precision(tick=15.62 ms)`.

## 5. Measured overhead (this laptop)

`hpc/profiling/bench_overhead.py`, 30 repeats. The disabled cases use 20,000 calls per repeat and the
enabled case 1,000. The time of the same loop without timers is subtracted. Run
`P2-overhead-20261128T052653Z-0e55`, 3 rows in results.csv.

| Case | p50 per call (µs) | p95 per call (µs) | Target |
|---|---:|---:|---|
| disabled, `with span(...)` | **0.747** | 1.384 | < 5 µs: met |
| disabled, `@spanned` function | **0.328** | 0.528 | < 5 µs: met |
| enabled, `with span(...)` (no SQL) | 69.505 | 135.818 | none; used to choose span granularity |

The test `test_disabled_cost_under_5_us` checks the same limit on every run. Most of the enabled
cost is the two psutil RSS reads (Windows `GetProcessMemoryInfo`). At about 70 µs, spans belong on
stages, not on per-creator loop bodies: `generate-all` today has 63,572 pairs (FLOW_MAP section 2),
so 63,572 spans would add about 4.4 s.

**CPU precision on Windows.** Python reports `process_time` resolution as 1e-07 s, but the
counter steps every **15.625 ms** (measured by busy-waiting until it moves, 5 of 5 steps = 15.625
ms). The spec said to flag cpu_s when the reported resolution is above 1 ms. Here the reported value would
never trigger the flag, so `spans.py` also measures the tick and sets `cpu_low_precision` when
either is above 1 ms. Every run on this laptop is flagged, and the tree marks the cpu column `cpu*`.
cpu_s of spans shorter than about 100 ms should not be read on Windows. P3 CPU numbers should come
from long spans or from the Linux runs.

## 6. Test results

`hpc/t5/.venv/Scripts/python -m pytest hpc/t5/tests -v` gave **40 passed in 5.04 s**. That is 18 P0
guard tests plus 22 P2 cases (15 test functions; `test_format_duration` has 8 parameter sets). The full log is in
`hpc/t5/reports/data/P2_pytest.txt`. The backend venv also passes 39, and skips the demo test because
matplotlib is not installed there, by design.

| Test | What it proves |
|---|---|
| `test_nesting_parent_depth_and_flow` | 3 levels: parent names and ids, depth, flow inherited from the root, `flow=` override |
| `test_self_time_excludes_children` | parent self = wall minus the child's wall (±2 µs). 6 decimals stored |
| `test_helpers_roll_up_to_open_spans_rows_stay_local` | llm/enc/idle inclusive, retries counted, rows not rolled up |
| `test_sqlalchemy_listener_counts_every_open_span` | listener counts at every open level, executemany = 1, nothing counted outside spans |
| `test_spanned_decorator_and_async` | decorator on sync and async functions, with attrs |
| `test_exception_is_recorded_and_reraised` | `attrs.error`, and the exception still propagates |
| `test_child_process_file_name` | `<run_id>.<pid>.jsonl` when another process owns the run |
| `test_meta_records_clock_resolution` | meta line holds the resolution, the measured tick, the flag and a 64-hex lock hash |
| `test_disabled_cost_under_5_us` | disabled `with span` and `@spanned` < 5 µs per call, no file written |
| `test_disabled_helpers_are_noops` | helpers do nothing when off; shared no-op object |
| `test_format_duration` (8 cases) | "2.35 ms", "999.00 ms", "1.00 s", "1.85 s", "-" for None |
| `test_rollup_and_percentiles` | per-name roll-up sums, p50 2.5, p95 3.85 (linear), edge cases |
| `test_results_csv_refuses_wrong_header` | never appends to a file without the C1 header |
| `test_synthetic_demo_tree_csv_and_waterfall` | demo → 8 spans, tree text, C1 row joined on run_id, PNG |
| `test_rule_a_database_url_is_dead` | Rule A still holds for these tests |

## 7. Problems and fixes

| # | Problem | Effect | Fix |
|---|---|---|---|
| 1 | Windows `process_time` reports 1e-07 s but ticks every 15.625 ms | a resolution-only check would never flag cpu_s | measure the tick too; flag when either is above 1 ms |
| 2 | Box-drawing tree characters fail on the cp1252 console | `UnicodeEncodeError` in report.py | ASCII tree (`|-`, `` `- ``) |
| 3 | The percentile helper rounded to 6 decimals | sub-µs overheads printed as 1.000 / 0.000 µs | no rounding in `percentile`; the first benchmark rows were deleted and the benchmark re-run |
| 4 | memray has no Windows wheel (sdist only) | `pip install` fails on this laptop | `memray==1.21.0; sys_platform != "win32"`, for the Linux runs only |
| 5 | Demo first passed an LLM attempt of 185 ms that was not slept | llm_ms larger than the span's wall | the demo's figures now match its sleeps; that run was deleted and re-run |
| 6 | Runs happen before the code is committed | git_sha alone would not identify the code | `git_dirty` flag added by report.py and the benchmark; these P2 rows carry it (code = the P2 commit) |

## 8. Use in P3 (next)

```
set PIPELINE_TIMERS=1                       # PowerShell: $env:PIPELINE_TIMERS = "1"
... run the instrumented flow ...           # prints nothing extra; writes profiles/spans/<run_id>.jsonl
hpc/t5/.venv/Scripts/python hpc/profiling/report.py <run_id> --item P3_<what> --setting "..." \
    --manifest-sha <manifest> --image-digest <digest> --figure-prefix P3_
```

Spans go in the code paths listed in FLOW_MAP section 5. The backend imports `hpc.profiling.spans`
only when the repo root is on `sys.path`; P3 decides how (a thin optional import in the backend, or
wrapping the scripts from `hpc/`).
