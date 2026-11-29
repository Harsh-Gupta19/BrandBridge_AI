# M1c: keyword table, lazy evidence, inputs once, rules over arrays

Hardware: **Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB
RAM, Windows 10, plugged in, High performance.** Core-seconds use the 4 logical threads. Code:
base origin/main **9ec2b6d** (frozen), on top of M1 (`t5-after-m1`, 1f07107); Alembic 0021; data
manifest `49291dad…`; encoder_revision fd1525a9. Every sub-step sits behind its own flag, **off
by default**. With all flags off, the code path is the one that the baseline and after_m1
measured.

All timings here are **smoke or micro-benchmark** (not idle-gated). The idle measurement is
tonight's `after_m1c` run (section 12).

| Sub-step | Flag | What changes | Gate (all passing flags on) | Main effect |
|---|---|---|---|---|
| **M1c-0** | `T5_KEYWORD_ONCE=1` | R6 searches the campaign text for each blocked keyword once per campaign (a table), not once per pair | bits identical; four checks **PASS** | smoke `match.rules` **13.58 → 4.05 s**; bench rules **26.88 → 8.52 s** |
| **M1c-1** | `T5_EVIDENCE_LAZY=1` | generate-all scores every pair without components or evidence; the full result is made only for the stored pairs and for creator-top entries | bits identical; four checks **PASS** | smoke `match.score` **3.83 → 0.69 s**, but about 1.6 s moves to write and the creator-top loop (net 1.28×) |
| **M1c-1b** | `T5_INPUTS_ONCE=1` | creator vectors, content signals and the pool per platform set are built once per run | bits identical; four checks **PASS** | smoke `match.features` **5.10 → 3.87 s**; SQL per later campaign **9 → 7** |
| **M1c-2** | `T5_RULES_VEC=1` | a structure-of-arrays creator table, built once per run, decides seven rules from its columns: R2, R3, R7 and R8 with numpy masks; R1, R10 and R13 with precomputed columns and campaign-side work done once | bits identical; four checks **PASS** | bench rules **8.46 → 5.38 s**; confirm rules **0.843 → 0.677 s** per campaign |

**No sub-step failed its gate; nothing was reverted.** On the micro-benchmark (10 campaigns,
13,820 pairs), all M1c flags take rules + score from **35.78 s (M1a) to 13.46 s: 2.66×** (4.21×
against the flags-off code). The Amdahl estimate for full generate-all is **166.6 s →
81–94 s (1.77–2.05× over after_m1)**. For the confirm request (flow A step A3) it is **5.34 →
4.00 s (1.34×)**.

## 1. Design

```mermaid
flowchart TD
  subgraph GA["generate-all run: one DiscoveryService, run caches enabled by scripts/discovery.py"]
    B["build once per run:<br/>CreatorFactsCache (M1b)<br/>RunInputs: vectors, content, pools (M1c-1b)<br/>CreatorTable arrays (M1c-2)"]
    C["campaign k (46)"] --> LF["load_facts<br/>campaign facts + reuse cache"]
    LF --> R["rules<br/>7 rules over arrays (M1c-2)<br/>R6: keyword table, once per campaign (M1c-0)<br/>R4 R5 R9 R11 R12: per pair"]
    R --> F["features<br/>campaign_inputs from RunInputs (M1c-1b)"]
    F --> S["score<br/>light results: status, Sb, Sc, Sr, coverage (M1c-1)"]
    S --> T{"would enter<br/>creator top / stored picks?"}
    T -- yes --> FULL["full result: components + evidence<br/>(same inputs, same engine)"]
    T -- no --> SKIP["skip: never stored"]
    FULL --> W["write / creator tops"]
    B -.-> LF
    B -.-> R
    B -.-> F
  end
  subgraph REQ["confirm request (one campaign, request-scoped service)"]
    Q["load_facts: no run cache"] --> QR["rules: keyword table for this request (M1c-0)<br/>+ a table built for this request only (M1c-2)"]
    QR --> QS["score: full results (lazy is generate-all only)"]
  end
```

Nothing is cached across requests. In the confirm path, the keyword table lives on that
request's campaign object, and the creator table is built from that request's facts and then
dropped. `T5_EVIDENCE_LAZY` and `T5_INPUTS_ONCE` take effect only in generate-all
(`score_campaign(lazy=True)` is called only by `generate_both`; the inputs cache is enabled only
by `scripts/discovery.py`).

### The creator table (structure of arrays)

```mermaid
classDiagram
  class CreatorTable {
    ids : tuple~UUID~ [n]
    country, state : tuple~str|None~ [n]
    city, where : tuple~str~ [n]
    travel : bool [n]
    platforms : tuple~str~ [P]
    rate_count, account_count, verified_count : int32 [n, P]
    best_followers : int64 [n, P]  (-1 = no count)
    rate_keys : tuple~(deliverable, platform)~ [K]
    has_key : bool [n, K]
    block_start, block_end : int64 day [m]
    block_status : tuple~str~ [m]
    block_offsets : int64 [n + 1]  (CSR rows into blocks)
    models : tuple~tuple~str~~ [n]
    creators : CachedCreator [n]  (for evidence text)
    build_s : float
  }
  class evaluate_all {
    same ids and order? else per-pair v4.evaluate_all
    ARRAY_RULES: R1 R2 R3 R7 R8 R10 R13
    other rules: per pair, unchanged
    soft-mode FAIL to REVIEW, status reduction as v4.evaluate
  }
  CreatorTable --> evaluate_all : one table per run (or per request)
```

Size: **1,382 creators, built in 0.099 s, 7.065 MB pickled** (frozen dataclass of tuples and
numpy arrays; picklable, ready to ship to M2 workers).

## 2. Rule mapping

Decisions are taken over the table's columns: numpy masks and sums for R2, R3, R7 and R8; for
R1, R10 and R13, a loop over precomputed columns with the campaign-side work done once. In
every rule, the `RuleOutcome` objects (reason, snapshot text, evidence) are still built per
creator, which is where the remaining time goes (section 8). They produce exactly the same `RuleOutcome`s (outcome, reason, snapshot text,
confidence, evidence) as the per-pair functions. The unit test checks this for every rule and
for `evaluate_all` over 160 synthetic creators × 6 campaigns, covering every outcome type. Over
the 46 real campaigns, the bit comparison and the four checks confirm it.

| Rule | Per-pair cost before M1c (s, 13,820 pairs) | Share of rules (%) | Path with all flags | Columns / mechanism |
|---|---:|---:|---|---|
| R6 creator block (keywords) | 18.86 | 77.7 | per pair + **keyword table** (M1c-0) | `keyword_hits(campaign)`: each table word's first (phrase, label) hit, searched once per campaign |
| R11 content rules | 1.48 | 6.1 | per pair | reads post texts and content signals, not tabular |
| R7 availability | 0.77 | 3.2 | **arrays** (numpy) | `block_*` CSR arrays, `travel`; `_union_days` merges overlapping blocks per creator |
| R5 budget | 0.67 | 2.8 | per pair | bundle / package search per creator (see section 3) |
| R1 geography | 0.63 | 2.6 | **table path** | campaign places resolved once; loop over the `country`, `state`, `city`, `where` columns |
| R8 followers | 0.54 | 2.2 | **arrays** (numpy) | `best_followers [n, P]`, stretch policy floor and fit |
| R2 platform | 0.33 | 1.3 | **arrays** (numpy) | `rate_count`, `account_count`, `verified_count [n, P]` |
| R3 content type | 0.30 | 1.2 | **arrays** (numpy) | `has_key [n, K]` against the required (deliverable, platform) keys |
| R13 workload | 0.23 | 1.0 | **table path** | campaign month and signed statuses once per campaign; a plain loop over creators counts signed deals in that month against `max_campaigns_month` (deals are lists, so not an array) |
| R12 exclusivity | 0.14 | 0.6 | per pair | deals and negotiations with exclusivity days (see section 3) |
| R10 deal model | 0.14 | 0.6 | **table path** | campaign model once; loop over `models` (upper-cased preferred models, precomputed) |
| R4 language | 0.12 | 0.5 | per pair | language share sum when content models are on (see section 3) |
| R9 competitor | 0.05 | 0.2 | per pair | competitor posts for the campaign (see section 3) |

![per-rule cost](../figures/m1c_rules_detail.png)

The figure shows the per-pair code with all flags off, one run (`bench_rules_detail.json`; the
rule detail total is 24.27 s). R6 alone was 78% of rules, which is why M1c-0 (one keyword
search per campaign instead of per pair) does most of the rules gain. The seven table-path
rules together were 12.1% of per-pair rule time.

**Sums stay exact.** Scores still use `math.fsum` in config order: Sb and Sc are `fsum` of the
weighted feature parts; coverage is `fsum(weight × confidence)`; cosine stays `fsum`. Ranks
therefore stay bit-identical. **Scoring itself was not vectorised.** After M1c-1 the score
stage is small (smoke 0.69 s for 3 campaigns), and element-wise numpy sums would change the
float order, breaking bit-identical Sr and ranks for no measurable gain.

## 3. Fallbacks and their share

| Fallback (approved) | Pairs that would take it, 46 campaigns (of 63,572) | Share (%) | What was done |
|---|---:|---:|---|
| R5: creators with bundles (package search) | 57,868 | **91.0** | R5 stays per pair: an array path would serve only 9% of pairs |
| R4: language share sum when content models are on | 0 | 0.0 | content models are off in the frozen data; R4 stays per pair (0.5% of rules) |
| R9: creators with competitor posts for the campaign | 0 | 0.0 | no campaign has competitor posts loaded; R9 stays per pair (0.2%) |
| R12: creators with deals or negotiations with exclusivity days | 0 | 0.0 | R12 stays per pair (0.6%) |
| Clusters, when content models are on | 0 | 0.0 | `content_models_active = false` for every campaign |
| `evaluate_all` table mismatch (ids or order differ) | 0 calls | 0.0 | smoke: 3 array calls, 0 per-pair calls |

Source: `hpc/t5/m1/fallback_shares.py` → `data/fallback_shares.json` (counts only, no rows).
Vectorising R4, R9 and R12 with fallbacks would cover all pairs but save at most 1.3% of
per-pair rule time, so they were left per pair. R5's 91% fallback share makes an array R5
pointless.

## 4. Correctness gates (per sub-step, all passing flags on)

Gate script: bits dump + comparison, `make_checks_db`, the four checks, the unit suite under
Rule A (dead `DATABASE_URL`), and the T5 tests. The reference `bits_off` holds the float.hex of
Sb, Sc, Sr and coverage, plus status and rank, for all 63,572 pairs with every flag off (sha
`334067fa…`).

| Gate | Flags on | Bits vs flags off (pairs / differing) | same_scores | same_exclusions | same_stored | same_opportunities | Unit suite (Rule A) | T5 tests |
|---|---|---|---|---|---|---|---|---|
| m1c0 | BRIEF, FACTS, KEYWORD | 63,572 / **0** | PASS | PASS | PASS | PASS | 1,692 passed, 5 failed* | 65 passed, 1 skipped |
| m1c1 | + EVIDENCE_LAZY | 63,572 / **0** | PASS | PASS | PASS | PASS | 1,692 passed, 5 failed* | 65 passed, 1 skipped |
| m1c1b | + INPUTS_ONCE | 63,572 / **0** | PASS | PASS | PASS | PASS | 1,694 passed, 5 failed* | 65 passed, 1 skipped |
| m1c2 | + RULES_VEC (final code, incl. confirm path) | 63,572 / **0** | PASS | PASS | PASS | PASS | 1,695 passed, 5 failed* | 65 passed, 1 skipped |

\* The same 5 failures as before M1c, unrelated to matching (they need models or settings that
are absent under Rule A): `test_knowledge_answer::test_interactive_model_uses_the_rag_timeout…`,
`test_output02_commercial::test_exact_pattern_features[PRICE…]`,
`test_output03_language::test_features_train_only_and_roundtrip`, and two in
`test_rag_warm_up`. All four bit dumps have the same sha256 as `bits_off`.

New unit tests:
- `test_eligibility_v4`: keyword table → same R6 outcome, one search per campaign.
- `test_pair_scoring`:
  - light results bit-identical, and the full result equals the eager result;
  - skipping items outside the current creator top keeps the final top;
  - the inputs cache changes no result;
  - on a request, the arrays build their own table and change no result.
- `test_creator_table`: every array rule and `evaluate_all` equal the per-pair rules; the
  fallback on order mismatch; pickling.

## 5. Smoke runs (3 campaigns, generate-all dry run, span trees)

In each column, "off" is the previous sub-step's flags and "on" adds this sub-step's flag.
These are single runs on a non-idle machine: totals move by ±10% between identical runs.

| stage (s) | M1c-0 off → on | M1c-1 off → on | M1c-1b off → on | M1c-2 off → on |
|---|---:|---:|---:|---:|
| match.load_facts | 5.39 → 6.74 | 6.22 → 5.04 | 5.22 → 7.56 | 5.02 → 5.40 |
| match.rules | **13.58 → 4.05** | 2.94 → 3.03 | 4.11 → 4.03 | **3.30 → 2.78** |
| match.features | 6.04 → 3.89 | 3.60 → 3.24 | **5.10 → 3.87** | 3.46 → 4.06 |
| match.score | 4.60 → 4.49 | **3.83 → 0.69** | 1.23 → 1.03 | 0.72 → 0.88 |
| match.write | 0.85 → 1.00 | 0.58 → 1.19 | 1.84 → 1.32 | 1.22 → 1.25 |
| match.write_creator_tops | 3.87 → 3.56 | 4.94 → 2.83 | 3.54 → 5.38 | 3.02 → 3.16 |
| match.generate own time | 0.17 → 0.19 | **0.14 → 1.68** | 3.40 → 2.27 | 2.32 → 2.28 |
| **total** | 35.18 → 24.84 | 23.14 → 18.14 | 24.97 → 26.35 | 19.68 → 20.46 |

![smoke stages](../figures/m1c_smoke_stages.png)

Per sub-step:
- **M1c-0:** rules per campaign went 5.33 / 2.65 / 5.60 → 1.60 / 1.53 / 0.92 s.
- **M1c-1:** score fell 5.5×. The full results then move: the stored picks are built in
  `match.write` (+0.61 s), and the creator-top entries in `match.generate`'s own time (+1.54 s;
  that loop had no child span). Net, score + write + own time went 4.55 → 3.56 s (1.28×). In
  these smokes the span coverage check (children ≥ 95% of the parent) failed on
  `match.generate` for this reason. The loop now has its own span, `match.offer_tops`, and
  coverage passes again (section 13).
- **M1c-1b:** features per campaign 2.04 s, then **1 ms** (same platform set), then 0.77 s (a
  new platform set builds its pool). SQL per campaign [16, 9, 9] → [16, 7, 7].
- **M1c-2:** 3 array calls, 0 per-pair calls. Rules 3.30 → 2.78 s. The totals are within noise.

The full trees are in `data/smoke_m1c{0,1,1b,2}_{before,after}_tree.txt`, and the span files in
`profiles/spans/generate-smoke-20261128T21*` / `T22*`. The M1c-2 "after" tree, the final state
with all flags on:

```
span                                                 wall       self       cpu*            sql
discovery.generate_all                            20.46 s  646.75 ms    14.94 s   35/   2.41 s
|- match.generate                                 10.66 s  992.38 ms     7.06 s   16/   1.67 s
|  |- match.load_facts                             5.20 s     5.20 s     3.23 s   12/   1.14 s
|  |- match.rules                                  1.01 s     1.01 s  640.62 ms    0/  0.00 ms
|  |- match.features                               2.28 s     2.28 s     1.64 s    3/467.25 ms
|  |- match.score                               360.91 ms  360.91 ms  328.12 ms    0/  0.00 ms
|  `- match.write                               806.76 ms  806.76 ms  671.88 ms    1/ 61.22 ms
|- match.generate                                  4.38 s     1.18 s     3.61 s    7/114.64 ms
|  |- match.load_facts                          123.29 ms  123.29 ms   46.88 ms    5/ 62.26 ms
|  |- match.rules                               983.95 ms  983.95 ms  781.25 ms    0/  0.00 ms
|  |- match.features                               1.23 s     1.23 s     1.06 s    1/  3.71 ms
|  |- match.score                               442.17 ms  442.17 ms  343.75 ms    0/  0.00 ms
|  `- match.write                               416.90 ms  416.90 ms  375.00 ms    1/ 48.67 ms
|- match.generate                                  1.62 s  106.22 ms     1.22 s    7/ 32.01 ms
|  |- match.load_facts                           77.12 ms   77.12 ms   46.88 ms    5/ 26.35 ms
|  |- match.rules                               781.53 ms  781.53 ms  515.62 ms    0/  0.00 ms
|  |- match.features                            552.20 ms  552.20 ms  484.38 ms    1/  2.77 ms
|  |- match.score                                74.08 ms   74.08 ms   62.50 ms    0/  0.00 ms
|  `- match.write                                25.00 ms   25.00 ms   31.25 ms    1/  2.89 ms
`- match.write_creator_tops                        3.16 s     3.16 s     2.55 s    3/544.16 ms
```

## 6. Micro-benchmark (`hpc/t5/bench_score.py`)

Setup (not timed): 10 pinned campaigns (smallest sha256), 13,820 pairs, facts and inputs loaded
once. Timed: rules (eligibility for every creator), then score (every pair). From v3 on, score
also includes every full result that generate-all would have to build (stored picks plus
creator-top entries: **5,721 per repeat**, 41% of pairs: the tops start empty and 10 campaigns
fill them only partly). Values are p50 of 3 repeats. Variants are cumulative.

| Variant | Flags | Rules (s) | Score (s) | Rules + score (s) | Speed-up vs v0 | Speed-up vs v1 (after M1) | CV of total (%) |
|---|---|---:|---:|---:|---:|---:|---:|
| v0 | none | 29.02 | 27.66 | 56.67 | 1.00× | — | 16.6 (first variant, warm-up) |
| v1 | + brief once (M1a) | 26.88 | 8.90 | 35.78 | 1.58× | 1.00× | 2.0 |
| v2 | + keyword table (M1c-0) | 8.52 | 9.08 | 17.60 | 3.22× | 2.03× | 5.0 |
| v3 | + lazy evidence (M1c-1) | 8.46 | 8.26 | 16.72 | 3.39× | 2.14× | 4.8 |
| v4 | + arrays (M1c-2) | **5.38** | 8.08 | **13.46** | **4.21×** | **2.66×** | 4.7 |

![bench](../figures/bench_score.png)

Rules v1 → v4: **5.00×** (keyword table 3.16×, then arrays 1.58×). The score stage gains only
1.10× from lazy evidence here, because 41% of pairs still need a full result in a 10-campaign
benchmark. Over a 46-campaign run, the creator tops fill up and that share drops (section 9
brackets it).

## 7. Confirm path (one campaign per request)

`hpc/t5/m1/confirm_rules.py`: for each of the 10 campaigns, the facts are loaded as a request
loads them (no run cache). Per repeat, it times per-pair `evaluate_all` against **building a
table for this request plus the array rules**. Both use `T5_KEYWORD_ONCE` as the request does,
and their results are compared (equal for every campaign).

| Path | Rules per campaign, p50 of 10 campaigns × 3 repeats (s) |
|---|---:|
| per pair (keyword table on) | 0.843 |
| per-request table + arrays | **0.677** |
| speed-up | **1.24×**, faster in **9 / 10** campaigns |

The arrays are faster even when the table is built for a single campaign, so **the array path
applies to confirm too** (as the decision rule required). The table is built per request and
never kept. In the confirm request, the keyword table is per request (on that request's
campaign object); there is no cross-request cache.

## 8. Profiles: Python vs native, before (v0) and after (v4)

**Scalene 2.4.0** (`--cpu-only --profile-all`, Windows; bench, 3 campaigns, 1 repeat, including
setup). The app is imported before freezegun starts (`scalene_bench.py` wrapper); otherwise
pydantic rejects FakeDatetime under the profiler's import hooks.

| Run | Elapsed under Scalene (s) | Python (%) | native (%) | system (%) | Python (s) | native (s) | system (s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| before (v0) | 40.74 | 14.6 | 65.6 | 19.8 | 5.58 | 25.12 | 7.58 |
| after (v4) | 25.69 | 14.5 | 62.6 | 22.8 | 3.35 | 14.44 | 5.27 |

**Caveat:** on Windows, Scalene attributes **83% of the CPU to `threading.py`** (its own sampling
thread) and only ~6.5% to the app (`eligibility_v4.py`). Its "native" share is mostly time
spent waiting in or around the sampler, so its per-file and Python/native split cannot be
trusted on this machine. Rules + score under Scalene: v0 16.62 s → v4 4.82 s.

**Cross-check with py-spy `--native`** (base interpreter, 5 Hz, bench with 1 campaign; leaf
frame of each sample; `data/scalene_share.json` → `pyspy`). Raw stacks:
`profiles/pyspy/m1c_bench_v{0,4}_native_raw.txt`.

| Run | Region | Samples | Interpreter (python313.dll) (%) | Extensions (numpy, psycopg, OpenSSL) (%) | OS / C runtime (%) |
|---|---|---:|---:|---:|---:|
| before (v0) | timed (rules + score) | 58 | 94.8 | 0.0 | 5.2 |
| after (v4) | timed (rules + score) | 26 | 88.5 | 0.0 | 11.5 |
| before (v0) | setup (imports, load) | 53 | 71.7 | 3.8 | 24.5 |
| after (v4) | setup (imports, load) | 41 | 80.5 | 0.0 | 19.5 |

Reading:
- Rules and scoring are **interpreter-bound before and after**. With arrays, the timed region
  needed **55% fewer samples** (58 → 26), but numpy never showed up as a leaf.
- The array work is too small to sample. The remaining cost is the Python that builds each
  `RuleOutcome` (reason, snapshot text, evidence) and the per-pair rules.
- Further gains need fewer Python objects per pair (M2 parallel campaigns, or dropping work), not
  more numpy.

At 5 Hz on one campaign the sample counts are small: treat them as ±10 points. Native unwinding
at 100 Hz stalled for over 30 minutes on Windows and was stopped.

## 9. Amdahl estimate

### Full generate-all (46 campaigns, dry run)

The after_m1 idle stages (`compare_after_m1.md`) are multiplied by the measured factors.
- **Conservative:** bench factors only (rules 5.00×; score 1.10× including full results);
  features unchanged.
- **Optimistic:** the smoke's lazy factor (1.28×), applied to score + write + other because the
  full results move there; features 1.32× (smoke M1c-1b).

| Stage | after_m1 (s) | Factor | Conservative (s) | Optimistic (s) |
|---|---:|---|---:|---:|
| match.load_facts | 6.05 | 1 | 6.05 | 6.05 |
| match.rules | 87.27 | 5.00× (bench v1→v4) | 17.46 | 17.46 |
| match.features | 29.09 | 1 / 1.32× (smoke) | 29.09 | 22.09 |
| match.score | 30.30 | 1.10× (bench) / 1.28× (smoke, with write + other) | 27.49 | 30.73 (incl. write + other) |
| match.write | 5.17 | 1 | 5.17 | — |
| match.write_creator_tops | 4.97 | 1 | 4.97 | 4.97 |
| other (generate own time, setup) | 3.74 | 1 | 3.74 | — |
| **total** | **166.59** | | **93.98 (1.77×)** | **81.30 (2.05×)** |

![amdahl](../figures/m1c_amdahl.png)

Against the baseline (368.46 s), that is **3.9–4.5×**. After M1c, rules is no longer the largest
stage. Score and features (each ~30 s) and rules (~17 s) are left, and all three are per-campaign
work with no shared state. That is what M2 (parallel campaigns over the picklable caches and
table) targets.

### Confirm path (flow A, step A3)

| Part of A3 (after_m1) | Before (s) | Factor | After (s) |
|---|---:|---|---:|
| load_facts (single campaign, no run cache) | 3.40 | 1 (M1b, M1c-1b do not apply to a request) | 3.40 |
| rules | 1.80 | 3.16× keyword table × 1.24× arrays = 3.93× | 0.46 |
| rest | 0.14 | 1 | 0.14 |
| **A3 total** | **5.34** | | **4.00 (1.34×)** |

Rules were 34% of A3, so the Amdahl limit with free rules is 1.51×. Flow A per new campaign:
17.09 → **~15.75 s (1.09×)**. The rest of flow A is the LLM steps (fixed 1.85 s per call) and
the single-campaign load_facts.

## 10. What was not done, and why

- **No sub-step was reverted.** All four passed their gates.
- **Score not vectorised** (section 2): bit-identical ranks need `math.fsum` in config order, and
  after M1c-1 the score stage is small.
- **R4, R5, R9, R11, R12 stay per pair** (sections 2 and 3). R5's fallback share is 91%. R4, R9
  and R12 together are 1.3% of per-pair rules time. R11 reads post texts, which are not tabular.
- **R6 is not an array rule.** The keyword table makes it a dictionary lookup per excluded
  category, which is cheaper than any array formulation.
- **`match.generate` coverage:** from M1c-1 on, the creator-top full results ran in
  `match.generate`'s own time, so its children covered less than 95%. Fixed afterwards with the
  `match.offer_tops` span (section 13).
- `scalene==2.4.0` was added to `requirements-t5-app.txt`. Installing it also pulled in
  `nvidia-ml-py` (unused, CPU-only).

## 11. Results rows

`results.csv` gets 55 rows:
- smoke rows `smoke_m1c{0,1,1b,2}_{before,after}_*`: the key stage(s) and the total per run
  (22 rows);
- bench rows `bench_v{0..4}_{rules,score,total}`: p50 and max of 3;
- `bench_creator_table_build`;
- `bench_rule_R*`: 13 rows;
- `confirm_rules_{per_pair,table_arrays}`;
- `scalene_{v0,v4}_elapsed`.

All are flagged `not_idle_gated`, git `1f07107+dirty(M1c uncommitted)`. Section 13 adds 3 rows,
`smoke_m1c_span_{offer_tops,generate_self,generate_all}`.

## 12. Tonight's idle run (`after_m1c`)

```
cd /c/BrandBridgeAI2/BrandBridge_AI && T5ENV=/c/bb_t5_runtimes/t5env.sh bash hpc/t5/baseline/run_baseline.sh --tag after_m1c --cpu-max 20 --steps a,b,e_campaign,checks --env "T5_BRIEF_ONCE=1 T5_FACTS_ONCE=1 T5_KEYWORD_ONCE=1 T5_EVIDENCE_LAZY=1 T5_INPUTS_ONCE=1 T5_RULES_VEC=1"
```

Expected: 3 dry runs of ~80–95 s each, one apply run of ~1.5 min, 3 flow runs, and the four
checks, plus idle-gate waits: **about 15–25 minutes**.

## 13. Follow-up: the `match.offer_tops` span

This is an instrumentation-only change. In `DiscoveryService.generate_both`, the loop that
offers each scored pair to the creator tops is wrapped in
`with span("match.offer_tops")`, through the no-op-safe shim `app/core/profiling.py`, the same
mechanism `pair_scoring.py` uses. With T5_EVIDENCE_LAZY, that loop builds the full results for
the entries that enter a top. The span records `offered` (scored pairs) and `full_results`.
Without PIPELINE_TIMERS (and in the backend image) it is a shared `nullcontext`. The only
other added work is one integer count per full result.

```mermaid
flowchart LR
  G["match.generate (per campaign)"] --> LF["match.load_facts"]
  G --> R["match.rules"]
  G --> F["match.features"]
  G --> S["match.score"]
  G --> W["match.write<br/>(stored picks: full results)"]
  G --> O["match.offer_tops (new)<br/>creator-top offer + lazy full results"]
```

| Check (all M1c flags on, PIPELINE_TIMERS=1, so the span is live) | Result |
|---|---|
| bits vs flags off, 46 campaigns | 63,572 pairs, **0 differing**, same sha `334067fa…` (`data/bits_m1c_span.json`) |
| same_scores (59 wrapped functions + in-code spans) | **PASS** (`data/m1c_span_check_same_scores.json`) |
| span coverage, 3-campaign smoke | **coverage_ok = true** (`data/smoke_m1c_span_after_smoke.json`) |
| related unit tests (Rule A) | 61 passed |

| Smoke, 3 campaigns, all M1c flags | M1c-2 "after" (s) | With the span (s) |
|---|---:|---:|
| `match.generate` own time, summed | 2.28 | **0.03** |
| `match.offer_tops`, summed | — | 1.21 (609 / 667 / 89 pairs offered; every one built fully, since the tops start empty) |
| uncovered share of `match.generate` (limit 5%) | 9–27% | **0.2 / 0.5 / 1.1%** |
| total wall | 20.46 | 11.33 |

The totals are not comparable: this smoke ran on a freshly restarted machine (Docker Desktop
had stopped and was started again; only the `bb-t5-throwaway` container was started). Tree:
`data/smoke_m1c_span_after_tree.txt`; spans:
`profiles/spans/generate-smoke-20261129T053130Z-b117.jsonl`. Tonight's after_m1c run will show
`match.offer_tops` as its own stage.

## 14. Files

| File | What |
|---|---|
| `backend/app/core/config.py` | four flags, default off |
| `backend/app/services/eligibility_v4.py` | `keyword_hits` table, R6 lookup (M1c-0) |
| `backend/app/services/pair_engine.py` | `light` mode: `LightResult` with exact Sb, Sc, Sr, coverage (M1c-1) |
| `backend/app/services/match_storage.py` | `CreatorTops.would_enter` (M1c-1) |
| `backend/app/services/discovery.py` | lazy tops loop and stored picks (M1c-1), `use_run_inputs_cache` (M1c-1b) |
| `backend/app/services/pair_scoring.py` | `ScoredSet.full` (M1c-1), `RunInputs` (M1c-1b), table dispatch (M1c-2) |
| `backend/app/services/creator_table.py` | the structure-of-arrays table and the seven array rules (M1c-2) |
| `backend/scripts/discovery.py` | enables the inputs cache in generate-all |
| `backend/tests/unit/test_creator_table.py`, `test_pair_scoring.py`, `test_eligibility_v4.py` | equivalence tests |
| `hpc/t5/m1/bits.py` | bit-level dump and comparison of all pairs |
| `hpc/t5/bench_score.py`, `hpc/t5/m1/confirm_rules.py` | micro-benchmark, confirm-path timing |
| `hpc/t5/m1/fallback_shares.py`, `scalene_share.py`, `pyspy_native_share.py`, `make_m1c_figures.py` | fallback counts, profile shares, figures and Amdahl |
| `figures/bench_score.png`, `m1c_rules_detail.png`, `m1c_smoke_stages.png`, `m1c_amdahl.png` | figures |
| `reports/data/…` | gate outputs, bit summaries, smoke JSON and trees, bench, confirm, fallback, profile shares, Amdahl |
