# Content clusters and reciprocal scoring

How the content models' outputs reach matching: what is built on this branch and what is still to
build. Background: [../content_intelligence/ARCHITECTURE.md](../content_intelligence/ARCHITECTURE.md);
the eligibility rules that run first: [README.md](README.md).

## Built

| Piece | Where | What it does |
|---|---|---|
| Creator summary | `creator_profiles.content_analysis["output01"]`, `app/services/content_signals.py` | Category, language and commercial shares, content areas, `sufficient_support`; stale reasons |
| Matching guard | `ContentSignalsService.matching_summary()` | Returns the summary only if every model it came from is active; otherwise matching treats the creator as having no summary |
| Content clusters | `creator_content_clusters`, `app/services/content_clusters.py`, `scripts/content_intelligence.py build-clusters --role passage\|query` | One centroid per content area (at most 4) with the pinned E5 encoder; role and encoder recorded; three exemplar posts each |
| Cluster lookup | `ContentIntelligenceRepository.cluster_similarities()` | Exact cosine of one campaign vector against the current Output01 clusters of the given eligible creators (no ANN needed: at most 4 per creator) |
| Category crosswalk | `app/ml/content/output01_crosswalk.json`, `crosswalk.py` | Output01 category ids ↔ the app's 12 category ids (one-to-many, gaps allowed) |
| Scoring functions | `app/ml/inference/reciprocal.py` (pure functions, unit-tested in `tests/unit/test_content_signals_v2.py`) | `semantic_fit`, `brand_side` (Sb), `authenticity`, `creator_side` (Sc), `reciprocal` (harmonic Sr), `passes_creator_gate` |

`semantic_fit` = 0.60 × best cluster (rescaled cosine 0.70–0.92 → 0–1, damped for a share under
40 %) + 0.25 × overall creator similarity + 0.15 × the creator's share of posts in the campaign's
categories. Sb blends ml, semantic, reach, engagement and budget by campaign objective
(`SCORING_PROFILES`; without an active ranker the ml weight is redistributed) and multiplies by an
authenticity factor from `sponsored_share` (1.0 up to 35 % sponsored, down to 0.7). Sc combines
category fit, pay fit, model match, values fit, workload fit and brand fit; a creator's hard boundary
caps it at 0.2. Sr is the harmonic mean; a campaign with Sc below 0.5 is not shown to the creator.
**Every weight is a hypothesis to validate on `pair_labels`.**

## Still to build

- **Wiring:** the creator Opportunities service (`app/services/opportunity.py`, Mayank's) uses its
  own rule-based two-sided fit and harmonic ranking; it does not call `reciprocal.py`, the
  clusters or the summary yet. Connecting them, and storing the components used in
  `match_scores.components`, is a later step (with Mayank).
- **Cluster role:** choose `passage` or `query` on the pair labels (ROC-AUC, NDCG@5) before
  building clusters for every creator (Prompt 4 in
  [../content_intelligence/RUNBOOK.md](../content_intelligence/RUNBOOK.md)).
- **Search text:** add the summary's content areas and top subject tags to the creator search text
  and rebuild creator vectors once (Prompt 5, Mayank's files).
- **Two-level matching:** retrieve with eligibility and the overall creator vector, then re-rank the
  retrieved creators with `cluster_similarities` and the scoring functions.
- **Activation first:** none of this uses model outputs until the models are active (Prompt 3).
- **Crosswalk gaps:** four Output01 categories have no app id, `other` maps to none, and
  `education_and_finance` maps to both education and finance; gaming could come back through a
  subcategory-level crosswalk (`other__gaming`).
- **Learned ranker:** `model_versions` task `match_ranker` stays the slot for a trained ranker; until
  one is active, Sb runs without the ml weight.
