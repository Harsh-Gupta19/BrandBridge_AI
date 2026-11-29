# Matching experiment: pre-registration (29 Nov 2026)
Dataset: matching-pairs v1 (M18). Validation = v4-val + v5-val (v5 EXCLUDED pairs never used). Test = human
labels (pairs-v1-human averaged + pairs-v2-human-adj), read once in Phase 8. Plan: phases 0–9 with gates.
## Questions
- MQ1 Content on vs off with scoring-v2 frozen. H: near zero. Descriptive.
- MQ2 Content generations old (Output01/02/03) / new (C1 + A) / oracle (gold labels, validation only), brand
  weights refit for each. H: new >= old; oracle > new. New kept over old only if the paired CI excludes 0;
  oracle is a reference, never selected. Also: profile accuracy (predicted vs gold: top niche, category-share,
  sponsored-share and language-share error) for in-sample vs clean creators.
- MQ3 category_fit from profile categories vs content summary vs a mix. Adopted only if better and no side
  drops.
- MQ4 Learned brand-side weights with content on, all 4 objectives (per objective if >= 150 labels, else
  pooled with objective terms) vs scoring-v2. Adopted if the paired CI excludes 0.
- MQ5 Learned creator-side weights vs hand weights (train on v4; v4 + v5 as a variant; values_fit and
  brand_pref fixed: no information). Adopted if the paired CI excludes 0; the gate threshold is re-checked
  afterwards on creator-side labels.
- MQ6 Combination: harmonic (default), product, minimum, weighted mean. Harmonic stays unless another beats
  it significantly.
- MQ7 Pointwise logistic regression vs pairwise LambdaMART (within campaign, within label source); training
  on v4 vs v4 + v5. Ties go to logistic regression on v4.
- MQ8 Descriptive: one-feature ablations; thresholds (gate 0.5, cosine rescale 0.70–0.92, sponsored
  tolerance 0.35); false exclusions per rule; slices (objective, vertical, follower band, platform); rater
  bias (leniency per rater and source; judge vs humans, mean signed difference); stage timings.
  Recommendations only.
## Metrics and views
Headline: mutual NDCG@5 (mutual = lower of the two side ratings); also brand and creator NDCG@5, mismatch@5,
exposure@5 by follower band, coverage, gate pass rate. Every result per source (v4-val, v5-val) and
combined, in three views: all pairs, in-sample creators (content models trained on them), clean creators
(never trained on). In-sample vs clean is indicative (different creators); profile accuracy against gold is
the direct evidence. Campaign bootstrap: 1,000 resamples on validation, 2,000 on test; paired differences on
shared resamples. Campaigns without a positive are dropped from that NDCG and counted. Noise ceiling:
human-vs-human NDCG@5 on the double-rated test pairs.
## Selection rule
Tested in order MQ2 -> MQ3 -> MQ4 -> MQ5 -> MQ6 -> MQ7. A change is adopted only if, on combined validation,
the paired 95% CI of mutual NDCG@5 excludes 0, the point estimate is not lower on either source, and neither
side's NDCG@5 drops significantly; otherwise the simpler choice stays (content off < on; profile < content
category_fit; hand < learned; harmonic default; logistic regression < LambdaMART; v4 < v4 + v5). The final
configuration is written as a hashed selection record, then confirmed once on the human test against the
reproduced E5b-brand, in the three views, against the averaged ratings and each human rater, with the noise
ceiling beside it. No re-selection afterwards.
## Data rules
Held-out creators never in train or validation. Content-understanding test labels never read (oracle on
validation only). Judge test ratings never used. v5 EXCLUDED pairs never used. Production files not edited.
Only questions the available labels can decide are run (diversity re-ranking, shortlist analysis and
fine-fit features are deferred). Every deviation is a dated M-number.
## Cut order if short of time
Cold start, rationale mining, Sr calibration, then the v4 + v5 training variant. Never the protocol, the
baselines or the one-time test.
