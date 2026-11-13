# Method 01 archive v1

Start with [METHOD_01_SUMMARY.md](METHOD_01_SUMMARY.md), [comparison.csv](comparison.csv)
and [archive_manifest.json](archive_manifest.json). Both selected candidates are retained:
LR is the provisional macro-F1 winner; SVM is a strong alternative. Neither is production-approved.

## Layout and retention

- `payload/models/logistic_regression/original_run/`: full Step4 run, selected root pipeline.
- `payload/models/linear_svm/original_run/`: full Step5 run, selected root pipeline.
- `payload/shared/dataset/`: one shared pool snapshot, split_manifest.csv/.parquet,
  exclusions, preparation configuration, audit and checksums in its own manifest.
- `payload/shared/original_taxonomy.json`: identity mapping/ordered23-category labels.
- `payload/shared/reviews/`, `payload/analyses/`: existing audits, template/provenance
  evidence and separate taxonomy rescore. No rescoring is a trained-model run.
- `payload/history/`: six-run search history and18-fit ledger.
- `payload/reproduction/`: archived source, dependency/version records, configs and docs.
- Root summaries/indexes are trackable; all caption-bearing/binary payload is ignored.

All runtime model/data paths in the archive manifest are archive-relative. Original
manifests retain original absolute paths only as historical evidence; loaders use copied
paths, so the archive survives cleanup of source run folders. Do not delete or publish
the payload. An extra backup is not created or claimed by this archive.

## Verify and load (no training)

From the repository root, set the archive location; if moved later, set its new path:

```bash
conda activate brandbridge
ARCHIVE="experiments/category_classification/archives/method_01_v1_20261112T163454Z_7ee1102a"
python "$ARCHIVE/verify_archive.py"
python "$ARCHIVE/predict.py" --model logistic_regression --caption "A healthy recipe with lentils"
python "$ARCHIVE/predict.py" --model linear_svm --caption "आज खाना बनाया"
```

The helpers resolve their own paths and import archived custom preprocessing/inference
code, not the current checkout. `verify_archive.py` checks all file hashes and reloads
a deterministic existing16-post Development sample; it does not evaluate Test or fit.
For a missing loading dependency use the recorded Python3.12 environment and
`payload/reproduction/dependencies/loading-requirements-pinned.txt`; complete installed
version records and original requirement specs are also preserved. Hardware/OS match
can matter for pickle compatibility. This is not a portable OS/container image.

**Joblib can execute code: load only these trusted local artifacts.** LR output is
named probabilities. SVM output is named, uncalibrated decision_scores in classes_
order, not probabilities/confidence percentages. No calibration/softmax is applied.
For binary SVM only, [-margin,margin] represents the two class scores; this archive's
selected models have23 classes. Do not compare native score magnitudes between models.

## Reproduction commands for a future explicitly authorised task

These commands **train** and were NOT run during archiving. They use the shared archived
pool snapshot/assignments, refuse writing inside the immutable archive, and create new
unique runs. No database connection is needed. Set a persistent ignored output location:

```bash
conda activate brandbridge
python "$ARCHIVE/reproduce.py" --model logistic_regression --action selected --output-root experiments/category_classification/outputs/reproductions
python "$ARCHIVE/reproduce.py" --model linear_svm --action selected --output-root experiments/category_classification/outputs/reproductions
python "$ARCHIVE/reproduce.py" --model logistic_regression --action search --output-root experiments/category_classification/outputs/reproductions
python "$ARCHIVE/reproduce.py" --model linear_svm --action search --output-root experiments/category_classification/outputs/reproductions
```

`selected` repeats only the preserved chosen settings; `search` repeats the original
Step4 eight-candidate or Step5 three-candidate search. Earlier baseline/Steps2–3 configs,
commands and source are retained in history/reproduction; their original live paths
must be redirected to this shared snapshot for a future reproduction. Do not run
prepare or regenerate assignments. Old source fits used dirty working trees; exact
historical code recovery is not claimed, though the current captured code reloads
these models exactly on the sampled existing evidence.

## Before Test evaluation or production use

An explicit separate decision is required. Resolve or quantify template leakage,
synthetic/public-observable source differences, unknown label quality, fragile rare
categories and sequential Development selection. Agree the final taxonomy/evaluation
protocol and any calibration/refit policy before touching Test. Production integration,
serving/security/monitoring and model approval remain outside this archive. Do not
start Method02 automatically.
