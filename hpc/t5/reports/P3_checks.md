# P3: fixed date (P3.0) and matching correctness checks (P3.1)

| | |
|---|---|
| Machine | i5-6300U, 2 cores / 4 threads, Windows 10 Pro; Docker VM 4 CPU / 7.7 GiB |
| Code | branch `Manjusha-Data-pipeline-workflow` at `48dca5b` = origin/main `a9f14a0` + T5 commits P0, P1, P2, P1b. **No app code changed** in P3 |
| Database | throwaway `127.0.0.1:56450/bb_t5_throwaway`, Alembic 0020, manifest `49291dad…` (dry runs, read-only connection); `bb_t5_checks` = a clone of it for the one check that writes |
| Workload | `hpc/t5/flows/workload_pin.json`: as_of 2026-11-28, 46 campaigns x 1,382 creators. The P3.1 checks use a fixed 3-campaign subset |
| LLM / encoder | not called (scoring reads stored vectors; no explanations in P3) |
| Harness packages | `freezegun==1.5.5`, `pyarrow==26.0.1`, installed into `backend/.venv` from `hpc/t5/requirements-t5-app.txt` (test/dev only) |

## 1. P3.0: where "today" is evaluated

I searched `backend/app` and `backend/scripts` for `date.today()`, `datetime.now(`, `utcnow(`,
`CURRENT_DATE`, `now()` and `func.now`.

| Path | file:line | Expression | Python or SQL | What it decides |
|---|---|---|---|---|
| generate-all | `backend/scripts/discovery.py:97` | `today = datetime.now(UTC).date()` | Python, then a bound parameter | `list_opportunity_candidates(today)`: which pinned campaigns are live; the rest are skipped as `not_live` |
| (all paths) live filter | `backend/app/repositories/campaign_repo.py:54-65` | `ends_on IS NULL OR ends_on >= :as_of` | SQL, but `as_of` comes from Python | the live campaign set |
| (all paths) campaign facts | `backend/app/services/eligibility_v4.py:281` | `CampaignFacts.today = field(default_factory=lambda: datetime.now(UTC).date())` | Python | rule windows (R9 lookback, R12/R13 dates, month start) when no `today` is passed |
| (all paths) creator facts | `backend/app/services/eligibility_v4.py:1315,1332` | `now = datetime.now(UTC)`; `today = now.date()` | Python | **active rates** (`effective_from/to`), account verification, deal window. **Ignores the `today` argument** |
| (all paths) account verification | `backend/app/services/pair_scoring.py:130`, `discovery.py:370,419` | `accounts_for(ids, now=datetime.now(UTC))` → `match_repo.is_verified` | Python comparison (`expires > now`) | whether an OAuth account counts as verified |
| confirm (A4) | `discovery.py:1451` `generate_after_confirm` → `:731` `generate_for_campaign(today=None)` | default `today` | Python | as the campaign facts above |
| opportunities refresh (B5) | `discovery.py:1201` `refresh_for_creator` | `today = today or datetime.now(UTC).date()` | Python | the live campaigns she is scored against |
| Opportunities page | `discovery.py:1240` `opportunities_for_user` | `datetime.now(UTC).date()` | Python | which stored rows are still live |
| exclusions page | `discovery.py:964` `exclusions` → `_live_run` → `eligibility_run` | default `today` | Python | the detail text of the page's rows (live rules) |
| (legacy) `opportunity.py:149` | `suggest_for_user` | `as_of=datetime.now(UTC).date()` | Python | not on the v2 path |
| SQL `now()` | `document_repo.py:46` (`updated_at=func.now()`); model `server_default=now()` columns | — | SQL | insert/update timestamps only; **never read by matching** |

**Result.** Every date or time the matching code acts on is computed in Python. SQL only
receives it as a bound parameter, so the user's "Python-only" branch applies: the clock can be
frozen in the harness, with no app change. A narrower `today=` argument would **not** have been
enough, because `creator_facts` and `accounts_for` read `datetime.now()` themselves
(`eligibility_v4.py:1315`).

### Fix: freeze the date in the harness

`hpc/t5/checks/common.py` `frozen_date(as_of)` works like this:
- `freezegun.freeze_time(f"{as_of}T12:00:00Z", tick=True)`, so the date is the pin's and the clock
  ticks in real time;
- then it **puts back the real `time.monotonic` / `perf_counter` (and `_ns`)**.

The reason for the second step is measured on this laptop:

| Call | Real (µs/call) | Under freezegun (µs/call) |
|---|---:|---:|
| `time.monotonic()` | 0.558 | 16.825 |
| `time.perf_counter()` | 0.245 | 15.219 |
| `datetime.now(UTC)` | 1.302 | 6.273 |

A 60x slower `perf_counter` would distort every span and SQL timer. `monotonic` also drives the
10 s confirm deadline. Only `datetime.now` / `date.today` stay patched, at about 5 µs per call;
they are called a handful of times per run, not per pair.

```mermaid
flowchart LR
  PIN["workload_pin.json<br/>as_of 2026-11-28, 46 IDs"] --> H["asof.py / same_*.py<br/>frozen_date(as_of)"]
  H -->|"datetime.now, date.today = as_of"| APP["app code on main<br/>(unchanged)"]
  H -->|"perf_counter, monotonic = real"| T["spans, 10 s deadline"]
  APP --> G["scripts.discovery generate-all<br/>--campaign ID x 46"]
  G --> DB[("throwaway 0020<br/>read-only connection")]
```

### Proof

`asof.py probe` evaluates what generate-all evaluates first. It runs the script's own expression
`datetime.now(UTC).date()` and then `list_opportunity_candidates(today)`.

| Frozen date | Script's `today` | Live campaigns | Pinned live | Pinned not live | Live set = pin |
|---|---|---:|---:|---:|---|
| **2026-11-28 (pin)** | 2026-11-28 | **46** | **46** | **0** | **yes** |
| 2026-11-25 | 2026-11-25 | 54 | 46 | 0 | no (8 more) |
| 2026-12-05 | 2026-12-05 | 17 | 17 | 29 | no |

These match the P1 counts by date, so the frozen clock is what decides `today`.

`asof.py run` then ran the real `generate-all --campaign <46 pinned IDs>` as a dry run under the
frozen pin date:

| Field | Value |
|---|---|
| live_campaigns / campaigns scored / not_live / skipped | **46 / 46 / 0 / 0** |
| pairs (candidates) | 63,572 (= 46 x 1,382) |
| eligible / review / excluded | 5,647 / 17,085 / 40,840 |
| would write: campaign rows + creator rows | 8,314 (≤ 8,725 bound from P1b), of which creator top-3 rows 3,782 |
| script seconds | 522.7 s (outer) |
| per campaign p50 / p95 / max (s) | 10.00 / 17.36 / 23.0 |
| campaigns above the 10 s confirm deadline | 23 of 46 (pre-PR62: 38 of 46) |

![sorted seconds](../figures/P3_generate_dryrun_sorted_seconds.png)

These timings are indicative only. They were taken with no spans, and **pytest and ruff ran
during this run** (CPU contention), which likely produced the 23.0 s outlier. P4 measures it
properly with spans and nothing else running.

## 2. P3.1: the correctness checks

All four checks share one harness, `hpc/t5/checks/common.py`. Each check works the same way:
- **`dump`** writes `hpc/t5/checks/ref/<name>.parquet` plus a `<name>.json` sidecar. The sidecar
  holds the rows, keys, tolerance, as_of, campaigns, manifest SHA, git SHA, build seconds and
  the parquet sha256.
- **`compare`** builds the frame again and compares it with the reference: same key set, no
  duplicates, floats within tolerance, everything else exact. It exits 1 on any difference.
- **`compare --tamper`** changes ONE value of the new frame first; that is the deliberate-fail
  demo.

**Subset.** The checks use the 3 pinned campaigns with the smallest sha256(id): a fixed rule that
does not depend on size. `--campaigns 46` gives the full pin (for P6).

**What a dump holds.** A dump never holds a creator ID: `creator_key = sha256(id)[:16]`. Evidence,
components, rule detail and exclusion JSON are stored as sha256 digests (they can hold handles or
captions). The dumps hold no names, emails or rows of personal data.

| Check | What it compares | Rows (subset) | Tolerance | Database | Gates (items it must pass for) |
|---|---|---:|---|---|---|
| `same_scores` | **every** pair of a dry run, not only stored rows. Keyed by (campaign, creator, direction); compares status, eligibility_status, scored, Sb, Sc, Sr and rank. B2C rank = full-ranking position; C2B rank = creator's Opportunities order over the subset | 8,292 (4,146 pairs x 2 directions) | Sb/Sc/Sr equal at 5 dp (abs ≤ 5e-6, i.e. identical `Numeric(6,5)` values); rest exact | throwaway, read-only | M1 (scoring), M2 (fact loading), any change to generate |
| `same_exclusions` | every (pair, rule) outcome, with a digest of the detail text; per campaign the summary exclusion list (digest, built with the app's `match_storage.exclusion_list`) and creators per rule and outcome | 53,976 | exact | throwaway, read-only | any rule / eligibility change, the exclusions page |
| `same_stored` | after `generate-all --apply` on the subset: the top-200 `match_scores` rows (B2C), the creator top-3 rows (C2B), and `match_campaign_summaries` (counts, top-20 Sr, exclusion list). Evidence/components JSON go in as digests; `id`, `run_id` and `computed_at` are left out | 1,680 (312 B2C + 1,365 C2B + 3 summaries) | scores exact at 5 dp; versions, final_rank, JSON digests exact | **`bb_t5_checks` clone** (refused elsewhere) | M3 (COPY, summary write), anything that changes stored rows |
| `same_opportunities` | the Opportunities list of 5 fixed pool creators (smallest sha256(id)). It comes from the app's own `refresh_for_creator(dry_run=True)` over all 46 live campaigns: campaign IDs, order, Sb/Sc/Sr, status, in top 3 | 230 (5 x 46) | scores at 5 dp; IDs, order, status exact | throwaway, read-only | flow B5, creator top-3, creator-side M1/M2 |

```mermaid
flowchart TD
  R["dump on the unchanged code<br/>ref/name.parquet + .json<br/>(git SHA, manifest SHA, as_of)"] --> C["make ONE change<br/>(an M item)"]
  C --> N["compare: rebuild on the changed code<br/>same pin subset, same frozen date"]
  N --> Q{"keys, statuses, ranks equal<br/>and scores within 5e-6?"}
  Q -->|"PASS (exit 0)"| K["keep the change<br/>record timing in results.csv"]
  Q -->|"FAIL (exit 1): missing / extra / mismatches"| V["revert, or fix and compare again"]
  V --> C
  K --> R2["next change starts from the kept code<br/>(new dump only if a change is meant to move results)"]
```

### Capture hook

You asked for "a small hook so a dry run can dump all pairs (behind an env flag, default off)".
I did that **in the harness, not in the app**:
- `hpc/t5/checks/capture.py` `capture()` wraps `PairScoringService.score_campaign` /
  `score_creator` only inside its `with` block, and restores them afterwards (there is a test for
  that).
- It is off unless a check enters the block, so no app file changed and no env flag sits in
  production code.
- If you prefer the hook in the app (an env flag read by `pair_scoring.py`), that is a small app
  change and needs your yes.

## 3. Demo: old vs old passes, one changed value fails

| Check | Dump (s) | Old vs old | Rows ref / new | Max abs diff | Tampered value | Tampered result |
|---|---:|---|---|---|---|---|
| `same_scores` | 41.6 | **PASS** (exit 0), 50.2 s | 8,292 / 8,292 | 0.0 | Sb 0.92752 → 0.92758 | **FAIL** (exit 1): `{"sb": 1}` |
| `same_exclusions` | 33.7 | **PASS**, 33.7 s | 53,976 / 53,976 | — | outcome PASS → `PASS#tampered` | **FAIL**: `{"outcome": 1}` |
| `same_opportunities` | 7.5 | **PASS**, 8.1 s | 230 / 230 | 0.0 | Sb 0.81771 → 0.81777 | **FAIL**: `{"sb": 1}` |
| `same_stored` | 37.0 | **PASS**, 38.5 s | 1,680 / 1,680 | 0.0 | Sb 0.95007 → 0.95013 | **FAIL**: `{"sb": 1}` |

Notes on the demo:
- `same_stored`'s dump wrote into an empty clone, and its compare re-applied over those rows.
  Both gave the same rows, so the write is idempotent.
- The throwaway itself still has 0 `match_scores` and 0 summaries, so its manifest stays 49291dad.
- The full outputs are in `hpc/t5/reports/data/P3_<check>_{old_vs_old,tampered}.json`.
- Unit tests (no database, Rule A): `hpc/t5/tests/test_checks.py`, 11 tests, covering:
  - pass and tamper-fail;
  - inside and beyond tolerance;
  - missing, extra and categorical changes, and null → number;
  - the parquet round trip;
  - creator_key;
  - the subset rule;
  - the frozen date with real timers;
  - the read-only URL;
  - the capture restore.

![check seconds](../figures/P3_check_build_seconds.png)

## 4. Deferred to 1 Dec

`same_chunks`, `same_vectors`, `same_top10` and `same_predictions` (C3b ingest, E5 vectors,
search top-10, worker predictions) are **not** written yet. They need the encoder/worker runs,
which come later.

## 5. results.csv rows added (13)

| item | setting | wall_s (s) | p50_s / p95_s (s) | flags |
|---|---|---:|---|---|
| P3_0_generate_all_dryrun_frozen_date | 46 pinned, dry run, frozen 2026-11-28 | 522.7 | 10.005 / 17.357 per campaign | dry_run; read_only_connection; no_spans; **contended**; over_10s=23/46 |
| P3_1_same_scores | dump / old vs old / tamper | 41.6 / 50.2 / 34.2 | — | check_run; checks_code_uncommitted |
| P3_1_same_exclusions | dump / old vs old / tamper | 33.7 / 33.7 / 33.1 | — | same |
| P3_1_same_opportunities | dump / old vs old / tamper | 7.5 / 8.1 / 9.1 | — | same |
| P3_1_same_stored | dump / old vs old / tamper | 37.0 / 38.5 / 36.2 | — | same; bb_t5_checks clone |

All rows have git `48dca5b…` and manifest `49291dad…`. CPU and RSS were not captured: these are
check runs, not baselines.

## 6. Problems and fixes

| # | Problem | Fix |
|---|---|---|
| 1 | freezegun's fake `perf_counter`/`monotonic` cost 15–17 µs per call (60x) | `frozen_date` restores the real timers after freezing; tested (`test_frozen_date_freezes_the_date_but_not_the_timers`) |
| 2 | A `today=` argument would not cover `creator_facts` / `accounts_for`, which call `datetime.now()` themselves | freeze the clock instead of adding an argument (no app change) |
| 3 | Capturing all 63,572 pairs of the 46-campaign run would keep them all in memory | the P3.0 run uses `keep=False` (counts only); the checks capture 3 campaigns |
| 4 | `same_stored` must write, which would change the throwaway's manifest | it runs only on `bb_t5_checks` (`CREATE DATABASE … TEMPLATE bb_t5_throwaway`, 18 s, `make_checks_db.sh`); it refuses any other database |
| 5 | Dry runs should provably not write | `app_db(read_only=True)` adds `default_transaction_read_only=on` to the connection |
| 6 | `test_spans.py::test_self_time_excludes_children` failed once (a 20 ms sleep measured 71 ms) while the 46-campaign run loaded both cores | re-run on an idle machine: pass; it is a timing test, flaky under load (noted, not changed) |
| 7 | The 46-campaign timing is contended by my own pytest and ruff runs | flagged `contended`; P4 repeats it idle with spans |
| 8 | ruff I001 (import order) in 3 new files | `ruff --fix` |
| 9 | `ruff check hpc/t5` found 3 older findings in committed T5 files: E402 in `db/manifest.py` and `db/workload_counts.py`, B905 in `figures/make_p0_figure.py` | `# noqa: E402` (the import must follow the `sys.path` insert); `zip(..., strict=True)`. P0 figure re-rendered byte-identical |

## 7. How to run

```bash
cd backend
export DATABASE_URL=<throwaway URL>            # never printed; guard.py checks it
../backend/.venv/Scripts/python ../hpc/t5/checks/asof.py probe --date 2026-11-28
../backend/.venv/Scripts/python ../hpc/t5/checks/asof.py run   # all 46, dry run, ~9 min
../backend/.venv/Scripts/python ../hpc/t5/checks/same_scores.py dump     # before a change
../backend/.venv/Scripts/python ../hpc/t5/checks/same_scores.py compare  # after it
bash ../hpc/t5/checks/make_checks_db.sh        # (re)make the clone for same_stored
DATABASE_URL=<clone URL> ../backend/.venv/Scripts/python ../hpc/t5/checks/same_stored.py compare
```

`hpc/t5/checks/run_demo.sh` runs dump, old vs old and tamper for all four checks. It reads
`THROWAWAY_URL` and `CHECKS_URL` from the environment.
