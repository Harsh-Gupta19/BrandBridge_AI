# baseline vs final

Hardware: Intel i5-6300U, 2 physical cores / 4 logical threads, Windows 10; core-seconds use the 4 logical threads. Idle profile on both sides (CPU gate <= 20.0% / 20.0%). After-run env: T5_BRIEF_ONCE=1 T5_FACTS_ONCE=1 T5_KEYWORD_ONCE=1 T5_EVIDENCE_LAZY=1 T5_INPUTS_ONCE=1 T5_RULES_VEC=1 T5_WORKERS=3 T5_SEARCH_BATCH=1 T5_SEARCH_BULKWRITE=1 T5_INGEST_LINEAR_CHUNK=1 T5_INGEST_BATCH=1 T5_INGEST_BULKWRITE=1 T5_WORKER_WARM=1.

## generate-all (dry run, 46 campaigns)

| Measure | Base | After | Speed-up |
|---|---|---|---|
| run wall p50 (s) | 368.46 | 49.94 | 7.38× |
| run wall p95 (s) | 370.06 | 52.78 | 7.01× |
| run wall p99 (s) | 370.20 | 53.03 | 6.98× |
| per-campaign p50 (s) | 7.79 | 1.79 | 4.36× |
| per-campaign p95 (s) | 9.65 | 2.67 | 3.62× |
| per-campaign p99 (s) | 10.22 | 2.97 | 3.44× |
| campaigns over 10 s | 6 / 138 (4.3%) | 0 / 138 (0.0%) | |
| throughput campaigns/s | 0.1248 | 0.9211 | 7.38× |
| throughput pairs/s | 172.5 | 1,273.0 | 7.38× |
| CV of run wall across repeats | 0.0045 | 0.0389 | |

| Stage | Base p50 (s) | After p50 (s) | Speed-up | SQL n base → after | SQL ms base → after |
|---|---|---|---|---|---|
| match.load_facts | 157.29 | 1.77 | 88.98× | 552 → 0 | 32,898 → 0 |
| match.rules | 84.43 | 31.12 | 2.71× | 0 → 0 | 0 → 0 |
| match.features | 29.02 | 32.82 | 0.88× | 138 → 0 | 4,309 → 0 |
| match.score | 84.68 | 10.00 | 8.47× | 0 → 0 | 0 → 0 |
| match.write | 5.41 | 5.50 | 0.98× | 44 → 44 | 721 → 1,064 |
| match.write_creator_tops | 4.66 | 5.26 | 0.89× | 3 → 3 | 692 → 793 |
| other (generate_all self + glue) | 3.12 | 21.71 | 0.14× | 0 → 0 | 0 → 0 |
| total (discovery.generate_all) | 368.46 | 49.94 | 7.38× | 737 → 47 | 38,619 → 1,857 |

![stages](../figures/compare_final_stages.png)

![per campaign](../figures/compare_final_per_campaign.png)

## generate-all with writes

| Measure | Base | After | Speed-up |
|---|---|---|---|
| wall (s) | 380.70 | 58.94 | 6.46× |
| rows written | 8,331 | 8,331 | |
| MB written / WAL MB | 37.14 / 41.69 | 37.11 / 37.69 | |

## Flows (3 runs × 5 events each)

| Flow | Measure | Base | After | Speed-up |
|---|---|---|---|---|
| campaign | user waits p50 (s) | 18.13 | 16.28 | 1.11× |
| campaign | user waits p95 (s) | 23.48 | 22.22 | 1.06× |
| campaign | background p50 (s) | 0.07 | 0.07 | 1.00× |
| campaign | background p95 (s) | 0.07 | 0.07 | 1.01× |
| campaign | fully matchable p50 (s) | 6.17 | 5.35 | 1.15× |
| campaign | fully matchable p95 (s) | 7.98 | 6.03 | 1.32× |
| campaign | LLM calls / event | 3.0 | 3.0 | |
| campaign | SQL statements / event | 319 | 319 | |
| creator | user waits p50 (s) | 3.74 | 4.36 | 0.86× |
| creator | user waits p95 (s) | 4.17 | 4.73 | 0.88× |
| creator | background p50 (s) | 0.13 | 0.13 | 1.01× |
| creator | background p95 (s) | 0.17 | 0.17 | 1.02× |
| creator | fully matchable p50 (s) | 74.43 | 8.27 | 9.01× |
| creator | fully matchable p95 (s) | 92.55 | 30.62 | 3.02× |
| creator | LLM calls / event | 0.0 | 0.0 | |
| creator | SQL statements / event | 475 | 214 | |
| brand | user waits p50 (s) | 0.53 | 0.61 | 0.86× |
| brand | user waits p95 (s) | 0.91 | 0.96 | 0.95× |
| brand | background p50 (s) | 0.08 | 0.08 | 0.99× |
| brand | background p95 (s) | 0.13 | 0.13 | 0.99× |
| brand | fully matchable p50 (s) | 44.16 | 3.30 | 13.37× |
| brand | fully matchable p95 (s) | 47.27 | 12.87 | 3.67× |
| brand | LLM calls / event | 0.0 | 0.0 | |
| brand | SQL statements / event | 85 | 71 | |

## ingestion B0

| Measure | Base | After | Speed-up |
|---|---|---|---|
| wall (s) | 216.84 | 158.81 | 1.37× |
| docs/s | 0.922 | 1.259 | 1.37× |

## Computational cost (base → after)

| Unit | wall_s | process_cpu_s | core_s | core_h | sql_statements | sql_ms | rows | mb | wal_mb | llm_calls | encoder_texts | peak_rss_mb |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| generate_dry_run_46 | 368.54 → 50.83 | 335.80 → 19.66 | 480.10 → 131.37 | 0.13 → 0.04 | 739.00 → 334.00 | 38,718.39 → 5,603.53 | 0.00 → 0.00 | 0.00 → 0.00 | n/r → n/r | 0.00 → 0.00 | 0.00 → 0.00 | 564.70 → 602.80 |
| generate_dry_per_campaign | 8.01 → 1.10 | 7.30 → 0.43 | 10.44 → 2.86 | 0.00 → 0.00 | 16.07 → 7.26 | 841.70 → 121.82 | 0.00 → 0.00 | 0.00 → 0.00 | n/r → n/r | 0.00 → 0.00 | 0.00 → 0.00 | 564.70 → 602.80 |
| generate_apply_run_46 | 380.70 → 58.94 | 343.17 → 24.61 | 499.47 → 144.53 | 0.14 → 0.04 | 1,204.00 → 799.00 | 44,640.07 → 11,756.16 | 8,331.00 → 8,331.00 | 37.14 → 37.11 | 41.69 → 37.69 | 0.00 → 0.00 | 0.00 → 0.00 | 561.70 → 602.00 |
| generate_apply_per_campaign | 8.28 → 1.28 | 7.46 → 0.53 | 10.86 → 3.14 | 0.00 → 0.00 | 26.17 → 17.37 | 970.44 → 255.57 | 181.11 → 181.11 | 0.81 → 0.81 | 0.91 → 0.82 | 0.00 → 0.00 | 0.00 → 0.00 | 561.70 → 602.00 |
| ingestion_b0_run_200 | 215.71 → 157.73 | 614.08 → 416.53 | 611.75 → 408.20 | 0.17 → 0.11 | 1,807.00 → 835.00 | 6,435.63 → 3,134.45 | 1,126.00 → 1,126.00 | n/r → n/r | n/r → n/r | 0.00 → 0.00 | 926.00 → 926.00 | n/r → n/r |
| ingestion_b0_per_1000_pdfs | 1,078.55 → 788.63 | 3,070.39 → 2,082.66 | 3,058.77 → 2,040.98 | 0.85 → 0.57 | 9,035.00 → 4,175.00 | 32,178.17 → 15,672.26 | 5,630.00 → 5,630.00 | n/r → n/r | n/r → n/r | 0.00 → 0.00 | 4,630.00 → 4,630.00 | n/r → n/r |
| flow_campaign_per_event | 18.85 → 17.37 | 10.26 → 8.66 | 23.11 → 19.24 | 0.01 → 0.01 | 319.00 → 319.00 | 3,069.44 → 3,091.38 | 202.00 → 202.00 | n/r → n/r | n/r → n/r | 3.00 → 3.00 | 0.00 → 0.00 | 347.58 → 352.13 |
| flow_campaign_per_100_events | 1,885.30 → 1,737.02 | 1,025.94 → 866.25 | 2,310.66 → 1,924.45 | 0.64 → 0.53 | 31,900.00 → 31,900.00 | 306,944.07 → 309,138.49 | 20,200.00 → 20,200.00 | n/r → n/r | n/r → n/r | 300.00 → 300.00 | 0.00 → 0.00 | 347.58 → 352.13 |
| flow_creator_per_event | 77.70 → 12.62 | 52.20 → 2.78 | 91.84 → 18.97 | 0.03 → 0.01 | 475.00 → 214.00 | 2,360.79 → 1,771.44 | 110.00 → 0.00 | n/r → n/r | n/r → n/r | 0.00 → 0.00 | 119.00 → 0.00 | 229.73 → 231.34 |
| flow_creator_per_100_events | 7,769.92 → 1,262.23 | 5,220.42 → 278.44 | 9,183.80 → 1,897.01 | 2.55 → 0.53 | 47,500.00 → 21,400.00 | 236,078.77 → 177,144.19 | 11,000.00 → 0.00 | n/r → n/r | n/r → n/r | 0.00 → 0.00 | 11,900.00 → 0.00 | 229.73 → 231.34 |
| flow_brand_per_event | 44.89 → 5.16 | 33.45 → 0.52 | 53.75 → 7.72 | 0.01 → 0.00 | 85.00 → 71.00 | 1,172.49 → 173.82 | 3.00 → 2.00 | n/r → n/r | n/r → n/r | 0.00 → 0.00 | 10.40 → 0.00 | 172.44 → 172.08 |
| flow_brand_per_100_events | 4,488.64 → 515.66 | 3,344.79 → 51.98 | 5,374.50 → 772.19 | 1.49 → 0.21 | 8,500.00 → 7,100.00 | 117,249.36 → 17,381.87 | 300.00 → 200.00 | n/r → n/r | n/r → n/r | 0.00 → 0.00 | 1,040.00 → 0.00 | 172.44 → 172.08 |

n/r = not recorded.

## SQL round trips, memory, batches

| Measure | Base | After |
|---|---|---|
| SQL statements per campaign (client spans) | 16.1 | – |
| SQL ms per campaign (client spans) | 842 | – |
| peak RSS generate-all dry (MB) | 564.7 | 602.8 |
| batch fill search_rebuild (%) | not recorded (one document per call; the document's token chunks are not counted) | – |
| batch fill ingestion_b0 (%) | 14.5 | 48.2 |

## Checks

| Check | Base | After |
|---|---|---|
| same_scores | PASS | PASS |
| same_exclusions | PASS | PASS |
| same_opportunities | PASS | PASS |
| same_stored | PASS | PASS |
