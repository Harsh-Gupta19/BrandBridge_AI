# Flow harness: smoke runs of the user-facing events (FLOW_MAP section 4)

Machine: **i5-6300U, 2 cores / 4 threads, Windows 10** (this laptop). Code: origin/main
**e59f042** (PR #63) + T5 commits, Alembic **0021**, data manifest `49291dad…`, schema
`e0d47096…` (see `sync_main_pr63.md`). Frozen date = workload pin as_of **2026-11-28**; real
timers. **All timings in this report are smoke** (one run of 5 events per flow). Flow A ran with
no other heavy job seen at its start. **Flows B and C are contended**: a RAG evaluation job from
the other checkout (`r5_overnight.py`, 2 python processes) ran during both, and two `pytest`
processes from that checkout were also running when flow B's first attempt started; nothing was
stopped.

> **Status:** all three flows ran (5 events each, cold, smoke). API steps run in `backend/.venv`
> (no torch, like the API image); ML steps run in a fresh process of the worker venv
> `C:\bb_t5_runtimes\worker_py312` (exact worker pins + `sentence-transformers` 3.4.1, see
> problem 8), as the worker job and operator scripts do in production.

## 1. The harness

```mermaid
flowchart LR
  G["guard.py: DATABASE_URL is the throwaway"] --> C["CREATE DATABASE bb_t5_flow_&lt;run&gt;<br/>TEMPLATE bb_t5_throwaway<br/>(busy: list pid + app name, stop)"]
  C --> E["settings isolated from .env<br/>(.env hidden at import; env checked)"]
  E --> L["fake LLM on 127.0.0.1<br/>(1.85 s, schema-valid JSON)"]
  L --> A["app in-process: FastAPI TestClient<br/>login override = fixture user<br/>PIPELINE_TIMERS=1, 59 wrappers"]
  A --> F["frozen date 2026-11-28<br/>events x n: flow.step spans"]
  F --> W["ML steps: fresh process in worker_py312<br/>(ml_step.py: tick, search vector, clusters,<br/>embed_pending, search rebuild)"]
  W --> S
  F --> S["spans -> profiles/spans/&lt;run&gt;.jsonl<br/>steps -> reports/data/flows_*.json"]
  S --> R["flows_report.py: tables,<br/>waterfalls, stacked bars, results.csv"]
  S --> D["DROP DATABASE bb_t5_flow_&lt;run&gt;<br/>(+ raw JSON and uploads removed)"]
```

| Part | What it does | Where |
|---|---|---|
| Clone | `CREATE DATABASE bb_t5_flow_<flow>_<ts> TEMPLATE bb_t5_throwaway` (5.5–8.5 s); dropped after the run. The template is never written. Busy template → prints `(pid, application_name)` of its connections, terminates nothing, exits 3 | `flows/harness.py` `create_clone` / `drop_clone` |
| Settings | the root `.env` is hidden while the app is imported (pydantic-settings and the two social-integration modules that copy `.env` into `os.environ`); then `os.environ` must have gained no key, and DB + both LLM slots must be the harness values, else it refuses to run | `harness.import_app` |
| LLM | `hpc/t5/fake_llm.py` (no shared fake LLM exists on main): OpenAI-compatible, fixed **1.85 s**, schema-valid JSON (json_schema and tool calls), no digits in text, error injection off by default. Both slots → fake; provider keys removed from the process env | `hpc/t5/fake_llm.py`, tests `tests/test_fake_llm.py` |
| Login | `app.dependency_overrides[get_current_user]` returns the fixture user (no OAuth, no app change); `/auth/register` itself is real (PBKDF2) | `harness.install_login_override` |
| YouTube | only Google calls stubbed (lookup, OAuth URL, token exchange, channel check, Data/Analytics/captions reads); encryption, raw-JSON save, adapter import and DB writes are the app's own. Recorded posts = 20 latest posts of a synthetic backlog creator | `harness.YouTubeStub`, `flows/fixtures.py` |
| Models | local only: worker bundles `.local/models/brandbridge_models_2026-11-21` (checksums OK), E5 `fd1525a9`, Output02/03 venvs in `C:\bb_t5_runtimes` | `harness.prepare_env` |
| ML steps | `harness.run_ml` starts `flows/ml_step.py` with the worker venv's Python (cwd `backend/`, same isolated env); the child hides `.env` at import exactly like the parent, imports torch + sentence-transformers **before** the frozen clock (problem 11), and writes its spans to `<run>.<pid>.jsonl` under the parent's `flow.step` (`PIPELINE_PARENT_SPAN_ID`). Step wall = spawn + interpreter start + imports + work + exit | `flows/ml_step.py`, `harness.run_ml` |
| Windows | Output02/03 subprocess runtime: `select()` on a pipe and a missing `SYSTEMROOT`; Output01 asset check compares backslash-separated paths with the manifest's `/` (problem 10). All Windows-only; harness shims (production runs Linux) | `flows/win_compat.py` |
| Timing | one `flow.step` span per step; BackgroundTasks run inside the TestClient call, so **in-request = step wall − BackgroundTask spans inside it** (`search.refresh_on_save`, `creator.sync.read_account`, `ingest.background`) | `flows/run_flow.py`, `flows/flows_report.py` |

Fixtures (synthetic, team-written, no real people; contacts on `example.com`):
- 5 campaign briefs, each for one existing pinned brand: owners of the pinned live campaigns,
  `ml_split` not `test`, smallest sha256(id);
- 5 new creators with the recorded posts of 5 synthetic YouTube creators (UUIDv5,
  `SYNTHETIC`, `ml_split` not `test`, ≥10 posts);
- 5 new brands, each with a one-page guideline PDF rendered from team-written text.

## 2. Flow A: new campaign (run `flow-campaign-20261128T103823Z-bd45`, 5 events, cold)

Steps per event: (fixture prep) → A1 create → A2 save → A3 confirm (generate in the request) →
A5 first view → A6 explanations for the top 3 recommendations, first as production, then on the
LLM path.

| Step | What | Who waits | Mean per event | Min–max | % of flow | Background in call (s) | SQL n / ms | LLM calls | Rows written |
|---|---|---|---|---|---|---|---|---|---|
| prep | seeded brand completes setup (untimed, problem 2) | – | 307 ms | 237–501 ms | – | 0.081 | 55 / 136 | 0 | 0 |
| A1 | POST /campaigns: create + rules brief parse | in-request | 136 ms | 105–224 ms | 1% | 0.020 | 28 / 57 | 0 | 0 |
| A2 | PUT /campaigns/{id}: save describe step | in-request | 88 ms | 85–92 ms | 0% | 0.020 | 20 / 40 | 0 | 0 |
| **A3** | PUT confirm: check + **generate in the request** | in-request | **7.57 s** | 7.23–7.90 s | **35%** | 0.025 | 57 / 1,275 | 0 | 202 |
| **A5** | GET recommendations + exclusions (first view) | in-request | **5.59 s** | 4.06–6.69 s | **26%** | 0 | 94 / 1,435 | 0 | 0 |
| A6 production | 3 × POST explain, routing decides | in-request | 573 ms | 502–772 ms | 3% | 0 | 60 / 276 | 0 | 0 |
| **A6 LLM path** | 3 × POST explain, `GROQ_ZDR_CONFIRMED=true` | in-request | **7.37 s** | 6.22–11.24 s | **35%** | 0 | 60 / 330 | 3 | 0 |

| Per event | Event 1 (cold) | 2 | 3 | 4 | 5 | Mean |
|---|---|---|---|---|---|---|
| In-request total (s) | 25.53 | 19.07 | 19.47 | 20.72 | 21.52 | **21.26** |
| Background (s) | 0.065 | 0.063 | 0.060 | 0.062 | 0.071 | 0.064 |
| Confirm outcome (10 s deadline) | generated | generated | generated | generated | generated | **0 / 5 hit the deadline** |

**Deadline:** every confirm generated within the request, at 7.2–7.9 s of the 10 s budget (A3
includes ~0.15 s of the PUT around generate). Only 2.1–2.8 s of headroom is left on this laptop.

**Explanations:**

| Mode | Route / decision (llm.route span) | Source returned | Per call |
|---|---|---|---|
| production (ZDR off) | `none` / template: 15 of 15 | `template` | ~0.19 s |
| LLM path (ZDR on in the harness only) | `fallback` / llm: 15 of 15 | `ai` (the numbers check passed) | first call in the process **~7.2 s** (client start-up), then **~2.05–2.3 s** (1.85 s fake LLM + ~0.2 s) |

**What stands out:**
- **First view (A5) is mostly the exclusions call:** `campaign.exclusions` averages **5.30 s**,
  against 0.22 s for recommendations. `match.load_facts` ran 22 times in this run but generate only
  5, so the exclusions page reloads facts and re-scores about 3–4 times per call (17 extra runs over
  5 events; the relax-rule recovery suggestions, to be confirmed). This is a separate lever from
  M1.
- **A3 ≈ generate:** load facts → rules → features → score → write (`match.generate` 7.43 s
  mean). It matches the generate-all smoke, now measured inside the real PUT.
- **Background is tiny here because the search refresh cannot encode.** The 0.06 s of
  `search.refresh_on_save` per event is PR #63's refresh-on-save logging "Search model
  unavailable": this venv, like the production API image (`backend/Dockerfile`:
  `requirements.txt` only), has no torch or sentence-transformers. The campaign is also not
  published in this flow, so it would have no search document anyway.

![flow A waterfall](../figures/flows_waterfall_campaign.png)

![in-request vs background vs freshness](../figures/flows_stacked.png)

## 3. Flow B: new creator (run `flow-creator-20261128T124144Z-edaa`, 5 events, cold, **contended**)

Steps per event: B1 register → B2a OAuth start → B2a′ OAuth complete (+ BackgroundTask: read the
recorded posts) → B2c import → B2d basics/content/rates + publish → B3 content-analysis request →
B5 opportunities refresh → **B4 worker tick** (`content_intelligence worker --watch --once`:
Output01 in-process, Output02/03 in their 3.12 venvs, summary) → **B6** search vector for this
creator → **B7** build-clusters for this creator → B5b refresh again (fully matchable).

| Step | What | Who waits | Mean per event | Min–max | % of flow | Background in call (s) | SQL n / ms | Rows written |
|---|---|---|---|---|---|---|---|---|
| B1 | POST /auth/register (creator) | in-request | 363 ms | 338–388 ms | 0% | 0 | 6 / 15 | 0 |
| B2a | POST youtube connection (OAuth start) | in-request | 76 ms | 41–208 ms | 0% | 0 | 5 / 16 | 0 |
| B2a′ | POST oauth/complete (+ BackgroundTask read of 20 recorded posts) | in-request | 282 ms | 191–496 ms | 0% | 0.192 | 24 / 101 | 0 |
| B2c | POST /creators: import account + posts | in-request | 470 ms | 256–761 ms | 0% | 0 | 58 / 293 | 0 |
| B2d | PUT /creators: basics, content, rates + publish | in-request | 535 ms | 428–819 ms | 1% | 0 | 59 / 378 | 0 |
| B3 | POST content-analysis/run (opens the request) | in-request | 49 ms | 41–60 ms | 0% | 0 | 6 / 16 | 0 |
| B5 | POST opportunities/refresh (before analysis) | in-request | 1.67 s | 1.49–1.84 s | 2% | 0 | 33 / 728 | 4 |
| **B4** | **worker tick** (cron */5) | batch | **40.18 s** | 33.79–60.73 s | **42%** | – | 236 / 585 | 101 |
| **B6** | search vector for this creator (operator) | operator | **25.92 s** | 24.51–26.78 s | **27%** | – | 9 / 47 | 1 |
| **B7** | build-clusters for this creator (operator) | operator | **22.75 s** | 22.36–23.27 s | **24%** | – | 6 / 25 | 0 |
| B5b | POST opportunities/refresh (fully matchable) | in-request | 2.27 s | 1.96–2.88 s | 2% | 0 | 33 / 1,068 | 4 |

Where the ML steps' time goes (median of 5; each step is one fresh worker-venv process):

| Step | Step wall (s) | Spawn + exit (s) | Interpreter start (s) | Imports: app + torch + sentence-transformers (s) | Work (s) |
|---|---|---|---|---|---|
| B4 worker tick | 35.8 | 2.8 | 0.1 | 17.2 | **15.7** (event 1: 39.3, two requests) |
| B6 search vector | 25.9 | 3.8 | 0.7 | 16.8 | **4.7** |
| B7 clusters | 22.8 | 2.7 | 0.4 | 16.9 | **2.9** |

| Per event | Event 1 (cold) | 2 | 3 | 4 | 5 | Median |
|---|---|---|---|---|---|---|
| In-request total (s) | 5.93 | 6.00 | 4.91 | 4.88 | 5.88 | **5.88** |
| Background (s) | 0.35 | 0.22 | 0.13 | 0.13 | 0.14 | 0.14 |
| Worker tick (s) | 60.73 | 34.84 | 33.79 | 35.76 | 35.77 | 35.76 |
| Operator scripts (s) | 50.05 | 46.87 | 49.06 | 48.21 | 49.19 | 49.06 |
| Time to fully matchable, measured (s) | 117.1 | 87.9 | 87.9 | 89.0 | 91.0 | **89.0** |

**Freshness (time to fully matchable)** = from B1's start to the end of B5b, plus the modelled wait
for the */5 cron before the tick starts: **89 s / 239 s / 389 s** at 0 / 150 / 300 s wait (median;
mean 94.6 / 244.6 / 394.6 s). B6 and B7 have no schedule in the app (operator scripts), so in
production the wait for them is open-ended; this assumes they run straight after the tick.

**What stands out:**
- **Process start-up dominates the operator steps:** 17 s of imports + 3–4 s spawn/exit per
  process against 3–5 s of real work for B6 and B7. Running the per-creator search vector and
  clusters inside the worker tick that already holds the E5 model would save ~40 s per creator.
- **Event 1's tick took 2 requests:** the template holds 1 open analysis request, which the first
  tick answered as well (60.7 s). Events 2–5 are one request each.
- **B7 returned `too_few_posts`** for all 5 creators (0 clusters; 20 recorded posts each). The flow
  still times the full path (load, encode, plan), but no clusters were written.
- **Background stays small** (0.13–0.35 s): only the recorded-posts read. No PR #63 search
  refresh runs on creator saves in this flow.

![flow B waterfall](../figures/flows_waterfall_creator.png)

## 4. Flow C: new brand (run `flow-brand-20261128T125112Z-f3ec`, 5 events, cold, **contended**)

Steps per event: C1 register → C2 company + products + publish (+ BackgroundTask search refresh,
PR #63) → C3a guideline PDF upload (+ BackgroundTask ingest: extract, chunk, store) → **C3b** embed
pending guideline chunks (`KnowledgeService.embed_pending()`, operator; problem 9) → **C4** search
vector via the script path (`SearchIndexService(session, E5).rebuild()`, which the script runs after
a person types the confirmation phrase; the harness does not automate that phrase and the pause is
not timed).

| Step | What | Who waits | Mean per event | Min–max | % of flow | Background in call (s) | SQL n / ms | Rows written |
|---|---|---|---|---|---|---|---|---|
| C1 | POST /auth/register (brand) | in-request | 525 ms | 402–582 ms | 0% | 0 | 6 / 20 | 0 |
| C2 | POST/PUT /brands: company, products + publish | in-request | 213 ms | 178–319 ms | 0% | 0.036 | 43 / 94 | 0 |
| C3a | POST guideline PDF (+ BackgroundTask ingest) | in-request | 298 ms | 169–409 ms | 0% | 0.066 | 22 / 96 | 2 |
| **C3b** | embed pending guideline chunks (operator) | operator | **35.79 s** | 33.54–40.69 s | 8% | – | 2 / 33 | 0 |
| **C4** | search rebuild, whole corpus (operator) | operator | **385.30 s** (median **36.2 s**) | 34.98–**1,783.45** s | 91% | – | 1,551 / 7,968 | 386 |

| Step | Step wall, median (s) | Spawn + exit (s) | Interpreter start (s) | Imports (s) | Work (s) |
|---|---|---|---|---|---|
| C3b embed pending | 34.7 | 4.2 | 0.2 | 22.6 | **8.2** |
| C4 search rebuild | 36.2 | 3.9 | 0.2 | 22.7 | **8.9** (event 1: **1,761.4**) |

| Per event | Event 1 (full re-encode) | 2 | 3 | 4 | 5 | Median |
|---|---|---|---|---|---|---|
| In-request total (s) | 0.98 | 0.85 | 1.01 | 1.04 | 0.78 | **0.98** |
| Background (s) | 0.15 | 0.11 | 0.08 | 0.08 | 0.09 | 0.09 |
| Operator scripts (s) | 1,817.0 | 75.7 | 71.5 | 71.0 | 70.2 | 71.5 |
| Time to fully matchable, measured (s) | 1,818.1 | 76.6 | 72.6 | 72.1 | 71.1 | **72.6** |

**Freshness** = from C1's start to the end of C4. Neither C3b nor C4 is scheduled anywhere in the
app, so the real wait is "until an operator runs them". If they ran on a */5 schedule like the
worker: **72.6 s / 222.6 s / 372.6 s** at 0 / 150 / 300 s wait (median of 5; event 1 alone:
1,818 / 1,968 / 2,118 s).

**What stands out:**
- **Event 1's C4 re-encodes the whole corpus:** the template's 1,923 search vectors (326 brand,
  216 campaign, 1,381 creator) were all built with an older E5 revision (`614241f6…`); the code
  pins `fd1525a9`, so the version check marks every document as changed and the first rebuild
  encoded all of them (1,925 documents, 1,761 s of work, about 0.91 s per document on this
  contended laptop). Every later rebuild skipped the unchanged
  documents and wrote only the new brand (8.9 s of work, mostly reading and hashing ~1,926 texts).
  The mean (385 s) is dominated by that one event; the median is the steady-state cost.
- **C3b in event 1 embedded 17 chunks:** 16 chunks already pending in the template plus the new
  brand's one; later events embed 1 chunk each.
- **The API side is fast** (under 1 s in-request) **because both BackgroundTasks have no encoder:**
  PR #63's refresh on save (C2, 0.036 s) logs "Search model unavailable", and the ingest (C3a,
  0.066 s) stores chunks without vectors and still reports `READY`.
- **The same process start-up cost as flow B:** 22.7 s of imports + ~4 s spawn/exit per step.

![flow C waterfall, event 1: full re-encode of the index](../figures/flows_waterfall_brand.png)

![flow C waterfall, event 2: warm index](../figures/flows_waterfall_brand_event2.png)

## 5. All three flows

| Flow | Run | Contended | User waits, in-request (s) | Background (s) | Time to fully matchable, measured (s) | With tick wait 0 / 150 / 300 s (s) | Top 3 steps (mean per event) |
|---|---|---|---|---|---|---|---|
| A new campaign | `…bd45` | no | **20.71** (mean 21.26) | 0.06 | 7.83 (A1 → end of A3: generated in the request) | 7.8 (no wait: in the request) | A3 confirm 7.57 s · A6 LLM path 7.37 s · A5 first view 5.59 s |
| B new creator | `…edaa` | **yes** | **5.88** (mean 5.52) | 0.14 | 89.0 (mean 94.6) | **89 / 239 / 389** | B4 worker tick 40.18 s · B6 search vector 25.92 s · B7 clusters 22.75 s |
| C new brand | `…f3ec` | **yes** | **0.98** (mean 0.93) | 0.09 | 72.6 (mean 422.1; event 1: 1,818) | 72.6 / 222.6 / 372.6 *(if scheduled)* | C4 search rebuild 385.30 s (median 36.2) · C3b embed 35.79 s · C1 register 0.53 s |

Values are medians of the 5 events unless marked mean. Background = BackgroundTask spans inside
the API calls.

![in-request vs background vs worker tick vs operator scripts, all three flows](../figures/flows_stacked.png)

## 6. Cross-topic findings

| Finding | Evidence (this report) | Topic / item | Owner |
|---|---|---|---|
| The exclusions page reloads facts and re-scores about 3–4 times per call | flow A: `campaign.exclusions` 5.30 s of A5's 5.59 s; `match.load_facts` 22 runs vs 5 generates | Topic 8, E8 | Harshit |
| The LLM client's start-up takes ~7.2 s on the first call in a process | flow A, A6 LLM path: first call ~7.2 s, later calls ~2.05–2.3 s (1.85 s fake LLM + ~0.2 s) | Topic 2, A8 | – |
| Excluded pairs take ~54% of `match.score`; rule outcomes must be kept | `subtimers.md` (53.8%; 50% on the PR #63 base) | Topic 5, M1 | – |
| PR #63's search refresh on save has no encoder in the API environment | flow A and C2: `search.refresh_on_save` 0.04–0.06 s, logs "Search model unavailable"; `backend/Dockerfile` installs `requirements.txt` only | team note | team |
| Worker pins and `Dockerfile.worker` lack `sentence-transformers` (and `pillow`), which the encoder imports | problem 8 | team note (**probable, to be verified on the real worker image by the team; no Azure calls made**) | team |
| `embed_pending()` is never called, so guideline chunks uploaded through the API keep no vector | flow C: C3a reports `READY` with 0 embedded; C3b had to run it by hand | team note (**probable, to be verified on the real worker image by the team; no Azure calls made**) | team |
| ML operator steps pay ~20–27 s of process start-up for 3–9 s of work | flows B and C, ML-step tables | Topic 5 (freshness) | – |
| Freshness is bounded by operator steps that nothing schedules | B6, B7, C3b, C4 have no schedule in the app | Topic 5 (freshness) | – |
| **Supabase search vectors are E5 `614241f6`, not the pinned `fd1525a9`:** all 1,923 current representations (326 brand, 216 campaign, 1,381 creator) in the throwaway, a copy of the Supabase data, carry encoder revision `614241f6…`; the version check therefore treats every document as changed, and the first rebuild re-encodes all ~1,925 documents (1,761 s of work, ~30 min on this laptop) | flow C event 1: 1,925 written; template counts in problem 12 | team note (**shared DB likely affected**; read from the copy only, Supabase not contacted) | team |
| **Output01/02/03 are `candidate`, not active, in the production dump** (P14, 2026-11-30): `model_versions` in both throwaway templates holds `output01_caption`, `output02_commercial_intent` and `output03_language` as `candidate` / not active (only `match_ranker` active), so content signals for new posts may be PENDING in production and clusters never form (`too_few_posts`) | `P14_worker.md` section 0; verified read-only on the templates (`SELECT task, status, is_active FROM model_versions`) | team note (**to verify on the shared database by the team; no changes made, Supabase not contacted**) | team |

## 7. Results rows

22 rows `flows_<flow>_<step>` in `results.csv` (mean = wall_s, p50, p95 over the 5 events): 6 for
flow A (flag `no_other_job_at_start`), 11 for flow B and 5 for flow C (flag **`contended`**).
Other flags: `smoke(1 repeat)`, `frozen_date`, `fake_llm=1.85s`, clone name. The lock-hash column
is the API venv's; the worker venv's freeze hash is in section 8.

## 8. Problems, findings and decisions

| # | Problem | Effect | Fix / decision |
|---|---|---|---|
| 1 | No shared fake LLM on main | – | created `hpc/t5/fake_llm.py` (+3 tests) |
| 2 | Seeded pinned brands are `NOT_STARTED`; `POST /campaigns` refuses them (409) | flow A cannot start as specified | **fixture prep (untimed):** each chosen brand completes COMPANY + PRODUCTS through `PUT /brands` in the clone only, with seeded values clipped to the form limits (`brand_name`, `industry`, `city` ≤ 120; `description` ≤ 280). **Shortened: `description` of 3 of the 5 brands**, 903 → 280, 575 → 280 and 887 → 280 characters (brands 2, 4 and 5 of the pinned order); every other field was within its limit (only lengths were read, no values). **Brand text feeds brand vectors:** the brand search document is built from `brand_name` + `description` (`app/repositories/search_repo.py:82`), so a vector rebuilt for these brands would differ from one built on the seeded text. Flow A builds no brand vector, and the change lives in the clone only |
| 3 | `.env` is read at import by pydantic-settings **and** copied into `os.environ` by `social_oauth/config.py` (and read by two integration modules) | real keys / Supabase URL could reach the process | `.env` hidden during import; environment and settings checked after import |
| 4 | Output02/03 runtime on Windows: `select()` on a pipe (WinError 10038) and no `SYSTEMROOT` in the child env (WinError 10106) | workers exit at start | harness-only shim `flows/win_compat.py`; both runtimes report ready in 3–4 s |
| 5 | `run_routed` imported by name into the chain modules | `llm.route` spans missing in the first run | aliases added in `instrument.py`; run repeated (59 wrappers) |
| 6 | **`backend/.venv` has no torch / sentence-transformers** (API image has neither: `backend/Dockerfile` installs `requirements.txt`) | E5 cannot load: no search refresh on save, guideline chunks without vectors, no worker tick (Output01), no clusters, no search rebuild | decided: worker venv `C:\bb_t5_runtimes\worker_py312` from `backend/requirements-worker.txt` (exact pins, torch 2.6.0 CPU, PyPI); B4, B6, B7, C3b and C4 run in it as fresh processes (`flows/ml_step.py`); API steps stay in `backend/.venv` |
| 7 | Output02/03 Python: lock says 3.12.16, only 3.12.10 exists as a Windows build (python.org and NuGet stop at 3.12.10) | patch-level mismatch | NuGet 3.12.10 in `C:\bb_t5_runtimes\nuget_py312`; all pins exact (50/50 and 8/8); recorded |
| 8 | **`requirements-worker.txt` has no `sentence-transformers`**, but the worker's encoder imports it: `scripts/content_intelligence.py` → `PinnedContentEncoder` (subclass of `E5SearchEncoder`) → `_load_model()` does `from sentence_transformers import SentenceTransformer`. Neither `requirements-output01-ac.txt` nor `Dockerfile.worker` adds it | as pinned, the worker image cannot load E5: Output01 tick, clusters, search rebuild and guideline embedding would all raise `EncoderUnavailable` | decided (option 1): `sentence-transformers==3.4.1` + `pillow==11.1.0` added harness-side with `--no-deps` from PyPI, no pinned package changed, `pip check` clean; encode smoke with E5 `fd1525a9` from the local copy, 2 synthetic sentences → shape (2, 384). **Team finding (probable, to be verified on the real worker image by the team; no Azure calls made):** the worker pins and `Dockerfile.worker` lack `sentence-transformers` (and `pillow`) |
| 9 | `KnowledgeService.embed_pending()` has **no caller** in the app or scripts, and the API environment has no encoder | in production, guideline chunks uploaded through the API are stored **without vectors** and nothing fills them later | C3b runs `embed_pending()` as an operator step in the worker venv. **Team finding (probable, to be verified on the real worker image by the team; no Azure calls made)** |
| 10 | Output01 asset check on Windows: `checked_manifest` compares `str(p.relative_to(root))` (backslashes for files under `models/`) with the manifest's `/` names | first flow B attempt: every tick request failed with `asset_file_set_mismatch` (`{"failed": 2}`) | harness-only shim in `flows/win_compat.py`: that module's `Path.relative_to` returns the POSIX form; checksums unchanged; `verify_assets` passes. Linux is unaffected |
| 11 | Importing torch while freezegun's clock is frozen overflows the native stack on Windows (exit `0xC00000FD`), even with torch in the ignore list | first flow B attempt: the B6 child crashed with no output | `ml_step.py` imports torch + sentence-transformers before `frozen_date` starts (inside the import span; production imports them at start-up too). The failed attempt (`…6210`) was a shakedown: its data and spans were deleted, no rows recorded |
| 12 | The template is not empty for these paths (read-only counts): 1 open content-analysis request, 16 guideline chunks without a vector, and 1,923 current search vectors built with E5 `614241f6…` instead of the pinned `fd1525a9` | the first event of flows B and C does extra work (B4: two requests; C3b: 17 chunks; C4: re-encodes the whole corpus, 1,925 documents, 1,783 s) | event 1 (cold) reported separately; medians used for the summary and the stacked bar. Template not changed |

Output02/03 runtimes (option a): NuGet `python.3.12.10.nupkg` sha256 `0eb85c2d…3b8`; installed in
12 min (second attempt; the first failed in seconds on my extraction filter). Worker venv: same
NuGet Python 3.12.10 (the pins say 3.12.16), installed in 8 min 36 s (12:18:44Z–12:27:20Z);
then `sentence-transformers==3.4.1` and `pillow==11.1.0` (`--no-deps`, PyPI, ~12:34Z). Freeze
before them `361236a7…3c`, after `bdfc3202…5f` (diff: exactly those two lines).

| Venv | Pins file (sha256) | Pins matched | Extra (unpinned) | Freeze sha256 |
|---|---|---|---|---|
| `C:\bb_t5_runtimes\output02_py312` | `output02/python/pip_freeze.txt` (`c38123ff…`) | 50 / 50 | colorama, greenlet (Windows deps) | `1ac2e8c9…` |
| `C:\bb_t5_runtimes\output03_py312` | `output03/bundle/requirements.lock.txt` (`ba474e0e…`) | 8 / 8 | 7 transitive deps (lock pins direct packages only) | `99ee190b…` |
| `C:\bb_t5_runtimes\worker_py312` | `backend/requirements-worker.txt` (`96fdb17c…a6`); Windows copy `worker_requirements_win.txt` (`032df3ef…33`) without `uvloop` (no Windows build) and `azure-identity` / `azure-storage-blob` (model download only, never run) | 116 / 116 (torch 2.6.0 CPU from PyPI, `--no-deps`, `pip check` clean) | colorama, pyreadline3 (Windows deps), freezegun 1.5.5 (harness frozen date), **sentence-transformers 3.4.1, pillow 11.1.0** (missing from the pins, problem 8) | `bdfc3202d59df7eb9d766d16fa80c12beea144cc113f6a1e41d48205c3ed665f` |

## 9. How to run

```bash
cd backend
export DATABASE_URL=<bb_t5_throwaway URL>      # never printed; guard.py checks it
.venv/Scripts/python ../hpc/t5/flows/run_flow.py --flow campaign --n 5 --repeats 1 --cold
# --flow creator | brand: the ML steps start C:\bb_t5_runtimes\worker_py312 by themselves
cd .. && hpc/t5/.venv/Scripts/python hpc/t5/flows/flows_report.py <run_id> [<run_id> ...] --csv
```
