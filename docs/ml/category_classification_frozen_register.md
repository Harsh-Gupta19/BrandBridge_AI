# Frozen category-classification candidate register

Established 14 November 2026. Experiments are frozen: no additional training, tuning,
selection, refitting, inference or Test evaluation is authorised by this register.
The existing [working agreement](category_classification_working_agreement.md) and
[methodology](category_classification.md) remain applicable.

One [machine-readable register](../../experiments/category_classification/registries/frozen_candidates_v1.json)
references existing artifacts; it does not duplicate models or relocate outputs.
Five preservation slots span four exact method identifiers:

| Candidate | Existing preservation role | Current verification |
|---|---|---|
| Method 01 TF-IDF + LR | Archived provisional original Development macro-F1 winner | Complete saved-run metadata and aligned predictions verified |
| Method 01 TF-IDF + Linear SVM | Archived retained alternative | Complete saved-run metadata and aligned predictions verified |
| Method 02 frozen E5 + LR | Candidate explicitly designated in Method 02 archive | Selected saved run, label map, metrics and aligned predictions verified |
| Method 03 transformer fine-tuning | Completed balanced baseline, selected epoch 3 | Completed manifest, selected config class order, critical hashes and Development predictions verified |
| Method 04 adapted E5 + LR | User-designated completed tuned run, C=10 balanced | Complete classifier manifest, label map/bundle checksums and Development predictions verified; adapted encoder remains externally referenced |

Method 01 roles come from `method_01_v1_20261112T163454Z_7ee1102a/archive_manifest.json`.
Method 02 comes from `method_02_v1_20261112T181414Z_72947b67/archive_manifest.json` and
its named tuned run. No newest-run scan or highest-score historical selection is used.
Method 04 uses the user-designated tuned run
`2026-11-13_181909_category_classification_method_04_FINE_TUNED_EMBEDDINGS_tune_708e8f94`.
Its fixed baseline `...baseline_7a784549` is referenced separately and is not substituted.
Method 03 uses the completed balanced baseline
`2026-11-13_033823_category_classification_method_03_TRANSFORMER_FINE_TUNING_baseline_38ea2d53`,
with the preserved epoch-3 checkpoint. No later unweighted run is assumed complete.
Both new folders were provided by the user and checked rather than discovered by
newest-run or highest-score scans. The register metadata version is 1.2.0; the original 1.1.0 register is preserved separately.

The register distinguishes method, candidate, original run, preservation role and
verification status. Known artifact paths are repository-relative, including external
local export references using `../../Arc_docs31Oct/...`; they are portable only when
that adjacent folder layout is retained. Missing fields are null with reasons. The
comparison's generated `validation_summary.json` supplies current presence, sizes,
streamed/inherited hashes, configuration/environment and metric reconciliation.
It never loads joblib, PyTorch checkpoints or a pretrained encoder.

Raw prepared data identities are unchanged:

- Train: 26,708; Development: 6,986; original taxonomy: 23 labels.
- Dataset raw SHA256: `fcdc35ed4935cf7d85b981d19d0352af9c29b84547974ed5589b58d8d2fabb05`.
- Split raw SHA256: `c84c037f29d634e037c9a69f131137a0032cb3ef3ef821c245da84e10abf93f4`.

Actual trained class order for Methods 01–04 is inherited from the preservation
record/label map, with its evidence. An alphabetical evaluation label list is not
used to infer trained order. Method 03 order is checked against the selected model config id2label. Method 04 order comes from the saved label map verified against its inference-bundle checksum; exported probability order is also recorded separately.
Large model hashes may be inherited from archived checksums, explicitly marked
**not recalculated**. Available predictions/metrics/configuration are streamed and
checked against preservation/frozen-register hashes. Metadata, population joins and
source class validation are required before any comparison.

## Remaining preservation gaps

All five candidates now have the artifacts needed for saved-prediction comparison.
Method 04 still references an adapted encoder checkpoint in Google Drive. Its encoder
training `manifest.json` and `final_encoder.json` would verify training duration and
final encoder selection; local model weights are unnecessary for this reporting task.
Do not download/retrain models merely to build the report. The Method 04 baseline
and tuned classifier folders are both present; the tuned manifest's selected settings
(C=10 balanced) take precedence over the base C=1 setting in its original config.
Original run IDs missing as manifest fields are explicitly sourced from the user-supplied
folder basename. Missing model components are not fabricated or counted as zero.

See the [comparison guide](category_classification_comparison_guide.md) for both
scenario definitions, reproduction commands, generated report and limitations.
Existing documented inference commands remain in each method's implementation guide;
they were not executed and no prediction console is included in this task.

## Active and historical taxonomy views

Active: **original_23** and **reduced_12 v1.0.0**. Lifestyle is separate from the
Beauty/Fashion merged target. Historical **reduced_11 v1.0.0** remains unchanged and
explicitly reproducible. Exclusions and retained IDs are identical between reduced
views: 150 excluded, 6,836 retained. Model identities and preservation roles do not
change with this sensitivity-analysis revision. See the shared scenario catalogue.
