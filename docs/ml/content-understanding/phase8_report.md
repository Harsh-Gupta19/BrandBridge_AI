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

Pending: the C-p8 GPU run and the vector extraction.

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
