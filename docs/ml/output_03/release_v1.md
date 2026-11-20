# Output 03 v1 — frozen release

Frozen on 20 November 2026 by explicit user approval.

- Release: `output03_v1`.
- Source run: `language_20261119T192059324396Z_a9baca6a`.
- Preserved model identity: `language_20261119T192059324396Z_a9baca6a_C1`.
- Canonical local bundle: `.local/output_03/releases/output03_v1/bundle`.
- Release lock: `experiments/output_03/releases/output03_v1.json`.
- Local release manifest: `.local/output_03/releases/output03_v1/manifest.json`.

## Decision

This release is selected for conformity to the agreed taxonomy v1.0 definition:
Hinglish includes romanised Hindi and Hindi–English code-mixing in any script.
Devanagari-majority text must allow Hinglish. Its routing therefore excludes
English only and permits Hinglish, Hindi and Other Indian languages & dialects.
The old run's Hindi/Other-only Devanagari restriction does not implement that
agreed definition. The old run is preserved as a historical reference.

This is **not a claim of demonstrated accuracy superiority**. Original-reference
Validation macro-F1 is 0.741634 versus 0.735571 historically; the paired bootstrap
difference interval [-0.001459, 0.018241] includes zero. Release choice was made
explicitly for policy conformity. Internal Test and external unseen stay closed.

## Frozen assets and versions

C=1 multinomial LR; frozen Train-fit char TF-IDF/vectorizer and scaler; seven
numeric features; `cross_script_v2`; `devanagari_allow_hinglish_v2`; unchanged
caption preprocessing/Unclear gate and ISO compatibility mapping. Taxonomy stays
v1.0. The separate annotation guideline v1.1 document remains a draft.

The copied bundle is byte-identical to the verified source bundle. Its manifest
SHA-256 is `d2b3194a107edf31c1da92ebf372465b8a76a0e11343924abc16610da690a785`.
Weights, source config, selection and original run artifacts were not rewritten.
The release has checksummed manifests and read-only files/directories. Never
replace this release in place; a future approved release needs a new identity.
There were zero approved overlay corrections in this run's captured approval file.

## Offline use

```python
from experiments.output_03.brandbridge_output03.inference import load_bundle

model = load_bundle(".local/output_03/releases/output03_v1/bundle")
rows = model.predict_batch([
    {"post_id": "example", "creator_id": "example", "caption": "Aaj ka workout bahut tough tha"}
])
```

The user-approved freeze does not itself write predictions to a DB, activate a
production model, change source labels or change the viewer's existing explicit
bundle path. No new training or real-data scoring was performed to freeze it.
