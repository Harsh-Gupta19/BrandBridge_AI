# match.score sub-timers: rules, features, weighted sum

Machine: **i5-6300U, 2 cores / 4 threads, Windows 10** (this laptop). Throwaway DB
`bb_t5_throwaway` (manifest `49291dad…`), frozen as_of **2026-11-28**, encoder revision
`fd1525a9` untouched, `PIPELINE_TIMERS=1`.

> **All timings in this report are smoke (1 repeat) and CONTENDED.** Before timing, the Python
> process list showed a `pytest -k "rag or knowledge"` run from a second checkout of the repo
> (pid 3944), using about 0.7 of a core with host CPU load at 100%. It was not stopped. The same
> 3-campaign smoke run took **71.1 s** here, against **31.1 s** idle earlier today. Use the shares
> and per-pair ratios, not the absolute seconds. The idle baseline comes later (P4).

## 1. What was added

`match.score` (the loop over pairs in `PairScoringService.score_campaign`) now carries accumulated
sub-timers as span attributes. There is no per-pair span. A `StageClock` adds the time since its
previous lap to a named bucket. The span gets `<bucket>_s` (seconds summed across pairs) and
`<bucket>_n` (pairs that reached that lap).

```mermaid
flowchart LR
    S["match.score span<br/>stage_clock(sp)"] --> P{"for each pair:<br/>PairEngine.score(..., clock)"}
    P --> R["rule evidence + info notes<br/><b>lap rules</b>"]
    R --> X{"excluded?"}
    X -- yes --> E["versions, intent,<br/>excluded PairResult<br/><b>lap excluded</b>"]
    X -- no --> F["versions, intent, price,<br/>profile sim, 14 signals<br/><b>lap features</b>"]
    F --> W["weights x values, fsum,<br/>reciprocal, gate, PairResult<br/><b>lap weighted_sum</b>"]
    E --> P
    W --> P
    P -- done --> A["sort; span.set(rules_s, features_s,<br/>weighted_sum_s, excluded_s, *_n)"]
```

| Bucket | Starts at | Ends at | Pairs |
|---|---|---|---|
| `rules` | previous lap (the previous pair's end, or loop start) | after the rule-evidence / info loop | all |
| `features` | `rules` lap | after the 7 brand + 7 creator signals | scored |
| `weighted_sum` | `features` lap | after the weighted features, Sb/Sc/Sr, gate, `PairResult` | scored |
| `excluded` | `rules` lap | after the excluded `PairResult` | excluded |

**Deviations from the request, for review:**
- **Laps per pair: 3 for a scored pair, 2 for an excluded one, not 2.** Each lap is one
  `perf_counter` call; the start of a pair reuses the previous pair's last lap. Measured cost:
  **0.98 µs per lap** (contended), so at most 3 µs per pair against 1,800–13,000 µs of scoring per
  pair: **at most 0.17%**.
- **An extra `excluded` bucket.** Excluded pairs never reach features or the weighted sum. Without
  this bucket their post-rules time would land in `rules` or be lost.
- **The `features` bucket starts before the signals.** It includes the versions block, objective and
  intent computed before the excluded branch, because the app code computes them there and the
  laps don't reorder code.
- **The loop overhead between pairs falls into `rules`.** That covers the deadline check, append
  and dict iteration, carried from the previous lap.
- **`score_creator` (Opportunities) gets no sub-timers.** Its loop also runs the rules and pool
  per campaign outside the engine, so carried laps would mislabel them. Its `match.score` span
  stays as before (`includes="rules,pool"`).

## 2. App lines changed

| File:line | Change | Why |
|---|---|---|
| `backend/app/core/profiling.py:33` | `StageClock` (lap, totals, counts, attrs) | accumulates buckets; looks up `time.perf_counter` on each call so the harness's real-timer restore under freezegun applies |
| `backend/app/core/profiling.py:59` | `stage_clock(sp)` | yields None unless timers are on (backend image: always None); sets the attrs on the span at exit |
| `backend/app/services/pair_engine.py:300` | `score(..., clock=None)` keyword-only | the engine stays pure; no caller changes |
| `backend/app/services/pair_engine.py:315/355/383/408` | `if clock is not None: clock.lap(...)` ×4 | the lap positions above; the excluded and scored returns now bind `result` first |
| `backend/app/services/pair_scoring.py:264,271` | `with span("match.score") as sp, stage_clock(sp) as clock:` and `clock=clock` | the only caller with sub-timers |
| `hpc/t5/instrument.py:334` | rebind `shim._enabled` | for when the shim was imported before hpc/ was on the path |

`git diff -w --stat backend/app`: 3 files, +70 / −8 (`profiling.py` +46/−1, `pair_engine.py` +20/−4,
`pair_scoring.py` +4/−3).

## 3. Proof nothing changes

| Check | Setting | Result | Rows | Mismatches | Max abs diff | Build (s) |
|---|---|---|---|---|---|---|
| `same_scores compare` | timers on, 57 wrappers + sub-timers, 3-campaign subset, read-only | **PASS** | 8,292 | 0 | Sb 0, Sc 0, Sr 0 | 95.2 (contended) |
| `test_pair_engine.py` | Rule A (dead local `DATABASE_URL`) | **32 passed** (2 new) | – | – | – | 2.2 |

The new tests check that a clock never changes a result (same JSON with and without one), that
each stage laps once per pair (excluded: `rules` and `excluded`), and that `stage_clock` is off
without timers. Report: `reports/data/subtimers_same_scores_timers_on.json`.

## 4. Smoke run (contended)

Run `generate-smoke-20261128T094403Z-9cb5`: 3 pinned campaigns, dry run, 71.10 s, 20 spans.
Coverage: generate_all 1.2% uncovered, each `match.generate` 0.5–0.7% (limit 5%, all OK). Tree:
`reports/data/subtimers_smoke_tree.txt`.

| Campaign | match.score (s) | Pairs scored / excluded | rules (s) | features (s) | weighted_sum (s) | excluded (s) | unlapped (s) |
|---|---|---|---|---|---|---|---|
| 1 | 7.410 | 609 / 773 | 0.852 | 2.954 | 0.549 | 3.047 | 0.009 |
| 2 | 2.559 | 667 / 715 | 0.981 | 0.893 | 0.283 | 0.391 | 0.011 |
| 3 | 8.968 | 89 / 1,293 | 1.585 | 0.587 | 0.038 | 6.756 | 0.003 |
| **all 3** | **18.937** | 1,365 / 2,781 | **3.418 (18.0%)** | **4.434 (23.4%)** | **0.869 (4.6%)** | **10.194 (53.8%)** | 0.022 (0.1%) |

"unlapped" is `match.score` wall minus the four buckets: the final sort plus the tail after the
last lap.

| Campaign | rules (µs/pair) | features (µs/scored pair) | weighted_sum (µs/scored pair) | excluded (µs/excluded pair) |
|---|---|---|---|---|
| 1 | 617 | 4,850 | 901 | 3,941 |
| 2 | 710 | 1,339 | 424 | 547 |
| 3 | 1,147 | 6,593 | 423 | 5,225 |

![match.score split](../figures/subtimers_match_score_split.png)

### What it shows (to confirm on the idle baseline)

- **The weighted sum itself is cheap:** 4.6% of `match.score`, about 0.4–0.9 ms per scored pair.
- **Excluded pairs cost more than all scored work in this subset:** 10.2 s of 18.9 s. Their
  bucket is the code that runs before the excluded branch (versions, objective, intent) plus
  building the excluded result.
- **Per-pair cost varies about 10× between campaigns** in the same buckets (campaign 2: 547 µs
  per excluded pair; campaign 3: 5,225 µs). So the cost depends on the campaign, for example the
  brief or the number of evidence items, not on the creator count.
- **For M1:** look at that pre-branch work, and at whether excluded pairs need the full result.
  This is a hypothesis; the next step is a pyinstrument profile of `match.score` (spans already
  support `profile_span`) on an idle machine.

### Recorded finding and constraint (decided 2026-11-28)

**Excluded pairs take about 54% of `match.score`** (10.19 s of 18.94 s on the 3-campaign smoke
subset, contended). Any later optimisation of this path must:

| May skip for excluded pairs | Must keep for excluded pairs |
|---|---|
| feature signals, the weighted sum, gate, and the pre-branch work used only by scored pairs | **every rule outcome**: the full rule evaluation, because the campaign summary stores all failed rules per excluded creator |

A change that skips or reorders rule evaluation for excluded pairs is acceptable only if
`same_exclusions` still passes, together with `same_scores` and `same_stored`.

## 5. Results rows (results.csv)

| item | wall (s) | cpu (s) | RSS (MB) | flags (short) | run_id |
|---|---|---|---|---|---|
| `subtimers_smoke_generate_all` | 71.10 | 47.03 (low precision) | 276.3 | dry_run; frozen_date; **contended**; smoke; git_dirty | generate-smoke-20261128T094403Z-9cb5 |
| `subtimers_check_same_scores` | 95.17 | – | – | check_run; pipeline_timers=1; **contended**; git_dirty | check-20261128T094153Z-133f |

## 6. How to run

```bash
cd backend
export DATABASE_URL=<throwaway URL>      # never printed; guard.py checks it
PIPELINE_TIMERS=1 .venv/Scripts/python ../hpc/t5/checks/same_scores.py compare --report ../hpc/t5/reports/data/subtimers_same_scores_timers_on.json
PIPELINE_TIMERS=1 .venv/Scripts/python ../hpc/t5/smoke_generate.py --campaigns 3 --out ../hpc/t5/reports/data/subtimers_smoke.json
cd .. && hpc/t5/.venv/Scripts/python hpc/t5/figures/make_subtimer_figures.py
```
