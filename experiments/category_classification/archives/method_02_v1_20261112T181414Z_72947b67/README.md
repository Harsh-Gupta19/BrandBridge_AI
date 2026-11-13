# Method 02 archive v1.0.0

Preserved `category_classification_method_02_FROZEN_EMBEDDINGS` and its complete embedding cache. Originals remain unchanged.
Selected C=1, balanced Logistic Regression; Development macro-F1 0.9177531438,
accuracy 0.9759519038. It did not beat Method 01 LR on macro-F1.

## Contents

`payload/repository/` preserves the relative repository layout: original baseline and
tune runs, token audit, supplementary handoff, all 132 float32 embedding chunks with
ID mapping and checksums, pinned E5 weights/tokenizer, shared pool dataset/splits,
training/inference/evaluation source, config, tests, dependencies and documentation.
Hugging Face links are internal relative links to copied blobs; none depend on originals.
Manifest records the pinned encoder, datasets, cache, chosen model and environment.
Keep the whole archive, including payload. Git ignores private payload; Git alone is
not its backup. No off-device backup or original-source cleanup was performed.

## Verify without training, encoder generation or Test

From this archive directory, with Conda brandbridge active:

```bash
python -B verify_archive.py
```

This verifies every listed byte/hash and inventory, eligible pool data, cache shape,
norms/IDs/splits and reloaded classifiers against existing Development outputs.
This is output-integrity verification, not new statistical evaluation.

## Load for new-caption prediction

Run from the archived repository copy so its pinned source computes the archived
repository root and resolves its original relative model/cache paths internally:

```bash
cd payload/repository
python -B scripts/train_category_classifier.py predict \
  --config experiments/category_classification/configs/category_classification_method_02_FROZEN_EMBEDDINGS.yaml \
  --bundle experiments/category_classification/outputs/2026-11-12_175142_category_classification_method_02_FROZEN_EMBEDDINGS_c36eba63/inference_bundle_manifest.json \
  --caption 'A new caption to classify'
```

The original numerical device/environment is MPS float32, encoder batch 8. A
different device/environment requires explicit revalidation. Weights are local;
no download is needed. Load only trusted joblib artifacts. Keep predictions outside
this archive if saving them. Do not train/resume into this archive: use working source
and a new output directory. Original run paths/commands remain verbatim provenance.
The archived comparison's Method 01 references are historical external evidence;
Method 01 has its own separate archive, not duplicated here.

## Handoff to Method 03

Method 02 is preserved; Method 03 has not started. Reuse the same original 23 labels
and verified creator-separated Train/Development artifacts. Never change these
archived files or mix fine-tuned vectors into this frozen-encoder cache. Method 03
needs its own method ID, config, outputs and any encoder-specific cache identity.
Final Test needs a separate explicit request. Template overlap, synthetic concentration,
unknown label quality and rare supports remain limitations.
