# Output 01 — frozen E5 multitask

Implemented stages: **Prompts 0–8: source audit, preprocessing/masks/split, typed export, frozen embeddings, cached-vector heads, validation comparison/selection, guarded internal Test evaluation, and portable inference**. The experiment contract is
[recorded here](../../docs/ml/output_01/contract.md); the
[implementation guide](../../docs/ml/output_01_frozen_e5_multitask.md) records
verified sources, counts, proposed modules and execution boundaries.

Step 1 commands and verified full workbook joins are documented in
[Step 1](../../docs/ml/output_01/step_1.md). After setting the roots below:

```sh
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output_01.py validate-taxonomy
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output_01.py audit-source
```

Each command creates a unique audit folder. Step 1 preserves selected pool raw
records privately; its summaries contain no captions. The original `audit.py`
remains the caption-free Prompt 0 command. Both use the one entry YAML.

Entry configuration: `configs/prompt_0.yaml`.
Taxonomy asset: `taxonomies/user_taxonomy_v1_0.json` (definitions and exact appendix
integer-index bindings only; no post rows or captions).

`audit.py` performs a repeatable-read **READ ONLY** source audit using the local
`training_reader` account. `source_audit.sql` returns only pool annotation metadata,
never captions. The output is a unique private directory containing aggregate
reports, a checksummed per-post eligibility CSV and candidate label-index bindings.
The CSV is **before gate preprocessing**, not a final training mask.

Required environment variables (no defaults or production fallback):

```sh
export BRANDBRIDGE_OUTPUT01_HOLDER='/Users/mohitgupta1989/Documents/00. ePGD AI and DS/06. AI in Practise/BrandBridge_Taxonomy_Database_v1_Final_Holder'
export BRANDBRIDGE_OUTPUT01_TAXONOMY_ROOT='/Users/mohitgupta1989/Documents/00. ePGD AI and DS/06. AI in Practise/BrandBridge_taxonomy_v1-3'
export BRANDBRIDGE_OUTPUT01_AUDIT_ROOT="$PWD/.local/output_01/source_audits"
/opt/anaconda3/envs/brandbridge/bin/python experiments/output_01/audit.py \
  --config experiments/output_01/configs/prompt_0.yaml
```

Run from the repository root. PostgreSQL must already be available at the verified
local endpoint. Credentials are read from the holder's private `.env.training`;
never copy that file into a bundle or Git. The holder's immutable import manifest
must match taxonomy and selection hashes. Live labels can differ from baseline
because of the recorded later AI annotation run; both interpretations are audited.
A unique output directory prevents overwriting earlier evidence.

Fixture checks (no DB/model downloads):

```sh
/opt/anaconda3/envs/brandbridge/bin/python -m pytest backend/tests/unit/test_output01_prompt0_audit.py -q
/opt/anaconda3/envs/brandbridge/bin/ruff check experiments/output_01/audit.py backend/tests/unit/test_output01_prompt0_audit.py
```

The sections below describe later implemented stages. Real internal Test execution
requires explicit launch; the owner has since reported completion. External unseen confirmation and
production integration remain unimplemented.

### Step 2: canonical snapshot and internal creator-component split

Run `python scripts/run_output_01.py prepare-snapshot` with the same holder and
taxonomy-root environment variables as Step 1, and set
`BRANDBRIDGE_OUTPUT01_AUDIT_ROOT` to the absolute repo `.local/output_01/step2`
directory. The explicit Step 1 source path/hash is in the single entry YAML.
This stage does not connect to a database or read external unseen data. Read
[the Step 2 policy](../../docs/ml/output_01/step_2.md) before consuming masks/splits.
A blocked duplicate-policy audit exits 2 and publishes no assigned split.

### Step 3: typed Parquet and minimal manual transfer package

```sh
export BRANDBRIDGE_OUTPUT01_EXPORT_ROOT="$PWD/.local/output_01/step3"
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output_01.py export-package
```

Only the resulting `training_upload.zip` / `training_upload/` belongs in a manual
training transfer. **Never upload the export root**, which also contains protected
internal Test and local quarantine files. See [Step 3](../../docs/ml/output_01/step_3.md)
for schema aliases, exact package boundaries and mounted-root instructions.
No uploads, model downloads or training run. The bundle contains the data interfaces
currently implemented; later model stages extend it explicitly.

### Step 4: user-run Colab frozen embeddings

```sh
export BRANDBRIDGE_OUTPUT01_COLAB_RELEASE_ROOT="$PWD/.local/output_01/step4"
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output_01.py prepare-colab
```

This command builds an allowlisted Colab starter and statically validates its
notebook/import paths. It does not mount/write Drive, download weights, encode
captions or run a Colab job. Read [Step 4](../../docs/ml/output_01/step_4.md) for the
pinned revision, explicit path/download/write/resume switches, dependency setup
and cache completion protocol. Internal/external Test inputs remain excluded.

### Step 5: cached-vector head training

```sh
export BRANDBRIDGE_OUTPUT01_HEAD_RELEASE_ROOT="$PWD/.local/output_01/step5"
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output_01.py prepare-head-training
/opt/anaconda3/envs/brandbridge/bin/python scripts/train_output_01_heads.py --help
```

The first command prepares a manual Colab release only. The separate portable CLI
has `audit-inputs`, `train-lr`, `train-mlp`, explicit `--execute-full-run` and
`--resume-run-id`. See [Step 5](../../docs/ml/output_01/step_5.md) for masks,
conditional hierarchy, fixed-threshold selection, final threshold tuning,
provenance strata and generation-checksum resume. No automatic real-data fitting,
encoder import/download or Test scoring occurs during preparation.

### Step 6: CPU validation reports and bundle selection

```sh
export BRANDBRIDGE_OUTPUT01_VALIDATION_RELEASE_ROOT="$PWD/.local/output_01/step6"
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output_01.py prepare-validation-report
/opt/anaconda3/envs/brandbridge/bin/python scripts/report_output_01_validation.py --help
```

Preparation creates a manual code/notebook release only. The user-run notebook
recovers missing row-level Validation probabilities once from the saved final
heads on CPU, preserving thresholds. Reports then consume saved predictions only,
with 1,000 component bootstrap draws, paired comparisons and immutable selected
bundles. No retraining, re-embedding or Test input is needed. Read
[Step 6](../../docs/ml/output_01/step_6.md) for metrics, provenance strata,
selection safeguards, exact artefacts and execution switches.

### Step 7: guarded internal Test final evaluation

```sh
export BRANDBRIDGE_OUTPUT01_TEST_RELEASE_ROOT="$PWD/.local/output_01/step7"
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output_01.py prepare-final-evaluation
/opt/anaconda3/envs/brandbridge/bin/python scripts/evaluate_output_01_test.py --help
```

Preparation reads Test/quarantine **manifest metadata only**, creating no Test
transfer and executing no real Test inference/scoring. The separate CLI exposes
`freeze-test-policy`, `stage-internal-test --allow-test-staging` and
`evaluate-test --execute-final-evaluation`. The notebook keeps policy freeze,
model download and real Test execution disabled by default. See
[Step 7](../../docs/ml/output_01/step_7.md) for the later two-phase transfer,
contract-bound resume, proxy/weak-reference reporting and preserved selected winner.

### Step 8: portable inference bundle and service adapter

```sh
export BRANDBRIDGE_OUTPUT01_INFERENCE_RELEASE_ROOT="$PWD/.local/output_01/step8"
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output_01.py prepare-inference
/opt/anaconda3/envs/brandbridge/bin/python scripts/predict_output_01.py --help
```

This builds code/notebook only; it packages no real model and runs no data.
The portable CLI separates `package-inference`, `stage-encoder` and
`predict-batch --execute-inference`. No implicit download/DB/Test fallback exists.
New input/output Pydantic schemas preserve per-head status, unknown/empty masks,
rule/failure/review distinctions, canonical labels and truncation. Typed Parquet
and JSON-cell CSV round-trip losslessly. The optional injected backend adapter
adds no routes/persistence/deployment. See [Step 8](../../docs/ml/output_01/step_8.md)
and the [stage handoff](../../docs/ml/output_01/final_handoff_2026-11-19.md).
