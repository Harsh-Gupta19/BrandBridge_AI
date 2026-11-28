# Instrumentation: profiling spans on the real code

| | |
|---|---|
| Machine | i5-6300U, 2 cores / 4 threads, Windows 10 Pro; Docker VM 4 CPU / 7.7 GiB |
| Code | branch `Manjusha-Data-pipeline-workflow` at `955a8bf` (origin/main `a9f14a0` + 5 local commits) + this change (uncommitted) |
| Database | throwaway `127.0.0.1:56450/bb_t5_throwaway`, Alembic 0020, manifest `49291dad…` (read-only connection); `bb_t5_checks` clone for `same_stored` |
| Workload | `workload_pin.json`, as_of 2026-11-28; the smoke run and the checks use the fixed 3-campaign subset |
| Switch | `PIPELINE_TIMERS=1` turns everything on; unset, the wrappers are not even applied and the 7 in-code spans are one shared no-op |
| LLM / encoder | not called in the smoke run (generate does not call either) |

## 1. Approach: smallest app diff

```mermaid
flowchart LR
  ENV["PIPELINE_TIMERS=1"] --> I["hpc/t5/instrument.py apply()<br/>57 wrappers on existing functions"]
  I -->|"setattr on class / module (+ aliases)"| APP["app code on main<br/>(unchanged files)"]
  SHIM["backend/app/core/profiling.py<br/>span() shim: no-op without hpc/"] --> PS["pair_scoring.py<br/>7 in-code stage spans"]
  I -->|"binds the shim to hpc.profiling.spans"| SHIM
  APP --> S["hpc/profiling/spans.py<br/>spans + SQL listener + counters"]
  PS --> S
  S --> J["profiles/spans/run_id.jsonl"] --> R["report.py: tree, results.csv, waterfall"]
```

- **Harness first.** `hpc/t5/instrument.py` wraps every step that is already its own function or
  method from outside:
  - on its class, or on its module;
  - for a function another module imported by name, also that module's attribute
    (`integrations.run_connection`, `scripts.discovery.COMMANDS['generate-all']`);
  - only when `PIPELINE_TIMERS=1`;
  - `restore()` undoes everything, and a test checks that.
- **In code only where a stage sits inside a larger function** (section 3). That means 7
  `with span(...)` blocks in `pair_scoring.py`, imported through a 22-line shim. The shim is a
  shared no-op when `hpc/` is not importable, which is the case in the backend image.
- **Counters instead of spans inside loops.**
  - Rows: the match/search/ingest/worker writes.
  - Encoder batches: E5 and the Output01 `CaptureEncoder`.
  - LLM provider attempts: every `_once` call in `run_chain` / `run_routed`; the routing decision
    goes on `llm.route` as `route` + `decision` = llm | template.
  - Worker sleep: `mark_idle`.
  - SQL: on every span via the SQLAlchemy listener.
- **No span runs per pair or per creator in matching.** The generate stages are one span each per
  campaign. The refresh loop over the 46 campaigns of one creator is one `match.score` span.

## 2. Every span and counter

**Harness wrappers (57).** The table is generated from `instrument.TARGETS`; line numbers are on
main `a9f14a0`. "(innermost open span)" means the target adds counters to the span around it and
opens no span of its own. Every span also gets SQL counts and SQL milliseconds from the listener.

| Flow step | Span | file:function | Kind | Counters / attrs |
|---|---|---|---|---|
| A1 | `campaign.create` | `backend/app/services/campaign.py:179` `CampaignService.create` | span | - |
| A2/A3 | `campaign.update` | `backend/app/services/campaign.py:199` `CampaignService.update` | span | attrs |
| A1-A3 | `campaign.save` | `backend/app/services/campaign.py:221` `CampaignService._save` | span | - |
| A1 | `campaign.parse.rules` | `backend/app/services/brief_reader.py:285` `read_brief` | span | - |
| A3 | `campaign.check` | `backend/app/services/campaign.py:361` `CampaignService._apply_check` | span | - |
| A4 | `campaign.confirm` | `backend/app/services/discovery.py:1451` `generate_after_confirm` | span | attrs, result attrs |
| A4 | `match.generate` | `backend/app/services/discovery.py:731` `DiscoveryService.generate_for_campaign` | span | attrs |
| D | `match.generate` | `backend/app/services/discovery.py:808` `DiscoveryService.generate_both` | span | attrs |
| A4d/D | `match.write` | `backend/app/services/discovery.py:554` `DiscoveryService._write_campaign` | span | attrs, result attrs |
| D/A8 | `match.write_creator_tops` | `backend/app/services/discovery.py:580` `DiscoveryService.write_creator_tops` | span | attrs, result attrs |
| A4d/B5/D | (innermost open span) | `backend/app/repositories/match_repo.py:294` `MatchRepository.replace_scores` | counter: rows | rows |
| A4d/D | (innermost open span) | `backend/app/repositories/match_repo.py:531` `MatchRepository.replace_summary` | counter: rows | rows |
| A4d/D | (innermost open span) | `backend/app/repositories/match_repo.py:518` `MatchRepository.put_run` | counter: rows | rows |
| D | (innermost open span) | `backend/app/repositories/match_repo.py:574` `MatchRepository.replace_creator_tops` | counter: rows | rows |
| A5 | `campaign.recommendations` | `backend/app/services/discovery.py:900` `DiscoveryService.recommendations` | span | - |
| A5 | `campaign.exclusions` | `backend/app/services/discovery.py:964` `DiscoveryService.exclusions` | span | - |
| A6 | `campaign.explain` | `backend/app/services/match_explanation.py:162` `MatchExplanationService.explain` | span | - |
| A6 | `llm.route` | `backend/app/ai/chains/base.py:88` `run_routed` | span | attrs |
| A6 | `llm.chain` | `backend/app/ai/chains/base.py:108` `run_chain` | span | - |
| A6 | (innermost open span) | `backend/app/ai/chains/base.py:75` `_once` | counter: llm_attempt | llm_n, llm_ms, provider:outcome, retries |
| D | `discovery.generate_all` | `backend/scripts/discovery.py:81` `generate_all` | span | - |
| B1/C1 | `creator.signup / brand.signup (by role)` | `backend/app/services/auth_service.py:72` `AuthService.register` | span | - |
| B2a | `creator.sync.start` | `backend/app/services/social_connection.py:274` `SocialConnectionService.start` | span | - |
| B2a | `creator.sync.oauth_complete` | `backend/app/services/social_connection.py:488` `SocialConnectionService.handle_youtube_callback` | span | attrs |
| B2a | `creator.sync.oauth_complete` | `backend/app/services/social_connection.py:562` `SocialConnectionService.handle_instagram_callback` | span | attrs |
| B2b | `creator.sync.read_account` | `backend/app/services/social_connection.py:795` `run_connection` | span | - |
| B2c | `creator.sync.import` | `backend/app/services/social_connection.py:648` `SocialConnectionService.import_connection` | span | - |
| B3 | `creator.analysis.request` | `backend/app/services/creator_content_analysis.py:84` `CreatorContentAnalysisService.request_run` | span | - |
| B4 | `worker.watch` | `backend/scripts/content_intelligence.py:183` `watch` | span + mark_idle | idle_s |
| B4 | `worker.tick` | `backend/app/services/content_analysis_runs.py:88` `ContentAnalysisQueue.process` | span | - |
| B4 | `worker.run` | `backend/app/services/content_worker.py:269` `ContentWorker.run` | span | - |
| B4 | `worker.models` | `backend/app/services/content_worker.py:233` `ContentWorker.select_models` | span | - |
| B4 | `worker.predict` | `backend/app/services/content_worker.py:317` `ContentWorker._output01` | span | attrs |
| B4 | `worker.predict` | `backend/app/services/content_worker.py:380` `ContentWorker._commercial` | span | attrs |
| B4 | `worker.predict` | `backend/app/services/content_worker.py:407` `ContentWorker._language` | span | attrs |
| B4 (worker.write rows) | (innermost open span) | `backend/app/services/content_storage.py:93` `ContentStorageService.record_prediction` | counter: rows | rows |
| B4 (worker.write rows) | (innermost open span) | `backend/app/services/content_storage.py:114` `ContentStorageService.record_embedding` | counter: rows | rows |
| B4 | (innermost open span) | `backend/app/services/content_worker.py:68` `CaptureEncoder.encode` | counter: encode_call | enc_n, enc_texts, enc_ms |
| B4 | `worker.summary` | `backend/app/services/content_signals.py:108` `ContentSignalsService.refresh_creator` | span | - |
| B5 | `creator.opportunities.refresh` | `backend/app/services/discovery.py:1198` `DiscoveryService.refresh_for_creator` | span | attrs |
| B5 | `creator.opportunities` | `backend/app/services/discovery.py:1235` `DiscoveryService.opportunities_for_user` | span | - |
| B6/C4/E | `search.rebuild` | `backend/app/services/search.py:61` `SearchIndexService.rebuild` | span | result attrs |
| B6/C4/E | `search.split` | `backend/app/repositories/search_repo.py:66` `SearchRepository.documents` | span | attrs |
| B6/C4/E | `search.split` | `backend/app/repositories/search_repo.py:227` `SearchRepresentationRepository.current` | span | attrs |
| B6/C4/E (search.write rows) | (innermost open span) | `backend/app/repositories/search_repo.py:243` `SearchRepresentationRepository.save` | counter: rows | rows |
| B6/C4/E (search.encode) | (innermost open span) | `backend/app/ai/embeddings/search_encoder.py:164` `E5SearchEncoder.documents` | counter: encode_call | enc_n, enc_texts, enc_ms |
| C3b/F (ingest.embed) | (innermost open span) | `backend/app/ai/embeddings/search_encoder.py:127` `E5SearchEncoder.passages` | counter: encode_call | enc_n, enc_texts, enc_ms |
| search queries | (innermost open span) | `backend/app/ai/embeddings/search_encoder.py:171` `E5SearchEncoder.query` | counter: encode_call | enc_n, enc_texts, enc_ms |
| B7 | `worker.clusters.rebuild` | `backend/app/services/content_clusters.py:75` `ContentClusterService.rebuild` | span | rows |
| C2 | `brand.setup` | `backend/app/services/brand.py:438` `BrandService._save` | span | - |
| C3a | `brand.upload` | `backend/app/services/brand.py:315` `BrandService.upload_document` | span | - |
| C3b/F | `ingest.document` | `backend/app/services/knowledge.py:121` `KnowledgeService.ingest` | span | - |
| C3b/F | `ingest.extract` | `backend/app/services/knowledge.py:150` `KnowledgeService._extract` | span | - |
| C3b/F | `ingest.chunk` | `backend/app/ai/rag/chunk.py:159` `chunk` | span | rows |
| C3b/F | `ingest.embed` | `backend/app/services/knowledge.py:170` `KnowledgeService._embed` | span | attrs |
| C3b/F | `ingest.write` | `backend/app/repositories/document_repo.py:92` `DocumentRepository.replace_chunks` | span | rows |
| F | `product_docs.load` | `backend/scripts/load_product_docs.py:56` `main` | span | - |

**In-code spans (7)**, all in `backend/app/services/pair_scoring.py`:

| Span | Lines (after the change) | Function | Why it cannot be wrapped from outside |
|---|---|---|---|
| `match.load_facts` | 207-210 | `campaign_inputs` | `campaign_facts` + `creator_facts` are two calls at the top of a larger function; wrapping each gives two spans, not the stage |
| `match.rules` | 211-215 | `campaign_inputs` | `rules.evaluate_all` is also called per campaign inside `score_creator`'s loop; a global wrapper would put 46 tiny spans in every refresh |
| `match.features` | 216-229 | `campaign_inputs` | pool percentiles + vectors + content signals + the PairInputs: 4 calls and a comprehension in the middle of the function |
| `match.score` | 264-271 | `score_campaign` | the per-creator engine loop + the ranking sort are the body of the function, after `campaign_inputs` |
| `match.load_facts` | 281-284 | `score_creator` | as above (B5 refresh) |
| `match.features` | 289-293 | `score_creator` | as above |
| `match.score` (`includes=rules,pool`) | 297-310 | `score_creator` | one creator: rules, pool and score of each campaign run together in one loop; one span around the loop |

## 3. App code changed (for PR reviewers)

| File | Change | Lines |
|---|---|---|
| `backend/app/core/profiling.py` | **new**: `span(name, **attrs)` = `hpc.profiling.spans.span` when importable, else one shared `nullcontext` | 22 |
| `backend/app/services/pair_scoring.py` | `from app.core.profiling import span` (line 26); the 7 `with span(...)` lines above; one line re-wrapped (`campaign_representations(...)`, line length) and one comment | `git diff -w`: **+11 / −1**; with indentation: +56 / −46 |

There is no behaviour change. The four checks pass against the P3 reference dumps with timers on
(section 5). The backend unit suite has the same 2 failures with and without the change (section 5).

## 4. The generate span hierarchy

```mermaid
flowchart TD
  GA["discovery.generate_all<br/>(batch D, scripts.discovery)"] --> MG["match.generate x campaigns<br/>generate_both"]
  CF["campaign.confirm<br/>(A4, generate_after_confirm, 10 s deadline)"] --> MG2["match.generate<br/>generate_for_campaign"]
  MG --> LF["match.load_facts<br/>campaign + creator facts (SQL)"]
  MG --> RU["match.rules<br/>13 rules x pool"]
  MG --> FE["match.features<br/>pool percentiles, vectors, content signals"]
  MG --> SC["match.score<br/>14 features + Sb/Sc/Sr per pair, ranking"]
  MG --> WR["match.write<br/>top 200 + summary + run (rows)"]
  GA --> CT["match.write_creator_tops<br/>top 3 per creator (rows)"]
  MG2 -.->|"same children"| LF
  RF["creator.opportunities.refresh (B5)"] --> LF2["match.load_facts"] & FE2["match.features"] & SC2["match.score (rules, pool, score)"]
```

## 5. Proof that it changes nothing

| Check (P3 reference, 3-campaign subset) | Timers | Wrapped | Rows ref / new | Result | Seconds |
|---|---|---:|---|---|---:|
| `same_scores` | `PIPELINE_TIMERS=1` | 57 | 8,292 / 8,292 | **PASS** (no mismatches) | 31.0 |
| `same_exclusions` | on | 57 | 53,976 / 53,976 | **PASS** | 30.9 |
| `same_opportunities` | on | 57 | 230 / 230 | **PASS** | 5.2 |
| `same_stored` (`--apply` on the clone) | on | 57 | 1,680 / 1,680 | **PASS** | 32.2 |

The check runs wrote spans as well (to a scratch folder, not committed). In the `same_stored` run,
`match.write` counted 318 rows: 312 scores + 3 runs + 3 summaries. `match.write_creator_tops`
counted 1,365 rows. Both match the stored rows. The dry runs count 0 written rows and carry
`would_write` instead.

| Suite (dead DATABASE_URL, Rule A) | Result |
|---|---|
| `hpc/t5/tests` in `backend/.venv` | 62 passed, 1 skipped (matplotlib) |
| `hpc/t5/tests` in `hpc/t5/.venv` | 43 passed, 2 skipped (no pandas / no app dependencies) |
| `backend/tests` (full) | 1,570 passed, 127 skipped, **2 failed**: `test_output02_commercial::test_exact_pattern_features[PRICE-…₹499…]` and `test_output03_language::test_features_train_only_and_roundtrip`. **Both fail the same way with `pair_scoring.py` reverted** (they were already failing; Output02/03 text features, not touched here) |
| `ruff check` (backend config) | clean |

New tests (`hpc/t5/tests/test_instrument.py`, 8) check that:
- nothing is applied without the switch;
- all 57 targets resolve, applying twice is the same as once, and `restore()` brings the
  originals back (including `COMMANDS`);
- the names follow FLOW_MAP;
- wrappers pass through when timers are off;
- the counter, encoder and LLM wrappers record the right numbers (an unconfigured model is not an
  attempt);
- the route decision attribute and the signup name are right;
- the in-code shim is one shared no-op;
- the idle wrapper marks the sleep and puts it back.

## 6. Smoke run (idle machine)

Run `generate-smoke-20261128T081935Z-24e5`, with nothing else running (CPU load 23 % before
start):
- `scripts.discovery generate-all --campaign` ×3 pinned, as a dry run;
- frozen as_of 2026-11-28, `PIPELINE_TIMERS=1`.

```text
span                                                 wall       self       cpu*            sql           llm           enc       idle   rows
discovery.generate_all                            31.08 s  345.81 ms    26.56 s   53/   3.49 s   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
|- match.generate                                 11.82 s   68.80 ms     9.95 s   16/   1.16 s   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
|  |- match.load_facts                             3.20 s     3.20 s     2.42 s   12/947.47 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
|  |- match.rules                                  3.98 s     3.98 s     3.30 s    0/  0.00 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
|  |- match.features                               1.21 s     1.21 s  953.12 ms    3/177.87 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
|  |- match.score                                  3.16 s     3.16 s     3.05 s    0/  0.00 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
|  `- match.write                               196.17 ms  196.17 ms  156.25 ms    1/ 34.70 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
|- match.generate                                  7.25 s   59.30 ms     5.94 s   16/   1.10 s   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
|  |- match.load_facts                             3.25 s     3.25 s     2.38 s   12/924.98 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
|  |- match.rules                                  1.47 s     1.47 s     1.22 s    0/  0.00 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
|  |- match.features                            895.94 ms  895.94 ms  796.88 ms    3/139.43 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
|  |- match.score                                  1.33 s     1.33 s     1.27 s    0/  0.00 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
|  `- match.write                               232.76 ms  232.76 ms  203.12 ms    1/ 40.55 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
|- match.generate                                  9.67 s   39.79 ms     8.59 s   16/878.48 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
|  |- match.load_facts                             3.42 s     3.42 s     2.61 s   12/854.69 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
|  |- match.rules                                  2.87 s     2.87 s     2.75 s    0/  0.00 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
|  |- match.features                            344.91 ms  344.91 ms  296.88 ms    3/ 21.29 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
|  |- match.score                                  2.98 s     2.98 s     2.88 s    0/  0.00 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
|  `- match.write                                14.36 ms   14.36 ms   15.62 ms    1/  2.50 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
`- match.write_creator_tops                        2.00 s     2.00 s     1.75 s    3/319.74 ms   0/  0.00 ms   0/  0.00 ms    0.00 ms      0
```

**Children against parents** (limit 5 %): every parent is covered.

| Parent | Wall | Children | Uncovered |
|---|---:|---:|---:|
| `discovery.generate_all` | 31.08 s | 30.73 s | 1.1 % |
| `match.generate` (campaign 1) | 11.82 s | 11.75 s | 0.6 % |
| `match.generate` (campaign 2) | 7.25 s | 7.19 s | 0.8 % |
| `match.generate` (campaign 3) | 9.67 s | 9.63 s | 0.4 % |

![waterfall](../figures/instrumentation_discovery_waterfall_generate-smoke-20261128T081935Z-24e5.png)

![stage totals](../figures/instrumentation_stage_totals.png)

**What the first instrumented run shows.** These are indicative: 1 repeat, 3 campaigns. P4
repeats it properly.

| Stage (sum over 3 campaigns) | Seconds (s) | Share | Of which SQL (s) |
|---|---:|---:|---:|
| `match.load_facts` | 9.87 | 32 % | 2.73 (12 queries per campaign) |
| `match.rules` | 8.33 | 27 % | 0 |
| `match.score` | 7.47 | 24 % | 0 |
| `match.features` | 2.45 | 8 % | 0.34 |
| `match.write_creator_tops` | 2.00 | 6 % | 0.32 |
| `match.write` (dry run: builds rows, writes none) | 0.44 | 1 % | 0.08 |
| self time of parents | 0.51 | 2 % | — |

- **Pure Python dominates.** Rules + score = 51 %, which is M1, the main lever, as the M3-scope
  note expected.
- **`load_facts` is mostly Python too.** It is 32 %, but only 28 % of that is SQL; the rest is
  building the creator facts from the rows (M2).
- **The write is small.** 0020 already made it 1 %.
- **Run-to-run spread is about 7 %.** A first smoke run 1 minute earlier took 29.00 s against
  31.08 s. It was discarded because `psutil` was missing from `backend/.venv`, so it had no RSS
  and showed "NoneC" cores; see Problems.
- **Memory:** max RSS 306.6 MB.

## 7. Decisions for you

1. **`match.features` is the feature *inputs*.** That means pool percentiles, vectors, content
   signals and PairInputs. The 14 features themselves are computed per pair inside
   `PairEngine.score`, together with Sb/Sc/Sr, so they are part of `match.score`. Splitting them
   would need a per-pair timer inside the engine (~1,382 x 2 `perf_counter` calls per campaign) or
   a two-pass loop. I left that out (smallest diff); say if you want it.
2. **`search.encode` / `search.write` are counters, not spans.** `SearchIndexService.rebuild`
   encodes and saves one entity at a time in one loop. Encode time is `enc_ms` and write rows are
   `rows`, both on the `search.rebuild` span, plus `sql_ms`. `search.split` is two sibling spans:
   sources, then the current vectors. The same applies to `worker.write`: rows are counted on
   `worker.predict`.
3. **Some spans run per unit of work inside a loop** (not matching):
   - `worker.predict` per claimed creator and output (≤ 20 creators per tick, each one model
     batch of 64 posts);
   - `worker.summary` per creator;
   - `worker.clusters.rebuild` per creator;
   - `ingest.*` per document: about 1,086 x 6 spans in a `load_product_docs` run, about 0.5 s
     of overhead in a run of minutes.

   These are the units the flows describe. Say if you want them reduced to counters.
4. **Span names.** I used the names in your message (`match.*`, `worker.*`, `search.*`,
   `ingest.*`) and updated the Span column of FLOW_MAP section 4 to match. Sections 6–8 keep their
   older, finer plan names; this report is the reference.
5. **Not smoke-run here.** These are checked only by the target/wrapper tests, and need P4's
   harness:
   - A1–A3, A5, A6: need the HTTP app and the fake LLM;
   - B1–B4: OAuth, and the worker models come from Azure Blob;
   - B6/B7 and C: need the E5 snapshot.

## 8. results.csv rows added (5)

| item | setting | wall_s (s) | cpu_s (s) | max_rss_mb (MB) | flags |
|---|---|---:|---:|---:|---|
| `instrumentation_smoke_generate_all` | 3 pinned, dry run, timers on, idle | 31.08 | 26.56 (low precision) | 306.6 | dry_run; read_only_connection; frozen_date; idle_machine; smoke(1 repeat); git_dirty; span_timestamps_on_frozen_clock |
| `instrumentation_check_same_scores` | compare, timers on | 31.0 | — | — | check_run; pipeline_timers=1 |
| `instrumentation_check_same_exclusions` | same | 30.9 | — | — | same |
| `instrumentation_check_same_opportunities` | same | 5.2 | — | — | same |
| `instrumentation_check_same_stored` | same, clone | 32.2 | — | — | same |

## 9. Problems and fixes

| # | Problem | Fix |
|---|---|---|
| 1 | The first timed checks failed: `PydanticSchemaGenerationError … FakeDatetime`. `instrument.apply()` imports the LLM chain module (`langchain_core`, lazy attributes); freezegun's start-up scan then imported them under the frozen clock | `frozen_date` passes `ignore=` for langchain/langsmith/langgraph/openai/groq/transformers/huggingface_hub/sentence_transformers/torch (none decides a date); regression test added; all four checks re-run: PASS |
| 2 | The smoke run's meta showed "NoneC/4T" and had no RSS: `psutil` is not in `backend/.venv` | `psutil==7.2.2` added to `requirements-t5-app.txt` and installed; that run's span file, figure and results row were deleted; re-run on the idle machine |
| 3 | Span `ts_start` and the C1 `ts_utc` were on the frozen clock (2026-11-28T12:00Z), because freezegun patches `time.time` and `datetime.now` | durations use the real `perf_counter` and are unaffected; `ts_utc` corrected to the real start (in the run id, 08:19:35Z) and flagged `span_timestamps_on_frozen_clock` |
| 4 | Dry runs count 0 written rows (nothing is written), which hides the write size | `match.write` / `match.write_creator_tops` carry the service's `would_write` counts as attributes |
| 5 | `rules.evaluate_all` is also called per campaign in `score_creator`, so a global wrapper would create 46 spans per refresh | in-code `match.rules` in `campaign_inputs` only; `score_creator` gets one `match.score` span around its loop |
| 6 | ruff I001 when run from `backend/` (first-party detection differs from the repo root) | lint run as before, from the repo root with `--config backend/pyproject.toml`; the app files also lint clean from `backend/` |
| 8 | ruff: B007 in the new figure script; an older E402 in `hpc/profiling/report.py` | unused loop variable removed; `# noqa: E402` (import after the `sys.path` insert), as in P3 |
| 7 | 2 backend tests fail (Output02 `₹499` pattern, Output03 round trip) | they were already failing: same result with `pair_scoring.py` reverted (stash); not touched here |

## 10. How to run

```bash
cd backend
export DATABASE_URL=<throwaway URL>      # never printed; guard.py checks it
PIPELINE_TIMERS=1 .venv/Scripts/python ../hpc/t5/smoke_generate.py --campaigns 3
../hpc/t5/.venv/Scripts/python -m hpc.profiling.report <run_id> --item ... --figure-prefix instrumentation_
PIPELINE_TIMERS=1 .venv/Scripts/python ../hpc/t5/checks/same_scores.py compare   # proof
```
