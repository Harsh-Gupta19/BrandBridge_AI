# baseline vs baseline

Hardware: Intel i5-6300U, 2 physical cores / 4 logical threads, Windows 10; core-seconds use the 4 logical threads. Idle profile on both sides (CPU gate <= 20.0% / 20.0%). After-run env: none.

## generate-all (dry run, 46 campaigns)

| Measure | Base | After | Speed-up |
|---|---|---|---|
| run wall p50 (s) | 368.46 | 368.46 | 1.00× |
| run wall p95 (s) | 370.06 | 370.06 | 1.00× |
| run wall p99 (s) | 370.20 | 370.20 | 1.00× |
| per-campaign p50 (s) | 7.79 | 7.79 | 1.00× |
| per-campaign p95 (s) | 9.65 | 9.65 | 1.00× |
| per-campaign p99 (s) | 10.22 | 10.22 | 1.00× |
| campaigns over 10 s | 6 / 138 (4.3%) | 6 / 138 (4.3%) | |
| throughput campaigns/s | 0.1248 | 0.1248 | 1.00× |
| throughput pairs/s | 172.5 | 172.5 | 1.00× |
| CV of run wall across repeats | 0.0045 | 0.0045 | |

| Stage | Base p50 (s) | After p50 (s) | Speed-up | SQL n base → after | SQL ms base → after |
|---|---|---|---|---|---|
| match.load_facts | 157.29 | 157.29 | 1.00× | 552 → 552 | 32,898 → 32,898 |
| match.rules | 84.43 | 84.43 | 1.00× | 0 → 0 | 0 → 0 |
| match.features | 29.02 | 29.02 | 1.00× | 138 → 138 | 4,309 → 4,309 |
| match.score | 84.68 | 84.68 | 1.00× | 0 → 0 | 0 → 0 |
| match.write | 5.41 | 5.41 | 1.00× | 44 → 44 | 721 → 721 |
| match.write_creator_tops | 4.66 | 4.66 | 1.00× | 3 → 3 | 692 → 692 |
| other (generate_all self + glue) | 3.12 | 3.12 | 1.00× | 0 → 0 | 0 → 0 |
| total (discovery.generate_all) | 368.46 | 368.46 | 1.00× | 737 → 737 | 38,619 → 38,619 |

![stages](../figures/compare_baseline_stages.png)

![per campaign](../figures/compare_baseline_per_campaign.png)

## generate-all with writes

| Measure | Base | After | Speed-up |
|---|---|---|---|
| wall (s) | 380.70 | 380.70 | 1.00× |
| rows written | 8,331 | 8,331 | |
| MB written / WAL MB | 37.14 / 41.69 | 37.14 / 41.69 | |

## Flows (3 runs × 5 events each)

| Flow | Measure | Base | After | Speed-up |
|---|---|---|---|---|
| campaign | user waits p50 (s) | 18.13 | 18.13 | 1.00× |
| campaign | user waits p95 (s) | 23.48 | 23.48 | 1.00× |
| campaign | background p50 (s) | 0.07 | 0.07 | 1.00× |
| campaign | background p95 (s) | 0.07 | 0.07 | 1.00× |
| campaign | fully matchable p50 (s) | 6.17 | 6.17 | 1.00× |
| campaign | fully matchable p95 (s) | 7.98 | 7.98 | 1.00× |
| campaign | LLM calls / event | 3.0 | 3.0 | |
| campaign | SQL statements / event | 319 | 319 | |
| creator | user waits p50 (s) | 3.74 | 3.74 | 1.00× |
| creator | user waits p95 (s) | 4.17 | 4.17 | 1.00× |
| creator | background p50 (s) | 0.13 | 0.13 | 1.00× |
| creator | background p95 (s) | 0.17 | 0.17 | 1.00× |
| creator | fully matchable p50 (s) | 74.43 | 74.43 | 1.00× |
| creator | fully matchable p95 (s) | 92.55 | 92.55 | 1.00× |
| creator | LLM calls / event | 0.0 | 0.0 | |
| creator | SQL statements / event | 475 | 475 | |
| brand | user waits p50 (s) | 0.53 | 0.53 | 1.00× |
| brand | user waits p95 (s) | 0.91 | 0.91 | 1.00× |
| brand | background p50 (s) | 0.08 | 0.08 | 1.00× |
| brand | background p95 (s) | 0.13 | 0.13 | 1.00× |
| brand | fully matchable p50 (s) | 44.16 | 44.16 | 1.00× |
| brand | fully matchable p95 (s) | 47.27 | 47.27 | 1.00× |
| brand | LLM calls / event | 0.0 | 0.0 | |
| brand | SQL statements / event | 85 | 85 | |

## search rebuild

| Measure | Base | After | Speed-up |
|---|---|---|---|
| wall (s) | 1,228.96 | 1,228.96 | 1.00× |
| docs/s | 1.566 | 1.566 | 1.00× |
| texts/s | 1.640 | 1.640 | |

## ingestion B0

| Measure | Base | After | Speed-up |
|---|---|---|---|
| wall (s) | 216.84 | 216.84 | 1.00× |
| docs/s | 0.922 | 0.922 | 1.00× |

## Computational cost (base → after)

| Unit | wall_s | process_cpu_s | core_s | core_h | sql_statements | sql_ms | rows | mb | wal_mb | llm_calls | encoder_texts | peak_rss_mb |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| generate_dry_run_46 | 368.54 → 368.54 | 335.80 → 335.80 | 480.10 → 480.10 | 0.13 → 0.13 | 739.00 → 739.00 | 38,718.39 → 38,718.39 | 0.00 → 0.00 | 0.00 → 0.00 | n/r → n/r | 0.00 → 0.00 | 0.00 → 0.00 | 564.70 → 564.70 |
| generate_dry_per_campaign | 8.01 → 8.01 | 7.30 → 7.30 | 10.44 → 10.44 | 0.00 → 0.00 | 16.07 → 16.07 | 841.70 → 841.70 | 0.00 → 0.00 | 0.00 → 0.00 | n/r → n/r | 0.00 → 0.00 | 0.00 → 0.00 | 564.70 → 564.70 |
| generate_apply_run_46 | 380.70 → 380.70 | 343.17 → 343.17 | 499.47 → 499.47 | 0.14 → 0.14 | 1,204.00 → 1,204.00 | 44,640.07 → 44,640.07 | 8,331.00 → 8,331.00 | 37.14 → 37.14 | 41.69 → 41.69 | 0.00 → 0.00 | 0.00 → 0.00 | 561.70 → 561.70 |
| generate_apply_per_campaign | 8.28 → 8.28 | 7.46 → 7.46 | 10.86 → 10.86 | 0.00 → 0.00 | 26.17 → 26.17 | 970.44 → 970.44 | 181.11 → 181.11 | 0.81 → 0.81 | 0.91 → 0.91 | 0.00 → 0.00 | 0.00 → 0.00 | 561.70 → 561.70 |
| search_rebuild_run | 1,227.69 → 1,227.69 | 3,588.95 → 3,588.95 | 3,692.89 → 3,692.89 | 1.03 → 1.03 | 7,704.00 → 7,704.00 | 27,017.34 → 27,017.34 | 1,924.00 → 1,924.00 | n/r → n/r | n/r → n/r | 0.00 → 0.00 | 1,924.00 → 1,924.00 | n/r → n/r |
| search_rebuild_per_1000_docs | 638.09 → 638.09 | 1,865.36 → 1,865.36 | 1,919.38 → 1,919.38 | 0.53 → 0.53 | 4,004.16 → 4,004.16 | 14,042.27 → 14,042.27 | 1,000.00 → 1,000.00 | n/r → n/r | n/r → n/r | 0.00 → 0.00 | 1,000.00 → 1,000.00 | n/r → n/r |
| ingestion_b0_run_200 | 215.71 → 215.71 | 614.08 → 614.08 | 611.75 → 611.75 | 0.17 → 0.17 | 1,807.00 → 1,807.00 | 6,435.63 → 6,435.63 | 1,126.00 → 1,126.00 | n/r → n/r | n/r → n/r | 0.00 → 0.00 | 926.00 → 926.00 | n/r → n/r |
| ingestion_b0_per_1000_pdfs | 1,078.55 → 1,078.55 | 3,070.39 → 3,070.39 | 3,058.77 → 3,058.77 | 0.85 → 0.85 | 9,035.00 → 9,035.00 | 32,178.17 → 32,178.17 | 5,630.00 → 5,630.00 | n/r → n/r | n/r → n/r | 0.00 → 0.00 | 4,630.00 → 4,630.00 | n/r → n/r |
| flow_campaign_per_event | 18.85 → 18.85 | 10.26 → 10.26 | 23.11 → 23.11 | 0.01 → 0.01 | 319.00 → 319.00 | 3,069.44 → 3,069.44 | 202.00 → 202.00 | n/r → n/r | n/r → n/r | 3.00 → 3.00 | 0.00 → 0.00 | 347.58 → 347.58 |
| flow_campaign_per_100_events | 1,885.30 → 1,885.30 | 1,025.94 → 1,025.94 | 2,310.66 → 2,310.66 | 0.64 → 0.64 | 31,900.00 → 31,900.00 | 306,944.07 → 306,944.07 | 20,200.00 → 20,200.00 | n/r → n/r | n/r → n/r | 300.00 → 300.00 | 0.00 → 0.00 | 347.58 → 347.58 |
| flow_creator_per_event | 77.70 → 77.70 | 52.20 → 52.20 | 91.84 → 91.84 | 0.03 → 0.03 | 475.00 → 475.00 | 2,360.79 → 2,360.79 | 110.00 → 110.00 | n/r → n/r | n/r → n/r | 0.00 → 0.00 | 119.00 → 119.00 | 229.73 → 229.73 |
| flow_creator_per_100_events | 7,769.92 → 7,769.92 | 5,220.42 → 5,220.42 | 9,183.80 → 9,183.80 | 2.55 → 2.55 | 47,500.00 → 47,500.00 | 236,078.77 → 236,078.77 | 11,000.00 → 11,000.00 | n/r → n/r | n/r → n/r | 0.00 → 0.00 | 11,900.00 → 11,900.00 | 229.73 → 229.73 |
| flow_brand_per_event | 44.89 → 44.89 | 33.45 → 33.45 | 53.75 → 53.75 | 0.01 → 0.01 | 85.00 → 85.00 | 1,172.49 → 1,172.49 | 3.00 → 3.00 | n/r → n/r | n/r → n/r | 0.00 → 0.00 | 10.40 → 10.40 | 172.44 → 172.44 |
| flow_brand_per_100_events | 4,488.64 → 4,488.64 | 3,344.79 → 3,344.79 | 5,374.50 → 5,374.50 | 1.49 → 1.49 | 8,500.00 → 8,500.00 | 117,249.36 → 117,249.36 | 300.00 → 300.00 | n/r → n/r | n/r → n/r | 0.00 → 0.00 | 1,040.00 → 1,040.00 | 172.44 → 172.44 |

n/r = not recorded.

## SQL round trips, memory, batches

| Measure | Base | After |
|---|---|---|
| SQL statements per campaign (client spans) | 16.1 | 16.1 |
| SQL ms per campaign (client spans) | 842 | 842 |
| peak RSS generate-all dry (MB) | 564.7 | 564.7 |
| batch fill search_rebuild (%) | not recorded (one document per call; the document's token chunks are not counted) | not recorded (one document per call; the document's token chunks are not counted) |
| batch fill ingestion_b0 (%) | 14.5 | 14.5 |

## Checks

| Check | Base | After |
|---|---|---|
| same_scores | PASS | PASS |
| same_exclusions | PASS | PASS |
| same_opportunities | PASS | PASS |
| same_stored | PASS | PASS |
