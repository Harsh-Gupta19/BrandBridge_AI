# Finish current-model selection, then integrate

The agreed scope is bounded: package the immediate two-checkpoint hybrid, measure a public-observable aligned baseline, A and C, optionally measure A+C if both separately meet the predeclared improvement rule, then review the current best bundle for BrandBridge integration. Other model families, single-task MLPs, B/D/I/S, longer encoder inputs and abstention experiments are deferred. Existing DB, labels, taxonomy, masks, splits, embeddings and historical artifacts remain unchanged. Internal Test stays closed; it was already inspected historically. External unseen remains untouched.

## Running the prepared workflow

Prepare with `scripts/prepare_output01_aligned_selection.py --package .local/output_01/annotation_v11/snapshot_20261119T075103514088Z/train_validation --output-root .local/output_01/aligned_selection`. Upload the generated starter ZIP into the existing Drive project root `My Drive/BrandBridge_Output01_FrozenE5_v1/`. Open `notebooks/model_experiments/BrandBridge_Output01_Current_Best_Selection.ipynb` in VS Code with Colab Python3.12 and an available GPU, then run cells in order. The isolated pinned environment and existing v1.1 training ZIP/caches are verified and reused. GPU is for two small MLP training runs only; the encoder is not loaded or trained. CPU can be chosen explicitly. Do not run prior ablation notebooks for this bounded task.

No real fitting, hosted bundle selection, integration or deployment occurs merely by preparing this release locally. The real assets remain on Drive and the user launches the prepared notebook there. Resume uses the same release/config and verified generations; existing successful work is reused. Do not remove old checkpoints.

## Selection contract

HYBRID preserves original epoch10 category/subcategory/tag/format trunks+heads and thresholds, using epoch6 trunk+intent. This choice is validation-informed and explicitly recorded. Its separate bundle is available before new fitting starts.

The PUBLIC baseline and A are fresh runs with the same seed42, original optimizer/architecture/batch limits, fixed annotation policy and synthetic treatment. Every epoch is retained. They use public-observable post-threshold mean-five-head validation score for early stopping (max40/patience5). Per-head selection then uses public post-threshold scores for every retained epoch, earliest ties. Category is selected first; subcategory/tags use that model's predicted parents. Thresholds are fitted using public validation only, grid0.05..0.95, highest threshold on ties, fallback0.5 below20 positives, styles capped at2. This is increased validation selection, not independent confirmation. A changes only cross-cutting negative loss weight0.3->1.0.

C preserves the PUBLIC baseline's selected weights and numeric thresholds, then suppresses tags with fewer than20 eligible public validation positives. These outputs remain false negatives where appropriate; evaluation masks and support are unchanged. No extra fitting is needed. A+C is measured only if A and C each strictly improve public tag micro-F1 without reducing mean-five-head score versus PUBLIC. It applies C to A, without another training run.

The aligned-only winner uses highest public mean-five-head F1; ties favor PUBLIC, C, A, AC. The overall validation-selected candidate also includes HYBRID, with ties favoring HYBRID. Individual-head trade-offs remain visible. No production selection is overwritten automatically. The bundle records source checksums, matching trunks, per-head epochs, thresholds, preprocessing/encoder identity and validation selection caveats. Synthetic metrics are separate. Proxy references are not independently reviewed gold.

Outputs under `aligned_selection/<release>/aligned_<identity>/`: `workflow_result.json`, `validation_selection.json`, `leaderboard.csv`, `report.html`, paired intervals versus the aligned baseline, and individual role directories with detailed reports, predictions and verified bundles. Share the final result and leaderboard for analysis; do not share raw protected captions.

## Integration boundary after results

The existing optional integration points are `backend/app/ml/inference/output01.py` (runtime adapter) and `backend/app/services/output01_inference.py` (injected prediction service). They currently target the earlier portable runtime; matching-trunk experimental bundles require an explicit compatible runtime extension after selection. No model should be loaded implicitly merely by importing the base FastAPI app.

Keep preprocessing, frozen pinned E5 encoder, masks/status schema, chosen trunks+heads and thresholds together as a versioned inference contract. Stage explicit local encoder/model assets with checksums; do not introduce network downloads during requests. Reuse the existing service/adapter layers inside the modular monolith; no new microservice. Typed Pydantic outputs should distinguish completed, gated and failed records. Gate-Unclear remains a rule result with unexecuted model heads and null confidence. Apply predicted-category constraints before decoding child outputs; styles remain capped at2 and suppressed tags stay blocked.

First integration work should verify the selected bundle on a small non-Test batch, check save/load and caption/hashtag preprocessing equivalence, then map outputs to the architecture's agreed content fields without overwriting source labels. Profile summaries and persistence require a separately reviewed mapping and, if schema changes are needed, normal migrations and tests. Existing platform `content_formats` (reel/video/short) must remain distinct from the model's editorial format. Production routes, live DB writes, migrations, deployment and marketplace actions are not part of this current selection workflow.

Success for this phase means a measured validation-selected current candidate, known per-head limitations and a concrete integration plan. It does not mean perfect labels or independently confirmed performance.
