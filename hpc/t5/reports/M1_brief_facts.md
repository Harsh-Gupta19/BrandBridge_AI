# M1a + M1b: read the brief once per campaign, build creator facts once per run

Hardware: **Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB
RAM, Windows 10, plugged in, High performance.** Core-seconds use the 4 logical threads. Code:
base origin/main **9ec2b6d** (frozen), M1a `73494f5`, M1b `bdcee77`; Alembic 0021; data manifest
`49291dad…`. Both changes sit behind flags that are **off by default**: with the flags off the
code path is the one the baseline measured.

All timings in this report are **smoke** (one run per side, 3 campaigns, not idle-gated) unless
marked otherwise. The idle measurement is tonight's `after_m1` run (section 8).

| Item | Flag | What changes | Gate | Smoke effect (3 campaigns) |
|---|---|---|---|---|
| **M1a** | `T5_BRIEF_ONCE=1` | the campaign brief's intents are read once per campaign, not once per pair | four checks **PASS**; 2 unit tests | `read_intents` **1,382 → 1** call per campaign; `match.score` 9.24 → 3.72 s |
| **M1b** | `T5_FACTS_ONCE=1` | the creators' campaign-independent facts are loaded once per generate-all run, not once per campaign | four checks **PASS** (both flags on); 1 unit test | `load_facts` on later campaigns **3.0 → 0.05 s**; SQL per campaign **16 → 9** (`load_facts` 12 → 5); peak RSS 306 → 271 MB |

## 1. Design

```mermaid
flowchart TD
  subgraph GA["generate-all run (scripts/discovery.py), one DiscoveryService"]
    C1["campaign 1"] --> LF1["load_facts: campaign facts (3 queries)<br/>+ build CreatorFactsCache once (M1b)<br/>+ deals, competitor posts (per campaign)"]
    Cn["campaigns 2..46"] --> LFn["load_facts: campaign facts<br/>+ reuse the cache (M1b)<br/>+ deals, competitor posts (per campaign)"]
    LF1 --> R["rules"] --> F["features"] --> S["score: wanted_intents once (M1a),<br/>copied into each pair"]
    LFn --> R
    S --> W["write / dry run"]
  end
  subgraph REQ["confirm request (PUT CHECK_BRIEF), exclusions page (E8)"]
    Q["one campaign, request-scoped service"] --> QL["load_facts: no cache (M1b off by design)"]
    QL --> QS["score: wanted_intents once (M1a applies)"]
  end
```

**M1a** (`app/services/pair_scoring.py:score_campaign`, `app/services/pair_engine.py:score/_intent`):
`score_campaign` calls `wanted_intents(objective, brief, settings)` once when the flag is on and
passes the result to `PairEngine.score(..., wanted=...)`; `_intent` gives each pair **its own
copies** (`dict(...)`, new lists), so a result that is later changed never touches the shared
value. Both generate-all and the confirm request go through `score_campaign`, so M1a helps both.
`score_creator` (one creator × many campaigns) reads each brief once already and is unchanged.

**M1b** (`app/services/eligibility_v4.py`): `EligibilityV4Service.enable_run_cache()` is called
only by `scripts/discovery.py generate-all` (via `DiscoveryService.use_run_facts_cache()`), when
`T5_FACTS_ONCE=1`. The first `creator_facts(campaigns)` of the run builds a `CreatorFactsCache`;
later campaigns reuse it. A request (confirm, exclusions) creates its own service and never
enables it: **no cross-request cache, so no stale facts there. M1b does not help a single-campaign
confirm**: the confirm request loads facts for one campaign only.

## 2. What M1b caches and why it is safe

| Fact | Source | In the cache? | Why |
|---|---|---|---|
| discoverable creator list (1,382) | `CreatorRepository.list_discoverable` | yes | campaign-independent |
| social accounts + latest snapshots | `MatchRepository.accounts_for(ids, now)` | yes | campaign-independent (uses "now") |
| availability blocks | `CreatorRepository.availability_for` | yes | campaign-independent |
| rate cards (active on today's date) | `CreatorRepository.active_rates_for` | yes | campaign-independent (uses "today") |
| preferences, bundles, negotiations | `preferences_for`, `active_bundles_for`, `negotiations_for` | yes | campaign-independent |
| content summary (`content_analysis.output01`) | creator profile | yes, as JSON text | campaign-independent; a dict is mutable, text is not |
| **signed deals** | `signed_deals_for(ids, since=campaign start − 366 days)` | **no**: queried per campaign | the window depends on the campaign |
| **competitor posts** | `competitor_posts(ids, since=…, handles=…)` | **no**: queried per campaign | the campaign's competitors and lookback |
| campaign facts | `campaign_facts` | **no** | it is the campaign |

**Nothing the run writes is in the cache.** generate-all writes only `match_*` tables; the
cache holds none of them.

**"now" once per run.** Without the cache, every campaign takes its own `now` (accounts: the
latest snapshot up to now; rates: active on now's date). With the cache, `now` is taken once when
it is built (`CreatorFactsCache.now_iso`). Under the frozen clock of the T5 runs this changes
nothing (the four checks pass). In a live run it could differ only if the run crossed midnight
(a rate starting or ending that day) or a new snapshot arrived during the run; a generate-all
run takes ~3–6 minutes.

**Immutability.** The cache is two frozen dataclasses (`CreatorFactsCache`, `CachedCreator`)
holding tuples of the already frozen fact types (`Rate`, `Bundle`, `Account`, `Block`,
`Negotiation`) and the content summary as JSON text. Each campaign gets new `CreatorFacts`
objects with **new lists** and a freshly parsed summary, so scoring can change its own copy but
never the cache. Checked twice:

| Check | Where | Result |
|---|---|---|
| value fingerprint (sha256 of the frozen tree's `repr`) before vs after scoring 3 campaigns | unit test `test_run_facts_cache_changes_no_result_is_never_modified_and_pickles` (in-memory SQLite) | equal |
| the same, on the real 1,382-creator pool, 3 smoke campaigns | `smoke_m1b_after` | equal (`6d997625…a21955d` before and after) |
| results with the cache = results without it, every pair of 3 campaigns | unit test | equal |

Pickle **bytes** are not used as the fingerprint: they also depend on how objects are shared in
memory, and a first attempt showed different bytes for unchanged values. The value comparison
(field by field) found no change; the fingerprint now hashes values only.

**M2-ready.** The cache is one self-contained object: plain values, frozen dataclasses and
tuples; no session, ORM object or open handle; `now` is ISO text, so no test-clock type is inside
(checked: no `freezegun` in the pickle). A process pool can send it to each worker once, in the
pool initializer.

| Cache measure (smoke, 1,382 creators) | Value |
|---|---|
| Build time (first campaign) | 4.10 s |
| Pickled size | **4.78 MB** |
| Pickle / unpickle time (best of 3) | **0.38 s / 0.49 s** |
| Round trip | equal values, equal fingerprint |

## 3. Correctness checks (against the baseline references)

| Check | M1a (`T5_BRIEF_ONCE=1`) | M1a + M1b (both flags) |
|---|---|---|
| same_scores | **PASS** | **PASS** |
| same_exclusions (every rule outcome kept) | **PASS** | **PASS** |
| same_opportunities | **PASS** | **PASS** |
| same_stored | **PASS** | **PASS** |
| backend unit suite (Rule A: dead local DATABASE_URL) | 1,687 passed, 38 skipped, 5 failed | 1,688 passed, 38 skipped, 5 failed |
| T5 tests | 65 passed, 1 skipped | 65 passed, 1 skipped |

The 5 failures are the same as on the frozen base before M1 (2 known Output02/03 tests, 3 PR #64
RAG tests; `sync_main_pr64.md`). With both flags on, the four checks themselves ran faster
(same_scores 33 s vs 48 s with M1a only), because they run generate-all.

## 4. Smoke results (3-campaign subset, generate-all dry run)

| Run | Flags | Total (s) | load_facts per campaign (s) | SQL per campaign | `read_intents` per campaign | match.score, 3 campaigns (s) | Peak RSS (MB) |
|---|---|---|---|---|---|---|---|
| `smoke_m1a_before` | none | 37.61 | 3.86 / 3.84 / 4.04 | 16 / 16 / 16 | 1,382 | 9.24 | 305.3 |
| `smoke_m1a_after` | M1a | 31.82 | 3.63 / 3.93 / 4.57 | 16 / 16 / 16 | **1** | **3.72** | 306.3 |
| `smoke_m1b_before` | M1a | 24.72 | 2.92 / 3.00 / 3.63 | 16 / 16 / 16 | 1 | 2.80 | 306.1 |
| `smoke_m1b_after` | M1a + M1b | **20.02** | 4.57 / **0.05** / **0.06** | 16 / **9** / **9** | 1 | 2.31 | **270.9** |

(The M1a rows' load_facts values are read from their span trees; the M1a smoke script did not yet
record them in its JSON.) The first campaign of `smoke_m1b_after` pays the cache build (load_facts 4.57 s, of which 4.10 s
is the build); every later campaign takes ~0.05 s with 5 statements (campaign facts 3, deals 1,
competitor posts 1) instead of 12. Peak RSS went **down** by 35 MB: the cache holds compact
frozen tuples, and the per-campaign ORM rows are no longer loaded. Run-to-run noise between the
two "M1a" runs (31.8 vs 24.7 s total) is large: these are smoke numbers.

Span trees, `smoke_m1b_before` (M1a only) and `smoke_m1b_after` (both flags); wall, self, CPU,
SQL statements / ms:

```
smoke_m1b_before
discovery.generate_all     24.72 s   cpu 20.77 s   53 SQL /  3.43 s
|- match.generate           8.29 s                 16 SQL /  1.14 s
|  |- match.load_facts      2.92 s                 12 SQL /  941 ms
|- match.generate           6.18 s                 16 SQL /  1.01 s
|  |- match.load_facts      3.00 s                 12 SQL /  821 ms
|- match.generate           7.99 s                 16 SQL /  956 ms
|  |- match.load_facts      3.63 s                 12 SQL /  928 ms

smoke_m1b_after
discovery.generate_all     20.02 s   cpu 17.11 s   39 SQL /  1.93 s
|- match.generate          10.28 s                 16 SQL /  1.20 s
|  |- match.load_facts      4.57 s                 12 SQL /  1.02 s   (builds the cache)
|- match.generate           3.73 s                  9 SQL /  314 ms
|  |- match.load_facts     50.38 ms                 5 SQL /   22 ms
|- match.generate           3.59 s                  9 SQL /   49 ms
|  |- match.load_facts     55.54 ms                 5 SQL /   24 ms
```

Full trees: `data/smoke_m1a_before_tree.txt`, `smoke_m1a_after_tree.txt`,
`smoke_m1b_before_tree.txt`, `smoke_m1b_after_tree.txt`.

![smoke stages](../figures/m1_smoke_stages.png)

## 5. Amdahl estimate vs the report's projection (~2×)

Inputs are all measured: baseline stage p50s (`BASELINE.md` §4), M1a's share of `match.score`
from the pyinstrument profile (13.56 of 25.82 s = 52.5%), and M1b's load_facts from the smoke
(first campaign 4.57 s, later ones 0.053 s).

| Stage (46 campaigns) | Baseline p50 (s) | Projected (s) | Basis |
|---|---|---|---|
| load_facts | 157.29 | **6.95** | 4.57 + 45 × 0.053 (M1b) |
| rules | 84.43 | 84.43 | unchanged |
| features | 29.02 | 29.02 | unchanged |
| score | 84.68 | **40.21** | × (1 − 0.525) (M1a) |
| write + creator tops + other | 13.19 | 13.19 | unchanged |
| **total** | **368.46** | **173.80** | **2.12×** |

Amdahl: p(load_facts) = 0.427 sped up 22.6×, p(brief) = 0.121 removed:
S = 1 / ((1 − 0.427 − 0.121) + 0.427 / 22.6) = **2.12×**; the ceiling if both parts were free is
1 / (1 − 0.548) = 2.21×. This matches the report's projection of **~2× for M1a + M1b**. After
M1, `rules` (84 s) is the largest stage at ~49% of the run: next are **M1c** (vectorise rules and
features) and **M2** (parallel campaigns on the 2 physical cores).

**Confirm request (flow A, A3):** M1a only (M1b is off by design). Per campaign, ~52% of
match.score's ~1.8 s goes, i.e. ~1 s of the ~7.8 s generate (~12%); A3 p50 5.94 s → ~5.3 s
(estimate). The exclusions call in A5 also goes through `score_campaign`, so it gains the same.

![Amdahl projection](../figures/m1_amdahl_projection.png)

## 6. Unit tests (Rule A)

| Test | What it proves |
|---|---|
| `test_pair_engine.py::test_precomputed_intents_give_the_same_result_without_reading_the_brief` | a pair scored with the campaign's intents passed in equals the per-pair result; the brief is not read; changing one result's intents does not change the shared value |
| `test_pair_scoring.py::test_brief_once_flag_reads_the_brief_once_and_changes_no_result` | `score_campaign` with the flag: identical results; `read_intents` 1 call instead of one per pair |
| `test_pair_scoring.py::test_run_facts_cache_changes_no_result_is_never_modified_and_pickles` | 3 campaigns: identical results with and without the cache; built once; fingerprint unchanged by scoring; pickle round trip equal; no test-clock type inside; a request-scoped service has no cache |

## 7. Results rows

`results.csv`: `smoke_m1a_{before,after}_{match_score,generate_all}`,
`smoke_m1b_{before,after}_{load_facts_first,load_facts_later,generate_all}`,
`smoke_m1b_facts_cache_pickle` (flags `smoke`, `not_idle_gated`, the env flags).

## 8. Tonight's idle run (`after_m1`)

Git Bash, VS Code closed, Docker Desktop running, only `bb-t5-throwaway` up:

```bash
cd /c/BrandBridgeAI2/BrandBridge_AI && T5ENV=/c/bb_t5_runtimes/t5env.sh bash hpc/t5/baseline/run_baseline.sh --tag after_m1 --cpu-max 20 --steps a,b,e_campaign,checks --env "T5_BRIEF_ONCE=1 T5_FACTS_ONCE=1"
```

| Step | Expected |
|---|---|
| pre-flight (30 s CPU gate; +2.5 min per retry) | ~1 min |
| a_dry_r1–3 (projected ~174 s + process start each) | ~3–3.5 min each, ~10 min |
| b_apply (clone, writes, sizes, WAL) | ~4 min |
| e_campaign_r1–3 (flow A, both explain modes; M1a applies, M1b does not) | ~1.7–2 min each, ~6 min |
| check_same_* (4) | ~2 min |
| **Total** | **~22–25 min** |

Afterwards: `make_baseline.py --tag after_m1 --csv`, `make_parameters.py --tag after_m1`,
`make_compare.py --base baseline --after after_m1`, then the M1 after-run report.

## 9. Files

- Code: `backend/app/core/config.py` (`t5_brief_once`, `t5_facts_once`),
  `backend/app/services/pair_engine.py`, `pair_scoring.py`, `eligibility_v4.py`, `discovery.py`,
  `backend/scripts/discovery.py`; tests in `backend/tests/unit/test_pair_engine.py`,
  `test_pair_scoring.py`.
- Tooling: `hpc/t5/m1/smoke_m1.py` (smoke + counters + cache measures),
  `hpc/t5/m1/make_m1_figures.py` (figures, `data/m1_amdahl.json`).
- Data: `data/m1a_check_*.json`, `data/m1b_check_*.json`, `data/m1a_backend_pytest.txt`,
  `data/m1b_backend_pytest.txt`, `data/smoke_m1{a,b}_{before,after}*.json|_tree.txt`; spans
  `profiles/spans/generate-smoke-20261128T19*.jsonl`.
- Figures: `figures/m1_smoke_stages.png`, `figures/m1_amdahl_projection.png`.
