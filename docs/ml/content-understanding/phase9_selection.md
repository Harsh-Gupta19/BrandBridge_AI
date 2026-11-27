# Phase 9 — selection record (validation)

Record: `config/phase9_selection_record_v1.json` (SHA-256 in `phase9_selection_record_v1.json.sha256`). Budget used for the selection: **≥ 5 posts/s** (D171; replaces D169's 11); the original 25 posts/s (D166) is shown as a sensitivity analysis. Validation only — the test file has not been read.

## Throughput (whole pipeline, 6 threads, 512 validation posts)

| Family | Posts/s | ≥ 5 (D171) | ≥ 25 (D166) |
|---|---|---|---|
| A | 115.2 | yes | yes |
| B | 22.4 | yes | no |
| C | 13.2 | yes | no |

C: unsorted batches: conservative lower bound (D171). At 5 posts/s a full re-score of 155,607 posts takes ≈ 8.6 h; a new creator with 500 posts ≈ 100 s.

Supplementary (not used for the selection): a second run with length-sorted C1 batches, made before D171, measured A 100.5, B 20.0, C1 19.2 posts/s; the selection under either budget is the same.

## Validation, refit platform (pooled primary; earlier value in brackets)

| Dimension | Metric | System | Primary [95% CI] | Instagram | YouTube | ECE | Rule |
|---|---|---|---|---|---|---|---|
| category | macro_f1 | A | 0.8869 [0.853, 0.906] (0.8869) | 0.9287 | 0.8589 | 0.0154 |  |
| category | macro_f1 | B | 0.8578 [0.817, 0.882] (0.8631) | 0.8712 | 0.8284 | 0.0050 |  |
| category | macro_f1 | B+ | 0.8742 [0.839, 0.895] (0.8797) | 0.9195 | 0.8402 | 0.0069 |  |
| category | macro_f1 | C1 | 0.8825 [0.847, 0.905] (0.8825) | 0.9303 | 0.8496 | 0.0104 |  |
| subcategory | macro_f1 | A | 0.6271 [0.598, 0.645] (0.6271) | 0.7649 | 0.5141 | 0.0304 |  |
| subcategory | macro_f1 | B | 0.6129 [0.583, 0.629] (0.6248) | 0.7062 | 0.5191 | 0.0494 |  |
| subcategory | macro_f1 | B+ | 0.5984 [0.573, 0.615] (0.6033) | 0.7250 | 0.4951 | 0.0314 |  |
| subcategory | macro_f1 | C1 | 0.6577 [0.629, 0.674] (0.6574) | 0.7829 | 0.5540 | 0.0213 |  |
| subject_tags | macro_f1 | A | 0.7193 [0.694, 0.731] (0.6811) | 0.7480 | 0.6003 | n/a | top_k |
| subject_tags | macro_f1 | B | 0.6830 [0.651, 0.697] (0.6520) | 0.7323 | 0.5518 | n/a | shrunk |
| subject_tags | macro_f1 | B+ | 0.6693 [0.635, 0.684] (0.6434) | 0.7399 | 0.5104 | n/a | shrunk |
| subject_tags | macro_f1 | C1 | 0.7404 [0.713, 0.752] (0.7086) | 0.8386 | 0.5975 | n/a | shrunk |
| editorial_format | micro_f1 | A | 0.8382 [0.820, 0.857] (0.8319) | 0.9479 | 0.7384 | n/a | top_k |
| editorial_format | micro_f1 | B | 0.8289 [0.810, 0.846] (0.8290) | 0.9276 | 0.7394 | n/a | shrunk |
| editorial_format | micro_f1 | B+ | 0.8259 [0.808, 0.843] (0.8179) | 0.9419 | 0.7215 | n/a | shrunk |
| editorial_format | micro_f1 | C1 | 0.8633 [0.847, 0.879] (0.8607) | 0.9580 | 0.7791 | n/a | shrunk |
| intent | macro_f1 | A | 0.7573 [0.735, 0.778] (0.7573) | 0.8772 | 0.6662 | 0.0160 |  |
| intent | macro_f1 | B | 0.7624 [0.738, 0.781] (0.7582) | 0.8773 | 0.6853 | 0.0122 |  |
| intent | macro_f1 | B+ | 0.7474 [0.723, 0.769] (0.7406) | 0.8692 | 0.6571 | 0.0103 |  |
| intent | macro_f1 | C1 | 0.7914 [0.771, 0.809] (0.7914) | 0.8960 | 0.7307 | 0.0146 |  |
| commercial_intent | macro_f1 | A | 0.7425 [0.677, 0.800] (0.7482) | 0.8591 | 0.6968 | 0.0041 | M4 C1_disclosure |
| commercial_intent | macro_f1 | B | 0.6821 [0.622, 0.737] (0.6684) | 0.7035 | 0.5806 | 0.0079 | M4 C1_disclosure |
| commercial_intent | macro_f1 | B+ | 0.7046 [0.650, 0.753] (0.7139) | 0.6810 | 0.6167 | 0.0075 | M4 C1_disclosure |
| commercial_intent | macro_f1 | C1 | 0.7170 [0.669, 0.770] (0.7213) | 0.8858 | 0.6534 | 0.0170 | M4 C1_disclosure |
| language | macro_f1 | A | 0.7381 [0.699, 0.775] (0.7381) | 0.7504 | 0.6991 | 0.0148 | M4 L_other_indic |
| language | macro_f1 | B | 0.7041 [0.656, 0.745] (0.6968) | 0.7225 | 0.6638 | 0.0131 | M4 L_other_indic |
| language | macro_f1 | B+ | 0.7058 [0.655, 0.747] (0.7066) | 0.8074 | 0.6683 | 0.0066 | M4 L_other_indic |
| language | macro_f1 | A char n-gram (Phase 5) | 0.7406 [0.703, 0.777] (0.7466) | 0.7359 | 0.7081 | 0.0099 | M4 L_other_indic |

## Selection — revised_D171 (≥ 5 posts/s)

| Dimension | Chosen | Primary | Before the ≤ 2-family rule | Best by metric | Notes |
|---|---|---|---|---|---|
| category | A (A) | 0.8869 | A (A) | A |  |
| subcategory | C1 (C) | 0.6577 | C1 (C) | C | C − A = +0.0306 [+0.0083, +0.0495] (significant); C − B = +0.0447 [+0.0242, +0.0642] (significant) |
| subject_tags | C1 (C) | 0.7404 | C1 (C) | C | C − A = +0.0211 [+0.0002, +0.0370] (significant); C − B = +0.0574 [+0.0445, +0.0719] (significant) |
| editorial_format | C1 (C) | 0.8633 | C1 (C) | C | C − A = +0.0251 [+0.0152, +0.0360] (significant); C − B = +0.0343 [+0.0253, +0.0439] (significant) |
| intent | C1 (C) | 0.7914 | C1 (C) | C | C − A = +0.0340 [+0.0193, +0.0500] (significant); C − B = +0.0290 [+0.0166, +0.0415] (significant) |
| commercial_intent | A (A) | 0.7425 | A (A) | A |  |
| language | A char n-gram (Phase 5) (A) | 0.7406 | B+ (B) | A | A: platform regression > 3 F1 vs B on ['instagram'] |

Families used before the ≤ 2 rule: A, B, C.
Two-family resolution (total primary-metric loss vs the choice before the rule; negative = a gain, when the rule removes a simpler family that had won a tie): A+C -0.0348; B+C 0.0507; A+B 0.1108
- **Flag:** language: A char n-gram (Phase 5) is 0.0715 below B+ on instagram (> 0.03; B+ is outside the chosen families)

## Selection — original_D166 (≥ 25 posts/s)

| Dimension | Chosen | Primary | Before the ≤ 2-family rule | Best by metric | Notes |
|---|---|---|---|---|---|
| category | A (A) | 0.8869 | A (A) | A | B: throughput 22.4 < 25.0 posts/s; C: throughput 13.2 < 25.0 posts/s |
| subcategory | A (A) | 0.6271 | A (A) | A | B: throughput 22.4 < 25.0 posts/s; C: throughput 13.2 < 25.0 posts/s |
| subject_tags | A (A) | 0.7193 | A (A) | A | B: throughput 22.4 < 25.0 posts/s; C: throughput 13.2 < 25.0 posts/s |
| editorial_format | A (A) | 0.8382 | A (A) | A | B: throughput 22.4 < 25.0 posts/s; C: throughput 13.2 < 25.0 posts/s |
| intent | A (A) | 0.7573 | A (A) | A | B: throughput 22.4 < 25.0 posts/s; C: throughput 13.2 < 25.0 posts/s |
| commercial_intent | A (A) | 0.7425 | A (A) | A | B: throughput 22.4 < 25.0 posts/s; C: throughput 13.2 < 25.0 posts/s |
| language | A char n-gram (Phase 5) (A) | 0.7406 | A char n-gram (Phase 5) (A) | A | B: throughput 22.4 < 25.0 posts/s |

Families used before the ≤ 2 rule: A.

## Language flag check: A char n-gram (M4) vs B+ (M4) by Instagram provenance

Macro-F1 [95% CI]; paired creator bootstrap (1000 resamples) of A char n-gram (Phase 5) − B+.

| Slice | Posts | Creators | A char n-gram (Phase 5) | B+ | Difference [95% CI] | Significant |
|---|---|---|---|---|---|---|
| Instagram, public (real) | 371 | 13 | 0.5822 [0.395, 0.817] | 0.5285 [0.453, 0.706] | +0.0537 [-0.0838, +0.1979] | no |
| Instagram, synthetic | 5591 | 190 | 0.9730 [0.917, 1.000] | 0.9395 [0.857, 0.991] | +0.0335 [-0.0305, +0.1158] | no |
| YouTube (all public) | 10348 | 219 | 0.7081 [0.670, 0.746] | 0.6683 [0.618, 0.713] | +0.0398 [+0.0109, +0.0737] | yes |

Per-label F1 on all Instagram (A char n-gram (Phase 5) / B+): english 0.994 / 0.982, hinglish 0.998 / 0.973, hindi 0.146 / 0.425, other_indian_languages_and_dialects 0.805 / 0.849, unclear 0.000 / 0.000.

The pooled-Instagram gap comes from **hindi**: 34 Instagram validation posts from 3 creators (30 from one creator), all public. Within each provenance slice A char n-gram (Phase 5) is not worse than B+. On YouTube, where hindi has 1908 posts from 113 creators, A char n-gram (Phase 5) is better overall (+0.0398, significant). Conclusion: **keep A + C (public-Instagram difference not significant)**. Limitation: Devanagari Hindi on Instagram rests on very few creators, and the synthetic-Instagram difference (+0.0335, not significant) only covers synthetic captions.

## Refit platform (D124)

Commit `8679910`, AMD EPYC 7B12, 8 cores, 54.8 GB, no GPU; Python 3.13.18, scikit-learn 1.6.1, torch 2.6.0+cu124; 23 runs started 2026-11-27T18:13–2026-11-27T19:49 UTC. Restored from the runs' env files and the original record read before it was overwritten (evidence listed in the record). The throughput sessions' platform files are kept as supplementary entries.

## C1: CPU (fp32, bundle) vs GPU (fp16, original run)

Headline mean primary: CPU 0.7704, GPU 0.7703.

| Head | Top-1 agreement | Max |Δ score| |
|---|---|---|
| category | 1.0000 | 0.0020 |
| subcategory | 0.9999 | 0.0018 |
| subject_tags | 0.9998 | 0.0025 |
| editorial_format | 0.9998 | 0.0025 |
| intent | 0.9998 | 0.0015 |
| commercial_intent | 0.9999 | 0.0018 |

## Notes

- Language char n-gram model: 0.7406 on the refit platform vs 0.7466 earlier (D119-type platform effect, D170); selection uses the refit value.
- ECE applies to single-label heads (calibrated by temperature); tags / formats use their decision rule (D141) and have no ECE limit.
- C1's tag / format rule is recomputed on C1 (D141's C winners were measured on C2).
- Earlier tag / format values (in brackets) used per-label thresholds; the refit values use each system's D141 rule, hence the higher numbers.
- The refit ran at commit 8679910 (see Refit platform); `platform.json` on Drive was later overwritten by a throughput session that kept the old module in memory.
