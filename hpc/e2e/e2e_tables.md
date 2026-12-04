| Pipeline | Measure | Off (s) | On p50 (s) | On runs (s) | CV on | Speed-up | Step off / on p50 (s) | Core-s off / on | Mean system CPU off / on (%) | Peak RSS off / on (MB) |
|---|---|---:|---:|---|---:|---:|---:|---:|---:|---:|
| generate-all dry, 46 campaigns | discovery.generate_all span | 389.56 | **52.56** | 49.36, 52.56, 53.49 | 4.2 % | **7.41×** | 397.6 / 57.4 | 546 / 149 | 34.3 / 64.7 | – / 1,100 |
| generate-all --apply, 46 campaigns | discovery.generate_all span | 389.95 | **61.59** | 60.00, 62.10, 61.59 | 1.8 % | **6.33×** | 403.9 / 70.1 | 543 / 175 | 33.6 / 62.5 | – / 1,553 |
| search rebuild, 1,924 documents | search.rebuild span | 1,209.66 | **1,021.01** | 1,008.17, 1,021.01, 1,028.32 | 1.0 % | **1.18×** | 1,265.7 / 1,045.7 | 3,774 / 3,195 | 74.5 / 76.4 | 1,083 / 1,187 |
| ingestion, 200 PDFs | ingest work (spans) | 226.81 | **149.35** | 149.53, 148.89, 149.35 | 0.2 % | **1.52×** | 250.9 / 171.4 | 710 / 440 | 70.8 / 64.2 | 1,124 / 1,193 |
| flow A, new campaign (fully matchable p50) | flow spans | 6.35 | **5.56** | 5.59, 5.56, 5.51 | 0.7 % | **1.14×** | 86.0 / 78.2 | 116 / 108 | 33.8 / 34.5 | – / – |
| flow B, new creator (fully matchable p50) | flow spans, like-for-like | 65.87 | **9.64** | 9.55, 9.67, 9.64 | 0.7 % | **6.83×** | 416.5 / 93.3 | 494 / 141 | 29.6 / 37.8 | 1,488 / 1,817 |
| flow C, new brand (fully matchable p50) | flow spans, like-for-like | 37.51 | **3.27** | 3.34, 3.27, 3.26 | 1.2 % | **11.46×** | 237.3 / 57.1 | 286 / 82 | 30.1 / 35.9 | 1,122 / 1,410 |

| generate-all | per-campaign p50 / p95 / p99 off (s) | p50 / p95 / p99 on, p50 of 3 (s) | campaigns over 10 s, off | over 10 s, on (3 runs) |
|---|---:|---:|---:|---:|
| dry | 8.23 / 10.31 / 11.06 | 1.89 / 2.81 / 3.05 | 5/46 | 0/138 |
| apply | 8.14 / 10.17 / 10.43 | 1.96 / 2.82 / 3.10 | 3/46 | 0/138 |

Flow A, every step present in both runs (like-for-like rows), p50 per event:

| Step | What | Kind | Off p50 (s) | On p50 of 3 runs (s) |
|---|---|---|---:|---:|
| A1 | POST /campaigns: create + rules brief parse | in_request | 0.12 | 0.12 |
| A2 | PUT /campaigns/{id}: save describe step | in_request | 0.09 | 0.09 |
| A3 | PUT confirm: check + generate in request (10 s deadline) | in_request | 6.02 | 5.37 |
| A5 | GET recommendations + exclusions (first view) | in_request | 5.17 | 4.88 |
| A6.production | POST explain (production mode) | in_request | 0.61 | 0.48 |
| A6.llm | POST explain (llm mode) | in_request | 0.60 | 0.48 |

Flow B, every step present in both runs (like-for-like rows), p50 per event:

| Step | What | Kind | Off p50 (s) | On p50 of 3 runs (s) |
|---|---|---|---:|---:|
| B1 | POST /auth/register (creator) | in_request | 0.28 | 0.29 |
| B2a | POST youtube connection (OAuth start) | in_request | 0.04 | 0.04 |
| B2a' | POST oauth/complete (+ BackgroundTask read: recorded posts) | in_request | 0.20 | 0.20 |
| B2c | POST /creators: import account + posts | in_request | 0.29 | 0.28 |
| B2d | PUT /creators: basics, content, rates + publish | in_request | 0.35 | 0.33 |
| B3 | POST content-analysis/run (open request) | in_request | 0.04 | 0.04 |
| B5 | POST opportunities/refresh (before analysis) | in_request | 1.27 | 1.53 |
| B4 | worker tick (cron */5): models, Output01/02/03, summary | batch | 35.11 | 5.36 |
| B6 | search vector for this creator (operator; scoped rebuild) | operator | 18.15 | 0.00 |
| B7 | build-clusters for this creator (operator) | operator | 19.59 | 0.00 |
| B5b | POST opportunities/refresh (fully matchable) | in_request | 1.26 | 1.53 |

Flow C, every step present in both runs (like-for-like rows), p50 per event:

| Step | What | Kind | Off p50 (s) | On p50 of 3 runs (s) |
|---|---|---|---:|---:|
| C1 | POST /auth/register (brand) | in_request | 0.30 | 0.37 |
| C2 | POST/PUT /brands: company, products + publish (+ BackgroundTask search refresh) | in_request | 0.20 | 0.19 |
| C3a | POST guideline PDF (+ BackgroundTask ingest) | in_request | 0.14 | 0.14 |
| C3b | embed pending guideline chunks (operator; no caller in the app) | operator | 21.76 | 0.15 |
| C4 | search vector via the script path (operator; whole corpus) | operator | 22.37 | 2.46 |
