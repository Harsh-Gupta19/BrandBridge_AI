# Pair judge: one-time test check (Stage 4)

This is the check of the frozen judge (prompt v2, decision M13) against the human test labels
(`pairs-v1-human`), under the pass rule M14 that was fixed before any rating. Aggregates only.
The human raters are pseudonymised as H1–H5.

## Procedure

1. M14 was recorded before any test pair was rated.
2. The 589 test pairs with at least 2 distinct human raters (50 campaigns, 517 creators) were
   selected by keys and rater counts only. No rating column was read.
3. The judge rated them once, with prompt v2 (`2d57dfd7…d448b`), in 24 shuffled blind batches,
   with no repeats. Every batch passed `validate_batch` and the check that no card is missing.
4. The ratings file was sealed (SHA-256
   `cd0483732c0ad2b26e20a088060895d59b87b2d685c13dbd3d818dc38c9e8bf0`, 2026-11-29 10:58 UTC).
   The comparing script checks the seal before it reads any human rating.
5. Comparison: one run, with a campaign bootstrap (2,000 resamples, percentile 95% CIs).

The judge's test ratings are kept in private files only. They are not in `pair_labels`.

## Result: PASS on both sides

| Side | Human-vs-human QWK | Judge mean QWK | Judge − human (95% CI) | Human within-1 | Judge within-1 | Judge − human (95% CI) | Pass |
|---|---|---|---|---|---|---|---|
| Brand | 0.172 [0.065, 0.258] | 0.403 [0.316, 0.461] | [+0.123, +0.331] | 70.1% [64.5, 75.1] | 83.3% [79.5, 86.6] | [+7.3, +19.4] pts | yes |
| Creator | 0.286 [0.182, 0.375] | 0.370 [0.274, 0.445] | [+0.000, +0.159] | 78.4% [73.8, 82.7] | 82.8% [78.7, 86.6] | [+0.7, +7.9] pts | yes |

The rule requires judge ≥ human − 0.05 for kappa and judge ≥ human − 5 points for within-1.
There are 603 human rater pairs on the 589 pairs; some pairs have three raters. The
human-vs-human values equal the Stage 1 inventory.

## By M03 change of `preferred_models` (a creator-side fact the human raters did not see)

| Subgroup | Pairs | Side | Human QWK | Judge QWK | Judge − human (95% CI) | Human within-1 | Judge within-1 | Pass |
|---|---|---|---|---|---|---|---|---|
| Changed in M03 | 310 | Brand | 0.142 | 0.416 | [+0.145, +0.379] | 67.2% | 83.1% | yes |
| | | Creator | 0.333 | 0.372 | [−0.074, +0.159] | 80.6% | 84.1% | yes |
| Unchanged | 279 | Brand | 0.203 | 0.384 | [+0.032, +0.333] | 73.5% | 83.5% | yes |
| | | Creator | 0.231 | 0.362 | [+0.007, +0.240] | 76.0% | 81.2% | yes |

The judge's agreement with the humans is about the same in both subgroups. On the creator side
for changed creators, the CI of the kappa difference includes 0, so the judge's lead there is not
certain.

## Per human rater (judge vs that rater)

| Rater | Pairs | Brand QWK | Brand within-1 | Brand exact | Creator QWK | Creator within-1 | Creator exact |
|---|---|---|---|---|---|---|---|
| H1 | 194 | 0.403 | 85.1% | 38.1% | 0.331 | 82.0% | 41.8% |
| H2 | 175 | 0.576 | 90.9% | 44.6% | 0.398 | 84.0% | 38.9% |
| H3 | 258 | 0.317 | 77.1% | 22.1% | 0.101 | 75.6% | 29.1% |
| H4 | 489 | 0.254 | 76.5% | 35.2% | 0.619 | 95.5% | 54.8% |
| H5 | 69 | 0.463 | 87.0% | 29.0% | 0.400 | 76.8% | 36.2% |

Agreement varies a lot between raters. The judge agrees least with H3 on the creator side and
with H4 on the brand side. H4 rated the most pairs, so H4 has the largest weight in the
human-vs-human pooled statistic, while the judge's mean gives each rater equal weight (M14).

## Limits

- The human raters saw the cards as they were when they labelled. The judge saw today's data,
  which includes M02 (deal model) and M03 (preferred deals). The subgroup table shows no large
  effect from M03.
- The judge mean weights the five raters equally, and H5 rated only 69 pairs.
- Passing means the judge agrees with the humans at least as well as they agree with each other.
  The humans agree only modestly (brand kappa 0.17), so this is a low bar, not proof of accuracy.

## Judge ratings used

919 in total (Stage 3: 330; Stage 4: 589), out of a budget of about 2,000 (hard cap 2,100).
