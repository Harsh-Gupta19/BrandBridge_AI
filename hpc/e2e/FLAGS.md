# Performance flags in the merged code (releaseHPC `9319ddad`)

Read from `backend/app/core/config.py` and the `os.environ` reads in `backend/app` and
`backend/scripts`. A setting named `t5_workers` is the environment variable `T5_WORKERS`.

**Rule for this run:** "all off" = every default. "All on" = each owner's kept or recommended
value.

## Topic 5 (batch pipelines; `hpc/t5/reports/FINAL.md`)

| Variable | Default | All on |
|---|---|---|
| `T5_BRIEF_ONCE`, `T5_FACTS_ONCE`, `T5_KEYWORD_ONCE`, `T5_EVIDENCE_LAZY`, `T5_INPUTS_ONCE`, `T5_RULES_VEC` | false | 1 |
| `T5_WORKERS` | 1 | 3 |
| `T5_WORKER_FETCH` | prefetch | default |
| `T5_ORDER_HINT` | empty | `hpc/t5/m2/lpt_after_m1c.json` |
| `T5_SEARCH_BATCH`, `T5_SEARCH_BULKWRITE` | false | 1 |
| `T5_SEARCH_BATCH_SIZE`, `T5_SEARCH_GROUP`, `T5_SEARCH_WRITE_MODE` | 16, 200, insert | default |
| `T5_INGEST_LINEAR_CHUNK`, `T5_INGEST_BATCH`, `T5_INGEST_BULKWRITE` | false | 1 |
| `T5_INGEST_BATCH_SIZE`, `T5_INGEST_GROUP`, `T5_INGEST_WRITE_MODE` | 16, 50, copy | default |
| `T5_WORKER_WARM` | false | 1 |
| `T5_WORKER_INIT` | unset | unset (a test hook, read from the environment only) |

## Topic 2 (LLM and RAG; `hpc/t2/LEARNING_REPORT.md` Part 3)

| Variable | Default | All on |
|---|---|---|
| `AI_CLIENT_CACHE` (O1) | false | 1 |
| `AI_PARALLEL_EXPLAIN_WORKERS` (O2) | 0 | 5 |
| `AI_STRUCTURED_MODE` (O4) | auto | json_schema |
| `AI_MAX_TOKENS_BY_PROMPT` (O5) | empty | `knowledge_answer_v1=224,explain_match_v1=160,campaign_parser_v1=512` |
| `AI_REPAIR_INVALID_JSON` (O7) | false | 1 |
| `RAG_FUSED_SQL`, `RAG_RETRIEVAL_CACHE` (O6) | false | 1 |
| `RAG_RETRIEVAL_CACHE_TTL_SECONDS` | 600 | default |
| `AI_CHAIN_TOTAL_BUDGET_SECONDS` (O3) | 12 | **12 in both runs** (see below) |
| `HPC_STEP_PROFILING` | false | off in both (instrumentation) |

## Topic 8 (API serving; `hpc/t8/README.md`)

| Variable | Default | All on |
|---|---|---|
| `PERF_SEARCH_CORPUS_CACHE` (E1) | false | 1 |
| `PERF_SEARCH_CORPUS_TTL_S` | 60 | default |
| `PERF_SHARED_ENCODER` (E2) | false | 1 |
| `PERF_QUERY_CACHE_SIZE` | 512 | default |
| `PERF_OPPORTUNITIES_BATCH` (E5) | false | 1 |
| `PERF_RELEASE_AUTH_CONNECTION` (E4c) | false | 1 |
| `PERF_EXCL_ONCE` (E8) | false | 1 |
| `PERF_THREADPOOL_LIMIT` (E4) | unset | **unset** (not kept: it can deadlock) |
| `PERF_INSTRUMENTATION`, `PERF_DB_DELAY_MS` | false, 0 | off in both (instrumentation) |

## Topic 7 (containerised training)

No application code and no flag. It adds `hpc/t7/` (Dockerfile, pipeline, reports), which wraps
the existing training script. It is not part of any pipeline measured here.

## Always on: the same in both runs

These came with the merged code and have no off switch in this comparison, so they cannot show up
in an off-vs-on difference.

| Change | From | Note |
|---|---|---|
| Index on `creator_content_items.social_account_id` (migration 0022) | main, via Topics 2/8 | applied to both throwaway copies |
| Matching run caches: `MATCHING_PAIR_CACHE_SECONDS` = 3600, `MATCHING_SUGGESTIONS_CACHE_SECONDS` = 21600 (A3) | main | on by default; 0 turns them off |
| LLM provider order `AI_PROVIDER_ORDER` = groq_first, per-attempt timeout and cooldown | main | with the fake LLM every slot points at the same local server |
| One deadline per chain run, `AI_CHAIN_TOTAL_BUDGET_SECONDS` = 12 (O3) | Topic 2 | Topic 2 measured 5 s in an outage test; the default is kept here |
| DB pool settings `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_PREPARED_STATEMENTS` | main | defaults equal the old behaviour |
| Content clusters rebuilt after every completed worker run | main | |
| `MATCHING_KEEP_ENDED_DAYS` = 0 | main | removes nothing |
| `RAG_SAMPLE_GUIDELINES_ENABLED` = false, `CONTENT_SHADOW_ENABLED` = false | main | features, not performance; left off |
