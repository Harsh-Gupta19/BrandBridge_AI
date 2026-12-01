# baseline vs after_m1c

Hardware: Intel i5-6300U, 2 physical cores / 4 logical threads, Windows 10; core-seconds use the 4 logical threads. Idle profile on both sides (CPU gate <= 20.0% / 20.0%). After-run env: T5_BRIEF_ONCE=1 T5_FACTS_ONCE=1 T5_KEYWORD_ONCE=1 T5_EVIDENCE_LAZY=1 T5_INPUTS_ONCE=1 T5_RULES_VEC=1.

## generate-all (dry run, 46 campaigns)

| Measure | Base | After | Speed-up |
|---|---|---|---|
| run wall p50 (s) | 368.46 | 71.18 | 5.18× |
| run wall p95 (s) | 370.06 | 73.20 | 5.06× |
| run wall p99 (s) | 370.20 | 73.38 | 5.05× |
| per-campaign p50 (s) | 7.79 | 1.29 | 6.05× |
| per-campaign p95 (s) | 9.65 | 2.12 | 4.55× |
| per-campaign p99 (s) | 10.22 | 4.93 | 2.07× |
| campaigns over 10 s | 6 / 138 (4.3%) | 0 / 138 (0.0%) | |
| throughput campaigns/s | 0.1248 | 0.6462 | 5.18× |
| throughput pairs/s | 172.5 | 893.1 | 5.18× |
| CV of run wall across repeats | 0.0045 | 0.0252 | |

| Stage | Base p50 (s) | After p50 (s) | Speed-up | SQL n base → after | SQL ms base → after |
|---|---|---|---|---|---|
| match.load_facts | 157.29 | 5.99 | 26.25× | 552 → 237 | 32,898 → 1,621 |
| match.rules | 84.43 | 17.85 | 4.73× | 0 → 0 | 0 → 0 |
| match.features | 29.02 | 19.45 | 1.49× | 138 → 48 | 4,309 → 364 |
| match.score | 84.68 | 6.41 | 13.21× | 0 → 0 | 0 → 0 |
| match.write | 5.41 | 9.26 | 0.58× | 44 → 44 | 721 → 750 |
| match.write_creator_tops | 4.66 | 4.26 | 1.10× | 3 → 3 | 692 → 719 |
| other (generate_all self + glue) | 3.12 | 8.01 | 0.39× | 0 → 0 | 0 → 0 |
| total (discovery.generate_all) | 368.46 | 71.18 | 5.18× | 737 → 332 | 38,619 → 3,455 |

![stages](../figures/compare_after_m1c_stages.png)

![per campaign](../figures/compare_after_m1c_per_campaign.png)

## generate-all with writes

| Measure | Base | After | Speed-up |
|---|---|---|---|
| wall (s) | 380.70 | 82.10 | 4.64× |
| rows written | 8,331 | 8,331 | |
| MB written / WAL MB | 37.14 / 41.69 | 37.14 / 37.87 | |

## Flows (3 runs × 5 events each)

| Flow | Measure | Base | After | Speed-up |
|---|---|---|---|---|
| campaign | user waits p50 (s) | 18.13 | 16.11 | 1.13× |
| campaign | user waits p95 (s) | 23.48 | 21.63 | 1.09× |
| campaign | background p50 (s) | 0.07 | 0.07 | 0.98× |
| campaign | background p95 (s) | 0.07 | 0.07 | 0.99× |
| campaign | fully matchable p50 (s) | 6.17 | 5.37 | 1.15× |
| campaign | fully matchable p95 (s) | 7.98 | 5.90 | 1.35× |
| campaign | LLM calls / event | 3.0 | 3.0 | |
| campaign | SQL statements / event | 319 | 319 | |

## Computational cost (base → after)

| Unit | wall_s | process_cpu_s | core_s | core_h | sql_statements | sql_ms | rows | mb | wal_mb | llm_calls | encoder_texts | peak_rss_mb |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| generate_dry_run_46 | 368.54 → 71.49 | 335.80 → 68.61 | 480.10 → 81.43 | 0.13 → 0.02 | 739.00 → 334.00 | 38,718.39 → 3,491.86 | 0.00 → 0.00 | 0.00 → 0.00 | n/r → n/r | 0.00 → 0.00 | 0.00 → 0.00 | 564.70 → 441.60 |
| generate_dry_per_campaign | 8.01 → 1.55 | 7.30 → 1.49 | 10.44 → 1.77 | 0.00 → 0.00 | 16.07 → 7.26 | 841.70 → 75.91 | 0.00 → 0.00 | 0.00 → 0.00 | n/r → n/r | 0.00 → 0.00 | 0.00 → 0.00 | 564.70 → 441.60 |
| generate_apply_run_46 | 380.70 → 82.10 | 343.17 → 74.92 | 499.47 → 101.81 | 0.14 → 0.03 | 1,204.00 → 799.00 | 44,640.07 → 9,926.77 | 8,331.00 → 8,331.00 | 37.14 → 37.14 | 41.69 → 37.87 | 0.00 → 0.00 | 0.00 → 0.00 | 561.70 → 441.60 |
| generate_apply_per_campaign | 8.28 → 1.78 | 7.46 → 1.63 | 10.86 → 2.21 | 0.00 → 0.00 | 26.17 → 17.37 | 970.44 → 215.80 | 181.11 → 181.11 | 0.81 → 0.81 | 0.91 → 0.82 | 0.00 → 0.00 | 0.00 → 0.00 | 561.70 → 441.60 |
| flow_campaign_per_event | 18.85 → 17.16 | 10.26 → 8.42 | 23.11 → 19.79 | 0.01 → 0.01 | 319.00 → 319.00 | 3,069.44 → 3,010.47 | 202.00 → 202.00 | n/r → n/r | n/r → n/r | 3.00 → 3.00 | 0.00 → 0.00 | 347.58 → 357.06 |
| flow_campaign_per_100_events | 1,885.30 → 1,715.60 | 1,025.94 → 841.77 | 2,310.66 → 1,979.28 | 0.64 → 0.55 | 31,900.00 → 31,900.00 | 306,944.07 → 301,046.61 | 20,200.00 → 20,200.00 | n/r → n/r | n/r → n/r | 300.00 → 300.00 | 0.00 → 0.00 | 347.58 → 357.06 |

n/r = not recorded.

## SQL round trips, memory, batches

| Measure | Base | After |
|---|---|---|
| SQL statements per campaign (client spans) | 16.1 | 7.3 |
| SQL ms per campaign (client spans) | 842 | 76 |
| peak RSS generate-all dry (MB) | 564.7 | 441.6 |
| batch fill search_rebuild (%) | not recorded (one document per call; the document's token chunks are not counted) | – |
| batch fill ingestion_b0 (%) | 14.5 | – |

## Checks

| Check | Base | After |
|---|---|---|
| same_scores | PASS | PASS |
| same_exclusions | PASS | PASS |
| same_opportunities | PASS | PASS |
| same_stored | PASS | PASS |
