# T5 P1: flow map (where the time can go)

Status (28 Nov 2026): read-only map of the code, no code changed. Updated in P1b: rebased onto main, revised event flows (section 4), workload pin. Topic 5, owner Manjusha,
branch `Manjusha-Data-pipeline-workflow`.

| What | Value |
|---|---|
| Code mapped | `origin/main` @ `a9f14a0` (PR #62 matching-storage-slim). It already contains `origin/deploy-worker` @ `51e6148` (the worker). |
| Our branch | rebased onto `a9f14a0` in P1b (T5 commits `9e59be9` P0, `7f8a0c3` P1, `e32c065` P2; never pushed). Before that it was based on `0143c7c`, 4 commits behind. |
| Data counted | throwaway `127.0.0.1:56450/bb_t5_throwaway`, READ ONLY transaction, counts only. P1: Alembic 0019, manifest `f05b4337…`. **P1b: Alembic 0020, manifest `49291dad…`, workload pin `hpc/t5/flows/workload_pin.json`** (counts unchanged). scoring-v2@9f2c8675de31 active. |
| Baseline machine (P3 onward) | this laptop: Intel Core i5-6300U @ 2.40 GHz, 2 cores / 4 threads, 15.9 GiB, Windows 10 Pro 19045, Python 3.13.5. Docker VM 4 CPU / 7.7 GiB. |
| Line numbers | refer to `a9f14a0`. They will drift on later commits; the function names are the stable reference. |

How to read the step tables: **DB calls per call** counts the SQL statements in the code (bulk statement vs
per row is stated; "N+1" means one statement per item). **In-request** means it runs inside the HTTP request.
**Batch** means a script, a cron job or a FastAPI BackgroundTask. Span names follow `<flow>.<step>`
(prefixes `campaign.`, `creator.`, `worker.`, `brand.`, `discovery.`, `search_index.`, `product_docs.`).
They are what P2's `span()` / `@spanned` will use in P3. "(inferred)" marks a conclusion drawn from the
shape of the code, not read directly.

## 1. Overview

```mermaid
flowchart LR
  subgraph REQ["In-request (FastAPI, all sync def)"]
    A["A new campaign: POST/PUT /campaigns -> confirm -> generate (10 s deadline)"]
    B["B new creator: register -> connect -> import at profile save -> opportunities refresh"]
    C["C new brand: register -> setup -> guideline PDF upload"]
  end
  subgraph BG["Background / scheduled"]
    BI["C ingest_in_background (BackgroundTask): extract -> chunk -> E5 -> chunks"]
    W["B worker tick (Azure cron */5): models -> Output01/02/03 -> post vectors -> summary"]
  end
  subgraph CLI["Manual batch scripts"]
    D["D scripts.discovery generate-all"]
    E["E scripts.search_index rebuild"]
    F["F scripts/load_product_docs.py"]
    K["B content_intelligence build-clusters"]
  end
  subgraph DB["Postgres tables"]
    MS[("match_scores, match_runs, match_campaign_summaries")]
    REP[("creator/campaign/brand_representations")]
    DOC[("documents, document_chunks")]
    CI[("creator_content_items, predictions, content_item_embeddings")]
    CL[("creator_content_clusters")]
  end
  A --> MS
  D --> MS
  B --> MS
  B --> CI
  W --> CI
  C -.->|"BackgroundTask"| BI --> DOC
  F --> DOC
  E --> REP
  K --> CL
  REP -.->|"read by scoring"| A
  CL -.->|"read by scoring"| A
```

The overview shows the main finding: **nothing in a request path writes the search index or the
content clusters.** A new campaign, creator or brand gets a vector only from the manual
`scripts.search_index rebuild --apply`, and clusters only from `content_intelligence build-clusters`.
Until those run, scoring falls back to neutral priors for profile and cluster similarity.

## 2. Workload on the throwaway (counts only, no rows)

Script: `hpc/t5/db/workload_counts.py` (guard first, `SET TRANSACTION READ ONLY`, then counts only).
Output: `hpc/t5/reports/data/P1_workload.json`. Figure: `hpc/t5/figures/P1_workload_counts.png`.
The filters mirror the code (Definitions in sections A and C).

| Measure | Throwaway (rows) | Handoff (rows) | Note |
|---|---:|---:|---|
| creators (all `creator_profiles`) | 1,662 | – | |
| **creators in matching pool** (`is_discoverable`) | **1,382** | ~1,381 | 1,381 = creator search vectors; 1 pool creator has no vector |
| creators with content items (any) | 1,621 | – | 1,369 of them are in the pool |
| **content items** | **158,093** | – | worker input; about 114 per creator |
| social accounts | 3,283 | – | |
| campaigns (all / published / requirements confirmed) | 650 / 218 / 531 | – | |
| **live campaigns** (as of 2026-11-28) | **46** | 49–54 | date-dependent, see below |
| brands (all / discoverable) | 339 / 326 | – | |
| **product-sheet documents** | **1,086** | – | guideline documents: 2, other: 0 |
| document chunks (NULL embedding) | 4,927 (16) | – | the 16 NULL vectors are never filled: `embed_pending` has no caller |
| search vectors creator / campaign / brand | 1,381 / 216 / 326 | – | |
| match_scores | 0 | – | no matches stored yet: generate-all has not run on this data |

**Live campaigns depend on the date.** `generate-all` and the opportunities refresh call
`list_opportunity_candidates(today)`, which drops every campaign whose `ends_on` is before today. The same data gives
76 live campaigns as of 20 Nov, 54 as of 25 Nov, 49 as of 26 Nov (the handoff's range), 46 today and 17
as of 5 Dec (`hpc/t5/figures/P1_live_campaigns_by_date.png`, data in
`hpc/t5/reports/data/P1_live_by_date.json`). On main the batch has no `--as-of` option:
`today = datetime.now(UTC).date()` (`backend/scripts/discovery.py:97`) is used both for the campaign list
and for scoring. A baseline repeated on a later day therefore measures a smaller workload. **P3 must pin
the workload.** `--campaign ID` (repeatable, `discovery.py:151`) fixes the campaign set, but `today`
still reaches the eligibility rules, so P3 should also record `campaigns_live` and the UTC date with
every run.

**Pinned in P1b:** `hpc/t5/flows/workload_pin.json` holds as_of 2026-11-28, the 46 campaign IDs
(IDs only) and pool 1,382 (size + sha256 of the IDs). Every later run uses the pin, not "live today".
`workload_counts.py --pin` re-checks it: 46/46 pinned campaigns are live as of the pin date, the set and the pool match.

![live campaigns by as_of date](../figures/P1_live_campaigns_by_date.png)

![workload sizes](../figures/P1_workload_counts.png)

Workload implied by these counts (from the code, not measured):

| Pipeline | Unit of work | Size today | Cost driver from the code |
|---|---|---:|---|
| D generate-all | campaigns x pool creators | 46 x 1,382 = 63,572 pairs | each pair runs 13 rules + 14 features in Python; 15–17 bulk SELECTs per campaign, pool reloaded per campaign |
| A generate on confirm | 1 campaign x pool | 1,382 pairs | same as one D campaign, inside a 10 s request deadline |
| B worker tick | content items x 3 outputs | ≤ 20 creators per tick, about 114 items each | E5 + MLP in batches of 64, then **per-row** SELECT FOR UPDATE + INSERT per item per output |
| B opportunities refresh | 1 creator x live campaigns | 46 pairs | loads the whole 1,382-creator pool for percentile stats |
| E search-index rebuild | stale entities | up to 1,382 + 216 + 326 = 1,924 | **one encoder call per entity**, 4–5 statements + COMMIT per entity |
| F product docs | documents | 1,086 docs, 4,927 chunks | sequential, one transaction per document, PDF parsed twice |

## 3. Differs from plan: every step that is missing, renamed or extra

Steps that are "as planned with change" are only in each flow's own table (sections A–F).

| Flow | Plan step | Status | What the code does | file:function |
|---|---|---|---|---|
| A | campaign_parser_v1 | renamed / split | The parse that the save stores is the deterministic rule reader `brief-rules-0.3` (no LLM). `campaign_parser_v1` is a separate optional endpoint (`AI_CHAINS_ENABLED`) that returns suggestions only. | `backend/app/services/brief_reader.py:285` `read_brief`; `backend/app/services/brief_parse.py:164` `parse` |
| A | search index update | missing | Nothing in the flow writes a campaign vector. Only `scripts.search_index rebuild --apply` does, and only for PUBLISHED campaigns. A just-confirmed (READY) campaign has no vector, so profile_sim falls back to a neutral prior. | `backend/scripts/search_index.py:65` `run` |
| A | top 3 per creator | missing (in A) | Confirm writes the brand-side set only. Creator tops come from D or the opportunities refresh. | `backend/app/services/discovery.py:580` `write_creator_tops` |
| A | (none) | extra | `_present` runs 4 funnel COUNTs on every POST/PUT. | `backend/app/services/campaign.py:454` `_present` |
| A | (none) | extra | The exclusions page reruns full scoring once per relaxable rule (up to 8). Likely the most expensive read. | `backend/app/services/discovery.py:997` `recovery_suggestions` |
| A | (none) | extra | Manual `POST /campaigns/{id}/recommendations/generate` has no deadline. | `backend/app/api/v1/endpoints/matching.py:73` `generate` |
| D | search index update | missing | The batch never touches search vectors. That is E, run before D in the RUNBOOK. | `backend/scripts/search_index.py:65` |
| D | (none) | extra | Any error other than an unconfirmed brief stops the batch, while committed campaigns stay written (inferred from the re-raise). There is no deadline. | `backend/scripts/discovery.py:114-119` |
| D | (none) | extra / unused | `rerank_creators` has no caller. | `backend/app/services/discovery.py:838` |
| B | social sync | renamed / split | 3 requests + 1 BackgroundTask (start, OAuth complete, `run_connection`). Posts and metrics reach the DB only when the creator saves the profile (`import_connection` -> adapter `persist_*`, N+1 per post). | `backend/app/services/social_connection.py:795` `run_connection` |
| B | (none) | extra | Legacy POC callback path with file-based jobs, plus `POST /bluesky/connect`. | `backend/app/api/v1/endpoints/social_connect.py:616` |
| B | (none) | extra | The worker only takes creators with an open run request (`POST /creators/{id}/content-analysis/run`, called by the frontend). Import does not queue it. | `backend/app/services/creator_content_analysis.py:84` `request_run` |
| B | post vectors | renamed | Not a separate step: Output01's E5 vectors are captured (`CaptureEncoder`) and stored as `content_item_embeddings`. | `backend/app/services/content_worker.py:55` |
| B | (none) | extra | `refresh_creator` rewrites the creator's content summary after each creator. | `backend/app/services/content_signals.py:108` |
| B | clusters / engagement | missing (from tick) | Only the manual CLI `content_intelligence build-clusters`. The watch never rebuilds clusters. | `backend/scripts/content_intelligence.py:286` |
| B | search index update | missing | Only the manual `scripts.search_index rebuild --apply`. | `backend/scripts/search_index.py:65` |
| B | (none) | extra (risk, inferred) | With `--split test` in `WATCH_ARGS`, a new creator (`ml_split` NULL) is never taken by the worker. | `backend/app/repositories/content_worker_repo.py:61-89` |
| C | product-sheet ingestion | renamed / missing over HTTP | The only brand upload stores a GUIDELINE PDF. PRODUCT_SHEET rows come only from F. | `backend/app/services/brand.py:315` `upload_document` |
| C | guideline cards | missing | No card entity exists. A guideline is a `documents` row + its chunks. | – |
| C | search index update | missing | Publishing only sets `is_discoverable`. The brand vector comes only from E. Document chunks are never in the search index. | – |
| C | (none) | extra | The multi-step brand setup save (1 INSERT per product, completeness computed twice, heavy `_present`) is the chattiest in-request step. | `backend/app/services/brand.py:438` `_save` |
| C | (none) | extra (perf risk) | The upload route is `async def` but calls the sync service, so DB I/O, the PDF parse and the file write block the event loop. | `backend/app/api/v1/endpoints/brands.py:231` |
| C/F | (none) | extra / unused | `embed_pending` would fill NULL chunk vectors but has no caller. | `backend/app/services/knowledge.py:237` |
| E | (none) | extra (duplicate) | The script loads sources + current vectors for the dry-run diff, then `rebuild()` loads both again (8–9 extra SELECTs). | `backend/scripts/search_index.py:92-95` |
| E | (none) | extra | Safety gate: dry run by default; `--apply` needs a TTY + typed phrase. | `backend/scripts/search_index.py:55` |
| E | documents / chunks | missing (by design) | The search index covers brands, campaigns and creators only. | – |
| F | (none) | extra (duplicate) | Each new PDF is parsed twice (page count, then `extract_pdf`). | `backend/scripts/load_product_docs.py:118,130` |
| F | (none) | extra (duplicate) | `existing_chunk_hashes` runs twice per document, loading the vectors each time. | `backend/app/services/knowledge.py:189` |
| F | search index update | missing | Product sheets never touch `*_representations`. | – |
| F | (none) | extra | The run ends with full-table counts (NULL embeddings, relation size, status GROUP BY). | `backend/scripts/load_product_docs.py:176-182` |

## 4. Revised event flows (P1b, code = origin/main a9f14a0 after the rebase)

These are the three user-facing events as the code on main runs them, with each step marked by
who waits:
- **in-request**: the user waits for the HTTP response.
- **background**: a FastAPI BackgroundTask after the response, seconds later.
- **batch / manual**: a cron job or an operator script, causing a freshness delay until it runs.

The details per step (DB calls, loops) are in sections 6–8. Workload = the pin (section 2):
46 campaigns × 1,382 creators, as_of 2026-11-28.

The Span column gives the names **as instrumented** (`hpc/t5/instrument.py` + the in-code `match.*` stage spans), see `hpc/t5/reports/instrumentation.md`. The finer names in sections 6-8 were the plan; the report lists which of them became counters instead.

### 4A. New campaign: create → save → confirm (generate in the request) → first view

| # | Step | file:function | Who waits | Freshness delay | Span |
|---|---|---|---|---|---|
| A1 | create, with the rule-based brief parse (no LLM) | `backend/app/services/campaign.py:179` `create` → `:270` `_apply_describe` → `backend/app/services/brief_reader.py:285` `read_brief` | in-request | – | `campaign.create` > `campaign.save` > `campaign.parse.rules` |
| A2 | save the wizard steps (describe, competitors, discovery) | `campaign.py:199` `update` → `:221` `_save` | in-request | – | `campaign.update` > `campaign.save` |
| A3 | confirm (`PUT /campaigns/{id}` with `check`) | `campaign.py:361` `_apply_check`, COMMIT | in-request | – | `campaign.update` > `campaign.save` > `campaign.check` |
| A4a | generate: load facts (4 campaign SELECTs + 8–9 bulk creator SELECTs over 1,382 IDs) | `backend/app/services/discovery.py:1451` `generate_after_confirm` → `backend/app/services/pair_scoring.py:249` `score_campaign` → `backend/app/services/eligibility_v4.py:1242/1306` | in-request (same PUT, **10 s deadline**) | – | `campaign.confirm` > `match.generate` > `match.load_facts` |
| A4b | generate: 13 rules × 1,382 creators | `eligibility_v4.py:1148` `evaluate_all` | in-request | – | `match.rules` |
| A4c | generate: 14 features + score | `backend/app/services/pair_engine.py:294` `PairEngine.score` | in-request | – | `match.features`, `match.score` |
| A4d | generate: write the top 200 ELIGIBLE + summary + run | `discovery.py:554` `_write_campaign` → `match_storage.campaign_selection`, `put_run`, `replace_scores`, `replace_summary`, COMMIT | in-request | – | `match.write` (rows) |
| A5 | first view: recommendations page (~17 SELECTs) | `discovery.py:900` `recommendations` | in-request | – | `campaign.recommendations`, `campaign.exclusions` |
| A6 | explanation: `match_detail`, then routing, then `explain_match_v1` (**fake LLM, fixed 1.85 s**; only on route `main`/`fallback`, see P1b section 6), else template | `backend/app/services/match_explanation.py:162` `explain` | in-request | – | `campaign.explain` > `llm.route` (route, decision) > `llm.chain` (llm attempts) |
| (A7) | campaign search vector (after publish only) | `scripts/search_index.py` rebuild (flow E) | manual | until an operator runs E | `search.rebuild` > `search.split` (+ encode, rows counters) |
| (A8) | creators' top-3 opportunities including this campaign | flow D `write_creator_tops`, or a creator's refresh (B5) | batch / per creator | until D runs or the creator refreshes | `match.write_creator_tops` (rows) |

The reference timing before PR62 (P1b section 4) was a dry run of the same scoring: **7.3–19.4 s per campaign** on this
laptop, 38 of 46 above the 10 s deadline. P3 measures A4 with spans on the 0020 code.

```mermaid
flowchart TD
  classDef req fill:#dbeafe,stroke:#257de0,color:#191919
  classDef bg fill:#f3f4f6,stroke:#666666,color:#191919,stroke-dasharray: 4 3
  A1["A1 POST /campaigns: create + read_brief (rules)"]:::req --> A2["A2 PUT /campaigns/{id}: save steps"]:::req
  A2 --> A3["A3 PUT /campaigns/{id} check: confirm + COMMIT"]:::req
  A3 --> G["A4 generate in the same request (10 s deadline)"]:::req
  G --> A4a["A4a load facts: 4 + 8-9 bulk SELECT"]:::req
  A4a --> A4b["A4b 13 rules x 1,382"]:::req
  A4b --> A4c["A4c 14 features + score"]:::req
  A4c --> A4d["A4d write top 200 ELIGIBLE + summary + match_runs"]:::req
  G -->|"timeout"| T["clear set: not generated"]:::req
  A4d --> A5["A5 GET recommendations (~17 SELECT)"]:::req
  A5 --> A6["A6 POST explain: route, fake LLM 1.85 s or template"]:::req
  A3 -.->|"after publish; operator"| A7["A7 search_index rebuild: campaign vector"]:::bg
  A4d -.->|"batch D or creator refresh"| A8["A8 creator top-3 rows"]:::bg
```

Legend: solid blue = in-request (the user waits); dashed grey = batch / manual (freshness delay).

### 4B. New creator: signup → social sync → worker tick → opportunities refresh

| # | Step | file:function | Who waits | Freshness delay | Span |
|---|---|---|---|---|---|
| B1 | signup (PBKDF2 210k iterations) | `backend/app/services/auth_service.py:72` `register` | in-request | – | `creator.signup` |
| B2a | start the connection + OAuth complete | `backend/app/services/social_connection.py` (start, complete) | in-request | – | `creator.sync.start`, `creator.sync.oauth_complete` |
| B2b | read the account, metrics and posts (**T5: recorded posts, no platform calls**) | `social_connection.py:795` `run_connection` | background (BackgroundTask) | seconds (the browser polls) | `creator.sync.read_account` |
| B2c | import at profile save: account, snapshot, posts (N+1 per post) | POST/PUT `/creators` → `import_connection` → adapter `persist_*_combined` | in-request | – | `creator.sync.import` |
| B3 | ask for content analysis (the frontend calls it on the setup step) | `backend/app/services/creator_content_analysis.py:84` `request_run` | in-request | – | `creator.analysis.request` |
| B4 | worker tick: queue count → model fetch (Blob + SHA) → claim ≤ 20 → Output01 E5 + MLP (batch 64) + post vectors → Output02/03 subprocesses → summary → close | `backend/scripts/worker_job.sh`, `backend/scripts/content_intelligence.py` `watch`, `backend/app/services/content_worker.py` | batch (Azure cron `*/5`) | **0–300 s wait + tick time** | `worker.watch` (idle) > `worker.tick` > `worker.run` > `worker.models`, `worker.predict` (rows, encode), `worker.summary` |
| B5 | opportunities refresh: score vs the 46 live campaigns, store the top 3 | `discovery.py:1198` `refresh_for_creator` | in-request (`MATCHING_V2_ENABLED`) | – | `creator.opportunities.refresh` > `match.load_facts`, `match.features`, `match.score` |
| B6 | search vector for this creator | `scripts/search_index.py` rebuild `--apply` (typed phrase, whole corpus, 1 encoder call per stale entity) | manual | until an operator runs it | `search.rebuild` > `search.split` (+ encode, rows counters) |
| B7 | content clusters + cluster engagement | `content_intelligence build-clusters --creator ID` (ML venv) | manual | until an operator runs it | `worker.clusters.rebuild` |

**Time to fully matchable** = B1…B3 (the user waits) + cron wait (0–300 s) + B4 tick + **B6
search_index rebuild for that creator + B7 build-clusters**, plus the operator's delay before running
B6 and B7. Until B6 and B7 have run, B5 scores the creator with neutral priors for profile similarity and
cluster fit. A refresh done earlier is therefore valid but less informed. P3 measures each term; the operator delay is reported as a
separate, unbounded term.

```mermaid
flowchart TD
  classDef req fill:#dbeafe,stroke:#257de0,color:#191919
  classDef bg fill:#f3f4f6,stroke:#666666,color:#191919,stroke-dasharray: 4 3
  B1["B1 POST /auth/register"]:::req --> B2a["B2a start connection + OAuth complete"]:::req
  B2a --> B2b["B2b run_connection: recorded posts (BackgroundTask)"]:::bg
  B2b --> B2c["B2c POST/PUT /creators: import posts (N+1)"]:::req
  B2c --> B3["B3 POST content-analysis/run: open request"]:::req
  B3 -.->|"cron */5: wait 0-300 s"| B4["B4 worker tick: models, Output01/02/03, post vectors, summary"]:::bg
  B2c --> B5["B5 POST /creators/me/opportunities/refresh: top 3 of 46"]:::req
  B4 -.->|"operator"| B6["B6 search_index rebuild: creator vector"]:::bg
  B4 -.->|"operator"| B7["B7 build-clusters: clusters + engagement"]:::bg
  B6 -.->|"fully matchable"| M["creator fully matchable"]:::bg
  B7 -.-> M
  M -.->|"refresh again"| B5
```

### 4C. New brand: signup → guideline upload → search vector by script

| # | Step | file:function | Who waits | Freshness delay | Span |
|---|---|---|---|---|---|
| C1 | signup | `auth_service.py:72` `register` | in-request | – | `brand.signup` |
| C2 | brand setup + publish (`is_discoverable`) | `backend/app/services/brand.py:438` `_save` | in-request | – | `brand.setup` |
| C3a | guideline upload: checksum, page count (pypdf), file write, INSERT `GUIDELINE`, COMMIT (`async def` route calling sync code) | `backend/app/api/v1/endpoints/brands.py:231` → `brand.py:315` `upload_document` | in-request | – | `brand.upload` |
| C3b | ingest: extract → chunk (300/50 tokens) → E5 (64 per call, batch 32, changed chunks only) → replace chunks → READY | `backend/app/services/knowledge.py:279` `ingest_in_background` | background | seconds to minutes (PDF size) | `ingest.document` > `ingest.extract`, `ingest.chunk`, `ingest.embed`, `ingest.write` |
| C4 | brand search vector (profile + ACTIVE products) | `scripts/search_index.py` rebuild `--apply` (flow E) | manual | until an operator runs it | `search.rebuild` > `search.split` (+ encode, rows counters) |
| – | product sheets | stay in pipeline F (`scripts/load_product_docs.py`); there is no HTTP path for them | batch | – | `product_docs.load` > `ingest.document` > `ingest.*` |

```mermaid
flowchart TD
  classDef req fill:#dbeafe,stroke:#257de0,color:#191919
  classDef bg fill:#f3f4f6,stroke:#666666,color:#191919,stroke-dasharray: 4 3
  C1["C1 POST /auth/register"]:::req --> C2["C2 POST/PUT /brands: setup + publish"]:::req
  C2 --> C3a["C3a POST /brands/{id}/documents: guideline PDF"]:::req
  C3a -.->|"BackgroundTask"| C3b["C3b ingest: extract, chunk, E5, chunks, READY"]:::bg
  C2 -.->|"operator"| C4["C4 search_index rebuild: brand vector"]:::bg
  F["pipeline F load_product_docs: product sheets"]:::bg -.->|"not part of this event"| C3b
```

Status of the version gap (formerly section 4): **resolved in P1b**. The branch was rebased onto
origin/main `a9f14a0` and the throwaway upgraded to Alembic 0020 (manifest `49291dad…`); see
`hpc/t5/reports/P1b_sync_main.md`.

## 5. Where P3 should put spans first

| Priority | Span(s) | Why |
|---|---|---|
| 1 | `discovery.generate_all.campaign.{load_facts,eligibility,score,write}` | largest CPU workload (63,572 pairs); pool reloaded per campaign |
| 2 | `campaign.generate.*` inside `PUT /campaigns/{id}` | must fit a 10 s deadline on a 2-core laptop |
| 3 | `worker.tick.predict.*`, `worker.tick.creator` | encoder + per-row writes over 158k items |
| 4 | `search_index.rebuild.{embed,write}` | one encoder call + one commit per entity |
| 5 | `product_docs.ingest.{extract,chunk,embed,write}` | sequential docs, double parse, double SELECT |
| 6 | `campaign.explain.*`, `campaign.exclusions.recovery` | LLM (fake, fixed 1.85 s) and up to 8 rescoring passes |

Span granularity: P2 measured about 70 µs per *enabled* span on this laptop (most of it is the
two RSS reads). So spans go on stages, never on a per-creator or per-pair loop body: 63,572 spans would add
about 4.4 s.

---

## 6. Flows A (new campaign) and D (generate-all)

Source: origin/main @ a9f14a0 (merge of PR #62 "matching-storage-slim"), read only. Paths are repo-relative.
Everything below was read from code unless marked "(inferred)".

General facts that hold for every row:

- Every endpoint involved is a plain `def` (sync). FastAPI runs it in its threadpool. No route in these flows is `async`, and none uses `BackgroundTasks`.
- Each request uses one SQLAlchemy `Session` (`DbSession` dependency). Auth (`require_role` -> `get_current_user`, backend/app/api/deps.py:44/102) adds its own user lookup per request, which is not counted below (inferred: 1 SELECT users).
- Feature flags: `MATCHING_V2_ENABLED` (default False, backend/app/core/config.py:75) gates generate-on-confirm and every `/recommendations`, `/matches` and `/exclusions` route. `AI_CHAINS_ENABLED` (default False, config.py:90) gates `/parse-brief` and `/explain`.
- "DB calls" counts statements seen in the code. `db.get()` may be served from the identity map with 0 SQL; where that matters it is written "0-1".
- LLM settings for chains (backend/app/ai/chains/base.py:53 `chain_settings`): timeout `AI_CHAIN_TIMEOUT_SECONDS`=8 s, SDK `max_retries`=`AI_CHAIN_MAX_RETRIES`=2, max tokens `AI_CHAIN_MAX_TOKENS`. Main provider is `LLM_*` (default `openai_compatible`, Gemini endpoint, model `gemini-3.5-flash-lite`, config.py:160-162). The fallback is `LLM_FALLBACK_*` (e.g. Groq, empty by default).
- Encoder: `intfloat/multilingual-e5-small` @ `fd1525a9…` (backend/app/core/content_policy.py:11-12). **No encoder runs in flows A or D.** Scoring only reads stored vectors (cosine in `pair_engine`).

---

### FLOW A: new campaign -> confirm -> generate -> first view

#### A.1 Steps

| # | Plan step | file:function | sync/async | in-request / batch | DB calls per call | LLM / encoder calls | Loops | Proposed span |
|---|---|---|---|---|---|---|---|---|
| A1 | create campaign | backend/app/api/v1/endpoints/campaigns.py:96 `create_campaign` -> backend/app/services/campaign.py:179 `CampaignService.create` -> :221 `_save` | sync | in-request (`POST /campaigns`) | brand `get_by_user` 1 SELECT. `BrandService.completeness` (backend/app/services/brand.py:150 -> `_facts` :552): 3 SELECT (accounts, count active products, documents). `campaigns.add` 1 INSERT (flush). If `describe` is present: `list_products` 1 SELECT when a product_id is given. Then the commit, `refresh` 1 SELECT and `_present` (see A9). | none | none | `campaign.create` |
| A2 | campaign_parser_v1 (brief parse), **rules part** | backend/app/services/campaign.py:270 `_apply_describe` (runs when `read_brief=true` on POST or PUT) -> backend/app/services/brief_reader.py:285 `read_brief` | sync | in-request (POST or PUT `/campaigns`) | `list_competitors` 1 SELECT (whole competitor_registry). `get_requirements` 0-1 SELECT, plus 1 INSERT if the row is missing. `replace_competitor_policies` 1 DELETE + 1 INSERT (add_all). UPDATE campaigns/requirements at the commit. | **none**: deterministic regex and keyword reader (`PARSER_VERSION = "brief-rules-0.3"`, brief_reader.py:25) | competitor registry entries (registry size) | `campaign.parse.rules` |
| A3 | campaign_parser_v1 (brief parse), **LLM part** (optional, separate call) | backend/app/api/v1/endpoints/ai.py:100 `parse_brief` -> backend/app/services/brief_parse.py:164 `BriefParseService.parse` | sync | in-request (`POST /campaigns/{id}/parse-brief`). Only when `AI_CHAINS_ENABLED` is on and the client calls it. | campaign get 0-1, brand `get_by_user` 1. `DataRouter.route` (backend/app/services/ai_data_router.py:40 -> backend/app/repositories/ai_routing_repo.py:58 `marks`): 4 SELECT (pair_labels, campaigns, document uploads, brand_profiles). `log_chain` (backend/app/services/ai_chain_support.py:110): 1 INSERT ai_execution_logs. `_keep_confidence`: requirements get 0-1 + 1 UPDATE at commit. Total about 6 SELECT + 1 INSERT + 1 UPDATE. | 1 chain `campaign_parser_v1` (backend/app/ai/chains/campaign_parser.py:13 -> base.py:88 `run_routed`). Route `main` (all-synthetic data): main provider, then the fallback provider once on failure (`run_chain` :108). Route `fallback` (real/gold data with ZDR): fallback provider only. Route `none`: no call. Each provider call is `extract_with_stats` (backend/app/ai/llm/structured.py:249): up to 2 attempts (1 repair retry), plus a free re-ask if the json_schema method is rejected. SDK retries are on top of that. Worst case about 2 providers x 2 attempts x (1+2 SDK retries). | none (the check over fields in `check_draft` :80 is constant-size) | `campaign.parse.llm` (children `campaign.parse.llm.route`, `campaign.parse.llm.call`, `campaign.parse.llm.check`, `campaign.parse.llm.log`) |
| A4 | save | backend/app/api/v1/endpoints/campaigns.py:122 `update_campaign` -> backend/app/services/campaign.py:199 `update` -> :221 `_save` | sync | in-request (`PUT /campaigns/{id}`) | `_owned`: campaign get 1 + brand `get_by_user` 1. `brands.get` 0-1. The step parts: describe (A2), competitors (1 SELECT + 1 DELETE + 1 INSERT), discovery (get policy 0-1, INSERT if new). 1 COMMIT (flushes UPDATEs), `refresh` 1 SELECT, then `_present` (A9). | none | none | `campaign.save` |
| A5 | PUT /campaigns/{id} confirm | same route; `_apply_check` backend/app/services/campaign.py:361. Generation is triggered at :204-209 when `body.check` is set, `confirmed_at` is set and `matching_v2_enabled` is on. | sync | in-request (`PUT /campaigns/{id}` with `check`) | `_owned` 2 SELECT. `get_requirements` 0-1. `get_discovery_policy` 0-1, plus 1 INSERT of the default ADJACENT policy (:412-413). 1 COMMIT (UPDATE campaigns, UPDATE campaign_requirements). `refresh` 1 SELECT. `_present` (A9) about 7 SELECT. | none | `settle_deliverables` over the deliverable lines | `campaign.confirm` (child `campaign.confirm.save`) |
| A6 | generate matches (wrapper) | backend/app/services/discovery.py:1451 `generate_after_confirm` -> :731 `DiscoveryService.generate_for_campaign` (deadline = now + `MATCHING_GENERATE_TIMEOUT_SECONDS`=10 s, config.py:78) | sync | **in-request**: runs inside the same PUT, after its commit. It is not a background task. The PUT response body (`out`) was built before generation. | `DiscoveryService.__init__` (:339) -> `active_matching_config` (backend/app/services/matching_config.py:71): 1 SELECT model_versions (active match_ranker). The YAML is read through `lru_cache`. `_own_campaign` 0-1 + 1 SELECT. On `ScoringTimeout`: rollback, then `clear_campaign_set` (:798) = the replace_scores statements with no rows (DELETE evidence, UPDATE proposals, DELETE scores, DELETE exclusions) + DELETE match_campaign_summaries + COMMIT. Any other error: rollback and log. The confirmation is never undone. | none | none | `campaign.generate` (child `campaign.generate.timeout_clear`) |
| A7a | generate: load facts (campaign) | backend/app/services/pair_scoring.py:249 `score_campaign` -> :199 `campaign_inputs` -> backend/app/services/eligibility_v4.py:1242 `EligibilityV4Service.campaign_facts` | sync | in-request (inside A6) | `campaign_context` (backend/app/repositories/match_repo.py:666): 2 SELECT (campaign+requirements+brand join, then products). `competitor_policies_for` (backend/app/repositories/campaign_repo.py:105): 1 SELECT. `active_models` (backend/app/repositories/content_intelligence_repo.py:47): 1 SELECT. Raises `EligibilityV4Error` if requirements are not confirmed. | none | competitor policies of the campaign | `campaign.generate.load_facts.campaign` |
| A7b | generate: load facts (creators = pool) | backend/app/services/eligibility_v4.py:1306 `creator_facts` | sync | in-request | All bulk statements, a constant count, each `IN (<all pool ids>)`: `list_discoverable` 1 (backend/app/repositories/creator_repo.py:56), preferences 1, active rates 1, active bundles 1, accounts + newest snapshot 1 (group-by subquery, match_repo.py:734), availability 1, signed deals 1, negotiations 1, competitor posts 0-1 (only if the campaign has competitor policies; one OR of `caption ILIKE %@handle%` per handle, match_repo.py:776). **8-9 SELECT, no N+1.** | none | Python build of `CreatorFacts`: N = discoverable creators, with inner loops over each creator's rates, bundles, accounts, blocks, posts, deals and negotiations | `campaign.generate.load_facts.creators` |
| A7c | generate: "13 rules" eligibility | backend/app/services/eligibility_v4.py:1148 `evaluate_all` -> :1091 `evaluate` over `RULES` :1056 | sync | in-request | 0 (pure) | none | N creators x 13 rules (R9 also loops the creator's posts x competitor names) | `campaign.generate.eligibility` |
| A7d | generate: pool + vectors + content signals | backend/app/services/pair_scoring.py:213 `pool_for` (built in memory from the loaded facts, 0 SQL). `creator_representations` 1 SELECT (IN over the scorable ids), `campaign_representations` 1 SELECT. `_content_for` :145: `active_models` 1 SELECT + `current_clusters_for` 0-1 SELECT (only when all content models are active). | sync | in-request | 3-4 SELECT | none (stored vectors only, pinned to the e5-small revision) | scorable creators (N minus EXCLUDED) | `campaign.generate.load_vectors` |
| A7e | generate: "14 features" + score | backend/app/services/pair_scoring.py:260 loop -> backend/app/services/pair_engine.py:294 `PairEngine.score` | sync | in-request | 0 (pure). The deadline is checked every 100 creators (:261). | none (cosine over stored 384-d vectors) | N creators (EXCLUDED ones return early, rules only). Then sorted by `rank_key`. | `campaign.generate.score` |
| A7f | generate: select top 200 + slim rows | backend/app/services/discovery.py:554 `_write_campaign` -> backend/app/services/match_storage.py:55 `campaign_selection` (top `MATCHING_STORE_PER_CAMPAIGN`=200 **PASS-only** pairs) -> discovery.py:529 `_stored_rows` | sync | in-request | `db_order` (match_repo.py:544): 2 SELECT `unnest(...) ORDER BY` (collation sort for the evidence keys and the review keys of all ≤200 picks; 0 when there are no keys) | none | ≤200 picks x evidence items | `campaign.generate.select` |
| A7g | generate: replace_scores + match_runs + summary | discovery.py:570 `put_run` (match_repo.py:518), :571 `replace_scores` (match_repo.py:294), :575 `replace_summary` (match_repo.py:531), then COMMIT at :754 | sync | in-request | `put_run`: 0-1 SELECT (`db.get` MatchRun) + 1 INSERT. `replace_scores` in a SAVEPOINT: 1 DELETE match_evidence (legacy rows), 1 UPDATE proposals SET match_score_id=NULL, 1 DELETE match_scores, 1 DELETE eligibility_exclusions, 1 **bulk** INSERT match_scores (executemany, ≤200 rows, evidence held as JSONB in the row). `replace_summary`: 1 DELETE + 1 INSERT match_campaign_summaries (counts, top 20 scores, compact exclusion list). 1 COMMIT. **About 1 SELECT + 3 DELETE + 1 UPDATE + 3 INSERT.** | none | none (bulk) | `campaign.generate.replace_scores` |
| A7h | generate: first page | discovery.py:760-772 (`_names` for the top 20) | sync | in-request | 1 SELECT creator_profiles | none | 20 rows | `campaign.generate.first_page` |
| A8 | search index update | **Not in this flow.** Campaign vectors are written only by backend/scripts/search_index.py:65 `run` (`rebuild --apply`) -> backend/app/services/search.py:61 `SearchIndexService.rebuild`. | sync | batch (manual CLI, typed phrase) | `documents()` several SELECT. Then per stale document: SELECT … FOR UPDATE + SELECT current row + UPDATE old row + INSERT + COMMIT (**per-row**, backend/app/repositories/search_repo.py:243 `save`). | e5-small `encoder.documents([doc])`, **one document per call** (the internal `batch_size=32` is never filled) | every public creator, brand and campaign. Campaigns must be PUBLISHED + discoverable + confirmed (search_repo.py:108-118). | `campaign.search_index.rebuild` (if instrumented; it is a script) |
| A9 | (extra) present campaign | backend/app/services/campaign.py:454 `_present` (runs at the end of every POST/PUT/GET) | sync | in-request | requirements 0-1, discovery policy 0-1, `funnels` 4 SELECT (campaign_repo.py:195: scores count, distinct matched, proposals, collaborations), competitor policies 1 SELECT. About 5-7 SELECT. | none | none | `campaign.present` |
| A10 | first view of recommendations | backend/app/api/v1/endpoints/matching.py:79 `recommendations` -> backend/app/services/discovery.py:900 `DiscoveryService.recommendations` | sync | in-request (`GET /campaigns/{id}/recommendations`) | `__init__` 1 (model_versions). `_own_campaign` 1-2. `page_scores` 2 (GROUP BY totals + page). Summary 0-1. `_names` 1. `_snapshots` 2 (profiles, accounts). `_review_rows` 0 (stored rows carry `components.review`). `evidence_for` 0 (compact JSON; +1 only for legacy rows). `scores_for` (all ≤200 rows) 1. `latest_changes` 6 SELECT max(). `runs_for` 1. `get_requirements` 0-1. With a price_band/platform filter: +1-2. **About 16-18 SELECT.** | none | page rows (≤100) | `campaign.recommendations` (children `campaign.recommendations.page`, `campaign.recommendations.staleness`) |
| A11 | open one match (E02) | matching.py:107 `match` -> discovery.py:1064 `match_detail` | sync | in-request (`GET /matches/{campaign}/{creator}`) | campaign 0-1, brand `get_by_user` 1, creator `get_by_user` 1, `get_pair` 1, `runs_for` 1, requirements 0-1, owner brand 0-1, `_live_campaigns` 1, `active_rates_for` 1, `_neighbours` -> `scores_for` the whole campaign set 1 (≤200 rows), names 1. About 9-11 SELECT. **If the pair is not stored** (outside the top 200, or a REVIEW pair): summary 1 + `_live_pair` -> `score_campaign(creator_ids=[id])`, a full A7a-A7e for one creator (about 15 SELECT). It is cached in process for `MATCHING_LIVE_CACHE_SECONDS`=120 s, with the 10 s deadline. | none | none (1 creator) | `campaign.match_detail` (child `campaign.match_detail.live_pair`) |
| A12 | explanations (explain_match chain) | backend/app/api/v1/endpoints/ai.py:73 `explain_match` -> backend/app/services/match_explanation.py:162 `MatchExplanationService.explain` | sync | in-request (`POST /matches/{c}/{cr}/explain`) | Calls `match_detail` in full first (A11: about 10 SELECT + a possible live pair). Cache hit (process `TTLCache`, key `match_score_id:view:prompt_version`; live pairs have no id and are never cached): 1 INSERT ai_execution_logs + COMMIT. Miss: `match_route` -> `DataRouter.route` 5 SELECT (pair_labels, creator_profiles, campaigns, uploads, brand_profiles) + 1 INSERT log + COMMIT. | 1 chain `explain_match_v1` (backend/app/ai/chains/explain_match.py:12 -> `run_routed`), with the same routing, fallback and retry rules as A3. The output is checked by `ungrounded_numbers`. A failure falls back to a template (no 2nd LLM call). | none (≤5 signals per side, ≤8 evidence items) | `campaign.explain` (children `campaign.explain.detail`, `campaign.explain.route`, `campaign.explain.llm`, `campaign.explain.log`) |
| A13 | (extra) manual generate | matching.py:73 `generate` -> discovery.py:731 `generate_for_campaign` with **no deadline** | sync | in-request (`POST /campaigns/{id}/recommendations/generate`) | as A6-A7h | none | as A7 | `campaign.generate.manual` |
| A14 | (extra) exclusions page (E03) | matching.py:94 `exclusions` -> discovery.py:964 `exclusions` -> :997 `recovery_suggestions` | sync | in-request | own 2, summary 1, `db_order` 1 (cached 120 s). `_with_details` -> `_live_run` for the page's creators: a full `eligibility_run` (about 13 SELECT). Names 1. **Plus one full `score_campaign(creator_ids=…, relax_rule=code)` (about 15 SELECT + scoring) per relaxable rule (up to 8 rules) that has creators excluded only by it.** | none | page rows, ≤8 relaxable rules x their creators | `campaign.exclusions` (child `campaign.exclusions.recovery`) |

Names of the **13 eligibility rules** (backend/app/services/eligibility_v4.py:1056 `RULES`; modes in backend/app/core/matching/config/eligibility-v4.yaml:10-71): R1 GEOGRAPHY (hard), R2 PLATFORM (hard), R3 CONTENT_TYPE (hard), R4 LANGUAGE (hard), R5 BUDGET (hard), R6 CREATOR_BLOCK (hard; also covers a paused creator, :672), R7 AVAILABILITY (hard), R8 FOLLOWERS (hard), R9 COMPETITOR (hard, fails only for EXCLUDE + verified paid), R10 DEAL_MODEL (soft), R11 CONTENT_RULES (soft), R12 EXCLUSIVITY (hard), R13 WORKLOAD (soft). That is 13, as the plan says: 10 hard and 3 soft. A soft FAIL becomes REVIEW. Every rule always runs, with no short-circuit.

Names of the **14 features** (backend/app/services/pair_engine.py:350-370; weights in backend/app/core/matching/config/scoring-v1.yaml:28-33). That is 14, as the plan says:
- brand side (7, weights by objective): content_fit (made of best_cluster / profile_sim / category_share / intent_fit), category_fit, reach_fit, engagement, cluster_engagement, authenticity, budget_fit.
- creator side (7): category_pref, pay_fit, deal_model_fit, rules_fit, values_fit, workload_fit, brand_pref (always 1.0).

Sb and Sc are weighted sums. Sr = `reciprocal.reciprocal(Sb, Sc)` (harmonic), then the creator-side gate (`gate.yaml`).

#### A.2 Flowchart

```mermaid
flowchart TD
  A1["POST /campaigns (create_campaign)"] --> A2["_apply_describe + brief_reader.read_brief (rules, no LLM)"]
  A2 --> A9["_present (funnels: 4 SELECT)"]
  A2 -.->|"optional, AI_CHAINS_ENABLED"| A3["POST /campaigns/{id}/parse-brief (campaign_parser_v1 LLM, suggestions only)"]
  A3 --> A3L["log_chain: INSERT ai_execution_logs"]
  A9 --> A4["PUT /campaigns/{id} (save describe / competitors)"]
  A4 --> A5["PUT /campaigns/{id} with check (confirm: _apply_check, COMMIT)"]
  A5 -->|"MATCHING_V2_ENABLED"| A6["generate_after_confirm (same request, 10 s deadline)"]
  A6 --> A7a["campaign_facts: 4 SELECT"]
  A7a --> A7b["creator_facts: 8-9 bulk SELECT over all discoverable creators"]
  A7b --> A7c["evaluate_all: N x 13 rules"]
  A7c --> A7d["pool (in memory) + representations + clusters: 3-4 SELECT"]
  A7d --> A7e["PairEngine.score: N x 14 features"]
  A7e --> A7f["campaign_selection: top 200 PASS + db_order x2"]
  A7f --> A7g["put_run + replace_scores + replace_summary + COMMIT"]
  A7g --> A7h["first page names (1 SELECT)"]
  A6 -->|"ScoringTimeout"| A6T["clear_campaign_set (not_generated)"]
  A7h --> A10["GET /campaigns/{id}/recommendations (~17 SELECT)"]
  A10 --> A11["GET /matches/{c}/{cr} (match_detail)"]
  A11 -->|"pair not stored"| A11L["_live_pair: score_campaign for 1 creator (cache 120 s)"]
  A10 --> A12["POST /matches/{c}/{cr}/explain"]
  A12 --> A11
  A12 --> A12R["DataRouter.route: 5 SELECT"]
  A12R --> A12C["explain_match_v1 LLM (main / fallback / none)"]
  A12C --> A12G["number check, else template; INSERT ai_execution_logs"]
  S["scripts/search_index.py rebuild (manual; PUBLISHED campaigns only)"] -.->|"not triggered by this flow"| A7d
```

#### A.3 Differs from plan

| Plan step | Status | What the code does | file:function |
|---|---|---|---|
| create campaign | as planned with change | The first save makes a DRAFT. It is refused (409) until the brand profile is complete, which costs 3 extra SELECTs. If `read_brief` is set, the brief is read in the same call. | backend/app/services/campaign.py:179 `create` |
| campaign_parser_v1 (brief parse) | renamed / split | The parse that the save path stores is the **deterministic rule reader** `brief-rules-0.3`, with no LLM. `campaign_parser_v1` is a **separate, optional** endpoint behind `AI_CHAINS_ENABLED`. It returns suggestions only, never writes requirement values, and stores only `extraction_confidence["ai"]` plus a log row. | backend/app/services/brief_reader.py:285 `read_brief`; backend/app/services/brief_parse.py:164 `parse` |
| save | as planned with change | Every wizard step is the same `PUT /campaigns/{id}` with optional parts (describe, check, discovery, competitors, publish). There is one commit per PUT. | backend/app/services/campaign.py:221 `_save` |
| PUT confirm | as planned with change | Confirm is the `check` part: PARSED -> READY. It also creates the default ADJACENT discovery policy. Confirming does **not publish**; that is a later PUT with `publish`. | campaign.py:361 `_apply_check` |
| generate matches | as planned with change | It runs **synchronously inside the PUT** (not in the background), after the confirm commit, with a 10 s deadline. On timeout the set is cleared. Errors are swallowed and the confirmation stays. It runs only with `MATCHING_V2_ENABLED`. The campaign is READY (not live) at this point. | backend/app/services/discovery.py:1451 `generate_after_confirm` |
| load facts | as planned | 4 + 8-9 bulk SELECTs, a constant count. The whole discoverable pool is loaded each time, with no per-campaign narrowing in SQL. | eligibility_v4.py:1242 `campaign_facts`, :1306 `creator_facts` |
| "13 rules" eligibility | as planned | 13 rules (10 hard, 3 soft), all evaluated for each pair. REVIEW pairs are still scored. | eligibility_v4.py:1056 `RULES`, :1091 `evaluate` |
| "14 features" | as planned | 7 brand-side + 7 creator-side. content_fit is itself made of 4 sub-signals. | pair_engine.py:294 `score` |
| score | as planned with change | Sr is harmonic, then the creator-side gate. The deadline is checked every 100 creators, but not during the load. | pair_scoring.py:249 `score_campaign` |
| replace_scores | as planned with change (0020) | Only the **top 200 PASS (ELIGIBLE) pairs** are stored. REVIEW pairs are scored but not stored, so E01 "review" lists are empty and those pairs are scored live on request. Evidence goes to a JSONB column, so no match_evidence rows are written. Versions go once to `match_runs`. Counts, the top 20 scores and the compact FAIL/REVIEW list go to `match_campaign_summaries`. `eligibility_exclusions` rows of the campaign are deleted and not rewritten. | discovery.py:554 `_write_campaign`; match_storage.py:55 `campaign_selection`; match_repo.py:294/518/531 |
| top 3 per creator | missing (in flow A) | Confirm/generate writes **only BRAND_TO_CREATOR**. A creator's CREATOR_TO_BRAND top 3 is written only by the batch (D7) or by `POST /creators/me/opportunities/refresh` (`refresh_for_creator`). | discovery.py:580 `write_creator_tops`, :1198 `refresh_for_creator` |
| search index update | missing | Nothing in flow A writes a search vector. Campaign vectors exist only after a manual `scripts.search_index rebuild --apply`, and only for **PUBLISHED** campaigns. At confirm time (READY) a new campaign has no vector, so `profile_sim` / content_fit takes the neutral prior with confidence 0 (pair_engine.py:483 "no campaign vector of the pinned encoder"). | backend/scripts/search_index.py:65 `run`; backend/app/services/search.py:61 `rebuild` |
| first view of recommendations | as planned with change | About 17 SELECTs per page. Totals come from the summary row. Staleness runs 6 max() queries. | discovery.py:900 `recommendations` |
| explanations (explain_match chain) | as planned with change | It runs the whole `match_detail` first, then the process TTL cache, then 5 routing SELECTs, then one LLM call (main->fallback or fallback-only by data kind), then a number check, else a template. One log row. A pair outside the stored top is scored live first. | match_explanation.py:162 `explain` |
| (none) | extra | `_present` (4 funnel COUNT queries) runs on every POST/PUT. | campaign.py:454 `_present` |
| (none) | extra | The E03 exclusions page reruns full scoring once per relaxable rule (`recovery_suggestions`). This is likely the most expensive read in the flow. | discovery.py:997 `recovery_suggestions` |
| (none) | extra | Manual `POST …/recommendations/generate` has **no deadline**. | matching.py:73 `generate` |

---

### FLOW D: `python -m scripts.discovery generate-all`

Entry: backend/scripts/discovery.py:164 `main` -> :81 `generate_all`. Dry run is the default. `--apply` needs a TTY and the typed phrase `write matches`, or `--yes-local` on localhost. The LOCAL COPY (127.0.0.1:55440/brandbridge) is refused. It uses one `Session` bound to one connection (backend/scripts/content_intelligence.py:62 `connection_session`).

#### D.1 Steps

| # | Plan step | file:function | sync/async | in-request / batch | DB calls per call | LLM / encoder calls | Loops | Proposed span |
|---|---|---|---|---|---|---|---|---|
| D0 | run | backend/scripts/discovery.py:164 `main` -> :81 `generate_all` | sync | batch (CLI) | none of its own | none | none | `discovery.generate_all` |
| D1 | guard / confirm | discovery.py:85-96 (`database_target`, `_confirm` :64) | sync | batch | 0 (parses DATABASE_URL) | none | none | `discovery.generate_all.guard` |
| D2 | list live campaigns | discovery.py:105 -> backend/app/repositories/campaign_repo.py:54 `list_opportunity_candidates(today)` | sync | batch | 1 SELECT (campaigns JOIN brand_profiles JOIN campaign_requirements) | none | none | `discovery.generate_all.live_campaigns` |
| D3 | service init | discovery.py:108 `DiscoveryService(session)` (backend/app/services/discovery.py:339) + :109 `new_creator_tops` (:610) | sync | batch | 1 SELECT model_versions (active match_ranker) | none | none | `discovery.generate_all.init` |
| D4 | per campaign | discovery.py:110-123 loop -> backend/app/services/discovery.py:808 `generate_both` | sync | batch | sum of D4a-D4e. **Repeated in full for every campaign**: the creator facts are reloaded per campaign, with no cache across campaigns. | none | **C = live campaigns** (or `--campaign` ids) | `discovery.generate_all.campaign` |
| D4a | load facts | backend/app/services/pair_scoring.py:249 `score_campaign` -> :199 `campaign_inputs` (same as A7a + A7b + A7d) | sync | batch | 4 (campaign) + 8-9 (creators, bulk `IN` over all pool ids) + 3-4 (representations / clusters / active_models) = **15-17 SELECT per campaign** | none (stored vectors) | N creators per campaign (Python fact build) | `discovery.generate_all.campaign.load_facts` |
| D4b | eligibility | backend/app/services/eligibility_v4.py:1148 `evaluate_all` | sync | batch | 0 | none | N x 13 rules | `discovery.generate_all.campaign.eligibility` |
| D4c | score | pair_scoring.py:260 loop -> backend/app/services/pair_engine.py:294 `score` (no deadline in the batch) | sync | batch | 0 | none | N | `discovery.generate_all.campaign.score` |
| D4d | write campaign set | discovery.py:821 `_write_campaign` (:554) + COMMIT :823 | sync | batch | `db_order` 2 SELECT always (also in a dry run). With `--apply` it adds the same statements as A7g: about 1 SELECT + 3 DELETE + 1 UPDATE + 3 INSERT (1 bulk ≤200 rows) + COMMIT. **One transaction per campaign.** | none | ≤200 picks | `discovery.generate_all.campaign.write` |
| D4e | offer pairs to creator tops | discovery.py:827-830 `tops.add` (backend/app/services/match_storage.py:77 `CreatorTops.add`) | sync | batch | 0 | none | every scored pair (ELIGIBLE + REVIEW) in the campaign. Memory is bounded to 2x3 entries per creator. | `discovery.generate_all.campaign.tops` (recorded as `match.offer_tops`, an in-code span in `generate_both`; with T5_EVIDENCE_LAZY it includes the full results built for entries that enter a top: attrs `offered`, `full_results`) |
| D5 | skip unconfirmed | discovery.py:117-119 (catches `DiscoveryRejected` from `EligibilityV4Error`) | sync | batch | none | none | none | (event on `discovery.generate_all.campaign`) |
| D6 | creator tops (top 3 per creator) | discovery.py:126 -> backend/app/services/discovery.py:580 `write_creator_tops` | sync | batch (once, after all campaigns) | `creator_rows_elsewhere` 1 SELECT (IN over every creator seen, NOT IN the batch's campaigns). `_stored_rows` -> `db_order` 2 SELECT (unnest over all picks' evidence; arrays up to creators x 3 x evidence). With `--apply`, `replace_creator_tops` (backend/app/repositories/match_repo.py:574) in a SAVEPOINT: 1 DELETE match_evidence, 1 UPDATE proposals, 1 DELETE match_scores (all CREATOR_TO_BRAND on the batch's campaigns + the dropped ids), 1 **bulk** INSERT, 1 executemany UPDATE final_rank (kept rows), then COMMIT. **One transaction for every creator.** | none | creators seen x ≤3 | `discovery.generate_all.creator_tops` (children `.load_existing`, `.order`, `.replace`) |
| D7 | report | discovery.py:134-144 + `main` prints JSON | sync | batch | 0 | none | campaigns (sort for "slowest") | `discovery.generate_all.report` |

Totals for one `--apply` run with C live campaigns and N discoverable creators: 2 + C x (about 17-19 SELECT + 3 DELETE + 1 UPDATE + 3 INSERT + COMMIT) + about 3 SELECT + 3 write statements + 1 executemany + COMMIT. The CPU cost is C x N x (13 rules + 14 features). No LLM or encoder calls are made.

#### D.2 Flowchart

```mermaid
flowchart TD
  D0["python -m scripts.discovery generate-all"] --> D1{"--apply ?"}
  D1 -->|"yes"| D1C["_confirm: TTY + phrase 'write matches' / --yes-local (localhost); refuse LOCAL COPY"]
  D1 -->|"no (dry run)"| D2
  D1C --> D2["list_opportunity_candidates(today): 1 SELECT"]
  D2 --> D3["DiscoveryService init: active match_ranker (1 SELECT)"]
  D3 --> D4{"for each live campaign (C)"}
  D4 --> D4a["score_campaign: campaign_facts + creator_facts + vectors (15-17 bulk SELECT)"]
  D4a --> D4b["evaluate_all: N x 13 rules"]
  D4b --> D4c["PairEngine.score: N x 14 features"]
  D4c --> D4d["_write_campaign: top 200 PASS, db_order, put_run, replace_scores, replace_summary, COMMIT"]
  D4d --> D4e["tops.add every scored pair"]
  D4a -->|"EligibilityV4Error"| D5["skipped[] (DiscoveryRejected)"]
  D4e --> D4
  D5 --> D4
  D4 -->|"done"| D6["write_creator_tops: rows elsewhere, db_order, replace_creator_tops (top 3 per creator), COMMIT"]
  D6 --> D7["JSON report (totals, slowest 3)"]
```

#### D.3 Differs from plan

| Plan step | Status | What the code does | file:function |
|---|---|---|---|
| every live campaign | as planned with change | "Live" = PUBLISHED + campaign discoverable + brand discoverable + requirements confirmed + not ended (see Definitions). A campaign that was confirmed but not published (READY) is not in the batch. | campaign_repo.py:54 `list_opportunity_candidates` |
| load facts / rules / features / score | as planned with change | It reuses `score_campaign` per campaign. The **whole creator pool is reloaded for each campaign** (15-17 SELECTs each). The `_pool_accounts` cache (pair_scoring.py:126) is not used on this path, because `pool_for` gets the loaded facts. | pair_scoring.py:199 `campaign_inputs` |
| replace_scores (top 200 per campaign) | as planned | Same as A7g, one commit per campaign. It runs only with `--apply`. A dry run still does all the reads plus the `db_order` SELECTs. | discovery.py:808 `generate_both`, :554 `_write_campaign` |
| top 3 per creator | as planned with change | Done **once at the end** over all campaigns, in a single savepoint/transaction. Stored CREATOR_TO_BRAND rows on campaigns outside the batch compete for the 3 places. | discovery.py:580 `write_creator_tops`; match_repo.py:574 `replace_creator_tops` |
| match_runs | as planned | One `run_id` for the whole batch. `put_run` writes the row once (the first campaign that writes). `write_creator_tops` does not write match_runs itself. | match_repo.py:518 `put_run` |
| search index update | missing | The batch never touches search vectors. That is the separate `scripts.search_index rebuild` (RUNBOOK step 2, which comes before generate-all in docs/matching/RUNBOOK.md:88-107). | backend/scripts/search_index.py:65 |
| rerank creators | extra / unused | `DiscoveryService.rerank_creators` exists, but no caller was found in app/ or scripts/. | discovery.py:838 |
| error handling | extra | Only `DiscoveryRejected` (unconfirmed requirements) is skipped. Any other exception rolls back that campaign and stops the batch (inferred from the uncaught re-raise at discovery.py:824-826). Campaigns already committed stay written. | scripts/discovery.py:114-119 |
| timeouts | extra | The batch has no deadline (`generate_both` passes none). | discovery.py:816 |

---

### Definitions

**(a) Creators in the matching pool**: backend/app/repositories/creator_repo.py:56-63 `CreatorRepository.list_discoverable`, used by backend/app/services/eligibility_v4.py:1311 `creator_facts` and backend/app/services/pair_scoring.py:129 `_discoverable_accounts`:

```sql
SELECT * FROM creator_profiles
WHERE creator_profiles.is_discoverable IS TRUE
ORDER BY creator_profiles.created_at
```

There is no other SQL filter. Paused creators (`creator_preferences.is_paused`) stay in the pool and are excluded by R6 CREATOR_BLOCK (eligibility_v4.py:672). The reach/engagement percentile pool is the same set (pair_scoring.py:135 `pool_for`). Staleness uses the same predicate (match_repo.py:645).

**(b) Live campaigns**: backend/app/repositories/campaign_repo.py:54-67 `CampaignRepository.list_opportunity_candidates(as_of)`, used by backend/scripts/discovery.py:105 and backend/app/services/discovery.py:1202 `refresh_for_creator`:

```sql
SELECT campaigns.* FROM campaigns
JOIN brand_profiles        ON brand_profiles.id = campaigns.brand_profile_id
JOIN campaign_requirements ON campaign_requirements.campaign_id = campaigns.id
WHERE campaigns.status = 'PUBLISHED'
  AND campaigns.is_discoverable IS TRUE
  AND brand_profiles.is_discoverable IS TRUE
  AND campaign_requirements.confirmed_at IS NOT NULL
  AND (campaigns.ends_on IS NULL OR campaigns.ends_on >= :today)
ORDER BY campaigns.id
```

The code uses other "live" notions, which are not the matching ones:
- `CampaignService._LIVE` (backend/app/services/campaign.py:88-93): status IN (PUBLISHED, PAUSED, CLOSED, ARCHIVED). It only locks brief, requirements and competitor edits.
- `DiscoveryService._live_campaigns` (backend/app/services/discovery.py:1360): status = PUBLISHED AND is_discoverable, per brand, used for the public brand page.
- The search-index campaign documents (backend/app/repositories/search_repo.py:108-118): the same predicate as (b) but without the `ends_on` check.

## 7. Flow B (new creator, worker tick, opportunities refresh)

Source: origin/main @ a9f14a0 (includes origin/deploy-worker 51e6148). Read only; nothing was run.
All paths are relative to the repo root. "(inferred)" marks a conclusion drawn from code shape, not a stated fact.

General notes:
- Every API route in this flow is a **sync `def`**. FastAPI runs it in its threadpool. The DB layer is sync SQLAlchemy `Session`.
- Every `BackgroundTasks` job here is a sync function. Starlette runs it in the threadpool after the response is sent, inside the API process (not a separate worker).
- **No LLM is called anywhere in Flow B.** The "content analysis v1" run at import is deterministic keyword counting (`backend/app/services/content_analysis.py:1-5`).
- The only ML model calls are in the worker tick (Output01 = E5 encoder + MLP heads; Output02/03 = joblib estimators in subprocesses) and in the manual CLIs `build-clusters` and `search_index rebuild` (E5 encoder).
- The encoder is `intfloat/multilingual-e5-small`, pinned to revision fd1525a9, 384-dim (`backend/app/core/config.py:154-155`, `backend/app/ml/inference/content_encoder.py:20`).

### 1. Step table

| # | Plan step | file:function | sync/async | in-request / batch | DB calls per call | LLM / encoder calls | Loops | Proposed span |
|---|---|---|---|---|---|---|---|---|
| 1 | signup (auth) | `backend/app/api/v1/endpoints/auth.py:97` `register` -> `backend/app/services/auth_service.py:72` `AuthService.register` -> `backend/app/repositories/user_repository.py:55` `UserRepository.create` | sync | in-request (POST /api/v1/auth/register) | `email_exists`: 1 SELECT user + 1 selectin SELECT roles. Then 1 INSERT user, 1 INSERT user_roles (one row per role, one flush), 1 INSERT creator_profiles when `creator_profile` is given, COMMIT, 1 SELECT (`refresh`). `issue_tokens` reads `user.roles` (+1 lazy SELECT, inferred) | None. CPU: `hash_password` is PBKDF2-SHA256 with 210,000 iterations (`backend/app/core/security.py:45`) | none | `creator.signup` (child `creator.signup.hash_password`) |
| 2 | social sync: start connect | `backend/app/api/v1/endpoints/integrations.py:71` `start_connection` -> `backend/app/services/social_connection.py:274` `SocialConnectionService.start` (`_prepare_youtube` :349, `_prepare_instagram` :416) | sync | in-request (POST /api/v1/integrations/{platform}/connections). Bluesky also queues `run_connection` with BackgroundTasks (integrations.py:96) | Auth: 1-2 SELECT. `get_profile_for`: 1 SELECT creator. Then 1 INSERT social_connections, COMMIT, 1 SELECT (refresh) | No LLM. External HTTP: YouTube makes 1 GET to the Data API `channels` or `search` endpoint (`youtube_public_lookup`, youtube.py:421) when YOUTUBE_API_KEY is set. Instagram makes none (it only builds a URL). Bluesky makes none here | none | `creator.sync.start` |
| 3 | social sync: OAuth complete | `backend/app/api/v1/endpoints/integrations.py:171` `complete_oauth` (dialog), or the API callbacks `backend/app/api/v1/endpoints/social_connect.py:616` `youtube_callback` / `:839` `instagram_callback` -> `integrations.py:269` `handle_connection_callback`. Both go to `social_connection.py:488` `handle_youtube_callback` / `:562` `handle_instagram_callback` | sync | in-request. On success, `run_connection` is queued with BackgroundTasks (integrations.py:194 / :289) | `find_by_state`: 1 SELECT. Then 1 UPDATE social_connections + COMMIT | YouTube: 1 POST to the Google token endpoint (`flow.fetch_token`, youtube.py:~599) and 1 `channels.list(mine=True)` (`verify_authorized_channel`, youtube.py:665). Instagram: 3 calls (POST code->token, GET long-lived token, GET /me profile: instagram.py:600, :654, :774) | none | `creator.sync.oauth_complete` |
| 4 | social sync: adapter reads account (metrics, posts) | `backend/app/services/social_connection.py:795` `run_connection` -> `_read_youtube` :951 / `_read_instagram` :997 / `_read_bluesky` :920. Collectors: `backend/app/integrations/social_oauth/youtube.py:886` `collect_youtube_data`, `:1053` `_collect_analytics_reports`, `:1402` `collect_youtube_transcripts`, `:1669` `save_youtube_combined`. `instagram.py:1476` `collect_instagram_data` (`get_media_insights` :996, `get_account_insights` :1183). `bluesky.py:484` `collect_bluesky_data` (`get_author_feed` :194) | sync | **background**: FastAPI BackgroundTasks in the API process (threadpool) | 1 SELECT (`db.get`). Each `report()` costs 1 SELECT (cancel check) + 1 UPDATE + COMMIT: 4 for YouTube, 2 for Instagram, 2 for Bluesky. The final DONE costs 1 SELECT + 1 UPDATE + COMMIT. The whole payload JSON is written into `social_connections.payload` | No LLM or encoder. Instagram transcription is disabled (instagram.py:1743). External HTTP, all sequential. **YouTube** (≤100 videos): channels.list ×2, playlistItems ≤2 pages, videos.list 2 per 50 ids (≤4), playlists ×1, Analytics ×5 (summary, daily, per-video 1 batch of ≤500 ids, country, demographics), and captions for the top 10 by views: list + download (≤20 calls; only when the youtube.force-ssl scope was granted). That is ≈34 calls at most. **Instagram**: profile ×1, media 1 page × 30, **one GET per metric per media**: 7 common + 6 feed/reels metrics ≈ 13 × 30 = **≈390 GETs**, plus ≈15 account-insight GETs (one per metric). **Bluesky**: getProfile ×2 (`_read_bluesky` and the collector), authorFeed ≤5 pages of 100 (cap 500), followers ≤2, follows ≤2: ≈11 | YouTube: playlist pages, 50-id batches, top-10 captions loop. Instagram: posts × metrics (nested, 30 × ~13). Bluesky: page loop. Size drivers: `YOUTUBE_MAX_VIDEOS`=100 (youtube.py:92), IG `DEFAULT_MEDIA_PAGE_LIMIT`=30 × `DEFAULT_MAX_MEDIA_PAGES`=1 (instagram.py:37,41), `BLUESKY_MAX_POSTS`=500 (bluesky.py:24). YouTube/IG also write and re-read a JSON file under `data/raw/social_connections/...` | `creator.sync.read_account` (children `creator.sync.fetch_profile`, `creator.sync.fetch_posts`, `creator.sync.fetch_insights`, `creator.sync.fetch_transcripts`, `creator.sync.save_raw_json`) |
| 5 | social sync: persist account, metrics, posts | `backend/app/api/v1/endpoints/creators.py:163` `create_profile` / `:180` `update_profile` -> `backend/app/services/creator.py:227` `CreatorService._save` -> `social_connection.py:648` `import_connection` -> adapters `backend/app/adapters/youtube/social_data_adapter.py:35` `persist_youtube_combined` (`_upsert_content_items` :295), `adapters/instagram/social_data_adapter.py:32` `persist_instagram_combined` (`_save_media` :217), `adapters/bluesky/social_data_adapter.py:31` `persist_bluesky_combined` (`_save_posts` :269). Then `creator.py:289` `_after_import` | sync | in-request (POST/PUT /api/v1/creators with `social_accounts[].connection_id`) | Per account: 1 SELECT connection. Adapter: 1 SELECT creator FOR UPDATE, 1 SELECT social_account, 1 INSERT/UPDATE account (flush), 1 INSERT snapshot. **Per post: 1 SELECT + 1 INSERT/UPDATE (N+1)**. Autoflush before each next SELECT sends every new row as its own INSERT, so nothing is batched (inferred). Then 1 INSERT sync log, YouTube ≈10-15 INSERT provider logs, COMMIT, 3 refresh SELECTs. After the adapter: 1 SELECT connection, 1 SELECT account, 1 UPDATE connection. `_after_import`: 1 SELECT accounts + 1 SELECT all posts (join) + UPDATE profile. `_save` also runs `list_connected_accounts` 2 more times, plus section writers, the final UPDATE + COMMIT + refresh and `_present` (several SELECTs) | None. `analyse_content` is deterministic keyword counting (content_analysis.py:195) | Posts per account (≤100 YT, ≤30 IG, ≤500 Bluesky), each with its own SELECT. `for account in body.social_accounts` | `creator.sync.import` (children `creator.sync.persist_account`, `creator.sync.persist_posts`, `creator.sync.content_analysis_v1`) |
| 6 | (not in plan) ask for the worker | `backend/app/api/v1/endpoints/creators.py:234` `request_content_analysis` -> `backend/app/services/creator_content_analysis.py:84` `request_run` -> `backend/app/services/content_analysis_runs.py:54` `record_request`. The frontend calls it on its own when the setup "What you create" step finds the summary pending or stale (`frontend/src/pages/dashboard/creator-setup/profile/CreatorModelSummary.tsx:124-129`) | sync | in-request (POST /api/v1/creators/{id}/content-analysis/run). It only writes a JSON flag | 1 SELECT creator, 1 SELECT DISTINCT creator_content_items.creator_id (`creators_with_content`). `read()` returns "pending" at once when there is no summary (0-3 more SELECTs otherwise). Then 1 UPDATE `creator_profiles.content_analysis.run_request` + COMMIT | none | none | `creator.analysis.request` |
| 7 | worker tick: trigger + queue gate | `backend/scripts/worker_job.sh` stage 1 -> `backend/scripts/content_intelligence.py:236` `queue_count` -> `content_analysis_runs.py:78` `pending` -> `backend/app/repositories/content_worker_repo.py:78` `count_open_run_requests` | sync | **batch**: Azure Container Apps scheduled Job, cron `*/5 * * * *`, 1 CPU / 2 GiB, parallelism 1 (`docs/content_intelligence/RUNBOOK.md:147,190-191`; `backend/Dockerfile.worker` CMD) | 1 SELECT COUNT on creator_profiles (JSON filter + optional ml_split). New engine + connection per process | none (no torch import) | none | `worker.tick.queue_count` |
| 8 | worker tick: model fetch | `worker_job.sh` stage 2 -> `backend/scripts/fetch_models.py:262` `fetch` (+ `verify_release` :203). Stage 3 (`env`) exports the OUTPUT0x paths | sync | batch (job). Runs only when the count > 0 | none | No model inference. Azure Blob download of the whole `MODEL_RELEASE` (managed identity, `download_blob(max_concurrency=4)`), then a SHA256 check of every file. The cache is `/tmp/models` on the job container's disk, so a fresh replica probably downloads every run (inferred) | per release file | `worker.tick.download_models`, `worker.tick.env` |
| 9 | worker tick: claim requests | `content_intelligence.py:183` `watch` (`--once`) -> `content_analysis_runs.py:88` `ContentAnalysisQueue.process` -> `:109` `_process` -> `content_worker_repo.py:67` `open_run_requests` | sync | batch | 1 `pg_try_advisory_lock` (watch lock) + 1 SELECT open requests (ORDER BY requested_at LIMIT `--max-creators`, default 20) + per tick 1 SELECT runnable model_versions (`_content_worker` -> `select_models`). At the end: unlock + COMMIT, plus 1 COUNT outside the split when `--split` is set | `runtimes.version()` reads the asset metadata files (no inference) | **per creator**: up to `--max-creators` (20) | `worker.tick` (root), `worker.tick.claim` |
| 10 | worker tick: per-creator run | `backend/app/services/content_worker.py:269` `ContentWorker.run([creator_id])` -> `:287` `run_creator` | sync | batch | Per creator: `pg_advisory_lock_shared` + COMMIT, 1 SELECT runnable models again (`select_models`), 1 SELECT DISTINCT `creators_with_content`, 1 SELECT all of the creator's items joined to platform (`items_with_platform`, no cap). At the end: unlock + COMMIT | — | all posts of the creator (no cap; the size driver is the sync caps in step 4) | `worker.tick.creator` |
| 11 | worker tick: predictions Output01 (+ post vectors) | `content_worker.py:317` `_output01` -> `runtime.predict_batch` (`backend/app/ml/inference/output01_ac_runtime.py:232`), `:346` `_keep_vector` -> `backend/app/services/content_storage.py` `record_prediction` / `record_embedding` | sync | batch | `pending()`: 1 SELECT `items_without_prediction` + 1 SELECT `current_rows`. **Per post: `record_prediction` = 1 SELECT … FOR UPDATE + (1 UPDATE retire, when there is an old row) + 1 INSERT (flush)**. When `content_store_post_vectors` is True (default, config.py:69), `record_embedding` adds another 1 SELECT FOR UPDATE + (UPDATE) + 1 INSERT per completed post. 1 COMMIT per batch | Encoder: FrozenE5 multilingual-e5-small @fd1525a9, max_length 128, plus MLP heads loaded with `torch.load` (output01_ac_runtime.py:60-76). Batch 64 (`--batch-size`, content_intelligence.py:371). The model loads lazily on the first batch, once per job process (`EnvironmentRuntimes.output01`, content_worker.py:96). Model files come from the Blob release (`OUTPUT01_BUNDLE_DIR`, `OUTPUT01_ENCODER_DIR`) | batches of 64 over the creator's IG/YT posts. Bluesky posts are skipped (`skipped_platform`) | `worker.tick.predict.output01` (children `worker.tick.encode`, `worker.tick.store_predictions`, `worker.tick.store_vectors`) |
| 12 | worker tick: predictions Output02 (commercial intent) | `content_worker.py:380` `_commercial` (`_vector_for` :363) -> `:414` `_auxiliary_batches` -> `backend/app/ml/inference/output02_03.py:80` `AuxiliaryRuntime.predict_batch` | sync | batch | 2 SELECT (`pending`) + 1 SELECT Output01 dependency rows + 1 SELECT stored query vectors. Per post: `record_prediction` (2-3 statements). 1 COMMIT per batch | joblib estimator in a **persistent subprocess** (`/opt/output02/bin/python output02_03_worker.py`, JSON over stdin/stdout). Batch 64. It reuses the Output01 vector (from this run, then the stored one). Otherwise it **re-encodes one post at a time** (`encoder.encode([text])`, content_worker.py:377) | batches of 64 | `worker.tick.predict.commercial` (child `worker.tick.reencode`) |
| 13 | worker tick: predictions Output03 (language) | `content_worker.py:407` `_language` -> `_auxiliary_batches` | sync | batch | 2 SELECT (`pending`) + per post `record_prediction` (2-3 statements) + 1 COMMIT per batch | joblib estimator in a subprocess (`/opt/output03`). Batch 64. No encoder | batches of 64, all platforms | `worker.tick.predict.language` |
| 14 | worker tick: creator summary | `backend/app/services/content_signals.py:108` `refresh_creator` (called at content_worker.py:299) | sync | batch | ≈5 SELECT (profile, model_versions, current predictions, current labels, items) + 1 more SELECT current predictions (`has_predictions`). When the digest changed: 1 UPDATE creator_profiles.content_analysis + COMMIT | none (`summarise_creator` is pure Python) | all items of the creator | `worker.tick.summary` |
| 15 | worker tick: close request | `content_analysis_runs.py:131` `ContentAnalysisQueue.close` | sync | batch | 1 SELECT creator FOR UPDATE (populate_existing) + 1 UPDATE + COMMIT | none | — | `worker.tick.close_request` |
| 16 | content clusters / engagement | **manual CLI only**: `content_intelligence.py:286` `build_clusters --role passage\|query (--creator … \| --all)` -> `backend/app/services/content_clusters.py:75` `ContentClusterService.rebuild` (`_engagement` :130, `_vectors` :153) | sync | batch (operator CLI, ML venv with sentence-transformers). **Not called by the worker tick** (content_intelligence.py:20-21, RUNBOOK.md:139) | Per creator: ≈5 SELECT (`signals`), 1 SELECT current clusters, `_engagement`: 1 SELECT latest snapshots + **1 `db.get` per account**, 1 SELECT stored vectors, 1 SELECT `current_representation_id`, 1 SELECT FOR UPDATE creator, 1 UPDATE retire + 1 bulk INSERT clusters (`add_all`), COMMIT. When the hash is unchanged it only updates engagement JSON (UPDATE per changed row) | `PinnedContentEncoder` (E5 small, from OUTPUT01_ENCODER_DIR, SHA-checked). `passage` role: one `encoder.documents(missing)` call (sentence-transformers batch_size 32). The worker stores only `query` vectors, so every member post is re-encoded on each rebuild (inferred). `query` role: stored worker vectors, with a missing one re-encoded **one post at a time** (`encoder.query`) | creators (`--all` = everyone with a current prediction from the active models), then clusters, then posts | `worker.clusters.rebuild` (children `worker.clusters.engagement`, `worker.clusters.encode`) |
| 17 | search index update | **manual CLI only**: `backend/scripts/search_index.py:65` `run` (`rebuild --apply`, needs an interactive terminal and the typed phrase "rebuild search index") -> `backend/app/services/search.py:61` `SearchIndexService.rebuild` -> `backend/app/repositories/search_repo.py:243` `SearchRepresentationRepository.save` | sync | batch (operator CLI). Nothing in the API or the worker writes `creator_representations` (`search.py:1`: "Only explicit rebuilds write") | `documents()`: SELECT every discoverable brand, product, campaign and creator, plus 1 window-function SELECT of the 10 newest captions per creator. `current()`: 1 SELECT per kind. **Per changed entity**: 1 SELECT parent FOR UPDATE + 1 SELECT old + (UPDATE retire) + 1 INSERT + COMMIT | `E5SearchEncoder(settings.search_model_path)`, **one `encoder.documents([doc])` call per entity** (batch size 1). The model comes from `.local/search/model` (config.py:31) | every discoverable entity, not only the new creator (full corpus, skips an unchanged version) | `worker.search_index.rebuild` (child `worker.search_index.encode`) |
| 18 | POST /creators/me/opportunities/refresh | `backend/app/api/v1/endpoints/matching.py:128` `refresh_opportunities` -> `backend/app/services/discovery.py:1232` `refresh_for_user` -> `:1198` `refresh_for_creator` -> `backend/app/services/pair_scoring.py:272` `score_creator` -> `backend/app/services/pair_engine.py` `PairEngine.score` (per campaign) -> `discovery.py:529` `_stored_rows` -> `backend/app/repositories/match_repo.py:518` `put_run`, `:294` `replace_scores` | sync | in-request. 404 unless `MATCHING_V2_ENABLED` (matching.py:44-49, default False, config.py:75) | All bulk, no per-row loop to the DB. `active_matching_config` (≥1 SELECT), `get_by_user` 1, `list_opportunity_candidates` 1 (published, live campaigns). `campaign_facts`: `campaign_context` 2 + competitor policies 1 + active models 1. `creator_facts`: ≈8 bulk SELECTs (creator, preferences, rates, bundles, accounts+newest snapshot, availability, signed deals, negotiations, + competitor posts if any). 1 SELECT creator representation (search vector), 1 SELECT campaign representations, 1 SELECT active models, 1 SELECT current clusters. **`pool_for` loads every discoverable creator** (`list_discoverable` + `accounts_for` over the whole pool, once per request; size driver = total discoverable creators). 2 `db_order` SQL queries. Write (savepoint): DELETE evidence, UPDATE proposals, DELETE scores, DELETE exclusions, bulk INSERT ≤3 scores (`MATCHING_STORE_PER_CREATOR`=3), INSERT match_run, COMMIT | None. Reads stored vectors only (`creator_representations.overall_embedding`, `campaign_representations.embedding`, cluster centroids). No encoder, no LLM | campaigns (all live campaigns): eligibility rules + `PairEngine.score` per campaign in Python. Pool stats are computed once per distinct platform set | `creator.opportunities.refresh` (children `creator.opportunities.load_facts`, `creator.opportunities.load_pool`, `creator.opportunities.score`, `creator.opportunities.store`) |

### 2. Flowchart

```mermaid
flowchart TD
  A["POST /auth/register (sync, in-request)"] --> B["POST /integrations/{platform}/connections"]
  B -->|"YouTube / Instagram"| C["Provider consent window"]
  C --> D["POST /integrations/{platform}/oauth/complete or GET /integrations/{yt|ig}/callback"]
  B -->|"Bluesky: BackgroundTasks"| E
  D -->|"BackgroundTasks"| E["run_connection: read account (API process threadpool)"]
  E --> E1["YouTube: Data API + Analytics + top-10 captions (≈34 HTTP)"]
  E --> E2["Instagram: 30 media x ~13 insight GETs (≈400 HTTP)"]
  E --> E3["Bluesky: profile + feed pages (≈11 HTTP)"]
  E1 --> F["social_connections.payload (stage DONE)"]
  E2 --> F
  E3 --> F
  F -->|"browser polls GET /integrations/connections/{id}"| G["POST/PUT /creators with connection_id"]
  G --> G1["adapter persist_*_combined: account, snapshot, posts (N+1 per post)"]
  G1 --> G2["_after_import: analyse_content v1 (keywords, no LLM)"]
  G2 --> H["POST /creators/{id}/content-analysis/run (frontend auto on setup step)"]
  H --> I[("creator_profiles.content_analysis.run_request (open)")]
  J["Azure Container Apps Job cron */5 (worker_job.sh)"] --> K["queue-count (1 COUNT)"]
  K -->|"0"| Kx["exit 0"]
  K -->|"> 0"| L["fetch_models: Azure Blob release -> /tmp/models, SHA256 verify"]
  L --> M["content_intelligence worker --watch --once"]
  I -.-> M
  M --> N["claim up to --max-creators open requests (watch advisory lock, --split filter)"]
  N --> O["per creator: ContentWorker.run"]
  O --> P["Output01: E5 encode + MLP heads, batch 64; store predictions + query vectors (per-row)"]
  P --> Q["Output02 commercial: subprocess, batch 64"]
  P --> R["Output03 language: subprocess, batch 64"]
  Q --> S["ContentSignalsService.refresh_creator: summary JSON"]
  R --> S
  S --> T["close run_request"]
  U["MANUAL CLI: content_intelligence build-clusters --role ... --all"] --> V[("creator_content_clusters + engagement")]
  W["MANUAL CLI: search_index rebuild --apply (typed phrase)"] --> X[("creator_representations / campaign_representations")]
  T -.->|"no automatic link"| U
  T -.->|"no automatic link"| W
  Y["POST /creators/me/opportunities/refresh (MATCHING_V2_ENABLED)"] --> Z["score_creator vs every live campaign (bulk reads, whole discoverable pool)"]
  V -.-> Z
  X -.-> Z
  S -.-> Z
  Z --> Z1["replace_scores: delete + bulk insert top 3 (match_scores)"]
```

### 3. Differs from plan

| Plan step | Status (missing / renamed / extra / as planned with change) | What the code does | file:function |
|---|---|---|---|
| signup (auth) | as planned with change | The register endpoint creates the user, the roles and (optionally) the creator profile in one transaction. The profile can also be created later by POST /creators. CPU cost is dominated by PBKDF2 (210k iterations) | `backend/app/services/auth_service.py:72` `register`; `backend/app/services/creator.py:204` `create` |
| social sync (OAuth complete, adapter reads account, metrics, posts) | as planned with change: split into **3 requests + 1 background task** | (a) start creates the connection row; (b) OAuth complete exchanges the code; (c) `run_connection` (BackgroundTasks in the API process) calls the platforms and leaves the JSON on `social_connections.payload`; (d) the adapter writes accounts, snapshots and posts only when the creator **saves the profile** (POST/PUT /creators). Bluesky has no OAuth: start queues the read directly | `integrations.py:71` / `:171`; `social_connection.py:795` `run_connection`; `creator.py:227` `_save` -> `social_connection.py:648` `import_connection` |
| social sync: legacy path | extra | An older POC path still exists: `/youtube/callback` and `/instagram/callback` fall back to a file-based job (`social_jobs.create_job/run_job`) when the state is not a DB connection. There is also `POST /bluesky/connect`, which persists in-request | `backend/app/api/v1/endpoints/social_connect.py:616`, `:839`, `:981` |
| (none) | extra | The worker only processes creators with an **open run request**. The request is written by POST /creators/{id}/content-analysis/run, which the frontend calls on its own on the setup step when the summary is pending or stale. Import does NOT queue the worker | `backend/app/services/creator_content_analysis.py:84` `request_run` |
| worker tick: model fetch | as planned with change | Triggered by an Azure Container Apps cron Job every 5 min. It first runs `queue-count` and exits without downloading when there is nothing to do. Otherwise it downloads the whole model release from Azure Blob into `/tmp/models` and SHA-verifies it, every job run (the cache is container-local, so expect a download per run, inferred), then runs exactly one tick (`--once`) | `backend/scripts/worker_job.sh`; `backend/scripts/fetch_models.py:262` `fetch` |
| worker tick: predictions | as planned with change | Three model outputs per post, each in batches of 64: Output01 (E5 + MLP heads, in-process, IG/YT posts only), Output02 commercial intent (subprocess, needs Output01), Output03 language (subprocess, all platforms). Writes are **per row** (SELECT FOR UPDATE + INSERT per post per output). Up to `--max-creators` (20) creators per tick; `WATCH_ARGS` may limit to `--split test` | `backend/app/services/content_worker.py:269` `run`, `:317`, `:380`, `:407` |
| worker tick: post vectors / content embeddings | as planned with change | Not a separate step: Output01's encoder vectors are captured (`CaptureEncoder`) and stored as `content_item_embeddings` role `query` when `CONTENT_STORE_POST_VECTORS` is True (default). Output02 reuses them | `content_worker.py:55` `CaptureEncoder`, `:346` `_keep_vector` |
| worker tick: creator summary | extra (not named in plan) | After each creator, `refresh_creator` recomputes `creator_profiles.content_analysis["output01"]` (category, intent, sponsored shares). Matching reads it, but only when all its models are **active** (`usable_for_matching`) | `backend/app/services/content_signals.py:108` |
| content clusters / engagement | **missing from the tick**: manual CLI | Clusters and their engagement figures are built only by `content_intelligence build-clusters --role passage\|query (--creator … \| --all)`, which needs the ML venv. The watch never rebuilds them (documented). A new creator has no clusters until an operator runs it | `backend/scripts/content_intelligence.py:286` `build_clusters`; `backend/app/services/content_clusters.py:75` `rebuild` |
| search index update | **missing from the flow**: manual CLI | `creator_representations` (the creator's search/profile vector) is written only by `scripts.search_index rebuild --apply`, which needs an interactive terminal and the typed phrase. It re-scans the whole corpus and encodes one entity per call. No API or worker path updates it for a new creator, so until a rebuild the pair engine reports "no creator vector of the pinned encoder" for profile similarity | `backend/scripts/search_index.py:65` `run`; `backend/app/services/search.py:61` `rebuild` |
| POST /creators/me/opportunities/refresh | as planned with change | Behind `MATCHING_V2_ENABLED` (default off, so 404). It scores the creator against every live campaign with eligibility rules and `PairEngine` from stored data only (no encoder, no LLM). It loads the whole discoverable pool for percentile stats and stores only the top `MATCHING_STORE_PER_CREATOR`=3 CREATOR_TO_BRAND rows. Exclusion reasons are recomputed live on GET /creators/me/opportunities (search.py:85) | `backend/app/services/discovery.py:1198` `refresh_for_creator`; `backend/app/services/pair_scoring.py:272` `score_creator` |
| ordering assumption (sync -> tick -> clusters -> index -> refresh) | as planned with change | Only sync -> request -> tick is chained automatically (the tick is time-based, up to 5 min later). Clusters and the search index are operator actions with no trigger. The refresh is a user button (`frontend/src/pages/dashboard/search/OpportunitiesSections.tsx:39,82`) and can run before any of them | — |

### 4. Definitions

**Which creators the worker processes** (`backend/scripts/content_intelligence.py:183` `watch`, `backend/app/services/content_analysis_runs.py:88-129`, `backend/app/repositories/content_worker_repo.py:61-89`):
1. The job runs only when `queue-count` > 0. That number is the count of creator_profiles whose `content_analysis->'run_request'->>'requested_at'` IS NOT NULL and `->>'completed_at'` IS NULL. When `--split` is given in `WATCH_ARGS`, it also requires `ml_split IN (splits)`.
2. A tick takes those open requests, oldest `requested_at` first (tie: creator id), `LIMIT --max-creators` (default 20). The tick holds an exclusive session advisory lock (`try_watch_lock`), so a second, overlapping watcher skips.
3. A request is opened only by POST /creators/{id}/content-analysis/run, and only when `CONTENT_ANALYSIS_ENABLED`, the creator has at least one content item, and the read status is not "ready". An open request is never duplicated (`record_request`).
4. For each claimed creator, `ContentWorker.run([id])` keeps the id only if it has content items. It then runs only the outputs whose registered `model_versions` row (status candidate or active) matches the staged runtime version. The outcome is `completed`, `no_posts`, `no_models` or `failed`, and the request is closed. A newer request recorded meanwhile stays open.
5. Consequence (inferred): `ml_split` is set only by the batch script `scripts/creator_splits.py`, so a brand-new creator has `ml_split` NULL. While the Azure job runs with `--split test` (the RUNBOOK example), the new creator's request is never taken. It only shows up in `waiting_outside_split`.

**Which creators count as "having content items"** (`backend/app/repositories/content_worker_repo.py:40` `creators_with_content`):
- `SELECT DISTINCT creator_id FROM creator_content_items [WHERE creator_id IN (…)]`, meaning any row from any platform.
- It does not filter on the social account's `sync_status`, so posts of a disconnected account still count. In contrast, `_after_import`'s `content_for_analysis` (social_repo.py:151) uses only connected accounts.
- Not every content item is processed by every model. Output01 and Output02 process only Instagram/YouTube posts (`OUTPUT01_PLATFORMS`, content_worker.py:43); a Bluesky-only creator counts as "having content" but gets only Output03 rows.
- For `refresh-summaries --all` / `build-clusters --all`, the set is different: creators with at least one **current prediction** from the selected (default: active) models (`creators_with_predictions`, content_worker_repo.py:46).

## 8. Flows C (new brand), E (search-index rebuild) and F (product docs)

Source: origin/main @ a9f14a0 (read-only). Paths are relative to the repo root. "(inferred)" means the code doesn't show it directly. Usually that's ORM or driver behaviour: SQLAlchemy 2.x with `postgresql+psycopg`, where ORM INSERTs of many rows in one flush go out as batched "insertmanyvalues" statements rather than one round trip per row.

Shared facts:
- **Encoder:** `intfloat/multilingual-e5-small` at revision `fd1525a9fd15316a2d503bf26ab031a61d056e98` (`backend/app/core/content_policy.py:11-12`).
  - Class: `E5SearchEncoder` (`backend/app/ai/embeddings/search_encoder.py:68`).
  - Output: 384-dim, L2-normalised, CPU torch with `EMBED_THREADS` (default cpu_count-1).
  - Loading is lazy: `_load_model` (`:86`) runs on the first encode and `_load_tokenizer` (`:105`) on the first token count.
  - In the API the encoder is warmed by a background thread in `lifespan` (`backend/app/main.py:19-26`, which calls `knowledge_api.warm_up`). That only happens when RAG is enabled.
- **RAG chunking:** `max_tokens=300` and `overlap=50` (`KnowledgeService.__init__`, `backend/app/services/knowledge.py:96`).
  - `HARD_LIMIT=380` tokens including the `"passage: "` prefix, and `MIN_SECTION_TOKENS=40` (`backend/app/ai/rag/chunk.py:29-30`).
  - Tokens are counted with the E5 tokenizer, or with `estimate_tokens` when the tokenizer is missing.
  - The chunker calls `count_tokens` many times per chunk: once in every `fits()`, `_overlap_tail` and `emit`. Each call is a full tokenizer `encode` under the encoder's RLock. That makes it roughly quadratic in sentences per chunk, so it is a likely hot spot.
- **RAG embedding:** `KnowledgeService._embed` (`knowledge.py:170`) slices texts into `EMBED_BATCH=64` and calls `encoder.passages()` once per slice.
  - Inside `passages` (`search_encoder.py:127`), every text is tokenised again for the 380-token check. Then `model.encode(batch_size=32)` runs.
  - The ingest flow makes no LLM calls.
- **Search-index embedding:** `E5SearchEncoder.documents([doc])` (`search_encoder.py:164`) is called with one entity at a time.
  - `_encode` (`:147`) tokenises the text, splits it into 400-token windows, encodes them with `batch_size=32`, then mean-pools and re-normalises.
  - The flow makes no LLM calls.
- **Transactions:** `KnowledgeService` makes one transaction per document. `SearchIndexService.rebuild` makes one transaction per entity written.

---

### Flow C: new brand (signup -> product sheet -> guideline cards -> search index)

What the code actually does over HTTP is: register, then brand setup saves (profile, products, publish), then a guideline PDF upload, then background ingest of that PDF. There is no HTTP product-sheet upload, no "guideline cards", and nothing in the request path writes to the search index (see "Differs from plan").

#### C.1 Steps

| # | Plan step | file:function | sync/async | in-request / batch | DB calls per call | LLM / encoder calls | Loops | Proposed span |
|---|---|---|---|---|---|---|---|---|
| C1 | signup | `backend/app/api/v1/endpoints/auth.py:97` `register` -> `backend/app/services/auth_service.py:72` `AuthService.register` | sync `def` (threadpool) | in-request `POST /api/v1/auth/register` | `email_exists` -> `get_by_email` (`backend/app/repositories/user_repository.py:34`): 1 SELECT users (+1 selectin SELECT user_roles only if a user is found). `create` (`user_repository.py:55`): 1 INSERT users + INSERT user_roles (1 row per role, batched in one flush (inferred)) + 1 INSERT brand_profiles if `brand_profile` was sent (NOT_STARTED profile) + 1 INSERT creator_profiles if a creator profile was sent. 1 COMMIT. `refresh(user)`: 1 SELECT. `issue_tokens` reads `user.roles`: possibly 1 lazy SELECT (inferred) | none. CPU: `hash_password` pbkdf2-sha256 with 210 000 iterations (`backend/app/core/security.py:43`) | roles (1-2) | `brand.signup` (children `brand.signup.hash_password`, `brand.signup.db_insert`) |
| C1a | (auth on every later call) | `backend/app/api/deps.py:44` `get_current_user` + `:102` `require_role` | sync | in-request (every brand route) | `get_by_id`: 1 SELECT users + 1 selectin SELECT user_roles | none (JWT decode) | – | `brand.auth.current_user` |
| C2 | (brand profile / products, a prerequisite for product sheets) | `backend/app/api/v1/endpoints/brands.py:182` `create_profile` (`POST /brands`) or `:200` `update_profile` (`PUT /brands/{id}`) -> `backend/app/services/brand.py:237` `create` / `:248` `update` -> `:438` `_save` | sync `def` | in-request | `create`: 1 SELECT brand_profiles by user, plus 1 INSERT + COMMIT only when no profile exists yet. `update`: `_owned` = 1 `session.get`. `_save`: per `social_accounts` ref, `import_brand_connection` (not mapped here). `_apply_profile` (`:487`): 1 SELECT `name_taken` if `brand_name` was sent. `_apply_products` (`:505`): 1 SELECT products, then **1 INSERT + flush per new product** (`brand_repo.add_product`, `backend/app/repositories/brand_repo.py:69`), then 1 UPDATE flush. `list_accounts`: 1 SELECT. `_refresh` -> `_facts` (`:552`): 3 SELECTs (accounts, active-product count, documents). 1 COMMIT (UPDATE brand_profiles). `refresh`: 1 SELECT. `_present` (`:569`): `_facts` again (3 SELECTs) + accounts, snapshots (if any), documents, chunk_counts (if any), products, campaign count = about 6-7 SELECTs. **Total about 14-17 statements, plus N product INSERTs** | none | products in body; accounts | `brand.setup.save` (children `brand.setup.apply_products`, `brand.setup.present`) |
| C2b | publish (`body.publish=true`) | `brand.py:470-475` inside `_save` | sync | in-request | no extra calls: sets `is_discoverable=True`, `status=PUBLISHED`, committed in the C2 COMMIT | none | – | `brand.setup.publish` |
| C3 | product-sheet ingestion: upload | **not present over HTTP.** The only upload is `brands.py:231` `upload_document` (`POST /brands/{id}/documents`) -> `brand.py:315` `BrandService.upload_document`, which stores a **GUIDELINE** PDF (INTERNAL) | **`async def` handler calling the sync service directly** (DB, pypdf and file write run on the event loop) | in-request | `_owned`: 1 SELECT by PK. `find_document_by_checksum`: 1 SELECT. `add_document`: 1 INSERT documents (flush). `_refresh`: 3 SELECTs. 1 COMMIT (+ UPDATE brand_profiles completeness). `refresh(document)`: 1 SELECT. **Total about 7 statements** | none. CPU: sha256 of up to 5 MB, `PdfReader(...).pages` page count (a full PDF parse) | – | `brand.upload` (children `brand.upload.validate`, `brand.upload.page_count`, `brand.upload.write_file`, `brand.upload.db_insert`) |
| C3a | schedule ingestion | `brand.py:380-383` `background.add_task(ingest_in_background, id)` -> `backend/app/services/knowledge.py:279` `ingest_in_background` | sync function run by Starlette BackgroundTasks in the threadpool after the response is sent | background (same process, after the response) | opens a new `SessionLocal()` | `default_encoder()` (`knowledge.py:260`): lock + `lru_cache`. On a cold process it constructs `E5SearchEncoder` (cheap, no weights) | – | `brand.ingest` (root of the background trace, linked to `brand.upload`) |
| C3b | ingest: status | `knowledge.py:121` `KnowledgeService.ingest` | sync | background | `get`: 1 SELECT documents (PK). `set_status(PROCESSING)`: 1 UPDATE (`backend/app/repositories/document_repo.py:42`) + flush. On failure: rollback + `_fail` = 1 UPDATE + COMMIT | – | – | `brand.ingest.status` |
| C3c | extract text | `knowledge.py:150` `_extract` -> `backend/app/ai/rag/extract.py:275` `extract_pdf` (or `:309` `extract_text`) | sync | background | none (reads the file from the `file://` storage_uri) | none. CPU: pypdf `extract_text` per page, header/footer removal, heading detection | pages | `brand.ingest.extract` |
| C3d | chunk | `knowledge.py:160` `_count_tokens` (tokenizer probe) + `backend/app/ai/rag/chunk.py:159` `chunk` | sync | background | none | E5 **tokenizer only** (`search_encoder.py:121` `count_tokens`; the first call loads the tokenizer): many calls per chunk | sections -> sentences. Size is driven by 300 max tokens, 50 overlap, 380 hard limit, 40 min section | `brand.ingest.chunk` |
| C3e | reuse check | `knowledge.py:189` -> `document_repo.py:84` `existing_chunk_hashes` | sync | background | 1 SELECT document_chunks (full rows, vectors included) | – | chunks | `brand.ingest.reuse_lookup` |
| C3f | embed | `knowledge.py:170` `_embed` -> `search_encoder.py:127` `passages` | sync | background | none | E5 passage encode of **only the changed chunks**. 1 `passages()` call per 64 chunks, `model.encode(batch_size=32)`, 384-dim. Plus 1 tokenizer pass per chunk for the 380 check. The first call loads the model weights (`_load_model`) | ceil(changed_chunks / 64) | `brand.ingest.embed` (child `brand.ingest.embed.model_load` on cold start) |
| C3g | write chunks | `knowledge.py:225` -> `document_repo.py:92` `replace_chunks` | sync | background | 1 SELECT document_chunks (`existing_chunk_hashes`, a **second time**). 1 DELETE document_chunks WHERE document_id. flush. INSERT of all chunks in one flush (ORM batched insertmanyvalues, effectively bulk (inferred)) | – | chunks (Python loop for vector reuse) | `brand.ingest.write_chunks` |
| C3h | finish | `knowledge.py:227-229` + `:129` commit | sync | background | `set_status(READY)`: 1 UPDATE. At commit the ORM flushes 1 UPDATE documents (page_count, language) (inferred). 1 COMMIT | none (`detect_language` is a regex over the text) | – | `brand.ingest.commit` |
| C4 | guideline cards | **no such entity or step.** The D04 "creator guidelines" PDF is C3 itself (`document_type='GUIDELINE'`). It is read back through `GET /brands/me/documents` (`brands.py:129` -> `brand.py:154`: 1 SELECT profile, 1 SELECT documents, 1 GROUP BY chunk count) | sync | in-request (polling) | 3 SELECTs | none | documents | `brand.documents.list` (only if polling cost matters) |
| C5 | search index update | **not in the request path.** Nothing in `app/` calls `SearchIndexService.rebuild` or `SearchRepresentationRepository.save`. The brand only gets a `brand_representations` row when someone runs Flow E. Until then `/search` either fails with `SearchIndexUnavailable` (`backend/app/services/search.py:117`) or serves it keyword-only when `keyword_fallback` is set (`search.py:94` `read_partial`) | – | – | – | – | – | `brand.search_index.pending` (marker only; the real work is under `search_index.*`) |

#### C.2 Flowchart

```mermaid
flowchart TD
  A["POST /auth/register (auth.py:97)"] --> A1["AuthService.register: SELECT user; pbkdf2; INSERT users/user_roles/brand_profiles; COMMIT"]
  A1 --> B["POST /brands or PUT /brands/{id} (brands.py:182/200)"]
  B --> B1["BrandService._save: profile, products (1 INSERT each), _refresh, COMMIT, _present (~14-17 stmts)"]
  B1 --> B2{"publish=true?"}
  B2 -->|"yes"| B3["is_discoverable=True (same COMMIT)"]
  B2 -->|"no"| C
  B3 --> C["POST /brands/{id}/documents (async def, brands.py:231)"]
  C --> C1["BrandService.upload_document: checksum SELECT, pypdf page count, write file, INSERT documents GUIDELINE/INTERNAL, COMMIT"]
  C1 --> R["201 response"]
  C1 -.->|"BackgroundTasks (threadpool)"| D["ingest_in_background (knowledge.py:279): new session, default_encoder()"]
  D --> D1["ingest: SELECT doc; UPDATE PROCESSING"]
  D1 --> D2["extract_pdf (pypdf, per page)"]
  D2 --> D3["chunk (300/50 tokens, E5 tokenizer)"]
  D3 --> D4["existing_chunk_hashes SELECT"]
  D4 --> D5["E5 passages: 64 per call, batch 32, 384-d (changed chunks only)"]
  D5 --> D6["replace_chunks: SELECT again; DELETE; batched INSERT"]
  D6 --> D7["UPDATE READY + page_count/language; COMMIT"]
  D7 -.->|"no link in code"| E["Search index (brand_representations) - only via Flow E script"]
  X["Guideline cards"] -.->|"missing"| C
  Y["Product-sheet upload"] -.->|"missing over HTTP; only Flow F script"| D
```

#### C.3 Differs from plan

| Plan step | Status | What the code does | file:function |
|---|---|---|---|
| signup | as planned with change | Registration and the brand profile are separate. Register creates the user, roles and an optional NOT_STARTED `brand_profiles` row. The brand becomes real (DRAFT, later PUBLISHED) through `POST /brands` / `PUT /brands/{id}` setup saves | `backend/app/services/auth_service.py:72` `register`; `backend/app/services/brand.py:438` `_save` |
| (brand setup / publish) | extra | The multi-step setup save (products: 1 INSERT per new product; completeness worked out twice per request; heavy `_present`) is the most DB-chatty in-request step | `brand.py:438` `_save`, `:505` `_apply_products`, `:569` `_present` |
| product-sheet ingestion | renamed / missing over HTTP | The only brand upload stores a **GUIDELINE** PDF (INTERNAL, ≤5 MB, PDF only). PRODUCT_SHEET documents are created only by the batch script `scripts/load_product_docs.py` (Flow F). The `documents.py` endpoint module is a placeholder | `backend/app/services/brand.py:315` `upload_document`; `backend/app/api/v1/endpoints/documents.py` (placeholder) |
| extract -> chunk -> embed -> write | as planned with change | Runs **after the response** in a FastAPI BackgroundTask with its own session. It embeds only chunks whose sha256 changed and reuses stored vectors. If the encoder is unavailable, chunks are stored with NULL vectors and the document is still READY. The PDF is parsed twice (page count in the request, then full extraction). The chunk table is SELECTed twice per ingest | `backend/app/services/knowledge.py:279` `ingest_in_background`, `:121` `ingest`, `:183` `_ingest`; `backend/app/repositories/document_repo.py:92` `replace_chunks` |
| (upload handler) | extra (perf risk) | `upload_document` is `async def` but calls the sync service inline, so DB I/O, the pypdf parse and the file write block the event loop | `backend/app/api/v1/endpoints/brands.py:231` `upload_document` |
| guideline cards | missing | No "card" entity, table or step for guidelines exists. The guideline is a `documents` row (`document_type='GUIDELINE'`) plus its `document_chunks` | – |
| search index update | missing (in this flow) | Nothing in the API writes `brand_representations`. Publishing a brand only sets `is_discoverable`. The brand enters the index only on a manual `python -m scripts.search_index rebuild --apply`. Product-sheet and guideline chunks are **never** part of the search index. The brand's search text uses profile fields plus ACTIVE `brand_products` name/description/category only | `backend/app/repositories/search_repo.py:66` `SearchRepository.documents`; `backend/app/services/search.py:61` `rebuild` |
| (embed_pending) | extra (unused) | `KnowledgeService.embed_pending` fills NULL vectors, but nothing in `app/` or `scripts/` calls it | `knowledge.py:237` `embed_pending` |

---

### Flow E: `python -m scripts.search_index rebuild` (batch)

The default is a dry run. `--apply` also requires an interactive TTY and the typed phrase "rebuild search index". The script uses `connection_session` (`backend/scripts/content_intelligence.py:62`): a new engine, one connection, one Session.

#### E.1 Steps

| # | Plan step | file:function | sync/async | in-request / batch | DB calls per call | LLM / encoder calls | Loops | Proposed span |
|---|---|---|---|---|---|---|---|---|
| E1 | parse and connect | `backend/scripts/search_index.py:124` `main` -> `:65` `run`; `deps.target()`, `deps.session()` | sync | batch (CLI) | connect (`create_engine` + `engine.connect`) | none | – | `search_index.rebuild` (root), `search_index.rebuild.connect` |
| E2 | status counts | `backend/app/repositories/search_maintenance_repo.py:20` `counts` | sync | batch | **3 SELECT … GROUP BY** (creator_representations, brand_representations, campaign_representations) | none | 3 tables | `search_index.rebuild.counts_before` |
| E3 | load encoder | `search_index.py:33` `_encoder` -> `E5SearchEncoder(settings.search_model_path)` | sync | batch | none | constructor only checks the folder and revision; weights load lazily at the first encode (E7) | – | `search_index.rebuild.encoder_init` |
| E4 | build source documents (dry-run pass) | `search_index.py:92` -> `backend/app/repositories/search_repo.py:66` `SearchRepository.documents` | sync | batch | 1 SELECT discoverable brands. 1 SELECT ACTIVE brand_products IN (brands). 0-1 SELECT campaigns+requirements for brands with an ambiguous vertical (`_vertical_names`, `:179`). 1 SELECT published campaigns (JOIN brand, OUTER JOIN requirement, product). 1 SELECT discoverable creators. 1 SELECT captions (`row_number()` window, ≤10 per creator, first 400 chars). **5-6 SELECTs** | none. CPU: taxonomy normalisation per brand, campaign and creator | brands, products, campaigns, creators, captions (all Python) | `search_index.rebuild.load_sources` |
| E5 | current vectors (dry-run pass) | `search_index.py:93` -> `search_repo.py:227` `SearchRepresentationRepository.current` | sync | batch | **up to 3 SELECTs** (one per kind, `IN (ids)`, `is_current`, role=passage), loading the 384-d vectors | none | kinds, rows | `search_index.rebuild.load_current` |
| E6 | stale count / dry-run report | `search_index.py:94-99` + `backend/app/services/search.py:42` `representation_version` | sync | batch | none | none (sha256 over text and encoder ids) | docs | `search_index.rebuild.diff` |
| E6a | confirm | `search_index.py:55` `confirm` | sync | batch (TTY input) | none | – | – | (exclude from timings, or `search_index.rebuild.confirm`) |
| E7 | rebuild: reload | `search.py:61` `SearchIndexService.rebuild` -> `documents()` again + `current()` again, then `db.rollback()` | sync | batch | **repeats E4 + E5: 5-6 + ≤3 SELECTs**, then 1 ROLLBACK | none | – | `search_index.rebuild.reload_sources` |
| E8 | per-entity encode | `search.py:74` -> `backend/app/ai/embeddings/search_encoder.py:164` `documents([doc])` -> `:147` `_encode` | sync | batch | none | E5 `passage` encode, **1 entity per call**. Text is split into 400-token windows, `model.encode(batch_size=32)`, mean-pooled and normalised to 384-d. The first call loads the model (`_load_model`, `:86`). Then the 384 / unit-norm checks run | **for every stale doc** (brands + published campaigns + discoverable creators). Size is driven by entity count and text length (creators: profile + ≤10 captions × 400 chars) | `search_index.rebuild.embed` (attr `kind`; child `search_index.rebuild.model_load`) |
| E9 | per-entity save | `search.py:81` -> `search_repo.py:243` `save` + `search.py:86` commit | sync | batch | **per entity:** 1 `SELECT parent.id … FOR UPDATE`, 1 SELECT current row, 1 UPDATE old `is_current=false` (flush, only if an old row exists), 1 INSERT new row (flush), 1 COMMIT. That is **4-5 round trips plus a commit per entity**, all per-row | none | stale docs | `search_index.rebuild.save` (attr `kind`) |
| E10 | after counts | `search_index.py:104` -> `counts` | sync | batch | 3 SELECT … GROUP BY | none | 3 tables | `search_index.rebuild.counts_after` |
| E11 | report | `search_index.py:127` JSON print | sync | batch | – | – | – | – |

#### E.2 Flowchart

```mermaid
flowchart TD
  A["python -m scripts.search_index rebuild [--apply]"] --> B["run (search_index.py:65): target(), connection_session()"]
  B --> C["SearchMaintenanceRepository.counts: 3 GROUP BY"]
  C --> D["_encoder(): E5SearchEncoder (no weights yet)"]
  D --> E["SearchRepository.documents: 5-6 SELECTs (brands, products, verticals, campaigns, creators, captions)"]
  E --> F["SearchRepresentationRepository.current: <=3 SELECTs"]
  F --> G["count stale by representation_version"]
  G --> H{"--apply?"}
  H -->|"no"| Z["dry-run report"]
  H -->|"yes"| I{"TTY + typed phrase?"}
  I -->|"no"| Z2["refused report"]
  I -->|"yes"| J["SearchIndexService.rebuild (search.py:61): documents() + current() AGAIN, rollback"]
  J --> K{"for each doc: version unchanged?"}
  K -->|"yes"| K
  K -->|"no"| L["encoder.documents([doc]): 400-token windows, batch 32, mean-pool, 384-d"]
  L --> M["save: SELECT FOR UPDATE parent; SELECT current; UPDATE old; INSERT new"]
  M --> N["COMMIT (per entity)"]
  N --> K
  K -->|"done"| O["counts again: 3 GROUP BY"]
  O --> P["print JSON report"]
```

#### E.3 Differs from plan

| Plan step | Status | What the code does | file:function |
|---|---|---|---|
| rebuild (whole index) | as planned with change | Incremental, not a full rebuild. Only entities whose `representation_version` (sha256 of source-text hash, encoder name, revision, recipe, role) differs or is missing get encoded and written. Unchanged rows are skipped | `backend/app/services/search.py:61` `rebuild` |
| load sources | extra (duplicate) | The script loads sources and current vectors once for the dry-run diff, then `rebuild()` loads both again: about 8-9 extra SELECTs and a second transfer of all current vectors | `backend/scripts/search_index.py:92-95`; `search.py:62-63` |
| embed | as planned with change | One entity per encoder call (no cross-entity batching). Long texts are split into 400-token windows and mean-pooled | `search.py:74`; `backend/app/ai/embeddings/search_encoder.py:147` `_encode` |
| write | as planned with change | Per-entity atomic swap with row lock and commit (4-5 statements plus a commit per entity). Old rows are kept with `is_current=false`. Deleting them is the separate `prune` command | `backend/app/repositories/search_repo.py:243` `save`; `backend/app/repositories/search_maintenance_repo.py:33` `delete_old` |
| (safety gates) | extra | Dry run by default. `--apply` needs a TTY and the typed phrase. Counts are taken before and after | `search_index.py:55` `confirm` |
| documents / chunks | missing (by design) | The search index does not cover `documents` / `document_chunks`. Those have their own vectors (`document_chunks.embedding`) used by RAG | – |

---

### Flow F: `python -m scripts.load_product_docs` (batch)

The only writer of PRODUCT_SHEET documents. `--db rag-work` is local. `--db supabase` also needs `--confirm-supabase` unless `--dry-run`. Options: `--limit`, `--brand`, `--reingest`. Uses `SessionLocal()` (the app engine) with one session throughout.

#### F.1 Steps

| # | Plan step | file:function | sync/async | in-request / batch | DB calls per call | LLM / encoder calls | Loops | Proposed span |
|---|---|---|---|---|---|---|---|---|
| F1 | parse args / select database | `backend/scripts/load_product_docs.py:56` `main` (`:37` `_args`; `backend/scripts/_db.py:59` `use_database` / `:41` `use_supabase`) | sync | batch | none (sets the `DATABASE_URL` env var before app imports) | none | – | `product_docs.load` (root) |
| F2 | read manifest | `load_product_docs.py:80-87` | sync | batch | none (reads `<BB_DATA>/product_docs/manifest.json`, sorts and filters) | none | manifest entries | `product_docs.load.manifest` |
| F3 | preload lookups | `load_product_docs.py:93-98` | sync | batch | **3 SELECTs**: brand_profiles (id, user_id) IN brands; brand_products (id, brand_id) IN brands; **all `documents` rows** of those brands (full ORM rows, any type) | none | – | `product_docs.load.preload` |
| F4 | per-entry plan (hash, dedupe, build row) | `load_product_docs.py:104-135` | sync | batch | none | none. CPU/IO: `read_bytes` + sha256 per PDF. For **new** documents also `PdfReader(path).pages` (a full PDF parse just for page_count) | **manifest entries** | `product_docs.load.plan` (child `product_docs.load.plan.hash_pdf`) |
| F5 | ingest-status check | `load_product_docs.py:138-141` | sync | batch | 1 SELECT documents (id, ingest_status) IN wanted | none | – | `product_docs.load.status_check` |
| F5a | dry run exit | `load_product_docs.py:146-150` | sync | batch | – | – | – | – |
| F6 | encoder | `load_product_docs.py:152` `default_encoder()` (`backend/app/services/knowledge.py:260`) | sync | batch | none | builds `E5SearchEncoder`, or None if the snapshot is missing (then everything is stored keyword-only with NULL vectors) | – | `product_docs.load.encoder_init` |
| F7 | register new documents | `knowledge.py:112` `KnowledgeService.register` | sync | batch | **1 INSERT documents + flush per new document** (`document_repo.add` flushes each, `backend/app/repositories/document_repo.py:37`) + 1 COMMIT | none | new documents | `product_docs.load.register` |
| F8 | per-document ingest loop | `load_product_docs.py:160-173` -> `knowledge.py:121` `ingest` | sync | batch | per document, same as C3b-C3h: 1 SELECT doc, 1 UPDATE PROCESSING, 1 SELECT chunks, 1 SELECT chunks again, 1 DELETE chunks, 1 batched INSERT of chunks (inferred), 1 UPDATE READY, 1 UPDATE page_count/language (inferred), 1 COMMIT. **About 8-9 statements per document** (+UPDATE + COMMIT on failure) | see F8a-F8d | **documents to ingest** (PENDING/FAILED, +READY with `--reingest`). Progress print every 25 | `product_docs.ingest` (per document, attr `document_id`) |
| F8a | extract | `knowledge.py:150` `_extract` -> `backend/app/ai/rag/extract.py:275` `extract_pdf` | sync | batch | none (reads the file again from `storage_uri`) | none. pypdf per page (a second parse of new PDFs) | pages | `product_docs.ingest.extract` |
| F8b | chunk | `backend/app/ai/rag/chunk.py:159` `chunk` | sync | batch | none | E5 tokenizer, many calls per chunk | sections -> sentences. 300 / 50 / 380 tokens | `product_docs.ingest.chunk` |
| F8c | embed | `knowledge.py:170` `_embed` -> `backend/app/ai/embeddings/search_encoder.py:127` `passages` | sync | batch | none | E5 passage, 64 texts per call, `batch_size=32`, 384-d. Only changed chunks (with `--reingest`, unchanged sha256 chunks reuse their stored vectors). The first call loads the model | ceil(changed / 64) per document | `product_docs.ingest.embed` |
| F8d | write chunks + finish | `document_repo.py:92` `replace_chunks`; `knowledge.py:225-229`, `:129` | sync | batch | as in F8 (SELECT, DELETE, batched INSERT, UPDATEs, COMMIT) | none | chunks | `product_docs.ingest.write_chunks`, `product_docs.ingest.commit` |
| F9 | summary stats | `load_product_docs.py:176-182` | sync | batch | **3 statements**: `COUNT(*)` of NULL-embedding chunks over the **whole** `document_chunks` table, `pg_total_relation_size('document_chunks')`, `GROUP BY ingest_status` over all documents | none | – | `product_docs.load.summary` |

#### F.2 Flowchart

```mermaid
flowchart TD
  A["python -m scripts.load_product_docs --db rag-work|supabase"] --> B["use_database / use_supabase (sets DATABASE_URL)"]
  B --> C["read BB_DATA/product_docs/manifest.json; filter --brand/--limit"]
  C --> D["3 SELECTs: brand users, products, existing documents"]
  D --> E{"for each manifest entry"}
  E -->|"brand/product/PDF missing"| E1["skip (counted)"]
  E -->|"ok"| F["read bytes + sha256"]
  F --> G{"(brand, sha256) exists?"}
  G -->|"yes"| H["wanted += existing id"]
  G -->|"no"| I["PdfReader page_count; new Document PRODUCT_SHEET / SHARED_WITH_CREATORS / PENDING"]
  H --> E
  I --> E
  E -->|"done"| J["SELECT ingest_status IN wanted; pick PENDING/FAILED (+READY if --reingest)"]
  J --> K{"--dry-run?"}
  K -->|"yes"| Z["print counts; exit"]
  K -->|"no"| L["default_encoder(); KnowledgeService.register: 1 INSERT per doc; COMMIT"]
  L --> M{"for each document to ingest"}
  M --> N["ingest: SELECT; UPDATE PROCESSING"]
  N --> O["extract_pdf (pypdf)"]
  O --> P["chunk (300/50, E5 tokenizer)"]
  P --> Q["E5 passages: 64 per call, batch 32, 384-d (changed only)"]
  Q --> R["replace_chunks: SELECT; DELETE; batched INSERT"]
  R --> S["UPDATE READY; COMMIT"]
  S --> M
  M -->|"done"| T["summary: NULL-embedding count, table size, status GROUP BY"]
```

#### F.3 Differs from plan

| Plan step | Status | What the code does | file:function |
|---|---|---|---|
| (create documents) | as planned with change | Creates rows only for manifest entries whose brand **and** product already exist. It never creates brands or products. Deduplicates by `(brand_profile_id, sha256)` (unique constraint `uq_document_brand_sha256`). Rows are `PRODUCT_SHEET`, `SHARED_WITH_CREATORS`, `PENDING`, with `product_id` set | `backend/scripts/load_product_docs.py:56` `main` |
| register | as planned with change | One INSERT + flush per document (not one bulk insert), then one commit | `backend/app/services/knowledge.py:112` `register`; `backend/app/repositories/document_repo.py:37` `add` |
| ingest | as planned with change | Sequential, one document at a time, one transaction each. No parallelism and no cross-document embedding batching. Resumable: only PENDING/FAILED unless `--reingest` | `load_product_docs.py:160` loop; `knowledge.py:121` `ingest` |
| extract | extra (duplicate work) | Each new PDF is read and parsed twice (sha256 + `PdfReader` page count in the script, then `extract_pdf` in ingest) | `load_product_docs.py:118,130`; `backend/app/ai/rag/extract.py:275` |
| write chunks | extra (duplicate SELECT) | `existing_chunk_hashes` runs twice per document (in `_ingest` and again in `replace_chunks`), each loading full chunk rows with vectors | `knowledge.py:189`; `document_repo.py:92` |
| embed | as planned with change | If the encoder snapshot is missing, chunks are stored with NULL vectors (`metadata.embedding="pending"`) and documents are still READY. Nothing later fills them (`embed_pending` is never called) | `knowledge.py:170` `_embed`, `:237` `embed_pending` |
| search index update | missing | Product sheets never touch the search index (`*_representations`). The only link is that brand search text uses `brand_products` fields, which this script doesn't change | – |
| summary | extra | Full-table COUNT of NULL embeddings, relation size and a status GROUP BY at the end | `load_product_docs.py:176-182` |

---

### Definitions

#### Product documents vs guideline documents

Both live in the same two tables.

**`documents`** (`backend/app/models/document.py:13`) has one row per file:
- `document_type` CHECK IN (`'PRODUCT_SHEET'`, `'GUIDELINE'`, `'OTHER'`) (`ck_document_type`). This is the "kind" column. Migration `0017_rag_documents` renamed the legacy `CREATOR_GUIDELINES` to `GUIDELINE`.
- `visibility` CHECK IN (`'INTERNAL'`, `'SHARED_WITH_CREATORS'`).
- `ingest_status` CHECK IN (`'PENDING'`, `'PROCESSING'`, `'READY'`, `'FAILED'`), plus `ingest_error`.
- Other columns: `owner_type` (`'BRAND'`), `owner_id`, `brand_profile_id` (the RAG owner), `product_id` (FK `brand_products`), `campaign_id`, `checksum` (sha256, unique per brand), `storage_uri` (`file://`), `mime_type`, `page_count`, `language`.

**`document_chunks`** (`backend/app/models/document_chunk.py:16`) holds the chunks of a document:
- `chunk_text`, `chunk_index` (unique per document), `page_from` / `page_to`, `section_title`, `token_count`, `text_sha256`.
- `embedding vector(384)`: nullable, HNSW cosine index.
- `encoder_revision`, `embedding_role='passage'`.
- `tsv`: a generated `to_tsvector('simple', chunk_text)` column with a GIN index.
- `metadata` JSONB.

How the writers set the type and visibility:

| Writer | `document_type` | `visibility` | `product_id` | mime | Notes |
|---|---|---|---|---|---|
| `scripts/load_product_docs.py` (Flow F) | `PRODUCT_SHEET` | `SHARED_WITH_CREATORS` | set (an existing product) | `application/pdf` | Creators reach product sheets through `campaigns.product_id = documents.product_id` (model comment, `document.py:50-51`) |
| `POST /brands/{id}/documents` (Flow C, D04 upload) | `GUIDELINE` | `INTERNAL` | NULL | `application/pdf` (≤5 MB) | Stored under `<uploads_dir>/brands/<brand_id>/<doc_id>.pdf` |
| `scripts/import_guidelines.py` (Data Studio export) | `GUIDELINE` | `INTERNAL` | NULL | `text/plain` | Stored under `<uploads_dir>/guidelines/<doc_id>.txt`. `--eval` can create eval-only brands |

So the difference between a product sheet and a guideline is `document_type` (`PRODUCT_SHEET` vs `GUIDELINE`), together with `visibility` (`SHARED_WITH_CREATORS` vs `INTERNAL`) and whether `product_id` is set. There is no separate `kind` or `source` column.

#### The search index

There is **no `search_representations` table**. That name is only the migration id `0014_search_representations` (`backend/alembic/versions/0014_search_representations.py`). The index is three tables, one per entity type. Each holds a versioned 384-d E5 `passage` vector with `is_current` and an HNSW cosine index:

| SearchKind | Table | Model | Key / vector column | Source entities (`SearchRepository.documents`, `backend/app/repositories/search_repo.py:66`) |
|---|---|---|---|---|
| BRAND | `brand_representations` | `BrandRepresentation` (`backend/app/models/search_representation.py:34`) | `brand_id` / `embedding` | `brand_profiles` with `is_discoverable=true`. Text = description, industry, vertical display name, and the name/description/category of each ACTIVE `brand_products` row. The brand name is the title only and is not embedded |
| CAMPAIGN | `campaign_representations` | `CampaignRepresentation` (`search_representation.py:51`) | `campaign_id` / `embedding` | `campaigns` that are PUBLISHED, discoverable, from a discoverable brand, with `campaign_requirements.confirmed_at` set. Text = title, brief, objective, category, preferred categories, brand name, product fields |
| CREATOR | `creator_representations` | `CreatorRepresentation` (`backend/app/models/creator_representation.py:17`) | `creator_id` / `overall_embedding` | `creator_profiles` with `is_discoverable=true`. Text = display name, headline, bio, categories, content topics, and up to 10 recent captions (400 chars each) |

Every row stores `source_text`, `source_hash`, `encoder_name`, `encoder_revision`, `recipe_version` (`e5-search-400token-normalized-mean-v1`), `representation_version`, `embedding_role` (`query` or `passage`; rebuild writes `passage`) and `is_current`. Each table has a partial unique index on the current row per entity: `uq_brand_repr_current` and `uq_campaign_repr_current` on (entity id, embedding_role) WHERE is_current, and `uq_repr_current` on the creator table.

The index covers brands, campaigns and creators. It does **not** cover `documents` / `document_chunks`. Those are searched separately by RAG (pgvector plus `tsv` full-text, through `ChunkSearchRepository`).
