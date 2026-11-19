# Output 01 Step 4: user-run Colab frozen embeddings

Implemented: portable frozen encoder, token-length audit, chunk cache protocol and
thin Colab notebook. **The notebook has not been run in Colab.** Local preparation
uses static/import tests and fake encoders only; it neither downloads model
weights nor computes real caption embeddings. There is no classifier training,
accuracy result or Test evaluation.

## Verified inputs and release

Use the immutable Step 3 **training package**, not its parent export directory:
`.local/output_01/step3/export_20261118T133211499071Z/training_upload/`.
It has 75,346 Train and 9,150 Validation inputs. Internal Test and all quarantined
rows remain outside this package and are not staged by the notebook.

Authoritative release:
`.local/output_01/step4/colab_release_20261118T134547372262Z/`.
The [caption-free local audit](step_4_audit_2026-11-18.json) records the exact release
manifest, ZIP hash, input-order hashes, counts and local validation boundaries.
The parent `LATEST.json` points explicitly to this release. Earlier implementation
check releases are historical, not the upload target.

Rebuild locally without cloud/model operations:

```sh
export BRANDBRIDGE_OUTPUT01_COLAB_RELEASE_ROOT="$PWD/.local/output_01/step4"
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output_01.py prepare-colab
```

The single entry YAML explicitly binds the Step 3 package/manifest. The builder
verifies that package and creates a unique release; no newest-file heuristic or
DB fallback is used. Its code ZIP is allowlisted and imports as
`brandbridge_output01` outside the repository. The Step 3 data package and its
older data-only code bundle remain unchanged. The new Step 4 bundle supplies all
seven required modules, including the embedding/cache/runtime modules.

## Pinned model and numerical contract

The encoder and tokenizer use the same immutable revision:
`intfloat/multilingual-e5-small@fd1525a9fd15316a2d503bf26ab031a61d056e98`.
This is verified against the [publisher's pinned file tree](https://huggingface.co/intfloat/multilingual-e5-small/tree/fd1525a9fd15316a2d503bf26ab031a61d056e98), not mutable `main`.
The [pinned safetensors file](https://huggingface.co/intfloat/multilingual-e5-small/blob/fd1525a9fd15316a2d503bf26ab031a61d056e98/model.safetensors)
reports SHA256
`1a55775f53449dac10a2bcbc312469fac40b96d53198c407081a831f81c98477`.

Only config, safetensors and fast-tokenizer files are downloaded. Public access
uses `token=False`, never copied credentials. On the user-run download the Hub's
resolved commit and each file size are checked; JSON/git blobs and LFS objects
are checked against their pinned metadata, and weights against the independently
recorded SHA above. The runtime records actual SHA256/byte sizes for every artifact
and the expected/actual total download footprint. Local preparation has no actual
model-download-size measurement. The allowlist avoids the `.bin`, ONNX and other
alternate weight copies. See the [official pinned-download API guidance](https://huggingface.co/docs/huggingface_hub/guides/download).

Encoder behavior: frozen parameters, eval mode, inference mode/no gradients,
float32 weights/output, explicitly disabled autocast/TF32, eager attention,
attention-mask-aware mean pooling, then L2 normalization; **384 dimensions**.
The prepared `model_text` is passed verbatim. It already contains `query: ` and
` </s> `; no second prefix, new cleaning, label text or segmentation is added.
Default max length is **128**, initial batch **64**, chunk **512**. Changes must
be explicit and produce a distinct cache identity. No hidden dtype/length/weight
or CPU fallback occurs. Numerical identity across different hardware is not
claimed; actual environment/hardware is recorded.

## Run in Colab

1. Keep the Step 3 training data under your manually chosen new project root:
   `BrandBridge_Output01_FrozenE5_v1/datasets/<snapshot_version>/train_validation/`.
   Use the existing Step 3 ZIP/instructions. Never upload its local export parent,
   protected Test, quarantine, Docker data, credentials or frozen source JSONL.
2. Extract `colab_starter.zip` locally and upload its **contents** into
   `<project>/code/<bundle_version>/`. Exact versions/hashes are in the release
   manifest and embedding config. Open a working copy of the supplied
   `BrandBridge_Output01_Frozen_Embeddings.ipynb` in Colab. Do not execute/save the
   original files in the checksummed release folder.
3. Run the mount cell. Set `PROJECT_ROOT` to the actual existing project folder
   under `/content/drive`; no account/Drive destination is guessed or created by
   local code. The suggested hierarchy is new, not a claim that it exists.
4. Select a GPU runtime. Leave `DEVICE="cuda"`; the preflight stops with guidance
   if no GPU is available. Use CPU only by explicitly setting `DEVICE="cpu"`.
5. Verify the hardcoded data/code/dependency hashes. Install the exact target pins
   in a **fresh text-only Python 3.11/3.12 runtime**. The install cell explicitly
   removes optional preinstalled torchvision/torchaudio/torchtext to avoid their
   incompatible Torch requirements, then installs the pinned text stack. No local
   installation is performed by preparation. Restart if Colab requests it; rerun
   mount/config/hash cells and continue after the install cell.
6. Run the installed-version and `pip check` cell. Stop on conflicts rather than
   changing pins silently. The dependency set is a target environment; local
   compilation/import tests do **not** establish successful Colab installation,
   CUDA support or compatibility with every preinstalled Colab package. Resolve
   reported fresh-runtime conflicts before continuing. The core target pins are
   Torch 2.6.0, Transformers 4.48.3, Tokenizers 0.21.0, Hub 0.28.1, Safetensors 0.5.3
   and NumPy 2.2.6, with the listed data/interface pins.
7. Inspect CPU/GPU/RAM/free disk. The preflight requires 4 GiB of free local space.
   Stage only manifest-listed training-package files to `/content`; each copy is
   rehashed. A different already imported code bundle requires a session restart.
8. Set `ALLOW_MODEL_DOWNLOAD=True` and run the pinned-download cell. Inspect the
   recorded revisions/bytes and the two static English/Hindi smoke vectors. This
   smoke check validates shape/finite/unit norms; it is not an accuracy test.
9. Run the aggregate token-length/truncation audit by split/language. Counts
   include special tokens and the unchanged prepared prefix/separator. The audit
   records p50/p95/p99/max and the number/share exceeding 128; no caption/ID preview
   is printed. Actual tokenizer counts are available only after your model setup.
10. Review the explicit `<project>/caches` destination, then set
    `WRITE_CACHES_TO_DRIVE=True`. Leave `RESUME[split]=False` for a fresh split.
    Run encoding. Progress logs show only split/row counts/batch size, not IDs/text.
11. Accept a split cache only after its `complete.json` verifies all artifacts,
    vector dtype/shape/finite values/norms and the saved/read-back matrix.

The notebook mounts/downloads/writes only when **you run its cells**. It does not
launch a background job from this workspace. No local Drive write has happened.

## Cache identity, indexes and safe restart

Each split has its own content-keyed cache directory. Identity includes ordered
post IDs/input hashes, selected/skipped membership, preprocessing versions, full
encoder/tokenizer artifact hashes/pins, pooling/normalization/precision/max length,
batch/chunk policy, configured device/library pins and implementation hashes.
Labels never feed the encoder or its numerical cache identity. A separate
`supervised_references/<hash>.json` binds the actual label-bearing Parquet,
train/validation membership, taxonomy and package hashes for later supervised runs.
Thus a label-only change with the same selected inputs can reuse verified vectors
while recording a new label reference.

`index.jsonl` aligns post ID, input hash, split, embedding index, language, token
count, truncated flag and encoded token count. Any provided gated, unlabelled or
otherwise ineligible row has a null embedding index and an explicit skipped reason;
there is **no fake zero embedding**. The current Step 3 package already excludes
all gate/conflict quarantine rows, so it has zero such rows inside the uploaded
Parquet files. Those original local rows remain in the Step 3 quarantine audit,
not in Colab or an embedding matrix. Offline fixtures exercise mixed eligible/
gate/unlabelled inputs to verify the index behavior.

Each completed chunk has an ordered-input fingerprint, start/stop offsets,
float32 `.npy`, file checksum and completion marker. Local files use temporary
writes, flush/fsync and atomic replace. Drive publication copies to a unique
partial name, checks the readback hash, replaces, rechecks, and publishes the
completion marker **last**; it does not assume Drive rename is transactional.
Incomplete chunks never count. The final `.npy` is assembled from verified chunks,
then copied/read back and checked before final `complete.json` is published.
No vector or checkpoint is accepted from a filename/date alone.

After interruption, rerun setup with the same data/model/config and explicitly
set `RESUME[split]=True` **only** for a split whose keyed directory already exists.
Leave False for a split not yet started. Completed chunks are reverified and
skipped; incomplete unmarked copies are re-encoded. Corrupt completed artifacts
stop for explicit repair/recompute rather than silently being reused or deleted.
Changing inputs/settings/model gives a different cache identity; a requested
resume with no matching identity stops and asks you to start fresh deliberately.

OOM produces `recoverable_status.json` and preserves completed chunks. Optional
batch halving is disabled by default; enable its bounded policy explicitly before
starting. It can reduce 64→32→16, at most twice, with changes recorded in chunk
metadata/completion and restored when completed chunks are resumed. Different
policy settings produce a new cache identity. No precision, max-length, model
weight or implicit device change is used to escape an OOM. A hard runtime kill
may prevent a status write, but valid prior chunk markers still govern restart.

The final cache includes `.npy`, full per-input index/token metadata, aggregate
length audit, job identity, chunk markers and completion manifest with model,
code and environment metadata. Expected vector payload is about 124 MiB for both
splits, plus duplicate chunk storage/indexes/manifests. Actual timing, resource use
and truncation rates must come from the user-run notebook, not local estimates.

## Local validation boundary

Tests use fake encoders and tiny synthetic tensors only. They cover pooling with
padding, frozen/eval/no-grad float32 execution, exact unchanged model input,
mocked Git/LFS artifact verification, missing-GPU refusal, type/norm checks,
length/index alignment, no Test split API, explicit resume, interrupted/unmarked
chunks, corrupt completion, changed identity refusal, label-only reuse, OOM and
bounded reduction/history. All notebook Python cells are compiled and have no
saved execution outputs; all bundled modules import outside this repository.
These checks are **not proof of actual Colab model download or GPU execution**.

## Verified local preparation — 18 November 2026

Bundle version: `output01_embeddings_v1_8973efeac35c`.
The starter ZIP is 21,398 bytes; SHA256
`382429ad82af1619b4b2a6ed60ae61707cf506b221bfc50e4459e708c3bd0950`.
Upload its extracted files under the corresponding `code/<bundle_version>/`.

The offline Parquet audit verified **75,346 Train** and **9,150 Validation**
eligible prepared inputs, including their unchanged input hashes/query prefixes
and order fingerprints. It performed no tokenization with the real tokenizer or
model inference. **96 tests and Ruff passed.** Model weights downloaded locally:
**none**. Real caption vectors computed locally: **zero**. Colab execution and
target dependency installation remain unverified until you run the notebook.

### Observed Colab preinstalled-package conflicts

On the user's Python 3.12.13/L4 runtime, all embedding pins matched but global
`pip check` reported FastAI/timm missing torchvision, diffusers/gradio requiring
newer Hub/Safetensors, missing IPython Jedi, and Numba 0.60 incompatible with NumPy
2.2.6. In the dedicated text-only runtime, remove unused fastai/timm/diffusers/gradio,
install Jedi 0.19.2 and Numba 0.61.2, then rerun `pip check`. Numba 0.61.2 explicitly
supports NumPy 2.2 ([release notes](https://numba.readthedocs.io/en/stable/release/0.61.2-notes.html)).
The generator now includes this cleanup for future releases. Existing checksummed
release files/data remain unchanged; the running session can apply the explicit
cleanup cell without changing any embedding-library pins. Successful execution
of this recovery is not presumed until the user reports its output.
