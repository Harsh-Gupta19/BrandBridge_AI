# Step 5: human review of exploratory predictions

This is a CPU-only CLI workflow over saved Step 4 inputs and prediction chunks.
It does not load model dependencies/artifacts, run inference, train, calculate
accuracy/F1, access a database or read reserved Test datasets. No GPU notebook is
created. The existing batch/readiness notebooks and all predictions remain preserved.

## Input and provenance context

Configure the original exploratory CSV, its exact Step 4 **run directory** (not a
report-generation subfolder), completed annotation CSV when available, optional
findings CSV and a separate review-output root. The run needs its session/input
manifests, input snapshot, status.json and committed chunks. The original input
bytes must match the Step 4 source hash; stable IDs are joined, never row order alone.
The actual completed Drive batch run is not available locally. Real review files
have not been prepared or validated by this implementation task.

The Step 5 request describes 100 AI-generated synthetic captions. The previously
created local 100-row CSV instead records 50 PUBLIC_OBSERVABLE and 50 SYNTHETIC
captions from Train-assigned pool posts. The user confirmed a different all-synthetic CSV is intended. Its path and matching
Step 4 run remain needed. The tool
preserves every row's recorded provenance and records counts in the manifest; it
never changes PUBLIC_OBSERVABLE into SYNTHETIC or declares either independently
validated. The example config sets expected_provenance=SYNTHETIC and rejects any
other recorded provenance rather than coercing it. If the original CSV has no
provenance column, explicitly set `declared_provenance` to `SYNTHETIC` only when
you know the captions were AI-generated. This fallback is recorded as a user
declaration, not independently verified source evidence; it never overrides a
provenance value already present in the CSV. The required report label describes the synthetic/exploratory review
context supplied by the user. Neither the collection nor reviewer judgements are
independently validated ground truth. These inputs are not a formal Test population.

## Local commands

Copy
`experiments/category_classification/configs/category_human_review.example.json`
to a private location, such as ignored experiment outputs or a folder outside Git.
Set `input_csv`, `prediction_run` and `output_root` to actual local paths (download
the complete Step 4 run from Drive first). Leave `annotations_csv` and `findings_csv`
null initially. `annotation_policy_version` and `reviewer` start blank; fill them
when your annotation policy/reviewer identity is established. Original_23/reduced_12
paths default to the repository definitions. An optional `scenario_paths` dictionary
can bind both explicitly to reviewed versioned files.

From the repository root:

```sh
python scripts/review_category_predictions.py prepare --config /absolute/path/review_config.json
```

A unique `..._review_<id>/` appears under `output_root`. **Fill
`blind_annotations.csv` first**, before opening `model_assisted_review.csv` when
possible. Keep IDs, caption and provenance unchanged. Read `annotation_guide.md`.
The generated guide includes blank policy-version/reviewer fields and all 23 allowed
label IDs. Fill the CSV's reviewer field on each completed annotation.

Then set `annotations_csv` in your private config to the completed file and run:

```sh
python scripts/review_category_predictions.py validate --config /absolute/path/review_config.json
python scripts/review_category_predictions.py report --config /absolute/path/review_config.json
```

Validation emits actionable errors, exits nonzero for invalid annotations and never
silently trims/corrects label text. Partial annotations are allowed: absent IDs or
blank review_status remain visibly unreviewed. Duplicate IDs, unknown IDs, changed
captions/provenance, unknown categories/statuses and clear annotations without one
primary category are rejected. A clear annotation has no alternatives. Completed
annotations require a reviewer. Header-only files still need valid annotation headers.

If you inspect model outputs and add follow-up findings, fill `findings.csv`, then
set `findings_csv` in config and generate another report. One row per row_id/candidate
pair, unique pairs, permitted finding values and blind/model_assisted mode are
validated. A mismatch never automatically becomes `likely_model_error`; that is an
optional human finding. Keep prediction-assisted judgements identified as such.

## Use the same workflow with Drive on Colab CPU

No model bundles, weights, dependency installation or new GPU notebook are needed.
Build the existing transfer workflow's new review-only option locally:

```sh
python scripts/package_category_readiness_colab.py --workflow review
```

Upload the printed small ZIP into your existing Drive `code/` folder. It contains
only standard-library review/IO/report helpers, taxonomy definitions, CLI, example
config, guide and tests. No Torch, Transformers, sklearn, NumPy or pandas is required
by review execution. On an ordinary CPU Colab session, mount Drive normally. Verify
and stage the ZIP once in a code cell:

```python
from google.colab import drive
drive.mount('/content/drive')
from pathlib import Path
import hashlib, json, zipfile, uuid

FREEZE = Path('/content/drive/MyDrive/BrandBridge_category_classification_freeze_01')
ZIP = FREEZE / 'code' / 'REPLACE_WITH_PRINTED_REVIEW_CODE_ZIP.zip'
EXPECTED_SHA256 = 'REPLACE_WITH_PRINTED_HASH'
with ZIP.open('rb') as stream:
    assert hashlib.file_digest(stream, 'sha256').hexdigest() == EXPECTED_SHA256
parent = Path('/content/category_review_code') / uuid.uuid4().hex
parent.mkdir(parents=True, exist_ok=False)
with zipfile.ZipFile(ZIP) as archive:
    members = archive.infolist()
    assert len(members) <= 200 and sum(m.file_size for m in members) < 5 * 1024**2
    for member in members:
        p = Path(member.filename)
        assert not p.is_absolute() and '..' not in p.parts and '\\' not in member.filename
        assert (member.external_attr >> 16) & 0o170000 != 0o120000
    archive.extractall(parent)
CODE = parent / 'BrandBridge_Readiness_Code'
transfer = json.loads((CODE / 'transfer_manifest.json').read_text())
for name, expected in transfer['files'].items():
    path = (CODE / name).resolve()
    assert path.is_relative_to(CODE.resolve())
    with path.open('rb') as stream:
        assert hashlib.file_digest(stream, 'sha256').hexdigest() == expected
```

Create the private configuration and run the CPU CLI:

```python
import subprocess, sys
config_path = FREEZE / 'human_review_config.json'
config = {
    'input_csv': str(FREEZE / 'inputs' / 'REPLACE_WITH_ALL_SYNTHETIC_CSV.csv'),
    'prediction_run': str(FREEZE / 'batch_prediction_outputs' / 'REPLACE_WITH_EXACT_RUN'),
    'annotations_csv': None,
    'findings_csv': None,
    'output_root': str(FREEZE / 'human_review_outputs'),
    'expected_provenance': 'SYNTHETIC',
    'declared_provenance': None,  # set SYNTHETIC explicitly only for known-generated captions without a provenance column
    'annotation_policy_version': '',
    'reviewer': '',
}
config_path.write_text(json.dumps(config, indent=2))
subprocess.run([sys.executable, str(CODE / 'scripts/review_category_predictions.py'),
                'prepare', '--config', str(config_path)], check=True)
```

Download/fill blind_annotations.csv and upload the completed copy. Set its actual
Drive path as config['annotations_csv'], save config, then replace `prepare` with
`validate` and `report` in the command. The source CSV, Step 4 run, completed
annotations and findings are read-only. No GPU allocation is necessary.

## Annotation and mapping semantics

Read caption text alone; do not infer unseen images/video or a creator's usual niche.
Use exact original_23 identifiers. Alternatives use `|` without surrounding spaces.
`clear` requires one primary label. `ambiguous` allows an optional primary and
alternatives. `insufficient_information` and `outside_original_taxonomy` permit
blank categories. Do not force uncertain short captions into a label. Outside the
original taxonomy differs from an original category excluded only by reduced_12.

Human primary labels are stored in original_23. Reduced labels are derived from
versioned definitions: Lifestyle remains separate; Beauty/Fashion merge;
Fitness/Sports/Yoga merge; Food/Nutrition merge. Excluded categories such as art
remain original labels and map to outside_reduced_taxonomy, never automatically
outside_original_taxonomy. Excluded model predictions remain visible. All input rows
remain in every review file; no score aggregation, category substitution or relabelling.

The mismatch summaries include only clear primary-labelled rows with successful
predictions for the named candidate. Reduced denominators additionally require a
substantive mapped reviewer label; reviewer-outside and unavailable prediction counts
are disclosed. An outside candidate prediction against an in-taxonomy clear label
is counted as a label mismatch, without declaring it a model error. Ambiguous,
insufficient, outside-original and unreviewed rows do not enter these counts.
Disagreement indicators require at least two different successful substantive
predictions in the selected scenario; shared outside-display text is not a category.
No accuracy, F1, performance ranking or winning-model selection is produced.

## Files, persistence and privacy

Every preparation/report call creates a unique output directory. It never joins
into or overwrites the blind source file or modifies saved predictions.

- `blind_annotations.csv` (prepare only): identity, caption, provenance and blank
  human fields; no predictions, scores, database labels/topics, creator niche or flags.
- `blind_annotations_exact.json`: exact source text, alongside spreadsheet-safe CSV.
- `annotation_guide.md`: policy/reviewer blanks and original label identifiers.
- `model_assisted_review.csv`: separate wide join of immutable saved predictions,
  execution/mapping statuses, scenario disagreement and available human annotations.
- `findings.csv`: optional long-format human findings, separate from model outputs.
- `review_exact.json`: exact original and annotation text, joined review data/findings.
- `report.html` (report only): self-contained paginated comparison with review status,
  human category, candidate prediction, disagreement, clear-row mismatch and unreviewed
  filters. Captions/notes are inert text and JSON embedding escapes script delimiters.
- `review_manifest.json`: source hashes, annotation/findings identity, source chunk
  hashes, per-row provenance counts, policy/reviewer configuration, taxonomy versions/
  hashes and generation timestamp; `COMPLETE` only after verified output writes.

CSV formula-like values receive an apostrophe for spreadsheet safety. Exact text is
retained in JSON. Validation accepts the generated escaped caption or its exact source
version, but never silently changes the annotation labels or notes. Original annotation
files remain the source of record. Keep private captions and reviews outside Git.
Mounted Drive persistence uses verified readback and is not a transactional guarantee;
retain source annotations and avoid editing files while a command is running.

## Focused verification

```sh
PYTHONPATH=backend PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest --confcutdir=backend/tests/unit backend/tests/unit/test_category_review.py backend/tests/unit/test_category_batch.py backend/tests/unit/test_category_console.py -q
ruff check backend/app/ml/inference/category_review backend/app/ml/inference/category_files.py backend/app/ml/inference/category_console/storage.py backend/app/ml/inference/colab_batch/persistence.py backend/tests/unit/test_category_review.py scripts/review_category_predictions.py scripts/package_category_readiness_colab.py
```

Tiny fixtures exercise stable joins, label/status validation, missing annotations,
provenance, outside mapping, denominator exclusions, spreadsheet/HTML safety and source
immutability. A fresh subprocess blocks model/dataframe imports during execution.
Fixture HTML and its browser-script interactions are inspected locally. The real
100-caption Step 4 run, actual human annotations, matching all-synthetic collection and
live mounted Drive execution remain unverified until supplied/run by the user.
