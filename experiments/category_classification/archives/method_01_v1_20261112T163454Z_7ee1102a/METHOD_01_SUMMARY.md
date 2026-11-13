# Method 01 archived summary

Method: `category_classification_method_01_TF_IDF`. Archive version1.0.0, created 2026-11-12T16:34:54.485491+00:00.
The original23-category task and prepared data/splits are preserved. Neither model
is approved for production. These are sequentially selected **Development** results.

## Both retained candidates

| candidate | macro_f1 | accuracy | public_observable_accuracy | nutrition_f1 | nutrition_false_positives | nutrition_false_negatives |
| --- | --- | --- | --- | --- | --- | --- |
| logistic_regression | 0.9295288822986475 | 0.9770970512453478 | 0.6588486140724946 | 0.7787114845938375 | 77 | 2 |
| linear_svm | 0.9161551774718256 | 0.9796736329802462 | 0.697228144989339 | 0.8506493506493507 | 36 | 10 |

- **Logistic Regression:** provisional winner under the predeclared overall macro-F1
  criterion. Source run `2026-11-12_160131_category_classification_method_01_TF_IDF_2d01a22f`, selected candidate6,
  C=0.5, balanced, word unigrams + character3–5grams.
- **Linear SVM:** strong retained alternative with higher observed public-observable
  accuracy and Nutrition F1, not a replacement chosen after switching metrics.
  Source run `2026-11-12_161655_category_classification_method_01_TF_IDF_f57875e6`, selected candidate0, C=0.1, balanced.
- Both use12,352 word +50,000 character features. Vocabularies/IDF and class ordering
  match; no model was fitted or selected again during archiving.
- Native outputs differ: LR probabilities versus SVM uncalibrated class margins.
  Do not numerically compare those scales or call margins probabilities.

## Shared fingerprints and context

Dataset: `fcdc35ed4935cf7d85b981d19d0352af9c29b84547974ed5589b58d8d2fabb05`.
Split: `c84c037f29d634e037c9a69f131137a0032cb3ef3ef821c245da84e10abf93f4`.
Taxonomy: `category_taxonomy_v1_23`, fingerprint `a410d22b85212afceac1511bffd290f6e773af1b1cb03b0e20be28c4923120f6`.
Preprocessing source: `8f5fa7331a47369be1dfe02962876e684d395147a405e0daef4494f6855faeb6`.

One complete pool dataset copy is under `payload/shared/dataset/`, including original
captions, exclusions, exact assignments and audits. It is private and Git-ignored.
There are no Test records. Original manifests retain existing aggregate role metadata;
no Test captions, campaigns or eval/pair_labels.json were accessed or copied.

All18 real candidate-fit records from six original runs are in the historical ledger.
The archive's revision/dirty state and installed environment are in archive_manifest.json;
original per-run revisions, dirty states, versions, timings and warnings remain verbatim
inside both copied runs and payload/history/. No historical code state was fabricated.

## What was preserved

Full copies of both selected source runs, including complete fitted pipelines,
configs/selected settings, ordered labels, native-score predictions, metrics,
provenance/Nutrition counts, raw/normalised confusion CSVs and figures, HTML/Markdown
reports, timing boundaries, candidate histories, models and warnings. Both selected
run directories include their original nonwinning candidates too.
Shared snapshot, split CSV/Parquet, preparation config, data audit/exclusions, prior
supplementary reviews, all local analysis directories, current custom source and
reproduction/dependency specifications are copied once into the payload.
Food/Nutrition-only rescoring stays separate with analysis_type=taxonomy_rescore,
retrained=false and no default taxonomy change.

## Limitations and missing context

- Provisional Development results selected sequentially; not final Test results or independent confirmations.
- Tiny category supports destabilise macro-F1; sports has one actual Development post.
- Eligible records are predominantly synthetic; 1576 template signatures cross Train/Development and affect 48.78% of Development captions.
- Label provenance is unknown. Public-observable record provenance is not human category-label verification.
- Neither candidate is approved for production; no calibration was applied to Linear SVM.
- Original fitting sessions had dirty working trees and no complete historical source snapshots. Current custom loading/reproduction code is captured and sampled reloads are checked; byte-for-byte historical training-code recovery is not claimed.
- Frozen image identity is a configured tag, not an independently retained immutable Docker image ID/dump from this task.
- No existing standalone persisted artifacts were located for the later conversational three-pair merge or sports-removal rescores; they were not regenerated. Persisted Food/Nutrition-only rescore is preserved separately.
- Recorded package versions/specifications are preserved; this is not a full OS/Conda binary environment image. Hardware/runtime measurements come from original runs and the saved Step 5 comparison.

Missing requested original files: **0**; details in archive_manifest.json.
No model metrics were regenerated to fill gaps. Some historical provenance cannot be
reconstructed, as stated above; archive integrity is not a claim that that audit passed.

## Integrity and handoff

All268 copied source files matched source checksums. All242
original dataset/run/analysis files remained unchanged. Both trusted pipelines were
loaded using archived custom code in a fresh process outside the repository. On the
same16 deterministic existing Development posts, predictions and native scores match
saved evidence, with verified score-column/class order and identical learned feature
vocabularies/IDF. This is a reload-integrity check, not a new evaluation.

`CHECKSUMS.sha256` covers archive files except itself; `integrity_report.json` records
reload/copy checks. See [README](README.md) for portable load/verify commands. Keep
payload intact, private and outside Git. No training, tuning, database access, Test
evaluation, production integration, commits, pushes or Method02 work occurred.
