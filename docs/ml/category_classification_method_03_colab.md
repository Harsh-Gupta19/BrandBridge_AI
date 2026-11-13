# Method 03 on Colab GPU

Use the existing Method 03 workflow on a CUDA GPU, with the same frozen data/splits,
original 23 labels and pinned XLM-R revision. The Mac's failed MPS attempt is not resumed.
Colab starts a fresh baseline only after its own successful disposable GPU benchmark.
This preparation task did not upload data, mount an account, provision paid compute or
start cloud training. The user executes the notebook in their own account.

## Prepared files

* [Colab notebook](../../notebooks/model_experiments/BrandBridge_Method03_Colab.ipynb).
* Private transfer ZIP:
  `experiments/category_classification/outputs/colab_bundles/BrandBridge_Method03_Colab_20261112T194542Z_d40b5737.zip`
  (259,116,837 bytes, approximately 259 MB).
* ZIP SHA256: `16fd4d67cf45d00edb6ed765fba52d7fe2486a3ee7eaf0563ac67e239335ccc3`.
* [Package builder](../../scripts/package_method03_colab.py).
* [Isolated Colab dependencies](../../notebooks/model_experiments/requirements-method03-colab.txt).

The bundle captures current local source, including code not committed to Git. It
contains 66 verified files: ML source, config, isolated fixture tests, unchanged pool
snapshot files and checksum-verified comparison tables/per-category evidence.
The immutable snapshot includes excluded/unlabelled **pool** rows as originally saved;
training still selects the same 33,694 eligible records. Filtering the snapshot before
transfer would change its required raw-file fingerprint, so it is not rewritten.

No `.env`, credentials, application raw social dumps, protected Test data, Docker image,
trained model binaries, E5 model weights or embedding caches are included. Earlier
archive folders in the ZIP are **comparison-evidence subsets**, not full archive backups.
The full Method 01/02 archives remain unchanged on the Mac. Keep the ZIP private because
it contains captions. Do not commit it or share notebook outputs containing private text.

To prepare a fresh bundle after future source changes, from the repository root:

```bash
conda activate brandbridge
python scripts/package_method03_colab.py
```

The builder verifies original dataset/split hashes, pool roles and selected archive
evidence, creates a unique private ZIP, verifies its contents and prints its checksum.
It never uploads anything. To resume an existing run, use its original bundle/source;
a new bundle with changed code may be intentionally incompatible with exact resume.

## Step by step

1. Open [Google Colab](https://colab.research.google.com/).
2. Choose **File → Upload notebook** and select `BrandBridge_Method03_Colab.ipynb`.
3. Choose **Runtime → Change runtime type → GPU**, then connect.
4. Run notebook cells 1–6 in order. Cell 1 prompts for the prepared ZIP from your Mac;
   a 259 MB browser upload can take time. The notebook verifies every bundled file.
5. Allow Drive mounting in your own account when prompted. Check Drive's Storage page
   and leave about **12–15 GB free for one baseline**, more for additional/resumed runs.
6. Review the GPU smoke and dry-run resource estimate. If it passed, change
   `RUN_BASELINE = False` to `RUN_BASELINE = True` in cell 7, then run that cell.

Do not launch the baseline after a failed or partial smoke. The notebook requires a
completed CUDA update, changed encoder/head parameters, finite gradients, a saved full
checkpoint and consistent model reload. It does not silently shorten text, change dtype,
freeze layers or use CPU fallback. An unsuccessful smoke stops execution.

The notebook keeps Colab's installed CUDA PyTorch instead of installing a Mac/CPU wheel.
It installs isolated ML requirements, checks actual CUDA/GPU memory and local disk,
and runs tiny fixture checks outside the application's FastAPI/database conftest.
If pip requests a Python-session restart, restart and rerun setup; a replaced VM needs
the same ZIP uploaded again. No GitHub login, repository push or `.env` upload is needed.

Colab GPU types, availability and runtime limits vary, and its VM can be deleted.
The notebook checks the hardware actually assigned rather than promising a particular
GPU or completion time. See the [official Colab FAQ](https://research.google.com/colaboratory/faq.html).

## Configuration and storage

The notebook writes a separate CUDA YAML under the extracted project's ignored local
outputs directory; it does not overwrite the Mac configuration or earlier artifacts.

| Setting | Colab baseline |
|---|---|
| Device | CUDA; fails if unavailable |
| Model | `FacebookAI/xlm-roberta-base` |
| Model/tokenizer revision | `e73636d4f797dec63c3081bb6ed5c7b0bb3f2089` |
| Precision | float32, no mixed precision |
| Microbatch / accumulation | 1 / 16; effective batch 16 |
| Maximum length | 512, dynamic padding |
| Gradient checkpointing | Enabled |
| Determinism | Strict requests, fixed seeds, `CUBLAS_WORKSPACE_CONFIG=:4096:8` |
| Baseline | LR 2e-5, balanced loss, maximum 3 epochs |

The MPS-only warning policy is explicitly overridden for the CUDA run. A CUDA
deterministic-operation error stops the smoke rather than being hidden. The seeded
experiment does not promise bitwise equality across different hardware/environments.

Data, model downloads and the large **disposable smoke checkpoint** remain on the
Colab VM's local disk. Only small smoke measurements are copied to Drive. Successful
training runs write their selected models, resumable checkpoints, reports, predictions
and manifests to:

```text
My Drive/BrandBridge_Method03/outputs/<unique-run-id>/
```

The notebook also retains session environment/package/source receipts in that private
Drive folder. Do not disconnect during checkpoint saves. Writing multi-GB checkpoints
to mounted Drive can be slower and quota-limited; the notebook tests the filesystem's
required create/chmod/fsync/rename operations before training, but that small test cannot
prove enough account quota for a full save. A mounted filesystem's reported free space
may differ from the real Drive account quota—check that quota manually.

Training requires approximately 10.55 GB peak free checkpoint space under the configured
retention policy; keeping old/resumed runs increases total storage. The initial local
smoke also needs space for its roughly 3.34 GB full checkpoint. The notebook checks for
at least 15 GiB free VM disk before proceeding. No automatic deletion of preserved data
or old Drive runs is performed.

## Interruption and resume

The old run's `latest_checkpoint.json` points to its last published full checkpoint.
In a new GPU session, upload the **same ZIP**, mount the same Drive, reproduce the saved
Python/dependency/configuration environment and rerun checks/smoke. Then use cell 8's
`RUN_RESUME = True` and set `OLD_RUN` to the previous Drive run directory.

Resume creates a new run, preserves the old one and restores compatible model,
optimiser, scheduler, RNG and data-order state. Checksum/identity checks reject partial,
corrupt or incompatible checkpoints; they are not silently treated as warm starts.
Colab's Python/runtime image or preinstalled CUDA PyTorch can change, so exact resume
is not guaranteed after an environment change. Keep the original notebook/bundle and
environment receipt; investigate an identity rejection rather than bypassing it.

After completion, cell 9 can download the self-contained `report.html`. The inference
bundle, predictions and checkpoints remain under the run's Drive folder. Preserve the
complete run directory if transferring it back. Do not equate the small GPU smoke's
timing with the full three-epoch training time. Actual estimates come from your GPU.

## Local verification and limits

The prepared ZIP passed CRC and per-file SHA256 checks; notebook code cells compile
and contain no saved outputs. An extracted-bundle test runs the isolated tiny ML
fixtures and CPU `inspect` without the rest of the repository, database access or
model download. Colab login/mounting, CUDA execution, Drive quota and a full baseline
cannot be validated from this local Mac session; the notebook gates them at runtime.

No full baseline, tuning or Test evaluation was run by this preparation task. Earlier
datasets, runs, archives, E5 cache, production code and databases remain unchanged.
For modelling/evaluation details and known data limitations, use the
[Method 03 guide](category_classification_method_03_TRANSFORMER_FINE_TUNING.md).
