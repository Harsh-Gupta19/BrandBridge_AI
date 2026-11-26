# Machine Learning Roadmap

**Content models (Output01 / Output02 / Output03, Mohit's):** what they predict, how they run
and how they are activated: [content-models.md](content-models.md).

**Content understanding experiment (research only; production untouched):** classifying captions
into seven dimensions with taxonomy `1.1-draft`:
[content-understanding/PLAN.md](content-understanding/PLAN.md).

The future recommendation system will compare:

- Logistic Regression
- Random Forest
- XGBoost

Potential features:

- `category_similarity`
- `audience_match`
- `country_match`
- `platform_match`
- `budget_match`
- `engagement_rate`
- `follower_score`
- `semantic_similarity`
- `creator_reliability`

Phase 1 does not train a model, select final weights, or expose recommendations as production behavior.

The creator-level train / validation / test split used for model work (frozen; new creators never
join it): [creator-splits.md](creator-splits.md).
