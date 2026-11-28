# baseline vs after_m1

Hardware: Intel i5-6300U, 2 physical cores / 4 logical threads, Windows 10; core-seconds use the 4 logical threads. Idle profile on both sides (CPU gate <= 20.0% / 20.0%). After-run env: T5_BRIEF_ONCE=1 T5_FACTS_ONCE=1.

## generate-all (dry run, 46 campaigns)

| Measure | Base | After | Speed-up |
|---|---|---|---|
| run wall p50 (s) | 368.46 | 166.59 | 2.21× |
| run wall p95 (s) | 370.06 | 169.84 | 2.18× |
| run wall p99 (s) | 370.20 | 170.13 | 2.18× |
| per-campaign p50 (s) | 7.79 | 3.43 | 2.27× |
| per-campaign p95 (s) | 9.65 | 4.89 | 1.98× |
| per-campaign p99 (s) | 10.22 | 6.38 | 1.60× |
| campaigns over 10 s | 6 / 138 (4.3%) | 0 / 138 (0.0%) | |
| throughput campaigns/s | 0.1248 | 0.2761 | 2.21× |
| throughput pairs/s | 172.5 | 381.6 | 2.21× |
| CV of run wall across repeats | 0.0045 | 0.0209 | |

| Stage | Base p50 (s) | After p50 (s) | Speed-up | SQL n base → after | SQL ms base → after |
|---|---|---|---|---|---|
| match.load_facts | 157.29 | 6.05 | 25.98× | 552 → 237 | 32,898 → 1,718 |
| match.rules | 84.43 | 87.27 | 0.97× | 0 → 0 | 0 → 0 |
| match.features | 29.02 | 29.09 | 1.00× | 138 → 138 | 4,309 → 4,443 |
| match.score | 84.68 | 30.30 | 2.79× | 0 → 0 | 0 → 0 |
| match.write | 5.41 | 5.17 | 1.05× | 44 → 44 | 721 → 725 |
| match.write_creator_tops | 4.66 | 4.97 | 0.94× | 3 → 3 | 692 → 721 |
| other (generate_all self + glue) | 3.12 | 2.40 | 1.30× | 0 → 0 | 0 → 0 |
| total (discovery.generate_all) | 368.46 | 166.59 | 2.21× | 737 → 422 | 38,619 → 7,607 |

![stages](../figures/compare_after_m1_stages.png)

![per campaign](../figures/compare_after_m1_per_campaign.png)

## generate-all with writes

| Measure | Base | After | Speed-up |
|---|---|---|---|
| wall (s) | 380.70 | 170.33 | 2.24× |
| rows written | 8,331 | 8,331 | |
| MB written / WAL MB | 37.14 / 41.69 | 37.13 / 37.82 | |

## Flows (3 runs × 5 events each)

| Flow | Measure | Base | After | Speed-up |
|---|---|---|---|---|
| campaign | user waits p50 (s) | 18.13 | 17.09 | 1.06× |
| campaign | user waits p95 (s) | 23.48 | 23.29 | 1.01× |
| campaign | background p50 (s) | 0.07 | 0.07 | 1.01× |
| campaign | background p95 (s) | 0.07 | 0.07 | 1.00× |
| campaign | fully matchable p50 (s) | 6.17 | 5.66 | 1.09× |
| campaign | fully matchable p95 (s) | 7.98 | 5.99 | 1.33× |
| campaign | LLM calls / event | 3.0 | 3.0 | |
| campaign | SQL statements / event | 319 | 319 | |

## Computational cost (base → after)

| Unit | wall_s | process_cpu_s | core_s | core_h | sql_statements | sql_ms | rows | mb | wal_mb | llm_calls | encoder_texts | peak_rss_mb |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| generate_dry_run_46 | 368.54 → 166.67 | 335.80 → 160.05 | 480.10 → 207.54 | 0.13 → 0.06 | 739.00 → 424.00 | 38,718.39 → 7,820.35 | 0.00 → 0.00 | 0.00 → 0.00 | n/r → n/r | 0.00 → 0.00 | 0.00 → 0.00 | 564.70 → 468.60 |
| generate_dry_per_campaign | 8.01 → 3.62 | 7.30 → 3.48 | 10.44 → 4.51 | 0.00 → 0.00 | 16.07 → 9.22 | 841.70 → 170.01 | 0.00 → 0.00 | 0.00 → 0.00 | n/r → n/r | 0.00 → 0.00 | 0.00 → 0.00 | 564.70 → 468.60 |
| generate_apply_run_46 | 380.70 → 170.33 | 343.17 → 160.28 | 499.47 → 204.39 | 0.14 → 0.06 | 1,204.00 → 889.00 | 44,640.07 → 14,002.75 | 8,331.00 → 8,331.00 | 37.14 → 37.13 | 41.69 → 37.82 | 0.00 → 0.00 | 0.00 → 0.00 | 561.70 → 469.30 |
| generate_apply_per_campaign | 8.28 → 3.70 | 7.46 → 3.48 | 10.86 → 4.44 | 0.00 → 0.00 | 26.17 → 19.33 | 970.44 → 304.41 | 181.11 → 181.11 | 0.81 → 0.81 | 0.91 → 0.82 | 0.00 → 0.00 | 0.00 → 0.00 | 561.70 → 469.30 |
| flow_campaign_per_event | 18.85 → 17.93 | 10.26 → 9.09 | 23.11 → 19.37 | 0.01 → 0.01 | 319.00 → 319.00 | 3,069.44 → 3,007.98 | 202.00 → 202.00 | n/r → n/r | n/r → n/r | 3.00 → 3.00 | 0.00 → 0.00 | 347.58 → 344.94 |
| flow_campaign_per_100_events | 1,885.30 → 1,793.30 | 1,025.94 → 909.38 | 2,310.66 → 1,937.02 | 0.64 → 0.54 | 31,900.00 → 31,900.00 | 306,944.07 → 300,797.55 | 20,200.00 → 20,200.00 | n/r → n/r | n/r → n/r | 300.00 → 300.00 | 0.00 → 0.00 | 347.58 → 344.94 |

n/r = not recorded.

## SQL round trips, memory, batches

| Measure | Base | After |
|---|---|---|
| SQL statements per campaign (client spans) | 16.1 | 9.2 |
| SQL ms per campaign (client spans) | 842 | 170 |
| peak RSS generate-all dry (MB) | 564.7 | 468.6 |
| batch fill search_rebuild (%) | not recorded (one document per call; the document's token chunks are not counted) | – |
| batch fill ingestion_b0 (%) | 14.5 | – |

## Checks

| Check | Base | After |
|---|---|---|
| same_scores | PASS | PASS |
| same_exclusions | PASS | PASS |
| same_opportunities | PASS | PASS |
| same_stored | PASS | PASS |
