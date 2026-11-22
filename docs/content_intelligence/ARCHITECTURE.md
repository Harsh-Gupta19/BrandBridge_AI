# Content intelligence — architecture

How posts become per-post labels, a creator summary and content clusters, and how matching will
use them. The three models (Output01 caption labels, Output02 commercial intent, Output03 language)
and their runtimes are Mohit's; this branch stores and uses their outputs on top of migration
`0015_content_intelligence`. Mohit's branch `feature/mohit-work-2026-11-12` is the reference and
will be closed without merging.

## Data flow

```mermaid
flowchart LR
    A[Platform adapters] -->|write| P[(creator_content_items)]
    P --> Q{Work queue query<br/>no current row, or<br/>caption revision changed}
    Q --> W[Worker<br/>scripts/content_intelligence.py worker]
    R[(model_versions<br/>candidate / active)] --> W
    W -->|Output01 in-process| O1[Output01 runtime<br/>E5 query: + heads]
    W -->|subprocess, OUTPUT02_PYTHON| O2[Output02 runtime]
    W -->|subprocess, OUTPUT03_PYTHON| O3[Output03 runtime]
    O1 -->|vector hand-off, same run| O2
    O1 & O2 & O3 --> S[ContentStorageService<br/>taxonomy-checked, idempotent]
    S --> CP[(content_item_predictions)]
    S --> CE[(content_item_embeddings<br/>role = query)]
    H[Review CSV / creator corrections] --> L[(content_item_human_labels)]
    CP & L --> SIG[ContentSignalsService]
    SIG --> SUM[(creator_profiles.content_analysis.output01)]
    SIG --> CL[ContentClusterService<br/>pinned E5, role passage or query]
    CL --> CC[(creator_content_clusters)]
    SUM --> API[GET /creators/id/content-analysis<br/>creator card]
    SUM & CC --> M[Matching: semantic_fit, Sb, Sc, harmonic Sr]
```

The worker is the only writer of the three content tables; the API only reads. Nothing writes to
`creator_content_items` (repository rule 5: adapters only).

## Tables

### The three new tables (0015)

| Table | One row is | Key rules |
|---|---|---|
| `content_item_predictions` | One model's output for one post and caption revision | One current row per (post, `output_type`, model version) (`uq_item_pred_current`); `output_type` OUTPUT01 / COMMERCIAL_INTENT / LANGUAGE; `status` COMPLETED / GATED / FAILED; a GATED Output01 row has label `unclear`; `decided_by` MODEL / RULE / MODEL_RULE / GATE_DEFAULT; Output02 rows carry `dependency_prediction_id` |
| `content_item_embeddings` | One stored post vector (384 floats) | One current row per (post, model version, `embedding_role`); role `query` or `passage`; HNSW index `ix_item_emb_vec` |
| `content_item_human_labels` | One person's correction of one field for one caption revision | One current row per (post, field, `input_hash`); `source` CREATOR / REVIEWER; fields CATEGORY, SUBCATEGORY, SUBJECT_TAGS, EDITORIAL_FORMAT, INTENT, COMMERCIAL_INTENT, LANGUAGE_GROUP, SCRIPT |

### Main's tables extended

| Table | Change |
|---|---|
| `model_versions` | `task` (match_ranker, output01_caption, output02_commercial_intent, output03_language), `status` (candidate / active / retired), `taxonomy_version`, `output_schema_version`, `encoder_name` / `encoder_revision`, `manifest_sha256`, `unavailable_label_ids`, approval (`approved_by`, `approved_at`, `validation_report_uri`), `activated_at` / `retired_at`; `model_version` widened to 512 characters; one active row per task (`uq_model_active_task`) |
| `creator_content_clusters` | `creator_id` (CASCADE), `representation_id` now optional (SET NULL), category / subcategory / taxonomy version, `label_source`, `model_version_id` (RESTRICT), `embedding_role`, encoder name and revision, recipe version, `source_hash`, mean confidence, top tag ids, exemplar post ids, `is_current`, `built_at`; one current row per (creator, label) |
| `creator_content_items` | `UNIQUE (id, creator_id)` (`uq_content_item_creator`) so every content row's `(content_item_id, creator_id)` foreign key proves the post belongs to that creator |

### Foreign keys and history

- Posts and creators: **CASCADE** (deleting a creator or post removes its predictions, vectors,
  labels and clusters).
- Model versions: **RESTRICT** (retire a model; a model with outputs cannot be deleted).
- Reviewers and approvers (`labelled_by`, `approved_by`) and a label's `prediction_id`: **SET NULL**.
- Output02 → Output01 (`dependency_prediction_id`): **NO ACTION** (a post delete still cascades;
  deleting an Output01 row a kept Output02 row needs is refused).
- **History guard** (`content_history_guard`, `BEFORE UPDATE` on the three tables): the only allowed
  update is `is_current` true → false, plus SET NULL of `labelled_by` / `prediction_id` on labels.
  New results are new rows; DELETE stays allowed for cascades and retention.

## Activation policy

- Models are registered as `candidate` (`register-models`). Activation is a separate, approved
  step: `status = 'active'` needs `approved_at` and `validation_report_uri`
  (`ck_model_activation_approved`), and Output02 cannot be active while
  `metrics.validation_status = 'not_human_reviewed'` (`ck_model_output02_reviewed`).
- **Matching reads active models only.** A creator summary may be computed from candidate models
  (the creator's preview card), but `ContentSignalsService.matching_summary()` returns it only if
  every model id in `summary["model_versions"]` is active (`usable_for_matching`); otherwise
  matching treats the creator as having no summary.

## Content-area rule (`app/core/content_policy.py`)

One rule shared by the summary, the clusters and matching (`POLICY_VERSION = content-policy-v1`):

- a content area is an Output01 category with at least **10 %** of the creator's completed posts
  and at least **3** posts; at most **4** areas are kept;
- below **10** completed Output01 posts there is too little evidence (`sufficient_support = false`;
  no clusters);
- `unclear` never forms an area.

## Encoder pin and E5 roles

- One encoder for Output01, search and clusters:
  `intfloat/multilingual-e5-small@fd1525a9fd15316a2d503bf26ab031a61d056e98`, weights SHA-256
  `1a55775f53449dac10a2bcbc312469fac40b96d53198c407081a831f81c98477`. The Output01 runtime checks
  its selection lock and frozen encoder constants against `content_policy`; the cluster builder
  refuses any other revision.
- Clusters use `PinnedContentEncoder` (`app/ml/inference/content_encoder.py`), a subclass of
  Mayank's `E5SearchEncoder` (his file is unchanged): revision from the encoder folder's
  `encoder_reference.json`, weights hash checked before loading.
- **Roles:** Output01 encodes captions as `query:`; search documents use `passage:`. Every stored
  vector and cluster records its `embedding_role`, and vectors of the other role are never reused.
- **Two environments, same weights:** `build-clusters` runs on `backend/.venv` (Python 3.13,
  torch 2.15, transformers 4.57); the worker on `.local/venvs/output01` (Python 3.12.16, torch
  2.6.0 CPU, transformers 4.48.3). On 5 test captions the two gave cosine 1.0000000 and identical
  Output01 labels.

## Clusters

`ContentClusterService.rebuild(creator)` plans one cluster per content area (`plan_clusters`),
takes each area's posts, encodes them with the chosen role (`passage`: re-encode the captions;
`query`: reuse the stored Output01 query vectors, no encoding), averages and normalises the
centroid and replaces the creator's current clusters in one transaction. A `source_hash` over
the plan, encoder, role and policy skips unchanged sets. Each cluster keeps its share, post count,
top subject tags and three exemplar post ids. Which role matching uses is decided in Prompt 4
(see [RUNBOOK.md](RUNBOOK.md)).

## Reciprocal scoring (`app/ml/inference/reciprocal.py`)

Pure functions (no database); every weight is a hypothesis to validate on `pair_labels`.

- **Semantic fit:** 0.60 × best cluster (rescaled cosine between the campaign vector and a
  cluster centroid, damped for a small share) + 0.25 × overall creator similarity + 0.15 × the
  creator's share of posts in the campaign's categories (via the Output01 → app crosswalk).
- **Brand side Sb:** profile-weighted blend of ml, semantic, reach, engagement and budget
  (`SCORING_PROFILES`; without an active ranker the ml weight is redistributed), multiplied by an
  authenticity factor from `sponsored_share`.
- **Creator side Sc:** category fit, pay fit, model match, values fit, workload fit, brand fit
  (`CREATOR_SIDE_WEIGHTS`); a hard boundary caps it at 0.2.
- **Reciprocal Sr:** harmonic mean of Sb and Sc; a campaign the creator would refuse
  (Sc below 0.5) never appears.

Status: the functions and their unit tests exist; wiring them into the opportunities and
recommendation services is still to build (see
[../matching/content-clusters-and-reciprocal-scoring.md](../matching/content-clusters-and-reciprocal-scoring.md)).

## Two-level matching (plan)

1. **Retrieve:** eligibility rules, then the creator's overall search vector (Mayank's
   `creator_representations`) against the campaign; in Prompt 5 the creator search text gains the
   content areas and top subject tags from the summary (only with `sufficient_support`).
2. **Re-rank:** for the retrieved, eligible creators, exact cosine of the campaign vector against
   their at most 4 current clusters (`ContentIntelligenceRepository.cluster_similarities`), then
   `semantic_fit`, Sb, Sc and Sr; the components are stored in `match_scores.components`.

## Decisions made while building

- **Gated Output01 rows** are stored with `decided_by = GATE_DEFAULT`, `label = 'unclear'`, no score.
- **Taxonomy version:** prediction rows store `1.1-draft`. Output01 predicts taxonomy v1.0 ids,
  which are unchanged in 1.1-draft (it only adds `unclear`); the model's own v1.0 is kept in
  `model_versions.metrics`.
- **Platforms:** Output01 (and so Output02) reads Instagram and YouTube posts only; other posts get
  the Language row only.
- **Staleness** (`ContentSignalsService.stale_reasons`, hashes only): `new_posts` (an
  Instagram/YouTube post without a current Output01 row), `waiting_for_reprocessing` (a post's
  `source_input_revision_v1` differs from its current Output01 row's `input_hash`),
  `correction_not_applied` (otherwise the stored digest differs from current predictions and labels).
- **Output02 band and sponsored candidate** are Mohit's rule, stored unchanged: a fired rule gives
  band `high` (or `low` for an Organic rule); otherwise an Organic top class is always band `low`
  (the band measures confidence in a *commercial* label), and another class is `high` / `medium`
  when its probability reaches that class's fitted threshold (precision targets 0.90 / 0.60),
  else falls back to Organic. `sponsored_candidate` is SPONSORED only for Brand-sponsored or
  Affiliate with band `high`.

## Open items

| # | Item | Owner / when |
|---|---|---|
| 1 | **Parity with Mohit's stored predictions** (CPU here vs his CUDA runs): cosine per post and label agreement per head on his export of 200 stored predictions. | Before Prompt 3 (model approval); does not block the PR |
| 2 | **Output01 training date:** the bundle records none. Phase 4 used the upper bound from commit `23a50f4d1b13354bbb50be53a287574c94344ac5` (2026-11-19), recorded as `trained_at_source = git_first_commit_upper_bound:<commit>`. | Mohit to confirm; Prompt 3 uses his date if given |
| 3 | **Search vectors on Supabase:** freeze v2 has 0 rows in `creator_representations`, `brand_representations` and `campaign_representations`. Run the same `encoder_revision` count on Supabase in Prompt 2. If it is also empty, proposal for Mayank: point `SEARCH_MODEL_PATH` at the pinned `fd1525a9` encoder folder before the first search index build. | Prompt 2 / Mayank |
| 4 | **Output01 input length:** in the freeze run Output01 truncated all 63 YouTube posts and most Instagram posts at 128 tokens. Freeze v2 stores no YouTube title, so those inputs are the description only; posts the app syncs put the title first in the caption (`backend/app/adapters/youtube/social_data_adapter.py`), so the title is in their input. Improvement: smarter truncation (e.g. keep the start of the description after the title). | Mohit (model item); no change now |
| 5 | **Bluesky creators** get Language only: no Output01 rows, no summary areas, no clusters. | Product decision |
| 6 | **Output02 SPONSORED is rule-only** with the staged thresholds (Brand-sponsored high and medium and Affiliate high are unattainable, 1.01), so `sponsored_share` is conservative. Matching must not use it while Output02 is a candidate (the summary is withheld then). | Mohit / Prompt 3 |
| 7 | **Hinglish read as Hindi:** Output03 labelled a romanised Hinglish caption `hindi` (0.62); its validation F1 for Hinglish is 0.53. | Mohit (model item) |
| 8 | **Crosswalk gaps** (`output01_crosswalk.json`): no app id for `music_and_dance`, `comedy`, `film_and_tv`, `spirituality_and_motivation`; `other → []`; `education_and_finance` maps to both `education` and `finance` (education-only creators also count for finance campaigns); gaming exists only as subcategory `other__gaming` — a later subcategory-level crosswalk (`other__gaming → gaming`, above a confidence threshold) could restore it. | Team |
| 9 | **Mohit to confirm the crosswalk.** | Mohit |
| 10 | **Creator deletion:** on `main`, `proposals` and `collaborations` reference `creator_profiles` without ON DELETE, so a creator with proposals cannot be deleted. Decide: delete with the creator, or keep agreements and anonymise. Not part of 0015. | Team decision |
| 11 | **Freeze image:** `splits.creator_role` (FK without ON DELETE) blocked a creator delete in the throwaway freeze container; a future freeze v3 needs a cascade or a documented removal step. | Data / freeze owner |
| 12 | **Occasional flake:** `tests/unit/test_global_search.py::test_creator_identity_does_not_change_global_relevance_or_write` failed once in the first run after the patch and passed in every run since; not reproduced on `main`. | Watch in CI |
| 13 | **Model releases on Azure Blob Storage:** `backend/scripts/fetch_models.py` is written and unit-tested with an in-memory store but has not been run against Azure; the models are not yet published there. | Team |
| 14 | **Worker hosting in production:** the worker needs its own environment (`requirements-worker.txt`, Python 3.12.16) plus the Output02/03 interpreters and the staged bundles; where it runs (and on what schedule) is not decided. | Team |
| 15 | **Official Output01 validation figures:** the bundle manifest's `selection_score` gives subject tags 0.501 (micro-F1); Mohit's taxonomy audit (`docs/taxonomy_audit/TAXONOMY_AUDIT.md`, Step 4) states 0.550. The other four heads agree (category 0.752, subcategory 0.419, intent 0.608, editorial format 0.378). See [../ml/content-models.md](../ml/content-models.md). | Mohit to confirm the official validation figures |
| 16 | **No activation command:** activating a model (`status='active'`, `is_active`, `approved_at`, `approved_by`, `validation_report_uri`, `activated_at`) is a SQL update; the local test (T9) showed the check constraints refuse an unapproved activation and an Output02 activation while it is `not_human_reviewed`. A small `activate-model` command with the same checks would make Prompt 3 less error-prone. | Team |
| 17 | **Held-out creators and the legacy category:** confirm that the freeze's held-out creators (`splits.creator_role = test_only`) and the source of the legacy per-post `content_category` were kept out of Output01 training. The bundle records `test_accessed: false` but not which creators its split used; until confirmed, agreement with `content_category` is not independent evidence. | Mohit |
| 18 | **Summary from a retired model shows `ready`:** retiring a model leaves its prediction rows current, so `creator_content_analysis.py` (pending check, then `stale_reasons`) reports `ready` and the card shows no note (its preview note covers only `candidate` models; `usable_for_matching` is correctly false). Add a `model_retired` stale reason and a card note. | Team |
