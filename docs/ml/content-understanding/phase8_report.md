# Phase 8 — extensibility (validation)

Held-out labels: `food_and_cooking__restaurants_and_eating_out` (subcategory), `street_food` (tag), `comparison` (format). Hidden from training (subcategory → its parent's `_other`; tag / format removed), validation keeps its gold. Added back with k examples from k distinct creators (5 repeats): zero-shot (definition, k = 0), prototype (subcategory: nearest class mean among the predicted category's children), head update on stored vectors, full retrain (upper bound = the existing model). Primary: average precision of the new label (threshold-free); F1 secondary. Label lifecycle and versioning: [label_lifecycle.md](label_lifecycle.md).

## Adding a label back — B

### food_and_cooking__restaurants_and_eating_out (subcategory; probe, 266 validation posts)

Without the label: old-label macro-F1 0.6147. Full retrain (upper bound): **AP 0.923**, F1 0.873, old-label macro-F1 0.6198.

Average precision of the new label (primary; mean ± SD over 5 repeats):

| Method | k = 0 | k = 5 | k = 10 | k = 20 | k = 50 | k = 100 |
|---|---|---|---|---|---|---|
| zero shot | 0.259 ± 0.000 | — | — | — | — | — |
| prototype | — | 0.573 ± 0.048 | 0.607 ± 0.084 | 0.741 ± 0.024 | 0.768 ± 0.034 | 0.787 ± 0.023 |
| head update | — | 0.335 ± 0.080 | 0.370 ± 0.120 | 0.691 ± 0.021 | 0.801 ± 0.018 | 0.839 ± 0.018 |

F1 (secondary; subcategory = the method's own decision, tags / format = 2-fold creator cross-fitted thresholds on validation — optimistic for few-shot) · interference (old-label macro-F1) · seconds per fit:

| Method | k = 0 | k = 5 | k = 10 | k = 20 | k = 50 | k = 100 |
|---|---|---|---|---|---|---|
| zero shot | F1 0.000 · old 0.6147 · 0.1s | — | — | — | — | — |
| prototype | — | F1 0.274 · old 0.6148 · 0.1s | F1 0.327 · old 0.6148 · 0.1s | F1 0.500 · old 0.6149 · 0.1s | F1 0.556 · old 0.6151 · 0.1s | F1 0.592 · old 0.6152 · 0.1s |
| head update | — | F1 0.000 · old 0.6139 · 5.4s | F1 0.000 · old 0.6136 · 7.0s | F1 0.003 · old 0.6162 · 7.5s | F1 0.113 · old 0.6132 · 5.3s | F1 0.082 · old 0.6110 · 4.9s |

### street_food (subject_tags; mlp, 128 validation posts)

Without the label: old-label macro-F1 0.6544. Full retrain (upper bound): **AP 0.850**, F1 0.798, old-label macro-F1 0.6494.

Average precision of the new label (primary; mean ± SD over 5 repeats):

| Method | k = 0 | k = 5 | k = 10 | k = 20 | k = 50 | k = 100 |
|---|---|---|---|---|---|---|
| zero shot | 0.203 ± 0.000 | — | — | — | — | — |
| prototype | — | 0.441 ± 0.115 | 0.581 ± 0.074 | 0.541 ± 0.160 | 0.596 ± 0.050 | 0.584 ± 0.034 |
| head update | — | 0.510 ± 0.133 | 0.580 ± 0.091 | 0.611 ± 0.113 | 0.710 ± 0.017 | 0.738 ± 0.009 |

F1 (secondary; subcategory = the method's own decision, tags / format = 2-fold creator cross-fitted thresholds on validation — optimistic for few-shot) · interference (old-label macro-F1) · seconds per fit:

| Method | k = 0 | k = 5 | k = 10 | k = 20 | k = 50 | k = 100 |
|---|---|---|---|---|---|---|
| zero shot | F1 0.277 · old 0.6544 · 0.0s | — | — | — | — | — |
| prototype | — | F1 0.440 · old 0.6544 · 0.0s | F1 0.556 · old 0.6544 · 0.0s | F1 0.516 · old 0.6544 · 0.0s | F1 0.600 · old 0.6544 · 0.0s | F1 0.560 · old 0.6544 · 0.0s |
| head update | — | F1 0.501 · old 0.6533 · 20.7s | F1 0.564 · old 0.6541 · 21.7s | F1 0.585 · old 0.6531 · 19.6s | F1 0.675 · old 0.6535 · 18.7s | F1 0.669 · old 0.6545 · 20.4s |

### comparison (editorial_format; mlp, 334 validation posts)

Without the label: old-label macro-F1 0.7623. Full retrain (upper bound): **AP 0.876**, F1 0.815, old-label macro-F1 0.7583.

Average precision of the new label (primary; mean ± SD over 5 repeats):

| Method | k = 0 | k = 5 | k = 10 | k = 20 | k = 50 | k = 100 |
|---|---|---|---|---|---|---|
| zero shot | 0.089 ± 0.000 | — | — | — | — | — |
| prototype | — | 0.316 ± 0.087 | 0.347 ± 0.149 | 0.412 ± 0.090 | 0.420 ± 0.074 | 0.415 ± 0.046 |
| head update | — | 0.033 ± 0.004 | 0.054 ± 0.015 | 0.068 ± 0.014 | 0.311 ± 0.151 | 0.547 ± 0.104 |

F1 (secondary; subcategory = the method's own decision, tags / format = 2-fold creator cross-fitted thresholds on validation — optimistic for few-shot) · interference (old-label macro-F1) · seconds per fit:

| Method | k = 0 | k = 5 | k = 10 | k = 20 | k = 50 | k = 100 |
|---|---|---|---|---|---|---|
| zero shot | F1 0.142 · old 0.7623 · 0.0s | — | — | — | — | — |
| prototype | — | F1 0.337 · old 0.7623 · 0.0s | F1 0.407 · old 0.7623 · 0.0s | F1 0.422 · old 0.7623 · 0.0s | F1 0.431 · old 0.7623 · 0.0s | F1 0.421 · old 0.7623 · 0.0s |
| head update | — | F1 0.065 · old 0.7622 · 12.7s | F1 0.105 · old 0.7586 · 13.1s | F1 0.127 · old 0.7592 · 11.0s | F1 0.351 · old 0.7607 · 11.1s | F1 0.502 · old 0.7592 · 11.4s |

## Adding a label back — C

### food_and_cooking__restaurants_and_eating_out (subcategory; linear probe on C vectors, 266 validation posts)

Without the label: old-label macro-F1 0.6460. Full retrain (upper bound): **AP 0.940**, F1 0.860, old-label macro-F1 0.6534.

Average precision of the new label (primary; mean ± SD over 5 repeats):

| Method | k = 0 | k = 5 | k = 10 | k = 20 | k = 50 | k = 100 |
|---|---|---|---|---|---|---|
| zero shot | 0.150 ± 0.000 | — | — | — | — | — |
| prototype | — | 0.611 ± 0.076 | 0.698 ± 0.082 | 0.774 ± 0.021 | 0.828 ± 0.035 | 0.836 ± 0.039 |
| head update | — | 0.736 ± 0.050 | 0.698 ± 0.066 | 0.775 ± 0.036 | 0.853 ± 0.016 | 0.846 ± 0.025 |

F1 (secondary; subcategory = the method's own decision, tags / format = 2-fold creator cross-fitted thresholds on validation — optimistic for few-shot) · interference (old-label macro-F1) · seconds per fit:

| Method | k = 0 | k = 5 | k = 10 | k = 20 | k = 50 | k = 100 |
|---|---|---|---|---|---|---|
| zero shot | F1 0.000 · old 0.6456 · 0.1s | — | — | — | — | — |
| prototype | — | F1 0.345 · old 0.6461 · 0.1s | F1 0.540 · old 0.6458 · 0.1s | F1 0.609 · old 0.6460 · 0.1s | F1 0.691 · old 0.6462 · 0.1s | F1 0.718 · old 0.6467 · 0.1s |
| head update | — | F1 0.020 · old 0.6475 · 3.3s | F1 0.019 · old 0.6481 · 2.8s | F1 0.008 · old 0.6466 · 3.0s | F1 0.090 · old 0.6515 · 2.3s | F1 0.131 · old 0.6512 · 2.2s |

### street_food (subject_tags; linear probe on C vectors, 128 validation posts)

Without the label: old-label macro-F1 0.7070. Full retrain (upper bound): **AP 0.891**, F1 0.829, old-label macro-F1 0.7064.

Average precision of the new label (primary; mean ± SD over 5 repeats):

| Method | k = 0 | k = 5 | k = 10 | k = 20 | k = 50 | k = 100 |
|---|---|---|---|---|---|---|
| zero shot | 0.239 ± 0.000 | — | — | — | — | — |
| prototype | — | 0.412 ± 0.168 | 0.658 ± 0.071 | 0.584 ± 0.170 | 0.682 ± 0.035 | 0.638 ± 0.031 |
| head update | — | 0.077 ± 0.026 | 0.136 ± 0.056 | 0.586 ± 0.143 | 0.741 ± 0.040 | 0.783 ± 0.011 |

F1 (secondary; subcategory = the method's own decision, tags / format = 2-fold creator cross-fitted thresholds on validation — optimistic for few-shot) · interference (old-label macro-F1) · seconds per fit:

| Method | k = 0 | k = 5 | k = 10 | k = 20 | k = 50 | k = 100 |
|---|---|---|---|---|---|---|
| zero shot | F1 0.337 · old 0.7070 · 0.0s | — | — | — | — | — |
| prototype | — | F1 0.383 · old 0.7070 · 0.0s | F1 0.630 · old 0.7070 · 0.0s | F1 0.546 · old 0.7070 · 0.0s | F1 0.653 · old 0.7070 · 0.0s | F1 0.619 · old 0.7070 · 0.0s |
| head update | — | F1 0.156 · old 0.7070 · 7.4s | F1 0.186 · old 0.7070 · 6.2s | F1 0.579 · old 0.7070 · 7.4s | F1 0.684 · old 0.7070 · 8.1s | F1 0.715 · old 0.7077 · 6.2s |

### comparison (editorial_format; linear probe on C vectors, 334 validation posts)

Without the label: old-label macro-F1 0.7985. Full retrain (upper bound): **AP 0.892**, F1 0.830, old-label macro-F1 0.7967.

Average precision of the new label (primary; mean ± SD over 5 repeats):

| Method | k = 0 | k = 5 | k = 10 | k = 20 | k = 50 | k = 100 |
|---|---|---|---|---|---|---|
| zero shot | 0.274 ± 0.000 | — | — | — | — | — |
| prototype | — | 0.501 ± 0.029 | 0.521 ± 0.063 | 0.561 ± 0.024 | 0.550 ± 0.022 | 0.552 ± 0.018 |
| head update | — | 0.041 ± 0.008 | 0.073 ± 0.054 | 0.237 ± 0.262 | 0.554 ± 0.105 | 0.624 ± 0.045 |

F1 (secondary; subcategory = the method's own decision, tags / format = 2-fold creator cross-fitted thresholds on validation — optimistic for few-shot) · interference (old-label macro-F1) · seconds per fit:

| Method | k = 0 | k = 5 | k = 10 | k = 20 | k = 50 | k = 100 |
|---|---|---|---|---|---|---|
| zero shot | F1 0.370 · old 0.7985 · 0.0s | — | — | — | — | — |
| prototype | — | F1 0.510 · old 0.7985 · 0.0s | F1 0.566 · old 0.7985 · 0.0s | F1 0.592 · old 0.7985 · 0.0s | F1 0.559 · old 0.7985 · 0.0s | F1 0.569 · old 0.7985 · 0.0s |
| head update | — | F1 0.077 · old 0.7985 · 1.3s | F1 0.110 · old 0.7986 · 1.3s | F1 0.248 · old 0.7986 · 1.4s | F1 0.507 · old 0.7990 · 1.4s | F1 0.597 · old 0.7992 · 1.4s |

## Discovery

### Simulated: do the hidden labels form a cluster? (hidden-label B models)

| Hidden label | Pool posts | Label posts in validation | Pool coverage | Clusters | Noise share | Best cluster purity | Recall | Size |
|---|---|---|---|---|---|---|---|---|
| food_and_cooking__restaurants_and_eating_out | 2381 | 266 | 0.89 | 35 | 0.41 | 1.00 | 0.21 | 51 |
| street_food | 1618 | 128 | 0.51 | 24 | 0.56 | 1.00 | 0.51 | 33 |
| comparison | 1916 | 334 | 0.19 | 31 | 0.49 | 0.12 | 0.08 | 42 |

### Real: candidate topics (full B subcategory model; pool 1678 posts, noise share 0.53)

Counts and keywords only (words used by ≥ 5 creators); example texts are on the private Drive.

Only clusters meeting the lifecycle threshold (≥ 15 posts from ≥ 5 creators, `label_lifecycle.md`) are listed: 8 of 30; the others come from 1–4 creators (style, not topic) and are counted only.

| Cluster | Posts | Creators | Top predicted subcategory | YouTube share | Keywords |
|---|---|---|---|---|---|
| 17 | 63 | 9 | travel__destinations_and_travel_vlogs | 1.00 | travel, girl, these, tour, tourist, meeting, love, watch, guide, phone |
| 5 | 52 | 19 | comedy__comedy_other | 0.00 | tag, who, someone, drops, yahi, bas, during, says, which, har |
| 2 | 43 | 15 | comedy__comedy_other | 0.00 | filmed, bloopers, laughed, week, shoot, than, sach, batana, aisa, karte |
| 28 | 41 | 7 | health_and_wellness__yoga_and_meditation | 1.00 | yoga, health, healthy, blood, free, telugu, lose, control, join, exercise |
| 24 | 33 | 5 | tech_and_gadgets__tech_help_and_troubleshooting | 1.00 | tech, maine, whatsapp, technology, bataya, find, tube, android, mobile, review |
| 0 | 22 | 9 | travel__travel_other | 0.00 | muddy, survived, flights, again, travelling, trek, never, without, train, user |
| 1 | 15 | 13 | travel__travel_other | 0.07 | flew, legroom, arrival, smooth, itinerary, next, post, time, check, user |
| 3 | 15 | 12 | comedy__comedy_other | 0.00 | relatable, rate, scale, yahi, bas, har, baar, hota, रहिए, देते |

### Staged subject-tag candidates rediscovered

**Pending — rerun when the database is up (Phase 10, D159).** The list of the 26 staged subject tags was not found in the repository, `.local/` or the post-freeze dump; `discovery.py --candidates <list.json>` reruns the check.

## Addendum (Phase 9, D166) — balanced head update for the new subcategory

The plain head update ranked the new subcategory well (AP) but almost never predicted it (F1 near 0). Balanced: sqrt-inverse-frequency class weights as before, then the k new rows are rescaled so the new class's total training weight equals the average class's. Same examples, k and 5 repeats. Not a selection input.

| System | Method | k = 5 | k = 10 | k = 20 | k = 50 | k = 100 |
|---|---|---|---|---|---|---|
| B | plain AP | 0.335 ± 0.080 | 0.370 ± 0.120 | 0.691 ± 0.021 | 0.801 ± 0.018 | 0.839 ± 0.018 |
| B | plain F1 | 0.000 ± 0.000 | 0.000 ± 0.000 | 0.003 ± 0.004 | 0.113 ± 0.088 | 0.082 ± 0.090 |
| B | balanced AP | 0.607 ± 0.058 | 0.712 ± 0.081 | 0.770 ± 0.054 | 0.856 ± 0.025 | 0.854 ± 0.017 |
| B | balanced F1 | 0.073 ± 0.037 | 0.148 ± 0.086 | 0.275 ± 0.070 | 0.412 ± 0.069 | 0.554 ± 0.034 |
| B | balanced old-label macro-F1 | 0.6164 | 0.6136 | 0.6125 | 0.6160 | 0.6158 |
| C | plain AP | 0.736 ± 0.050 | 0.698 ± 0.066 | 0.775 ± 0.036 | 0.853 ± 0.016 | 0.846 ± 0.025 |
| C | plain F1 | 0.020 ± 0.021 | 0.019 ± 0.017 | 0.008 ± 0.006 | 0.090 ± 0.030 | 0.131 ± 0.058 |
| C | balanced AP | 0.736 ± 0.042 | 0.726 ± 0.035 | 0.789 ± 0.034 | 0.831 ± 0.027 | 0.849 ± 0.041 |
| C | balanced F1 | 0.113 ± 0.075 | 0.120 ± 0.051 | 0.198 ± 0.042 | 0.405 ± 0.046 | 0.534 ± 0.049 |
| C | balanced old-label macro-F1 | 0.6500 | 0.6518 | 0.6484 | 0.6514 | 0.6505 |
