"""Build an independent private Method 02 archive, preserving working originals."""

import hashlib
import importlib.metadata
import json
import shutil
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path("/Users/mohitgupta1989/local_projects/GITHUB_BBAI/BrandBridge_AI")
BASE = Path("experiments/category_classification")
OUTPUTS = BASE / "outputs"
METHOD = "category_classification_method_02_FROZEN_EMBEDDINGS"
RUNS = {
    "baseline": OUTPUTS
    / "2026-11-12_175102_category_classification_method_02_FROZEN_EMBEDDINGS_60073698",
    "tune": OUTPUTS
    / "2026-11-12_175142_category_classification_method_02_FROZEN_EMBEDDINGS_c36eba63",
}
CACHE = (
    OUTPUTS
    / "method02_embedding_cache/cbb47bfa6c9ced281a4261123158470d0c6a0c5c83b0f81337cfd783a490ef56"
)
DATA = BASE / "datasets/freeze_v1_caption_v1"
stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
archive = (
    ROOT / BASE / "archives" / ("method_02_v1_" + stamp + "_" + uuid.uuid4().hex[:8])
)
archive.mkdir(mode=0o700)
repo = archive / "payload/repository"
repo.mkdir(parents=True)
(archive / ".gitignore").write_text("/payload/\n")


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def copy(relative):
    source = ROOT / relative
    target = repo / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(
            source,
            target,
            symlinks=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".locks"),
        )
    else:
        shutil.copy2(source, target)
    print("Preserved:", relative, flush=True)


assert (
    sha(ROOT / DATA / "dataset.parquet")
    == "fcdc35ed4935cf7d85b981d19d0352af9c29b84547974ed5589b58d8d2fabb05"
)
assert (
    sha(ROOT / DATA / "split_manifest.parquet")
    == "c84c037f29d634e037c9a69f131137a0032cb3ef3ef821c245da84e10abf93f4"
)
original = {}
for directory in [*RUNS.values(), CACHE, DATA, OUTPUTS / "method02_models"]:
    for file in (ROOT / directory).rglob("*"):
        if (
            file.is_file()
            and "__pycache__" not in file.parts
            and ".locks" not in file.parts
        ):
            original[str(file.relative_to(ROOT))] = sha(file)
for relative in [
    *RUNS.values(),
    CACHE,
    DATA,
    OUTPUTS / "method02_models",
    OUTPUTS
    / "2026-11-12_172802_category_classification_method_02_FROZEN_EMBEDDINGS_token_audit_e7819f93",
    OUTPUTS / "2026-11-12_method02_handoff_3ee9ab91",
    Path("backend/app/ml/training/category_classification"),
    Path("backend/app/ml/bbdata"),
    Path("backend/app/ml/evaluation"),
    Path("backend/app/ml/inference"),
    Path("backend/tests/unit/test_frozen_embeddings.py"),
    Path("backend/tests/unit/test_category_classification.py"),
    Path("backend/tests/unit/test_category_audit.py"),
    Path("scripts/train_category_classifier.py"),
    Path("backend/requirements-frozen-embeddings.txt"),
    Path("backend/requirements-category-classification.txt"),
    Path("backend/requirements.txt"),
    Path("backend/requirements-dev.txt"),
    Path("backend/pyproject.toml"),
    BASE / "configs/category_classification_method_02_FROZEN_EMBEDDINGS.yaml",
]:
    copy(relative)
for relative in [
    "backend/app/__init__.py",
    "backend/app/ml/__init__.py",
    "backend/app/ml/training/__init__.py",
    "backend/tests/conftest.py",
    "docs/ml/category_classification_working_agreement.md",
    "docs/ml/category_classification.md",
    "docs/ml/category_classification_method_02_FROZEN_EMBEDDINGS.md",
    "docs/ml/category_classification_method_02_results.md",
    "AGENTS.md",
    "backend/app/ml/AGENTS.md",
]:
    if (ROOT / relative).exists():
        copy(Path(relative))
for path in repo.rglob("*"):
    if path.is_symlink():
        assert path.resolve().is_relative_to(repo) and path.exists(), str(path)
for relative, checksum in original.items():
    assert sha(repo / relative) == checksum, relative
    assert sha(ROOT / relative) == checksum, relative
shutil.copy2("/tmp/verify_method02_archive.py", archive / "verify_archive.py")
shutil.copy2("/tmp/preserve_method02.py", archive / "build_archive_snapshot.py")
pd_manifest = json.loads((ROOT / RUNS["tune"] / "manifest.json").read_text())
manifest = {
    "method_id": METHOD,
    "archive_version": "1.0.0",
    "archive_id": archive.name,
    "created_at_utc": datetime.now(UTC).isoformat(),
    "status": "copied_pending_integrity_verification",
    "repository_copy": "payload/repository",
    "dataset_dir": str(DATA),
    "dataset_sha256": pd_manifest["dataset_hash"],
    "split_sha256": pd_manifest["split_hash"],
    "encoder_id": "intfloat/multilingual-e5-base",
    "encoder_revision": pd_manifest["encoder"]["revision"],
    "encoder_weights_and_tokenizer": str(OUTPUTS / "method02_models"),
    "embedding_cache": str(CACHE),
    "cache_key": CACHE.name,
    "runs": {key: str(value) for key, value in RUNS.items()},
    "selected_candidate": 3,
    "selected_settings": {"C": 1.0, "class_weight": "balanced"},
    "unique_classifier_fits": 6,
    "labels": pd_manifest["labels"],
    "dataset_counts": {"Train": 26708, "Development": 6986},
    "original_files_preserved": len(original),
    "original_run_and_cache_hashes_unchanged": True,
    "packages": {
        d.metadata["Name"]: d.version for d in importlib.metadata.distributions()
    },
    "source_provenance": {
        "revision": pd_manifest["code_revision"],
        "dirty": pd_manifest["dirty_working_tree"],
    },
    "limitations": [
        "Development selection only; not Test or production approval.",
        "93.28% synthetic Development; unknown label provenance.",
        "1576 cross-split heuristic template signatures affect 48.78% of Development.",
        "Rare category supports and sequential Development tuning limit conclusions.",
        "Local independent copy only; not an off-device backup.",
    ],
    "training": False,
    "test_access": False,
    "database_access": False,
}
(archive / "archive_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
shutil.copy2(
    ROOT / OUTPUTS / "2026-11-12_method02_handoff_3ee9ab91/comparison.csv",
    archive / "comparison.csv",
)
(archive / "README.md").write_text(f"""# Method 02 archive v1.0.0

Preserved `{METHOD}` and its complete embedding cache. Originals remain unchanged.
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
python -B scripts/train_category_classifier.py predict \\
  --config {BASE}/configs/{METHOD}.yaml \\
  --bundle {RUNS["tune"]}/inference_bundle_manifest.json \\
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
""")
checked = subprocess.run(
    [sys.executable, "-B", str(archive / "verify_archive.py"), "--build-check"],
    capture_output=True,
    text=True,
    check=True,
)
report = json.loads(checked.stdout)
(archive / "integrity_report.json").write_text(json.dumps(report, indent=2) + "\n")
manifest["status"] = "complete_integrity_checks_passed"
(archive / "archive_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
files = sorted(
    p
    for p in archive.rglob("*")
    if p.is_file() and p.name != "CHECKSUMS.sha256" and "__pycache__" not in p.parts
)
(archive / "CHECKSUMS.sha256").write_text(
    "".join(sha(p) + "  " + str(p.relative_to(archive)) + "\n" for p in files)
)
final = subprocess.run(
    [sys.executable, "-B", str(archive / "verify_archive.py")],
    capture_output=True,
    text=True,
    check=True,
)
print(final.stdout)
print("ARCHIVE:", archive, flush=True)
