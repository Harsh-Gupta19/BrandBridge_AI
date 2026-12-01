# Step-trace report · p9-O2-before

5 requests in 1 paths.

## Where the time goes (mean per request)

| Path | TTFT | Decode | LLM, not streamed | Failed / retried calls | Set-up | Retrieval | Database | Other | Total |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `graph.start (5 candidates, mock LLM)` | 1.54 s (16%) | 7.78 s (83%) | 0.0 ms (0%) | 0.0 ms (0%) | 16.7 ms (0%) | 0.0 ms (0%) | 0.0 ms (0%) | 9.8 ms (0%) | 9.35 s |

Categories: **TTFT** = network + queue + prefill, until the first chunk; **Decode** = writing the answer, token by token; **LLM, not streamed** = a successful call we could not split (function_calling); **Failed / retried calls** = timeouts, 429s, rejected schemas, invalid replies; **Set-up** = chat-client / encoder / graph set-up; **Retrieval** = E5 encoding, search, fusion, chunk loading (our code); **Database** = waiting for SQL statements and commits; **Other** = everything else (validation, logging code, framework).

## `graph.start (5 candidates, mock LLM)`

- requests: 5 · total p50 **9.34 s** · p95 **9.37 s** · max 9.37 s
- charts: `waterfall_p9-o2-before_graph-start-5-candidates-mock-llm_p50.svg`, `waterfall_p9-o2-before_graph-start-5-candidates-mock-llm_p95.svg`

| Step | Count | p50 | p95 | Mean | Share of request | CPU ÷ wall |
|---|---:|---:|---:|---:|---:|---:|
| `graph.build` | 5 | 13.1 ms | 13.8 ms | 12.7 ms | 0.1% | 0.98 |
| `graph.parse_campaign` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.27 |
| `graph.validate_requirements` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.60 |
| `graph.search_creators` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.05 |
| `graph.load_cached_metrics` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.06 |
| `graph.calculate_ml_match` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.09 |
| `graph.calculate_semantic_similarity` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.08 |
| `graph.combine_reciprocal` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.00 |
| `graph.generate_explanation` | 5 | 9.32 s | 9.35 s | 9.33 s | 99.8% | 0.00 |
| `graph.generate_explanation.item[*]` | 25 | 1.86 s | 1.88 s | 1.87 s | 99.8% | 0.00 |
| `chain.render_prompt` | 25 | 0.1 ms | 0.1 ms | 0.1 ms | 0.0% | 1.01 |
| `chain.client_init` | 50 | 0.3 ms | 0.7 ms | 0.4 ms | 0.0% | 1.00 |
| `chain.attempt[1]` | 25 | 1.86 s | 1.88 s | 1.86 s | 99.7% | 0.00 |
| `graph.retrieve_brand_guidelines` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.16 |
| `graph.human_approval` | 5 | 0.0 ms | 0.0 ms | 0.0 ms | 0.0% | 1.56 |

*Share* = the step's time ÷ all request time of this path (a parent step includes its children). *CPU ÷ wall* near 0 = waiting (network, DB, another thread); near 1 = our own code computing.

