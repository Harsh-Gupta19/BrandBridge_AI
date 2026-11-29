# Step-trace report · baseline-mock

65 requests in 4 paths.

## Where the time goes (mean per request)

| Path | TTFT | Decode | LLM, not streamed | Failed / retried calls | Set-up | Retrieval | Database | Other | Total |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `rag.answer (mock LLM, fixed retrieval)` | 317.0 ms (9%) | 3.18 s (91%) | 0.0 ms (0%) | 0.0 ms (0%) | 0.0 ms (0%) | 0.0 ms (0%) | 0.0 ms (0%) | 3.0 ms (0%) | 3.50 s |
| `chain.explain_match_v1 (mock LLM)` | 307.8 ms (17%) | 1.55 s (83%) | 0.0 ms (0%) | 0.0 ms (0%) | 0.9 ms (0%) | 0.0 ms (0%) | 0.0 ms (0%) | 0.6 ms (0%) | 1.86 s |
| `chain.explain_match_v1 (20% primary timeouts)` | 308.0 ms (14%) | 1.56 s (69%) | 0.0 ms (0%) | 401.5 ms (18%) | 0.9 ms (0%) | 0.0 ms (0%) | 0.0 ms (0%) | 0.6 ms (0%) | 2.28 s |
| `graph.start (5 candidates, mock LLM)` | 1.53 s (16%) | 7.78 s (83%) | 0.0 ms (0%) | 0.0 ms (0%) | 14.3 ms (0%) | 0.0 ms (0%) | 0.0 ms (0%) | 8.9 ms (0%) | 9.33 s |

Categories: **TTFT** = network + queue + prefill, until the first chunk; **Decode** = writing the answer, token by token; **LLM, not streamed** = a successful call we could not split (function_calling); **Failed / retried calls** = timeouts, 429s, rejected schemas, invalid replies; **Set-up** = chat-client / encoder / graph set-up; **Retrieval** = E5 encoding, search, fusion, chunk loading (our code); **Database** = waiting for SQL statements and commits; **Other** = everything else (validation, logging code, framework).

## `rag.answer (mock LLM, fixed retrieval)`

- requests: 20 · total p50 **3.48 s** · p95 **3.68 s** · max 3.70 s
- charts: `waterfall_baseline-mock_rag-answer-mock-llm-fixed-retrieval_p50.svg`, `waterfall_baseline-mock_rag-answer-mock-llm-fixed-retrieval_p95.svg`

| Step | Count | p50 | p95 | Mean | Share of request | CPU ÷ wall |
|---|---:|---:|---:|---:|---:|---:|
| `rag.route` | 20 | 0.2 ms | 0.2 ms | 0.2 ms | 0.0% | 1.00 |
| `rag.retrieve` | 20 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.04 |
| `rag.cache_lookup` | 20 | 0.0 ms | 0.1 ms | 0.0 ms | 0.0% | 1.02 |
| `rag.build_prompt` | 20 | 0.1 ms | 0.3 ms | 0.1 ms | 0.0% | 0.49 |
| `rag.llm_call` | 20 | 3.48 s | 3.67 s | 3.50 s | 99.9% | 0.00 |
| `llm.attempt[1]` | 20 | 3.48 s | 3.67 s | 3.50 s | 99.9% | 0.00 |
| `rag.grounding_check` | 20 | 0.2 ms | 0.4 ms | 0.3 ms | 0.0% | 0.78 |
| `rag.log_write` | 20 | 0.2 ms | 2.2 ms | 1.6 ms | 0.0% | 0.98 |

*Share* = the step's time ÷ all request time of this path (a parent step includes its children). *CPU ÷ wall* near 0 = waiting (network, DB, another thread); near 1 = our own code computing.

## `chain.explain_match_v1 (mock LLM)`

- requests: 20 · total p50 **1.86 s** · p95 **1.87 s** · max 1.89 s
- charts: `waterfall_baseline-mock_chain-explain-match-v1-mock-llm_p50.svg`, `waterfall_baseline-mock_chain-explain-match-v1-mock-llm_p95.svg`

| Step | Count | p50 | p95 | Mean | Share of request | CPU ÷ wall |
|---|---:|---:|---:|---:|---:|---:|
| `chain.render_prompt` | 20 | 0.1 ms | 0.4 ms | 0.2 ms | 0.0% | 0.65 |
| `chain.client_init` | 40 | 0.4 ms | 1.0 ms | 0.5 ms | 0.1% | 0.96 |
| `chain.attempt[1]` | 20 | 1.86 s | 1.87 s | 1.86 s | 99.9% | 0.00 |

*Share* = the step's time ÷ all request time of this path (a parent step includes its children). *CPU ÷ wall* near 0 = waiting (network, DB, another thread); near 1 = our own code computing.

## `chain.explain_match_v1 (20% primary timeouts)`

- requests: 20 · total p50 **1.86 s** · p95 **3.89 s** · max 3.98 s
- charts: `waterfall_baseline-mock_chain-explain-match-v1-20-primary-timeouts_p50.svg`, `waterfall_baseline-mock_chain-explain-match-v1-20-primary-timeouts_p95.svg`

| Step | Count | p50 | p95 | Mean | Share of request | CPU ÷ wall |
|---|---:|---:|---:|---:|---:|---:|
| `chain.render_prompt` | 20 | 0.1 ms | 0.2 ms | 0.1 ms | 0.0% | 0.93 |
| `chain.client_init` | 40 | 0.4 ms | 1.1 ms | 0.5 ms | 0.0% | 0.87 |
| `chain.attempt[1]` | 20 | 1.86 s | 2.01 s | 1.89 s | 83.3% | 0.00 |
| `chain.attempt[2]` | 4 | 1.88 s | 1.96 s | 1.90 s | 16.7% | 0.00 |

*Share* = the step's time ÷ all request time of this path (a parent step includes its children). *CPU ÷ wall* near 0 = waiting (network, DB, another thread); near 1 = our own code computing.

## `graph.start (5 candidates, mock LLM)`

- requests: 5 · total p50 **9.33 s** · p95 **9.36 s** · max 9.37 s
- charts: `waterfall_baseline-mock_graph-start-5-candidates-mock-llm_p50.svg`, `waterfall_baseline-mock_graph-start-5-candidates-mock-llm_p95.svg`

| Step | Count | p50 | p95 | Mean | Share of request | CPU ÷ wall |
|---|---:|---:|---:|---:|---:|---:|
| `graph.build` | 5 | 11.1 ms | 11.6 ms | 10.9 ms | 0.1% | 1.00 |
| `graph.parse_campaign` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.30 |
| `graph.validate_requirements` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.60 |
| `graph.search_creators` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.06 |
| `graph.load_cached_metrics` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.05 |
| `graph.calculate_ml_match` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.07 |
| `graph.calculate_semantic_similarity` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 0.92 |
| `graph.combine_reciprocal` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.05 |
| `graph.generate_explanation` | 5 | 9.31 s | 9.34 s | 9.31 s | 99.8% | 0.00 |
| `graph.generate_explanation.item[*]` | 25 | 1.86 s | 1.87 s | 1.86 s | 99.8% | 0.00 |
| `chain.render_prompt` | 25 | 0.1 ms | 0.1 ms | 0.1 ms | 0.0% | 1.01 |
| `chain.client_init` | 50 | 0.3 ms | 0.6 ms | 0.3 ms | 0.0% | 1.00 |
| `chain.attempt[1]` | 25 | 1.86 s | 1.87 s | 1.86 s | 99.8% | 0.00 |
| `graph.retrieve_brand_guidelines` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.33 |
| `graph.human_approval` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.08 |

*Share* = the step's time ÷ all request time of this path (a parent step includes its children). *CPU ÷ wall* near 0 = waiting (network, DB, another thread); near 1 = our own code computing.

