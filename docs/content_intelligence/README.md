# Content intelligence (Output01, Output02, Output03) on the search and matching stack

Migration `0015_content_intelligence` comes straight after Mayank's `0014_search_representations`. It is one linear revision, with a single Alembic head.

## Models (unchanged, never retrained here)

| Output | Predicts | Stored as `output_type` |
|---|---|---|
| Output01 | category, subcategory, subject tags, editorial format (up to 2), intent | `OUTPUT01` |
| Output02 | commercial intent class, confidence band, sponsored candidate, probabilities | `COMMERCIAL_INTENT` |
| Output03 | language group, script, ISO codes | `LANGUAGE` |

**Encoder:** `intfloat/multilingual-e5-small@fd1525a9fd15316a2d503bf26ab031a61d056e98` (`app/core/content_policy.py`). It is the same pinned copy that search uses. Output01 encodes captions with the `query:` prefix; search documents use `passage:`. The two roles give different vectors, so every stored vector records its role.

## Storage

| Need | Where |
|---|---|
| Output01/02/03 results | `content_item_predictions`: one table, keyed by `output_type`. Each (post, output type, model version) has one current row, so a candidate model can run in shadow beside the active one. |
| Output02 needs the Output01 vector | `dependency_prediction_id`, set to NO ACTION |
| Post vectors | `content_item_embeddings`, with `embedding_role` (query or passage) and an HNSW index |
| A person's correction | `content_item_human_labels`: one field for one caption revision (`input_hash`). The newest current row wins. |
| Model registry | Main's `model_versions`, extended: `task`, `status`, approval gate, encoder and taxonomy columns. `model_version` widened to 512 characters. One active row per task. |
| Creator summary | `creator_profiles.content_analysis["output01"]`. It carries an input digest that shows when it is stale, and the keyword re-analysis on the setup screen keeps it. |
| Content areas for matching | `creator_content_clusters`: one row per Output01 category that passes `content_policy`. The centroid uses the pinned encoder, with its role recorded. |
| Work queue | A query: `items_without_prediction(model, output_type)`. Writes are idempotent per `input_hash`. |
| Review queue | A query: `review_sample(model)` |
| Score inputs | `match_scores.components`. It records the values used, never snapshot ids. |

**Nothing is written to `creator_content_items`.** That is repository rule 5: only the adapters write it. The only change there is `UNIQUE (id, creator_id)`, which the composite foreign keys need.

**Self-reported profile fields are never overwritten.**

## Rules

- **Foreign keys:**
  - posts and creators: CASCADE;
  - model versions: RESTRICT (retire a model, don't delete it);
  - reviewers and approvers: SET NULL;
  - the Output02 → Output01 dependency: NO ACTION.
- **History:**
  - **UPDATE:** `content_history_guard` rejects every update except `is_current` going from true to false, plus SET NULL of `labelled_by` or `prediction_id` on labels.
  - **DELETE:** allowed, so cascades and retention work.
- **Matching reads active models only.** Experiments pass model ids explicitly. Output02 cannot be activated while `metrics.validation_status = 'not_human_reviewed'`, and every content model needs `approved_at` and `validation_report_uri` before it is activated.
- **Retention:** `ContentRetentionService.prune` deletes:
  - rows that are not current and older than the cutoff;
  - rows of models retired before the cutoff.

  Rows a label points at, and Output01 rows a kept Output02 row depends on, always stay. It refuses to run while a worker holds the shared advisory lock.

## Supabase

`sql/0015_upgrade.sql`, `sql/0015_verify.sql` (16 checks) and `sql/0015_rollback.sql`.

- **Upgrade:** guarded and run as one transaction, with RLS on the new tables. It stops if any content table from earlier designs already exists, or if more than one model version is active.
- **Rollback:** refuses while any content data exists.
