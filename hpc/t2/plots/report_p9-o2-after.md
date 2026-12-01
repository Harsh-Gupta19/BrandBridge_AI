# Step-trace report · p9-O2-after

5 requests in 1 paths.

## Where the time goes (mean per request)

| Path | TTFT | Decode | LLM, not streamed | Failed / retried calls | Set-up | Retrieval | Database | Other | Total |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `graph.start (5 candidates, mock LLM)` | 1.57 s (17%) | 7.83 s (83%) | 0.0 ms (0%) | 0.0 ms (0%) | 10.3 ms (0%) | 0.0 ms (0%) | 0.0 ms (0%) | 6.1 ms (0%) | 9.42 s ⚠ parallel steps |

Categories: **TTFT** = network + queue + prefill, until the first chunk; **Decode** = writing the answer, token by token; **LLM, not streamed** = a successful call we could not split (function_calling); **Failed / retried calls** = timeouts, 429s, rejected schemas, invalid replies; **Set-up** = chat-client / encoder / graph set-up; **Retrieval** = E5 encoding, search, fusion, chunk loading (our code); **Database** = waiting for SQL statements and commits; **Other** = everything else (validation, logging code, framework).

## `graph.start (5 candidates, mock LLM)`

- requests: 5 · total p50 **1.90 s** · p95 **1.91 s** · max 1.91 s
- charts: `waterfall_p9-o2-after_graph-start-5-candidates-mock-llm_p50.svg`, `waterfall_p9-o2-after_graph-start-5-candidates-mock-llm_p95.svg`

| Step | Count | p50 | p95 | Mean | Share of request | CPU ÷ wall |
|---|---:|---:|---:|---:|---:|---:|
| `graph.build` | 5 | 8.7 ms | 9.8 ms | 8.8 ms | 0.5% | 1.00 |
| `graph.parse_campaign` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.25 |
| `graph.validate_requirements` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.00 |
| `graph.search_creators` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.04 |
| `graph.load_cached_metrics` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.02 |
| `graph.calculate_ml_match` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.08 |
| `graph.calculate_semantic_similarity` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.16 |
| `graph.combine_reciprocal` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.07 |
| `graph.generate_explanation` | 5 | 1.89 s | 1.89 s | 1.89 s | 99.3% | 0.00 |
| `graph.generate_explanation.parallel` | 5 | 1.89 s | 1.89 s | 1.89 s | 99.3% | 0.00 |
| `graph.generate_explanation.item[*]` | 25 | 1.88 s | 1.89 s | 1.88 s | 495.0% | 0.00 |
| `chain.render_prompt` | 25 | 0.0 ms | 0.1 ms | 0.0 ms | 0.0% | 1.01 |
| `chain.client_init` | 50 | 0.1 ms | 0.3 ms | 0.2 ms | 0.1% | 1.00 |
| `chain.attempt[1]` | 25 | 1.88 s | 1.89 s | 1.88 s | 494.9% | 0.00 |
| `graph.retrieve_brand_guidelines` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.38 |
| `graph.human_approval` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.43 |

*Share* = the step's time ÷ all request time of this path (a parent step includes its children). *CPU ÷ wall* near 0 = waiting (network, DB, another thread); near 1 = our own code computing.

