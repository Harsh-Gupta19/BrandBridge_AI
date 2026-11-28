# Switching content model versions (proposal)

Status: **proposal, docs only** (2026-11-28). Nothing here is built. It describes how the
application can switch between the old content models and the new ones, and back, without losing
data or re-scoring posts.

The new setup assumed here is the proposed one (D199, D200, [integration_notes.md](integration_notes.md)):

| Task (`model_versions.task`) | Old (production today) | New (proposed) |
|---|---|---|
| `output01_caption` | Output01 AC runtime (frozen e5 + heads) | **C1 alone** (`bundles_v1.1/output01`): subcategory, subject tags, editorial format, intent; category = parent of the subcategory (S2) |
| `output02_commercial_intent` | Output02 runtime (reads the Output01 caption vector) | **A** + disclosure rule (`commercial_intent` bundle) |
| `output03_language` | Output03 runtime | **A** char n-gram + script rule (`language` bundle) |

## 1. What already supports switching

| Mechanism | Where | What it gives |
|---|---|---|
| Version statuses `candidate` / `active` / `retired` | `model_versions.status` (`ck_model_status`, `ck_model_active_status`, `ck_model_retired_at`) | a new model can be registered and scored without being used |
| One active version per task | partial unique index `uq_model_active_task` | the product reads exactly one generation per task |
| Activation needs approval | `ck_model_activation_approved` (`approved_at` and `validation_report_uri` set); `ck_model_output02_reviewed` | no model goes live without a recorded approval and report |
| Predictions per version | `content_item_predictions`: one current row per (post, output type, model version), `uq_item_pred_current` | old and new predictions live side by side; activating one deletes nothing |
| Embeddings per version | `content_item_embeddings`: one current row per (post, model version, role), `uq_item_emb_current` | the same for vectors |
| The worker scores candidates too | `ContentWorker.select_models` runs the candidate/active rows whose `model_version` equals the staged runtime | the new generation can be scored before it is activated |
| Matching reads only active models | `content_signals.usable_for_matching`: every model version recorded in a creator's summary must be active | a half-switched creator is ignored by matching (content signals off), never mis-scored |
| Rollback precedent | matching's `scripts/match_ranker.py` (`register` / `activate` / `retire`, typed phrase) | the pattern to copy |

**Missing today:** an activate / retire command for the three content tasks (only `match_ranker`
has one), and a way to run two generations of one output type in the same worker process (the
staged runtime is one per output type, set by environment).

## 2. Post embeddings: a separate base-e5 step

**Today** `content_item_embeddings` are written by the old Output01 runtime as a by-product: the
pinned base e5 (`intfloat/multilingual-e5-small` @ `fd1525a9`, frozen), role `query`, 128 tokens,
under the Output01 model version. Clusters (role `query`) read them, and the old Output02 takes
the same vector inside the worker run (the new commercial A model does not need it). With C1 alone,
OUTPUT01 no longer writes base-e5 vectors, so they need their own step.

**Proposal: an embedding step independent of the content models.**

| Item | Proposal |
|---|---|
| Model | the pinned base e5 `fd1525a9` (`app/core/content_policy.py`), frozen, through `PinnedContentEncoder` |
| Recipe | role `query`, 128 tokens, the same input text as the Output01 runtime's vectors today; normalised |
| Version | its own `model_versions` row (needs a new task value, e.g. `content_embedding`, i.e. a migration widening `ck_model_task`) |
| When it runs | for every post with a caption, whichever content models are active; skipped when the post already has a current vector of that version with the same `input_hash` |
| Readers | clusters (role `query`) read this version's vectors; nothing reads them through an OUTPUT01 version any more |
| Continuity | if its text recipe equals the old runtime's, its vectors equal the existing rows (check on a sample before the switch); matching cosines and clusters then stay in the same space |

**Rule: C1's fine-tuned vectors are never stored as post embeddings.** C1's LoRA-adapted encoder
lives in another vector space; `content_item_embeddings`, search, clusters and matching use the
base e5 space only.

## 3. A worker runtime for the new bundles

| Item | Proposal |
|---|---|
| Code | port `bundles/predict.py` (`Pipeline.load`, `run`, `decide`, the S2 category rule) into production inference (`app/ml/inference/`), with no import from the experiment package; keep the hash check of every bundle file (refuse on mismatch) |
| Choosing the runtime | by the version's manifest (`model_versions.manifest_sha256`, `artifact_path`): `kind = content_understanding_bundle_v1` → the bundle runtime; otherwise the old runtimes |
| Mapping to rows | follow the result-JSON proposal in [integration_notes.md](integration_notes.md): same fields for every reader, plus `abstain`, `component`, calibrated scores; `probabilities`, `script_shares`, `iso_codes` kept |
| Commercial dependency | commercial rows point at the composite OUTPUT01 row of the same post (`ck_item_pred_dependency` unchanged), so OUTPUT01 still runs first |
| Checks before registration | the reproduction check on the worker image (100 % labels and abstain on validation, with the new S2 category reference); `peft` installed or the LoRA merged into the weights |

## 4. Summaries and clusters are rebuilt on every switch

`creator_profiles.content_analysis["output01"]` and `creator_content_clusters` (one current set per
creator) hold **one generation**. On every activation or rollback:

1. `refresh-summaries` for all creators, from the now-active versions' predictions;
2. `build-clusters` for all creators (skips unchanged ones by `source_hash`);
3. matching regenerates its stored sets (`scripts/discovery generate-all`).

**Both generations' predictions are kept** (no prune of the inactive generation until the new one
has been live long enough), so a rollback is an activation plus a rebuild: **no re-scoring**.

## 5. All three tasks switch together

- Activate `output01_caption`, `output02_commercial_intent` and `output03_language` **in one
  transaction** (and retire the old three in the same transaction). A mixed state would make every
  summary `usable_for_matching = false` until the rebuild.
- Before activation: the full re-score with the new versions (as candidates), then matching's
  threshold re-check on the new distributions (eligibility, content fit, gate), as in the
  integration checklist.

## 6. Rollback rehearsal before going live

On a **scratch database** (a copy of the local database, never Supabase), before the live switch:

| Step | Check |
|---|---|
| 1. Register the new three as candidates; score all posts | both generations have current predictions; the embedding step's vectors exist |
| 2. Activate the new three (one transaction); rebuild summaries, clusters; regenerate matching | one active per task; every summary records the new versions; `usable_for_matching` true; clusters built from the new labels |
| 3. Reactivate the old three; rebuild | summaries and clusters identical to before step 2 (compare hashes); **no model ran** in this step |
| 4. Activate the new three again; rebuild | identical to step 2 |
| 5. Record | duration of each rebuild, row counts per version, any difference; attach to the go-live approval |

The live switch follows the same steps on Supabase, run by a person, after a backup.
