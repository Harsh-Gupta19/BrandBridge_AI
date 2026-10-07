# ML Module

The recommendation system will compare Logistic Regression, Random Forest, and XGBoost models.

Planned features include:

- `category_similarity`
- `audience_match`
- `country_match`
- `platform_match`
- `budget_match`
- `engagement_rate`
- `follower_score`
- `semantic_similarity`
- `creator_reliability`

No final scoring weights are hardcoded in Phase 1. Experiments should live in notebooks or training modules before production APIs consume them.

## Text embedding integration

`embedding_models/` contains individual BGE, multilingual E5 and Qwen3 adapters.
`embedding_worker/` manages caption/bio chunking, persistence, resume and run reports.
`embedding_review/` handles retrieval evidence and human evaluation separately.
See [the operational guide](../../../docs/text-embeddings.md).
