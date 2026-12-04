# Scope estimates vs measured results

**Source of the estimates:** *Topic 5 Baseline Performance Report and HPC Optimisation Scope*
(29 Nov 2026, a Claude document; the exported PDF is kept by Manjusha). It lists 12 opportunities,
each with an expected gain made before any change was built.

The **measured** column comes from `REPORT_T5.md` and the reports it cites. All measured values
are idle runs on the same laptop: Intel i5-6300U, 2 physical cores / 4 logical threads, 15.9 GiB,
Windows 10.

| # | Opportunity | Expected gain (scope) | Measured (idle) | Met? | Source |
|---:|---|---|---|---|---|
| 1 | **M1b**: load creator facts once per run | load_facts 157 s → 15–30 s; batch (generate-all) 1.5–1.6× | load_facts **157.3 → 6.05 s**; generate-all **2.21×** together with M1a | exceeded | compare_after_m1.md §1–2 |
| 2 | **M1a**: read the campaign brief once, not per pair | ~44 s saved | match.score **84.7 → 30.3 s (−54 s)** | exceeded | compare_after_m1.md §2 |
| 3 | **M1c**: vectorise rules and features | 5–10× on rules and features | rules **87.3 → 17.9 s (4.9×)**; features 29.1 → 19.5 s (1.5×); generate-all 2.34× over M1 | partly: rules at the low end, features not | compare_after_m1c.md §3 |
| 4 | **M2**: parallel campaigns | S(2) 1.6–1.8; S(4) 1.9–2.2 | **S(2) 1.31×, S(3) 1.46×, S(4) 1.41×** | not met: 27 % serial (Amdahl ceiling 1.57 at p = 2) and Hyper-Threading | M2_parallel.md §3 |
| 5 | Confirm deadline misses | → 0 % | **6 / 138 → 0 / 138 (0 %)**; p99 10.22 → 4.93 s | met | compare_after_m1c.md §4 |
| 6 | **P2**: search rebuild batching and bulk writes | 5–10× on encode; commits 1,924 → ~10 | encode **1.16×** (1,173 → 1,009 s); commits **1,924 → 11**; rebuild 1.21× | commits met; encode not met (CPU arithmetic-bound) | compare_after_p2a.md §1–2 |
| 7 | Ingestion (P13) | ≥ 3× | **1.62×** (216.8 → 134.0 s) | not met: embedding 81 % of the run, only its padding removable | compare_after_ingest.md §1 |
| 8 | Worker freshness (P14), flow B new creator | 74 s → ~30 s; worst case 374 → ~30 s with an event trigger | like-for-like **63.6 s → ≈ 37.4 s** deployable today, **≈ 7.4 s** with a long-lived warm worker; worst case 363.6 → ≈ 337.4 → **≈ 17.4 s** (10 s polling); event trigger ≈ 7.4 s (design only) | met only with a deployment change | compare_after_worker.md §1 |
| 9 | **E8**: exclusions page re-scores | ~4 s per first view | **not built in Topic 5**: belongs to Topic 8 (E8, Harshit). Measured evidence: `campaign.exclusions` 5.30 s of the 5.59 s first view; facts reloaded and re-scored about 3–4 times per call | – | flows_smoke.md §6 |
| 10 | **A8**: LLM client start-up | ~5 s per event | **not built in Topic 5**: belongs to Topic 2 (A8). Measured evidence: ≈ 7.2 s on the first LLM call per process, later calls ≈ 2.05–2.3 s (1.85 s fake LLM + ≈ 0.2 s) | – | flows_smoke.md §6 |
| 11 | **M3**: writes (COPY, summary) | ≤ 12 s | **not built** (optional, dropped for time). In the `--apply` runs the write stage (`match.write`) is **12.9 s of 380.7 s (3.4 %) at baseline → 14.4 s of 82.1 s (17.6 %) after M1c**; dry runs: 5.4 s of 368.5 s (1.5 %) → 9.3 s of 71.2 s (13 %). Listed as future work. Amdahl: shrinking the large stages raised the share of the small ones. The scope PDF's "3.3 %" is the baseline apply-run figure, consistent with the measured 3.4 %. The write grew because lazy evidence (M1c-1) builds the stored pairs' components and evidence inside `match.write`: SQL unchanged (503 statements, 4.96 → 4.75 s), process CPU 10.41 → 11.92 s | future work | baseline_summary.json, after_m1c_summary.json (apply and dry-run stage tables); compare_after_m1c.md §1, §3 |
| 12 | **M4** | dropped in the scope | – | – | – |
| | **Combined projection** (generate-all) | **~6×** | **7.23×** (368.5 → 51.0 s, M1 + M1c + M2 at p = 3); final run with every flag on **7.38×** (49.9 s) | exceeded | compare_after_m1c.md §7; FINAL.md §1 |

**What the comparison shows:**
- **The caching and vectorising estimates were conservative.** M1a, M1b and the combined total
  all came in better than the scope expected.
- **The parallel and inference estimates were optimistic for this hardware:**
  - **M2:** 2 cores, with the main process and Postgres sharing them, and Hyper-Threading.
  - **P2 and ingestion:** CPU encoding gains from batching only through less padding and call
    overhead, not from less arithmetic.
- **Worker freshness:** the ~30 s target is reachable only with a deployment change, a long-lived
  worker or an event trigger.

**Item 11, M3.** The main figure is the `--apply` run, which writes the 8,331 rows: `match.write`
12.9 s of 380.7 s at baseline and 14.4 s of 82.1 s after M1c. The secondary line is the dry-run
stage table (`match.write` p50 over 3 idle runs; nothing is committed). The scope PDF's 3.3 % is
the baseline apply-run share, consistent with the 3.4 % measured here.
