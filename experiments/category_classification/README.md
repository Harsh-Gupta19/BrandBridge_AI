# Category classification experiments

## Method 03 implementation and feasibility

The [full XLM-R workflow](../../docs/ml/category_classification_method_03_TRANSFORMER_FINE_TUNING.md)
is implemented and fixture-tested. Its [real feasibility benchmark](../../docs/ml/category_classification_method_03_feasibility.md)
failed at the AdamW step on the 8GB Mac, even with microbatch 1 and gradient checkpointing.
No full baseline, tuning, real selected model or Test result exists for Method 03.
Completed earlier artifacts remain preserved. Full execution is separately gated.

## Preserved Method 02

Method 02, its complete embedding cache and pinned local encoder are
[archived independently](archives/method_02_v1_20261112T181414Z_72947b67/README.md).
Original source runs/cache remain intact. Do not modify completed artifacts when
starting another method; Method 03 has not started.

## Final Method 01 archive

See the [archive summary](archives/method_01_v1_20261112T163454Z_7ee1102a/METHOD_01_SUMMARY.md),
[loading/verification README](archives/method_01_v1_20261112T163454Z_7ee1102a/README.md)
and [archive index](archives/README.md). Both selected LR/SVM pipelines, their full
source runs and one shared immutable pool dataset copy are preserved independently
of the original run directories. Caption-bearing data/models/reports are private in
the ignored archive payload; small aggregate indexes remain trackable.
This closes Method 01 research handoff, not Test evaluation or production approval.

The first offline implementation is **A1: word TF-IDF + Logistic Regression**, with exact
method ID `category_classification_method_01_TF_IDF`. See its
[implementation guide](../../docs/ml/category_classification_method_01_TF_IDF.md)
for executable commands, configuration and actual output filenames.
Method 02 now has a separate [frozen E5 implementation guide](../../docs/ml/category_classification_method_02_FROZEN_EMBEDDINGS.md).
Method 03 is implemented through feasibility verification; full training is pending.
Method 04 is implemented through local sampling and fixtures; see its
[triplet-adapted E5 guide](../../docs/ml/category_classification_method_04_FINE_TUNED_EMBEDDINGS.md).
Its GPU smoke is a Colab handoff; no full training, extraction or classifier fitting has run.

Read the [working agreement](../../docs/ml/category_classification_working_agreement.md)
for standing engineering/data rules and the
[methodology](../../docs/ml/category_classification.md) for A1–A4, source contract,
split policy, metrics and the proposed implementation map. They are authoritative;
this page defines experiment configuration and output organisation.

## Relationship to existing experiments

The parent [guide](../README.md) and [template](../TEMPLATE_config.yaml) are for
campaign ranking. Keep their existing runs intact. Use date-prefixed classification
run IDs consistent with that naming convention, adding approach and a unique suffix:
`YYYY-MM-DD_A1_<short-name>_<unique-id>`. Classification configuration must not inherit
campaign splits or ranking metrics without an explicit reason.

## Configuration conventions

Track human-authored YAML at `configs/<name>.yaml`. Method 01 configurations are provided.
Store reviewed run configuration/aggregate references under
`runs/<run-id>/`. Each executed run saves its fully resolved, credential-free
`config.json` in a configurable persistent output directory, preferably outside the
repository. Proposed configuration names are conventions to implement later, not
environment variables already supported by code, except those documented by the method guide.

Required configuration sections:

| Section | Contents |
|---|---|
| `run` | Unique ID, approach A1–A4, purpose, seed, author |
| `data` | Explicit frozen-source mode/path or secret reference; snapshot identity; eligibility and cleaning policy versions |
| `split` | Saved assignment location, version/hash, group rules, seed, Train/Development selection, explicit final-Test gate |
| `preprocessing` | Caption-only normalization/tokenization and fitted transforms |
| `model` | Model/encoder revision, parameters, label mapping and artifact format |
| `tuning` | Search space, trial/time budget and Development selection rule |
| `evaluation` | Metrics, category order/coverage, zero-division policy, timing settings |
| `output` | Persistent root, immutable run directory, retained outputs |

Resolve secrets separately; never serialize them into run configs. A missing ML source
must fail rather than use application settings. Existing `BB_DATA` is a Parquet source
helper, not permission to reuse application `DATABASE_URL`.

## Generated run output contract

Every run has its own directory; refuse to overwrite one that exists. Partial/failed
runs retain status and warnings so failures do not disappear from the experiment log.

| Output | Required contents |
|---|---|
| `config.json` | Resolved configuration, excluding secrets |
| `manifest.json` | Run ID/status, seed, source/dataset/split fingerprints, revision/dirty status, dependencies, hardware, commands, warnings/convergence/failures, artifact hashes |
| `data_audit.json` | Input/eligible/excluded counts, reasons, provenance, missingness, duplicates/conflicts, split and category support checks |
| `metrics.json` | Split identity (Development or Test), fixed metric definitions and aggregate scores, timings/throughput, embedding cost when applicable |
| `per_category_metrics.csv` | Ordered category, precision, recall, F1, support and coverage flags |
| `predictions.parquet` | Post ID, creator ID, true category, predicted category; optional named probabilities or decision scores |
| `confusion_matrix.csv` | Count matrix with explicit ordered labels |
| `confusion_matrix.png` | Count and row-normalised panels with labels and support/context |
| `confusion_matrix_normalized.csv` | Row-normalised numeric matrix for reproducibility |
| Model/pipeline artifact | Suitable format, preprocessing, model and label mapping; format/load instructions in manifest |
| `summary.md` | Findings, chosen model/preprocessing, limitations, warnings and next decisions |

Method 01 writes `confusion_matrix_counts.csv` and `confusion_matrix_normalised.csv`
for the two matrix outputs. Its immutable per-run comparison records form a generated
`comparison_register/` beneath the configured output root; a reviewed tracked aggregate
comparison can link to these records without exposing captions.

Optional probabilities must identify their category order. Decision scores are not
probabilities; name them separately and document their shape and interpretation.
Models that do not provide probabilities must not fabricate them. Save only intended
evaluated-split predictions, not protected data gathered for convenience.

## Comparison register and Git boundaries

Create `comparison.md` when results exist. Each entry links to the run ID and durable
output location plus a reviewed aggregate summary, approach, dataset/split hashes,
code revision/dirty status, Development versus Test, coverage, tuning budget, metrics,
timings and limitations. Never present Development as final Test performance.

Track code, configs, documentation and small reviewed aggregate results. Keep datasets,
caption-bearing predictions, pipeline/model binaries and large outputs outside Git.
Existing ignore rules cover Parquet, common model formats and experiment `artifacts/`.
The category-local `.gitignore` additionally protects local `outputs/` and `datasets/`
fallback directories; it does not ignore this experiment tree or its tracked configs.
Custom output paths remain the author's responsibility to keep outside tracked paths.

## Future run sequence

Read agreement/protocol; audit eligible pool data; freeze assignments/configuration;
run meaningful fixture-based tests; execute the requested approach; save all outputs;
inspect warnings and Development results; update the comparison register. Final Test
requires an explicit separate request. No step is executed by this documentation task.
