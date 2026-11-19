# BrandBridge Output01: final implementation handoff

19 November 2026, Asia/Kolkata. This records stages 0–8, their evidence and pending
execution. It does not assert independent verification of user-run cloud metrics.
The original category-classification methods and source databases remain separate
and preserved. No commit, push, deployment or production database change occurred.

## Roots and source identity

Repository:
`/Users/mohitgupta1989/local_projects/GITHUB_BBAI/BrandBridge_AI`.
Local interpreter: `/opt/anaconda3/envs/brandbridge/bin/python`.
Entry YAML: `experiments/output_01/configs/prompt_0.yaml`.

Original annotation/training holder:
`/Users/mohitgupta1989/Documents/00. ePGD AI and DS/06. AI in Practise/BrandBridge_Taxonomy_Database_v1_Final_Holder`.
Taxonomy root:
`/Users/mohitgupta1989/Documents/00. ePGD AI and DS/06. AI in Practise/BrandBridge_taxonomy_v1-3`.
Frozen taxonomy asset: `experiments/output_01/taxonomies/user_taxonomy_v1_0.json`.
Its semantic display version is **v1.0**, not inferred from directory `v1-3`.
Trainable outputs are **14 / 74 / 90 / 16 / 7**; rule-only Unclear is separate.

Frozen snapshot:
`.local/output_01/step2/snapshot_20261118T131611050618Z/`.
Manifest SHA256:
`208b44c99e0aeca7df080829fc605ced33e29d809269e87f6af4644e88228996`.
Training package:
`.local/output_01/step3/export_20261118T133211499071Z/training_upload/`.
Manifest SHA256:
`968fd80822c4cbacf6f1855981137f212fd966cd88d89c48ff8bcb6b661065cf`.

Drive project root, confirmed by owner-run notebooks:
`/content/drive/MyDrive/BrandBridge_Output01_FrozenE5_v1`.
Actual Drive training data folder includes the extra nested directory:
`datasets/snapshot_20261118T131611050618Z/train_validation/training_upload`.
Never overwrite the old `BrandBridge_category_classification_freeze_01` family.

## Stage handoff and commands

All `scripts/run_output_01.py` commands run from the repository root with the
interpreter above. The configuration uses explicit paths/environment variables;
there is no application/Supabase fallback.

| Stage | What changed / main files | Entry command | Execution status / detail |
|---|---|---|---|
| 0 | Accepted contract, original appendix, source/eligibility audit under `experiments/output_01/audit.py` | `python experiments/output_01/audit.py --config experiments/output_01/configs/prompt_0.yaml` | Local read-only audit recorded; [contract](contract.md) |
| 1 | Explicit adapters, taxonomy/join/provenance validation, audit CLI under `step1/` | `run_output_01.py validate-taxonomy`; `audit-source` | Local audits completed; [Step 1](step_1.md) |
| 2 | Exact preprocessing, independent masks, exclusions, component split under `step2/` | `run_output_01.py prepare-snapshot` | Frozen local snapshot completed; [Step 2](step_2.md) |
| 3 | Typed Parquet, minimal training transfer, separate protected Test/quarantine under `step3/` | `run_output_01.py export-package` | Local export verified; user uploaded training data; [Step 3](step_3.md) |
| 4 | Pinned frozen E5/cache modules, thin embedding notebook under `step4/` | `run_output_01.py prepare-colab` | Local fixture/static checks; owner reports real Train/validation caches completed; [Step 4](step_4.md) |
| 5 | LR/MLP masks/losses/training/checkpoint/threshold CLI and notebook under `step5/` | `run_output_01.py prepare-head-training`; `train_output_01_heads.py --help` | Local fixture fits; owner reports both full cloud runs completed; [Step 5](step_5.md) |
| 6 | Saved probability recovery, canonical reports/bootstrap/comparison/freeze under `step6/`, `val_*.py` | `run_output_01.py prepare-validation-report`; `report_output_01_validation.py --help` | Owner reported both reports and selected MLP freeze; [Step 6](step_6.md) |
| 7 | Policy freeze, guarded Test staging/evaluation/resume, separate notebook under `step7/`, `test_*.py` | `run_output_01.py prepare-final-evaluation`; `evaluate_output_01_test.py --help` | Local policy checked/staging performed after owner request; owner explicitly launched cloud Test and reported results; [Step 7](step_7.md) |
| 8 | Portable bundle/schema/staging/inference CLI, exploratory notebook, injected backend adapters under `step8/`, `inference_*.py` | `run_output_01.py prepare-inference`; `predict_output_01.py --help` | Implemented and fixture-tested; actual cloud packaging/staging/new-data inference pending; [Step 8](step_8.md) |

Read stage guides for subcommand arguments; do not rerun earlier audits/exports or
fitting merely to use the frozen model. Every generated output is versioned.

Output environment variables for local release preparation:

| Command | Required variable / exact intended value |
|---|---|
| Read-only audit/snapshot | `BRANDBRIDGE_OUTPUT01_HOLDER` and `BRANDBRIDGE_OUTPUT01_TAXONOMY_ROOT` = roots above; `BRANDBRIDGE_OUTPUT01_AUDIT_ROOT` = explicit repo `.local/output_01/<stage>` absolute directory |
| `export-package` | `BRANDBRIDGE_OUTPUT01_EXPORT_ROOT="$PWD/.local/output_01/step3"` |
| `prepare-colab` | `BRANDBRIDGE_OUTPUT01_COLAB_RELEASE_ROOT="$PWD/.local/output_01/step4"` |
| `prepare-head-training` | `BRANDBRIDGE_OUTPUT01_HEAD_RELEASE_ROOT="$PWD/.local/output_01/step5"` |
| `prepare-validation-report` | `BRANDBRIDGE_OUTPUT01_VALIDATION_RELEASE_ROOT="$PWD/.local/output_01/step6"` |
| `prepare-final-evaluation` | `BRANDBRIDGE_OUTPUT01_TEST_RELEASE_ROOT="$PWD/.local/output_01/step7"` |
| `prepare-inference` | `BRANDBRIDGE_OUTPUT01_INFERENCE_RELEASE_ROOT="$PWD/.local/output_01/step8"` |

No credentials should be copied into any release. Stages 2–8 do not need a live DB.

## Actual snapshot counts

The local frozen audit reports **95,877 rows, 1,437 creators and 1,122 identity/
duplicate components**, Instagram35,252 / YouTube60,625. Not all heads are known
on every row; finalized/direct flags are not human-review certification.

| Partition | Original assigned rows | Exported model rows | Source exclusions |
|---|---:|---:|---:|
| Train | 77,524 | 75,346 | 2,178 |
| Validation | 9,184 | 9,150 | 34 |
| Internal Test | 9,169 | 9,103 | 66 |
| Total | 95,877 | 93,599 | 2,278 |

Full snapshot exclusions are 2,263 duplicate-label conflicts and 15 rule-gate/
source-category disagreements. They remain unchanged; no post-Test relabelling
or easy/high-confidence-only evaluation was introduced.

| Head | Train eligible (local verified) | Validation eligible (local verified) | Test eligible (owner report) |
|---|---:|---:|---:|
| Category | 75,346 | 9,150 | 9,103 |
| Subcategory | 50,630 | 6,089 | 6,114 |
| Subject tags | 69,719 | 8,994 | 9,006 |
| Editorial format | 59,419 | 7,467 | 7,361 |
| Intent | 48,075 | 5,854 | 5,565 |

The reported independently reviewed evaluation count is zero for all five Test
heads. These are proxy/weak references, not a human-gold benchmark. Source labels
remain authoritative under the owner's taxonomy decision; conflicting duplicates
stay excluded until a separately planned review.

## User-reported cloud model/results and frozen roles

Frozen encoder/tokenizer:
`intfloat/multilingual-e5-small@fd1525a9fd15316a2d503bf26ab031a61d056e98`.
Float32, 384 dimensions, mean pooling with attention mask, L2, max128.

Completed cache folders under `<project>/caches/`:

- `777a1fe4fa81d219484a1c95c63a9de2e56ca61b7fa4f54c3396f58a7d202e34/train`
- `e1b69be7c8f8015faeee957fe161054720b522880f7bdd5bbb3ce64ecba63a59/validation`

Original LR run: `lr_20261118T164218841437Z_46ecf904`.
Original MLP run: `mlp_20261118T164904369933Z_0a2f4ca4`.

| Primary F1 | LR Validation | MLP Validation | Selected MLP internal Test |
|---|---:|---:|---:|
| Category fixed14 macro | 0.8140465842 | 0.8361068276 | 0.8184458610 |
| Subcategory fixed74 macro | 0.4695116944 | 0.4799771682 | 0.4982169442 |
| Subject tags micro | 0.5562994522 | 0.5297215952 | 0.4800400200 |
| Editorial format fixed16 macro | 0.6616161525 | 0.6695017626 | 0.6108318910 |
| Intent fixed7 macro | 0.5924924374 | 0.6419624802 | 0.6637928229 |
| Combined Validation selection score | 0.6187932642 | 0.6314539667 | Not used for selection |

The reported paired Validation comparison used 225 components, 1,000 seed42 draws;
MLP minus LR combined interval was [0.0050730083, 0.0212477935], with head-coverage
caveats. LR was better on tags. These values come from pasted owner-run outputs,
not newly recalculated real-data scoring here.

Frozen selection under `<project>/`:

```text
reports/output01_step6/selected_bundles/validation_selected_fb15d4ba69b75d2f04621ba5
```

Frozen Test policy under `<project>/`:

```text
final_evaluation/output01_internal_test_v1/policies/f0168828fad5f4947ba289c66bd16c27b50491d9b754980bf535384e43ddef77
```

The downloaded policy was checksum-verified locally. A clean verified copy excluded
Finder `.DS_Store`; the user's original folder was unchanged. Explicit staging
created the following package, verified locally, with 9,103 model rows and 66
caption-free exclusion records (including five rule gates):

```text
.local/output_01/step7/staged_internal_test/internal_test_packages/bfdc987a518d84c312684653e78a9c4e29d296ffaa543046844228f1ba369ec3/
```

The owner uploaded that folder to `<project>/final_evaluation/internal_test_packages/`
and explicitly launched evaluation. Reported final result under `<project>/`:

```text
final_evaluation/output01_internal_test_v1/evaluations/internal_test_3ec203557682ab290c8275cf
```

Its reported status preserves the Validation-selected MLP and leaves external
unseen data untouched. The 66 exclusions are 61 duplicate-label conflicts + five
gates. Do not rerun or use Test to adjust thresholds/select another winner.
Old implementation audits truthfully say no Test execution **during preparation**;
this later owner-reported execution does not overwrite that historical evidence.

## Step 8 next execution, when requested

Use the new inference starter/notebook. Its version and checksums are recorded in
the Step 8 audit/LATEST. Upload only extracted starter contents under its new
`<project>/code/<version>/` folder. It contains no data, models or credentials.

1. Mount/config/hash/install; restart and rerun setup while skipping installation.
2. Enable `PACKAGE_BUNDLE` to create a new portable inference bundle from the exact
   selected MLP and frozen asset package. No Test file is required.
3. Explicitly stage the pinned encoder using an existing snapshot or deliberate
   public download. `load_bundle`/`predict_batch` cannot download.
4. Set `INPUT_JSONL` to owner-chosen exploratory records, configure CPU/CUDA, then
   explicitly enable `RUN_INFERENCE`. Output is new private Parquet/CSV plus hashes.

The notebook retains exact created bundle/encoder paths in version-bound local
state across config reruns. There is no newest-file/source-data discovery.
No input corpus was selected or processed during this implementation.

Backend future integration is an injected adapter/service only. The host worker
must explicitly provide the portable code package, bundle and encoder paths.
Profile category vocabulary, platform formats and language hard filters are not
rewired by this task. Persistence, production endpoints and deployment need a
separate implementation request.

## Validation, limitations and preservation

Current focused suite: **171 Output01 tests passed**, including 22 Step 8 tests;
scoped Ruff passed. Tests fit tiny synthetic head fixtures, use a fake normalized
encoder and verify serialization, masks, gate/failure/review distinctions,
Unicode/list/null export equivalence, strict checksums and adapter imports without
SQLAlchemy/psycopg/Torch. They do not prove real pinned E5/GPU execution for Step 8.

No unrelated application/ frontend tests were run for this isolated ML interface
change, and no unrelated failures were hidden or modified. The broad existing
working tree includes prior annotation and application work; it was preserved.
All prior head/embedding/metric modules, selected bundles, labels, split assignments,
source DBs and old four-method classification artefacts remain unchanged.
No external unseen data was fetched/scored and no model/threshold was retrained.

Remaining verification is user-run Step 8 real-bundle packaging, model staging and
prediction on an explicitly chosen exploratory input. Human-gold quality and
external confirmation remain unavailable, rather than being inferred from proxy
Test F1. Keep new inference outputs private because `model_text` contains text.
