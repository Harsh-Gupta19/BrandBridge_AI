# after_m1 vs after_m1c

Hardware: Intel i5-6300U, 2 physical cores / 4 logical threads, Windows 10; core-seconds use the 4 logical threads. Idle profile on both sides (CPU gate <= 20.0% / 20.0%). After-run env: T5_BRIEF_ONCE=1 T5_FACTS_ONCE=1 T5_KEYWORD_ONCE=1 T5_EVIDENCE_LAZY=1 T5_INPUTS_ONCE=1 T5_RULES_VEC=1.

## generate-all (dry run, 46 campaigns)

| Measure | Base | After | Speed-up |
|---|---|---|---|
| run wall p50 (s) | 166.59 | 71.18 | 2.34× |
| run wall p95 (s) | 169.84 | 73.20 | 2.32× |
| run wall p99 (s) | 170.13 | 73.38 | 2.32× |
| per-campaign p50 (s) | 3.43 | 1.29 | 2.66× |
| per-campaign p95 (s) | 4.89 | 2.12 | 2.30× |
| per-campaign p99 (s) | 6.38 | 4.93 | 1.29× |
| campaigns over 10 s | 0 / 138 (0.0%) | 0 / 138 (0.0%) | |
| throughput campaigns/s | 0.2761 | 0.6462 | 2.34× |
| throughput pairs/s | 381.6 | 893.1 | 2.34× |
| CV of run wall across repeats | 0.0209 | 0.0252 | |

| Stage | Base p50 (s) | After p50 (s) | Speed-up | SQL n base → after | SQL ms base → after |
|---|---|---|---|---|---|
| match.load_facts | 6.05 | 5.99 | 1.01× | 237 → 237 | 1,718 → 1,621 |
| match.rules | 87.27 | 17.85 | 4.89× | 0 → 0 | 0 → 0 |
| match.features | 29.09 | 19.45 | 1.50× | 138 → 48 | 4,443 → 364 |
| match.score | 30.30 | 6.41 | 4.73× | 0 → 0 | 0 → 0 |
| match.write | 5.17 | 9.26 | 0.56× | 44 → 44 | 725 → 750 |
| match.write_creator_tops | 4.97 | 4.26 | 1.17× | 3 → 3 | 721 → 719 |
| other (generate_all self + glue) | 2.40 | 8.01 | 0.30× | 0 → 0 | 0 → 0 |
| total (discovery.generate_all) | 166.59 | 71.18 | 2.34× | 422 → 332 | 7,607 → 3,455 |

![stages](../figures/compare_after_m1_vs_after_m1c_stages.png)

![per campaign](../figures/compare_after_m1_vs_after_m1c_per_campaign.png)

## generate-all with writes

| Measure | Base | After | Speed-up |
|---|---|---|---|
| wall (s) | 170.33 | 82.10 | 2.07× |
| rows written | 8,331 | 8,331 | |
| MB written / WAL MB | 37.13 / 37.82 | 37.14 / 37.87 | |

## Flows (3 runs × 5 events each)

| Flow | Measure | Base | After | Speed-up |
|---|---|---|---|---|
| campaign | user waits p50 (s) | 17.09 | 16.11 | 1.06× |
| campaign | user waits p95 (s) | 23.29 | 21.63 | 1.08× |
| campaign | background p50 (s) | 0.07 | 0.07 | 0.97× |
| campaign | background p95 (s) | 0.07 | 0.07 | 0.99× |
| campaign | fully matchable p50 (s) | 5.66 | 5.37 | 1.05× |
| campaign | fully matchable p95 (s) | 5.99 | 5.90 | 1.02× |
| campaign | LLM calls / event | 3.0 | 3.0 | |
| campaign | SQL statements / event | 319 | 319 | |

## Computational cost (base → after)

| Unit | wall_s | process_cpu_s | core_s | core_h | sql_statements | sql_ms | rows | mb | wal_mb | llm_calls | encoder_texts | peak_rss_mb |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| generate_dry_run_46 | 166.67 → 71.49 | 160.05 → 68.61 | 207.54 → 81.43 | 0.06 → 0.02 | 424.00 → 334.00 | 7,820.35 → 3,491.86 | 0.00 → 0.00 | 0.00 → 0.00 | n/r → n/r | 0.00 → 0.00 | 0.00 → 0.00 | 468.60 → 441.60 |
| generate_dry_per_campaign | 3.62 → 1.55 | 3.48 → 1.49 | 4.51 → 1.77 | 0.00 → 0.00 | 9.22 → 7.26 | 170.01 → 75.91 | 0.00 → 0.00 | 0.00 → 0.00 | n/r → n/r | 0.00 → 0.00 | 0.00 → 0.00 | 468.60 → 441.60 |
| generate_apply_run_46 | 170.33 → 82.10 | 160.28 → 74.92 | 204.39 → 101.81 | 0.06 → 0.03 | 889.00 → 799.00 | 14,002.75 → 9,926.77 | 8,331.00 → 8,331.00 | 37.13 → 37.14 | 37.82 → 37.87 | 0.00 → 0.00 | 0.00 → 0.00 | 469.30 → 441.60 |
| generate_apply_per_campaign | 3.70 → 1.78 | 3.48 → 1.63 | 4.44 → 2.21 | 0.00 → 0.00 | 19.33 → 17.37 | 304.41 → 215.80 | 181.11 → 181.11 | 0.81 → 0.81 | 0.82 → 0.82 | 0.00 → 0.00 | 0.00 → 0.00 | 469.30 → 441.60 |
| flow_campaign_per_event | 17.93 → 17.16 | 9.09 → 8.42 | 19.37 → 19.79 | 0.01 → 0.01 | 319.00 → 319.00 | 3,007.98 → 3,010.47 | 202.00 → 202.00 | n/r → n/r | n/r → n/r | 3.00 → 3.00 | 0.00 → 0.00 | 344.94 → 357.06 |
| flow_campaign_per_100_events | 1,793.30 → 1,715.60 | 909.38 → 841.77 | 1,937.02 → 1,979.28 | 0.54 → 0.55 | 31,900.00 → 31,900.00 | 300,797.55 → 301,046.61 | 20,200.00 → 20,200.00 | n/r → n/r | n/r → n/r | 300.00 → 300.00 | 0.00 → 0.00 | 344.94 → 357.06 |

n/r = not recorded.

## SQL round trips, memory, batches

| Measure | Base | After |
|---|---|---|
| SQL statements per campaign (client spans) | 9.2 | 7.3 |
| SQL ms per campaign (client spans) | 170 | 76 |
| peak RSS generate-all dry (MB) | 468.6 | 441.6 |

## Checks

| Check | Base | After |
|---|---|---|
| same_scores | PASS | PASS |
| same_exclusions | PASS | PASS |
| same_opportunities | PASS | PASS |
| same_stored | PASS | PASS |
