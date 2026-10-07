# Portable embeddings: VS Code + Colab GPU

Use the same model adapters on CPU, Apple MPS or NVIDIA CUDA. The ordinary local
worker remains unchanged. This workflow exports text locally, runs inference
without database access, and imports vectors locally. No migration is required.

## First local trial (backend terminal)

Keep the embedding environment active and Docker running. Start with 20 sources:

```bash
python -m app.ml.embedding_portable export --limit 20 --output embedding_outputs/portable/sources.json
python ../scripts/package_embedding_runtime.py
```

To test everything locally before Colab, use a fresh result folder:

```bash
python -m app.ml.embedding_portable infer --bundle embedding_outputs/portable/sources.json --output embedding_outputs/portable/local_qwen --model qwen --revision 97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3 --device mps
python -m app.ml.embedding_portable import --bundle embedding_outputs/portable/sources.json --results embedding_outputs/portable/local_qwen --operator 'Mohit Gupta'
```

Import defaults to a dry run: validates under row locks, then rolls back. Repeating
with `--commit` saves a completed audited run. Dry runs print proposed UUIDs; those
UUIDs are not persisted. Existing complete jobs with identical configuration/source
hashes are skipped. Validate before committing:

```bash
python -m app.ml.embedding_portable import --bundle embedding_outputs/portable/sources.json --results embedding_outputs/portable/local_qwen --operator 'Mohit Gupta' --commit
```

## Colab from VS Code

1. Install Google's **Colab** extension (publisher Google) and its Jupyter dependency.
2. Open `notebooks/portable_embeddings_colab.ipynb`.
3. Select Kernel > Colab > New Colab Server; sign in and select an available GPU.
4. Right-click `embedding_runtime.zip` and `sources.json` in VS Code's Explorer,
   then **Upload to Colab**. Inspect the Colab Contents panel and confirm the paths.
5. Run notebook cells in order. The CUDA check refuses a CPU-only runtime.
6. Transfer the resulting ZIP to your Mac and extract it to
   `backend/embedding_outputs/portable/remote_qwen/`.
7. Run the local import dry run, then commit, using that results directory.

Official setup/file transfer guide:
https://github.com/googlecolab/colab-vscode/wiki/User-Guide

The notebook uses uploaded inference code, so a private GitHub token and a remote
clone of the whole repository are unnecessary. Python calls made by the Colab
notebook execute remotely; your ordinary VS Code terminal still executes locally.
No local database password is uploaded. Input captions/bios do go to the remote
runtime; upload only the intended export.

## Resuming and keeping checkpoints

Each completed source has an atomic checkpoint JSON. Rerun with the same source
bundle, model settings, package versions and result directory to resume. If the
configuration changes, use a new output folder. Corrupted checkpoints fail visibly.
By default `/content` is temporary. For checkpoints that survive runtime deletion,
mount Google Drive with the extension and set notebook OUTPUT to a Drive folder
before starting inference. Keep the source export and result ZIP as a matched pair.
The final results file is written atomically; import requires COMPLETED metadata.

## Metadata and compatibility

Exports carry source IDs, full text SHA-256, provenance and an ordered bundle hash.
Results record immutable model revision, dimensions, prefixes, token budget,
normalization, dtype, package versions, device, batch size and completion counts.
Import validates source and result hashes, vector shapes/unit norms, complete source
coverage, chunk offsets/input prefixes and current source text, creator ownership
and provenance. Any changed/deleted source aborts the whole import with rollback.
Import acquires the same configuration lock used by the local worker.

Package versions are part of the existing configuration fingerprint. A Colab run
with different packages is stored as a **new configuration**, even with the same
weights. This is deliberate: do not overwrite its metadata to force it into the
local configuration. Use its new ID for retrieval. For exact configuration reuse,
match inference packages/dtype and all processing settings. Devices are recorded
but are not part of the vector configuration fingerprint.

Token counts are recorded by the shared tokenizer during remote inference. Import
checks bounds and exact input text but does not download a tokenizer to recompute
the counts. Hashes detect accidental mismatches; they are not digital signatures.
Import only results produced by your own trusted runtime. At present all results
must complete before import; an interrupted run resumes remotely first.

The importer validates the complete result set in memory and writes in one
transaction. This is appropriate for the present dataset; much larger datasets
may need a streaming importer. One writer per output directory is required.

## GitHub and data

Commit Python modules, this notebook with cleared outputs, tests and docs.
All bundles, checkpoints, result ZIPs and vectors belong under ignored
`embedding_outputs/`. Notebook outputs can reveal data; clear them before committing.
Neither GitHub nor the extension automatically transfers local vectors to Colab.
