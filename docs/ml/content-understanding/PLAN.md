# Content understanding experiment — plan

**Experiment plan (full document):**
[BrandBridge Content Understanding — Experiment Plan](https://claude.ai/artifact/QkfmtxSFxnzTeS3NSB5E4V).

This page tracks the experiment that classifies captions into seven dimensions: category,
subcategory, subject tags, editorial format, intent, commercial intent and language. It uses
taxonomy `1.1-draft` and the pinned encoder
`intfloat/multilingual-e5-small@fd1525a9fd15316a2d503bf26ab031a61d056e98`
(`app/core/content_policy.py`).

## Research only: production stays untouched

This experiment does not change the running application. Specifically:

- no rows in `model_versions`, and no writes to `content_item_predictions`,
  `content_item_embeddings`, `creator_profiles.content_analysis` or any other application table;
- no changes to the worker, the API, the Output01/02/03 runtimes
  (`backend/app/ml/inference/output0*`) or `experiments/output_0{1,2,3}/`;
- no Supabase access.

The current Output01/02/03 models are reference baselines. Putting a selected model into the
application is a separate plan, written after model selection.

## Data

| Item | Rule |
|---|---|
| Source | Human and AI annotations in the local PostgreSQL `annotation` schema (local only, not part of the application's migrations), joined to `public.creator_content_items` |
| Contract | A frozen Parquet export plus a manifest (row counts, SHA-256 hashes, source revision, split version). Training reads only the export, never the database. |
| Split | `creator_profiles.ml_split`, the creator-level profile split ([../creator-splits.md](../creator-splits.md)). The test split is not read until the one-time final test run. |
| Duplicates | Prose-group weights and overlap flags from `app.ml.training.prose_groups` ([../prose-group-training.md](../prose-group-training.md)) |
| Drive | A private folder. Creator ids are pseudonymised; no handles or names. |
| Annotation changes | Only as new versions in the `annotation` schema; never in place |

## Phases

| Phase | Title | Status |
|---|---|---|
| 0 | Protocol (repository foundations done: prose groups on the profile split, rules, package skeleton, Colab requirements) | locked: [PROTOCOL.md](PROTOCOL.md) v1, sha256 `e8a2fe4c7db1…` |
| 1 | Data freeze (`dataset_v1`) | frozen 2026-11-26: [dataset card](dataset_v1_card.md) |
| 2 | Preprocessing (`preprocess_v2`) | frozen 2026-11-26 at `8774e88` ([stats report](preprocess_v2_report.md); hand-check 150/150 OK) |
| 3 | Baselines (B0, Z, A, B, B+) | done 2026-11-26: [phase3_leaderboard.md](phase3_leaderboard.md), [monastery_snapshot_v1.json](monastery_snapshot_v1.json) |
| 4 | Fine-tuned model C | C1 (16 trials) and C2 (9) done 2026-11-27: [phase4_c1_summary.md](phase4_c1_summary.md), [phase4_c2_summary.md](phase4_c2_summary.md); GPU order: c1_long → seeds → Phase 8 retrain → learning curve → cost → export (D154) |
| 5 | Rules, calibration, abstain | A / B / B+ done 2026-11-27: [phase5_report.md](phase5_report.md), [monastery_snapshot_v3.json](monastery_snapshot_v3.json); model C to add (M1, M4) |
| 6 | Ablations and error analysis | B ablations, slices, confusion done 2026-11-27: [phase6_report.md](phase6_report.md); error sheet with the project owner for coding; top 2–3 ablations to confirm on C |
| 7 | Creator profile | done 2026-11-27 (C = C1 final run): [phase7_report.md](phase7_report.md), [monastery_snapshot_v4.json](monastery_snapshot_v4.json) |
| 8 | Extensibility | B, C and discovery done 2026-11-27: [phase8_report.md](phase8_report.md), [label_lifecycle.md](label_lifecycle.md), [monastery_snapshot_v5.json](monastery_snapshot_v5.json); staged-tag check pending (D159) |
| 9 | Selection and one-time test | — |
| 10 | Integration plan and Monastery (read-only results page `/monastery`, `monastery_snapshot_vN.json`) | — |

### Phase 9 steps (before the selection record)

1. **Refit on one platform (D124).** Refit and score every finalist (each candidate system per
   dimension, with its rules, calibration and abstain parameters) on ONE recorded platform:
   Colab CPU high-RAM. Record the platform, Python and package versions, fixed thread counts
   (`OMP_NUM_THREADS`, `MKL_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, joblib workers; one BLAS thread
   per fit) and the solver settings (solver, tol, max_iter, seed) in each run. Model C finalists are
   scored from their exported bundles on the same runtime.
2. Re-run the cross-fitted calibration and abstain thresholds on those refit scores, and apply
   each finalist's winning tag / format decision rule (D141, [decision_rules_report.md](decision_rules_report.md));
   selection (protocol section 6) uses only these numbers.
3. Write, hash and commit the selection record; then the one-time test run. For model C the
   deployed model is the seed-13 run; the test report gives its score AND the 3-seed mean ± SD
   (selection optimism and seed variance visible, D160). Limitation: patience-2 early stopping
   ends seeds at different epochs.

### Phase 10 steps (review before any merge, D161)

1. Phase 9 selection record and the one-time test run.
2. Final results report, and **Monastery as a standalone, read-only viewer** of the
   `monastery_snapshot_v*.json` files, run locally from this branch: aggregates and synthetic
   examples only; nothing merged.
3. **Team review** of the results.
4. After the review: merge the new `main` into this branch (a merge, no rebase); then a fresh
   integration branch off the new `main` with only the production-bound code, tests passing, PR
   description and checklist ready — **the PR is not opened**. The checklist includes a **parity
   check of the chosen systems on Python 3.12** (production runtime; the Phase 9 refit ran on
   Python 3.13 on Colab, D172): same validation predictions within tolerance.
5. The project owner opens the PR together with a teammate.

The in-app `/monastery` route later reuses the standalone viewer.

### Notes for after this experiment

- **No relabelling or annotation changes in this experiment** (D155). The error coding found known
  gold-label errors (D145–D146), but `dataset_v1` stays frozen until this experiment's results are
  reported; every result carries the label-noise note (D147).
- **Follow-up experiment (planned from these results):** relabelling, guideline fixes and a blind
  double-annotated gold set — priority commercial intent, then language, then subcategory (D148).

### Future work (follow-up experiment)

- **Multi-task vs single-task model C** (protocol section 7, category and format): moved out of
  this experiment (D154). Here the multi-task model C is a design choice (one encoder serving
  every head), not a tested one.

## Label notes

- Category = 14 trained classes; `unclear` is the rule-gate output (taxonomy has 15 terms).
- Taxonomy for the experiment: `brandbridge_taxonomy_v1_1_draft_defs_d1.json` in the package's
  `config/` folder, pinned by SHA-256. The production file
  `backend/app/core/taxonomy/brandbridge_taxonomy.json` is not changed.

## Where things live

| What | Path |
|---|---|
| Code | `backend/app/ml/training/content_understanding/` |
| Versioned config (link domains, hashtag stoplist) | `backend/app/ml/training/content_understanding/config/` |
| Colab runners (thin; they call the package) | `notebooks/model_experiments/content_understanding/` |
| Run records (`config.yaml`, `metrics.json`) | `experiments/2026-11-26_content-understanding/` |
| Colab dependencies | `backend/requirements-colab.txt` |
| Unit tests | `backend/tests/unit/test_content_understanding_*.py` |
| Dataset export (git-ignored) | `data/content_understanding/dataset_v1/` (`python -m app.ml.training.content_understanding.export`) |
| Dataset card, label counts | [dataset_v1_card.md](dataset_v1_card.md), `dataset_v1_label_counts.csv` (`python -m app.ml.training.content_understanding.card`) |
| Taxonomy v1.2 candidates | [taxonomy_v1_2_notes.md](taxonomy_v1_2_notes.md) |
