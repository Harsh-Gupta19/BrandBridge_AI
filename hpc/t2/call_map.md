# Topic 2 · P0 — Map of every LLM call path

- **Date:** 2026-11-27. **Branch:** `feature/hpc-topic2-profiling` (from `main` @ `399aefb`).
- **Method:** read-only code reading. Nothing was run, no env value was read or printed.
- **Note vs the PDF:** the LangGraph flow (PR #59) is now **on `main`**, so P4 does not need a
  separate `feature/langgraph-e05` worktree; it is in this branch.

Paths below are relative to `backend/`.

---

## Shared building blocks (used by all three paths)

| Block | File : function | What it does | Cost type |
|---|---|---|---|
| Chat-model construction | `app/ai/llm/provider.py:get_chat_model` → `langchain.chat_models.init_chat_model` | builds a LangChain client (Gemini via its OpenAI-compatible endpoint by default) | CPU (imports + client objects), first call can be seconds |
| Fallback model construction | `app/ai/llm/provider.py:get_fallback_chat_model` | same, for `LLM_FALLBACK_*` (Groq) | CPU |
| Structured call + repair | `app/ai/llm/structured.py:extract_with_stats` → `_invoke` → `model.with_structured_output(schema, method=…, include_raw=True).invoke(messages)` | one provider HTTP call per loop turn | network / GPU |
| Method fallback | same function: on a 400/422 with `json_schema` → retry with `function_calling`, remembered per (provider, model, host) in `_working_method` | +1 call the first time per process | network |
| Repair retry | same function: parsed output invalid → append `REPAIR_PROMPT`, call once more | +1 call | network |
| SDK-internal retries | `max_retries` passed to `init_chat_model` (openai SDK retries 429/5xx/timeouts **inside** one `invoke`) | hidden extra calls, invisible to `stats.attempts` | network |
| Error → category | `structured.py:classify_error`, `is_server_error`, `_schema_rejected` | maps SDK errors to `timeout / rate_limited / …` | CPU, tiny |
| Token usage | `structured.py:_record` reads `AIMessage.usage_metadata` (`input_tokens`, `output_tokens`) and `response_metadata` (`finish_reason`, `model_name`) | — | — |
| Streaming | **not used anywhere** (`grep stream` finds nothing in `app/ai`, `app/services`) | so TTFT is not measurable today, only total call time | — |

---

## A · RAG answer — `POST /api/v1/knowledge/ask`

Execution order:

| # | Step (profiler name) | File : function | Notes |
|---|---|---|---|
| 0 | rag.auth | `app/api/v1/endpoints/knowledge.py:ask` + deps `rag_enabled`, `asking_role`, `CurrentUser` | sync `def` route → runs on the AnyIO threadpool |
| 1 | rag.rate_limit | `app/services/knowledge_api.py:KnowledgeApiService.ask` → `limiter().check` | in-process counters |
| 2 | rag.scope | `KnowledgeApiService._scope` (`BrandRepository.get_by_user` / `CreatorRepository.get_by_user`) | **1 DB query** |
| 3 | rag.visible_product | `KnowledgeApiService._visible_product` → `KnowledgeAccessRepository.*` | **0–3 DB queries** |
| 4 | rag.client_get | `knowledge_api.py:interactive_chat_model` (lock + `lru_cache`) | already cached + warmed up at startup (`warm_up`) ✅ |
| 5 | rag.route | `app/services/knowledge_answer.py:KnowledgeAnswerService.answer` → `route_question` (`app/ai/rag/router.py`) | CPU, rules only |
| 6 | rag.narrow | `KnowledgeAnswerService._narrow` | 0–1 DB query |
| 7 | rag.encode_question | `app/services/retrieval.py:Retriever.search` → `Retriever.embed` → `PassageEncoder.query` (`app/ai/embeddings/search_encoder.py`, E5 384-d) | **CPU-bound** |
| 8 | rag.sql_vector | `app/repositories/chunk_search_repo.py:ChunkSearchRepository.vector_candidates` | **3 DB round trips**: `SET LOCAL hnsw.iterative_scan`, `SET LOCAL hnsw.ef_search`, `SELECT … <=>` |
| 9 | rag.sql_keyword | `ChunkSearchRepository.keyword_candidates` (`websearch_to_tsquery` + `ts_rank_cd`) | 1 DB round trip |
| 10 | rag.rrf + rag.load_chunks | `Retriever.fuse` → `app/ai/rag/retrieve.py:rrf_fuse` (k = `RAG_RRF_K`=30) → `ChunkSearchRepository.chunks` | CPU + 1 DB round trip |
| 11 | rag.neighbours | `ChunkSearchRepository.neighbours` → `expand_neighbours` | 1 DB round trip |
| 12 | rag.cache_lookup | `KnowledgeAnswerService._generate` → `cache_key` (sha256 over question + scope + every chunk text) → `TTLCache.get` | in-process, **after** retrieval (key includes chunk texts) |
| 13 | rag.llm_gate | `LLMGate.acquire` (`app/services/knowledge_limits.py`) | busy / daily cap → extractive answer |
| 14 | rag.build_prompt | `_generate_call` → `app/ai/prompts/knowledge_answer_v1.py:build_messages` | ~1,030 input tokens (PDF) |
| 15 | rag.llm_call | `_call_model` → `_llm_pool` (ThreadPoolExecutor, **4 workers**) → `extract_with_stats(AnswerOutput, …)` | hard deadline `RAG_LLM_TIMEOUT_SECONDS` (5 s); one extra try on a server error if ≥ `SERVER_ERROR_RETRY_MIN_SECONDS` left |
| 16 | rag.grounding_check | `app/ai/rag/grounding.py:check` | CPU |
| 17 | rag.extractive (fallback) | `_extractive` → `extractive_answer` + `ChunkSearchRepository.brand_names` | only on failure; +1 DB query |
| 18 | rag.cache_store | `TTLCache.set` | — |
| 19 | rag.log_write | `KnowledgeAnswerService._finish` → `_log` → `AILogRepository.add` + **`commit`** | 1 INSERT + COMMIT |
| 20 | rag.public | `KnowledgeApiService._public` → `ChunkSearchRepository.chunks` again | **1 more DB round trip** (re-reads chunks already loaded in step 10) |

**Already measured today:** `KnowledgeAnswer.stages_ms` (embed, vector, keyword, fuse, cache, llm,
grounding, log) and `latency_ms` (`retrieve`, `llm`, `total`), stored in `ai_execution_logs.details.timings_ms`.
Missing: CPU time, DB round-trip count, TTFT/decode split, tokens per step.

**DB round trips on a normal answer:** scope 1 + product 0–3 + vector 3 + keyword 1 + chunks 1 +
neighbours 1 + log/commit 2 + public chunks 1 ≈ **10–13**.

```mermaid
sequenceDiagram
    participant U as Browser
    participant R as knowledge.ask (route)
    participant S as KnowledgeApiService
    participant A as KnowledgeAnswerService
    participant E as E5 encoder
    participant DB as Postgres
    participant P as rag-llm pool (4)
    participant L as LLM provider
    U->>R: POST /knowledge/ask
    R->>S: ask(user, role, body)
    S->>S: limiter.check
    S->>DB: scope + visible product (1–4 queries)
    S->>A: answer(question, scope)
    A->>A: route_question (rules)
    A->>E: query(question) [CPU]
    A->>DB: SET LOCAL ×2 + vector SELECT
    A->>DB: keyword SELECT
    A->>A: rrf_fuse
    A->>DB: chunks + neighbours
    A->>A: cache_key + TTLCache.get
    alt cache hit
        A-->>S: cached answer
    else miss
        A->>A: LLMGate.acquire, build_messages
        A->>P: submit extract_with_stats
        P->>L: with_structured_output(json_schema).invoke
        L-->>P: JSON (no streaming)
        opt 400/422
            P->>L: retry with function_calling
        end
        opt invalid JSON
            P->>L: repair retry
        end
        P-->>A: outcome (deadline 5 s)
        A->>A: grounding.check, TTLCache.set
    end
    A->>DB: INSERT ai_execution_logs + COMMIT
    S->>DB: chunks again (snippets)
    S-->>U: KnowledgeAnswerOut
```

---

## B · LangChain chains via `run_chain`

The four chains are thin wrappers that build messages and call `run_chain`:

| Chain | Wrapper | Called from (service) | Route |
|---|---|---|---|
| explain_match_v1 | `app/ai/chains/explain_match.py:explain_match` | `app/services/match_explanation.py:MatchExplanationService.explain` | `app/api/v1/endpoints/ai.py:explain_match`; also LangGraph |
| proposal_draft_v1 | `app/ai/chains/proposal_draft.py:draft_proposal` | `app/services/proposal_draft.py` | `endpoints/ai.py:draft_proposal`; LangGraph after approval |
| agreement_draft_v1 | `app/ai/chains/agreement_draft.py:draft_agreement` | `app/services/collaboration.py:draft_agreement` | `endpoints/collaborations.py:draft_agreement` |
| campaign_parser_v1 | `app/ai/chains/campaign_parser.py:parse_campaign_brief` | `app/services/brief_parse.py` | brief parse endpoint |

Execution order (explain_match as the example):

| # | Step | File : function | Notes |
|---|---|---|---|
| 1 | chain.build_facts | `MatchExplanationService.explain` → `DiscoveryService.match_detail` | DB queries (pair, scores, evidence) |
| 2 | chain.cache_lookup | `cache_key(detail)` → `TTLCache` (`AI_EXPLANATION_CACHE_SECONDS`) | in-process |
| 3 | chain.facts_payload | `match_evidence(detail)` | CPU |
| 4 | chain.render_prompt | `app/ai/prompts/explain_match_v1.py:build_messages` | CPU |
| 5 | chain.client_init (fallback) | `app/ai/chains/base.py:run_chain` → `chain_fallback_model()` → `get_fallback_chat_model` | ⚠️ **built on every call, before the first attempt, even if never used** |
| 6 | chain.client_init (primary) | `run_chain` → `chain_model()` → `get_chat_model(chain_settings())` → `init_chat_model` | ⚠️ **rebuilt on every call** (no cache, unlike RAG) |
| 7 | chain.attempt[n] | `base.py:_once` → `extract_with_stats` (json_schema → function_calling → repair) | timeout `AI_CHAIN_TIMEOUT_SECONDS` 8 s **per HTTP call**, SDK `max_retries` = `AI_CHAIN_MAX_RETRIES` 2 |
| 8 | chain.provider_fallback | `run_chain`: if first fails (not `blocked`) → `_once` with the fallback model | same timeout again |
| 9 | chain.parse_validate | Pydantic inside `with_structured_output`; then `grounding_numbers.ungrounded_numbers` | CPU |
| 10 | chain.fallback_template | `template_explanation(facts)` when model off / failed / ungrounded | CPU |
| 11 | chain.log_write | `MatchExplanationService._log` → `ai_chain_support` → INSERT `ai_execution_logs` + **commit** | DB |

**Worst case wall time of one chain call** (no total budget): primary 2 methods × (1 + 2 SDK
retries) × 8 s + repair, then the same on the fallback → in theory **> 90 s**. This is why the
PDF asks for one total budget (O3).

```mermaid
sequenceDiagram
    participant API as endpoint (ai.py)
    participant SV as MatchExplanationService
    participant DB as Postgres
    participant RC as run_chain
    participant X as extract_with_stats
    participant G as Gemini (primary)
    participant Q as Groq (fallback)
    API->>SV: explain(campaign, creator, actor)
    SV->>DB: match_detail (pair + evidence)
    SV->>SV: TTLCache.get
    SV->>SV: match_evidence + build_messages
    SV->>RC: explain_match(facts)
    RC->>RC: init_chat_model(fallback)  [every call]
    RC->>RC: init_chat_model(primary)   [every call]
    RC->>X: _once(primary)
    X->>G: json_schema invoke (SDK retries ≤2)
    opt 400/422
        X->>G: function_calling invoke
    end
    opt invalid
        X->>G: repair invoke
    end
    alt primary failed (not blocked)
        RC->>X: _once(fallback)
        X->>Q: invoke (+ same retries)
    end
    RC-->>SV: ChainRun
    SV->>SV: ungrounded_numbers → model text or template
    SV->>DB: INSERT ai_execution_logs + COMMIT
```

---

## C · LangGraph campaign-match workflow (`app/ai/agents/graph.py`)

Entry: `app/services/campaign_match_workflow.py:CampaignMatchWorkflow.start` →
`match_graph.start(_Deps, state, on_step)` → `build_graph` (**compiled on every request**) →
`graph.invoke`. Resume: `approve` / `reject` → `match_graph.resume`.

| # | Node (`graph.<node>`) | `app/ai/agents/nodes.py` | What it costs |
|---|---|---|---|
| 1 | parse_campaign | `deps.campaign_brief` | 2 DB queries |
| 2 | validate_requirements | — | CPU; may END (`needs_confirmation`) |
| 3 | search_creators | `deps.ranking` → `DiscoveryService.recommendations` (may `generate_for_campaign` first) | DB, can be heavy the first time |
| 4 | load_cached_metrics | `deps.match_detail` × N | DB × N (memoised in `_Deps._details`) |
| 5 | calculate_ml_match | `deps.match_detail` × N | memo hits |
| 6 | calculate_semantic_similarity | `deps.match_detail` × N | memo hits |
| 7 | combine_reciprocal | `deps.match_detail` × N | memo hits |
| 8 | **generate_explanation** | `deps.explain` × N → `MatchExplanationService.explain` (path B) | ⚠️ **N = 5 LLM chains one after another**; each one reloads `match_detail` (not the memo), rebuilds 2 clients, and **commits** |
| 9 | retrieve_brand_guidelines | `deps.guideline_chunk_ids` → `Retriever.search` (path A steps 7–11, no LLM) | E5 + DB |
| 10 | human_approval | — | CPU; graph **interrupts before** node 11 |
| 11 | generate_proposal_draft (on approve) | `deps.draft_proposal` × picked → proposal_draft_v1 chain | LLM × picked, serial |

`on_step` (`CampaignMatchWorkflow._on_step`) adds one `ai_execution_logs` row per node with
`latency_ms=0`, so per-node time is **not** recorded today.

```mermaid
sequenceDiagram
    participant API as workflow endpoint
    participant W as CampaignMatchWorkflow
    participant G as LangGraph (compiled per request)
    participant D as _Deps
    participant DB as Postgres
    participant EX as MatchExplanationService (path B)
    API->>W: start(campaign)
    W->>G: build_graph + invoke
    G->>D: parse_campaign / validate
    D->>DB: campaign + requirements
    G->>D: search_creators → ranking
    D->>DB: recommendations (top 5)
    G->>D: load_cached_metrics … combine_reciprocal
    D->>DB: match_detail ×5 (memoised)
    loop 5 candidates, one after another
        G->>D: explain(creator i)
        D->>EX: explain → run_chain → LLM
        EX->>DB: match_detail again + log + COMMIT
    end
    G->>D: retrieve_brand_guidelines (E5 + SQL)
    G->>G: human_approval → interrupt
    G-->>W: state (waiting_for_approval)
    W->>DB: on_step rows + COMMIT
```

---

## Settings that control time, retries and tokens (names only, defaults from `app/core/config.py`)

| Setting | Default | Used by |
|---|---|---|
| `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_REASONING_EFFORT` | openai_compatible, Gemini endpoint, `gemini-3.5-flash-lite`, low | all |
| `LLM_TEMPERATURE` | 0 | all |
| `LLM_TIMEOUT_SECONDS` / `LLM_MAX_RETRIES` / `LLM_MAX_TOKENS` | 8 / 1 / 400 | base values |
| `RAG_LLM_TIMEOUT_SECONDS` / `RAG_LLM_MAX_RETRIES` | 5 / 0 | RAG client + total deadline |
| `RAG_LLM_CONCURRENCY` / `RAG_DAILY_LLM_LIMIT` | 4 / 400 | `LLMGate` |
| `RAG_TOP_K` / `RAG_CANDIDATES` / `RAG_RRF_K` | 5 / 20 / 30 | retrieval |
| `RAG_CACHE_TTL_SECONDS` | 86400 | answer cache |
| `EMBED_THREADS` | auto | E5 encoder |
| `AI_CHAINS_ENABLED` | false | chains on/off |
| `AI_CHAIN_TIMEOUT_SECONDS` / `AI_CHAIN_MAX_RETRIES` / `AI_CHAIN_MAX_TOKENS` | 8 / 2 / 1200 | chains (per HTTP call, no total budget) |
| `AI_EXPLANATION_CACHE_SECONDS` | — | explain cache |
| `AI_WORKFLOW_TOP_N` | 5 | LangGraph fan-out size |
| `LLM_FALLBACK_PROVIDER/_BASE_URL/_MODEL` | unset | chains only (not RAG) |
| `AI_COST_PER_1K_INPUT_TOKENS` / `…_OUTPUT_TOKENS` | 0 | cost estimate in logs |

Hard-coded: `_llm_pool` = 4 workers (`knowledge_answer.py`), `hnsw.ef_search = max(40, 2n)`.

---

## First findings from reading (to be confirmed by measurement)

1. **Chains rebuild both chat clients on every call**, and the fallback client is built even when it
   is never used. RAG already caches its client. → O1 (`AI_CLIENT_CACHE`).
2. **LangGraph explains 5 candidates serially.** → O2 (`AI_PARALLEL_EXPLAIN_WORKERS`).
3. **No total time budget for chains**: per-call timeout × SDK retries × methods × providers. → O3.
4. **Method fallback costs a full round trip** the first time per process (and after a restart). → O4.
5. **No streaming anywhere**, so TTFT vs decode can't be told apart yet. → P2/P3 add it under the profiler.
6. **RAG reads chunks twice** (`Retriever.fuse` and `_public`) and sends 2 `SET LOCAL` before the vector query. → O6.
7. **The explain service reloads `match_detail`** that `_Deps` already memoised, and commits once per candidate inside the LangGraph run.
8. **`build_graph` compiles the graph on every request** (small CPU cost; measure before touching).
9. LangGraph `on_step` logs `latency_ms=0`, so node timings are missing today.
