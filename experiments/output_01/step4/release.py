"""Build an offline, allowlisted Colab starter. Never mounts/downloads/encodes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import yaml

from experiments.output_01.audit import canonical, digest
from experiments.output_01.portable.brandbridge_output01.embedding_runtime import (
    REVISION,
    WEIGHTS_SHA256,
)
from experiments.output_01.portable.brandbridge_output01.reader import verify_package
from experiments.output_01.step2.preprocessing import sha

REPO = Path(__file__).resolve().parents[3]
ALLOWLIST = (
    "__init__.py",
    "schema.py",
    "reader.py",
    "preprocessing.py",
    "embedding_runtime.py",
    "embedding_cache.py",
    "embeddings.py",
)
PINS = {
    "torch": "2.6.0",
    "transformers": "4.48.3",
    "tokenizers": "0.21.0",
    "huggingface-hub": "0.28.1",
    "safetensors": "0.5.3",
    "numpy": "2.2.6",
    "pyarrow": "26.0.1",
    "regex": "2026.11.9",
    "PyYAML": "6.0.3",
    "psutil": "7.2.2",
}


def notebook(config, code_hash, requirements):
    cells = []

    def md(text):
        cells.append(
            {
                "cell_type": "markdown",
                "metadata": {},
                "source": text.splitlines(keepends=True),
            }
        )

    def code(text):
        compile(text, "<notebook>", "exec")
        cells.append(
            {
                "cell_type": "code",
                "metadata": {},
                "execution_count": None,
                "outputs": [],
                "source": text.splitlines(keepends=True),
            }
        )

    md(
        "# BrandBridge Output 01 — frozen Train/validation embeddings\nUser-run notebook: not executed in Colab during local preparation. No Test data, classifier fitting or accuracy evaluation. Configure paths and execution switches deliberately. Run on Python 3.11/3.12; use a fresh GPU runtime. Install cell may require a session restart before importing model libraries. Do not edit checksummed package files.\n"
    )
    code('from google.colab import drive\ndrive.mount("/content/drive")\n')
    code(
        """from pathlib import Path
import json, hashlib, os, shutil, subprocess, sys, zipfile
# REPLACE the empty root with your actual existing project folder after manual upload.
PROJECT_ROOT = ""
SNAPSHOT = """
        + repr(config["snapshot_version"])
        + """
BUNDLE_VERSION = """
        + repr(config["bundle_version"])
        + """
DEVICE = "cuda"  # CPU is allowed only by explicitly changing this to "cpu".
ALLOW_MODEL_DOWNLOAD = False  # Set True to authorize the pinned public download.
WRITE_CACHES_TO_DRIVE = False  # Set True after inspecting all roots below.
RESUME = {"train": False, "validation": False}  # Set each split explicitly.
ALLOW_BATCH_REDUCTION = False
INITIAL_BATCH = 64
MINIMUM_BATCH = 16
if not PROJECT_ROOT.strip(): raise ValueError("Set PROJECT_ROOT explicitly; no destination is assumed")
project = Path(PROJECT_ROOT).expanduser().resolve()
if not project.is_dir(): raise ValueError("Configured project root does not exist")
if not project.is_relative_to(Path("/content/drive").resolve()): raise ValueError("PROJECT_ROOT must be under the explicit Drive mount; do not save caches only to ephemeral /content")
package = project / "datasets" / SNAPSHOT / "train_validation"
release = project / "code" / BUNDLE_VERSION
cache_destination = project / "caches"
print({"package": str(package), "release": str(release), "cache_destination": str(cache_destination), "device": DEVICE})
"""
    )
    code(
        """# Standard-library hash verification happens BEFORE imports or dependency installation.
def checksum(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1048576), b""): h.update(block)
    return h.hexdigest()
EXPECTED_DATA_MANIFEST = """
        + repr(config["data_manifest_sha256"])
        + """
EXPECTED_CODE_BUNDLE = """
        + repr(code_hash)
        + """
EXPECTED_PINS = """
        + repr(sha(requirements))
        + """
if checksum(package / "manifest.json") != EXPECTED_DATA_MANIFEST: raise ValueError("Wrong data package manifest")
data_manifest = json.loads((package / "manifest.json").read_text())
expected_names = set(data_manifest["files"]) | {"manifest.json"}
if {str(p.relative_to(package)) for p in package.rglob("*") if p.is_file()} != expected_names: raise ValueError("Unexpected or missing data package files")
for name, info in data_manifest["files"].items():
    path = (package / name).resolve()
    if not path.is_relative_to(package.resolve()) or checksum(path) != info["sha256"]: raise ValueError("Data package checksum mismatch")
if checksum(release / "code_bundle.zip") != EXPECTED_CODE_BUNDLE: raise ValueError("Wrong code bundle")
if checksum(release / "requirements-colab.lock.txt") != EXPECTED_PINS: raise ValueError("Dependency lock changed")
print({"data_verified": True, "code_verified": True})
"""
    )
    code("""# A tested dependency resolution is still required in YOUR actual Colab runtime.
if sys.version_info[:2] not in ((3, 11), (3, 12)): raise RuntimeError("Use a Python 3.11/3.12 runtime for this pinned environment")
# Text-only fresh runtime: remove optional preinstalled audio/vision packages whose
# Torch pins otherwise conflict. No application or data files are changed.
subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "torchvision", "torchaudio", "torchtext", "fastai", "timm", "diffusers", "gradio"], check=True)
subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", "-r", str(release / "requirements-colab.lock.txt"), "jedi==0.19.2", "numba==0.61.2"], check=True)
print("If Colab requests a restart, restart the session and rerun mount/config/hash cells; then skip this install cell.")
""")
    code(
        """import importlib.metadata
PINS = """
        + repr(PINS)
        + """
mismatches = {p: {"expected": v, "installed": importlib.metadata.version(p)} for p, v in PINS.items() if importlib.metadata.version(p) != v}
if mismatches: raise RuntimeError("Dependency mismatch: " + json.dumps(mismatches))
# Stop on dependency conflicts rather than silently running a mixed environment.
subprocess.run([sys.executable, "-m", "pip", "check"], check=True)
local_root = Path("/content/brandbridge_output01")
code_root = local_root / BUNDLE_VERSION
code_root.mkdir(parents=True, exist_ok=True)
ALLOWED_CODE = """
        + repr(["brandbridge_output01/" + n for n in ALLOWLIST])
        + """
with zipfile.ZipFile(release / "code_bundle.zip") as z:
    if set(z.namelist()) != set(ALLOWED_CODE): raise ValueError("Code allowlist mismatch")
    z.extractall(code_root)
loaded = sys.modules.get("brandbridge_output01")
if loaded is not None and not Path(loaded.__file__).resolve().is_relative_to(code_root.resolve()): raise RuntimeError("Restart the session before using a different code bundle")
sys.path.insert(0, str(code_root))
from brandbridge_output01.embedding_runtime import preflight, download_pinned, FrozenE5
from brandbridge_output01.embeddings import plan, encode_partition
from brandbridge_output01.embedding_cache import validate_vectors
from brandbridge_output01.reader import verify_package
runtime = preflight(DEVICE, local_root)
runtime["installed_packages"] = sorted({d.metadata["Name"]: d.version for d in importlib.metadata.distributions()}.items())
# Avoid paths/URLs from unrelated environment packages in logs.
print({k: v for k, v in runtime.items() if k != "installed_packages"})
"""
    )
    code("""# Stage ONLY the manifest-listed Train/validation package, never its local export parent.
local_package = local_root / SNAPSHOT / "train_validation"
local_package.mkdir(parents=True, exist_ok=True)
for name in sorted(expected_names):
    destination = local_package / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".partial")
    shutil.copyfile(package / name, temporary)
    if checksum(temporary) != checksum(package / name): raise IOError("Staging checksum mismatch")
    os.replace(temporary, destination)
verify_package(local_package)
print({"staged_rows": data_manifest["metadata"]["rows"], "internal_test_staged": False})
""")
    code("""# Explicit pinned download. Only safetensors/config/fast-tokenizer assets are allowed.
model_path, model_metadata = download_pinned(local_root / "models", allow_download=ALLOW_MODEL_DOWNLOAD)
print({"encoder_revision": model_metadata["encoder_revision"], "tokenizer_revision": model_metadata["tokenizer_revision"], "artifact_bytes": model_metadata["artifact_bytes"]})
encoder = FrozenE5(model_path, DEVICE, model_metadata, max_length=128)
smoke_inputs = ["query: A small smoke check </s> example", "query: यह एक परीक्षण है </s> उदाहरण"]
smoke = encoder.encode(smoke_inputs)
validate_vectors(smoke, 2)
print({"smoke_shape": list(smoke.shape), "dtype": str(smoke.dtype), "finite_and_unit_norm": True})
""")
    code("""from brandbridge_output01.embeddings import length_audit
# Aggregate audit only. No caption/ID previews or Test inspection.
for split in ("train", "validation"):
    selected, index = plan(local_package, split)
    summary = length_audit(selected, index, encoder, 128)
    print({"split": split, "length_audit": summary})
""")
    code("""if not WRITE_CACHES_TO_DRIVE: raise ValueError("Review cache_destination, then explicitly enable WRITE_CACHES_TO_DRIVE")
settings = {"max_length": 128, "dimension": 384, "dtype": "float32", "pooling": "attention_mask_mean", "normalization": "l2", "batch_size": INITIAL_BATCH, "chunk_size": 512, "minimum_batch_size": MINIMUM_BATCH, "allow_batch_reduction": ALLOW_BATCH_REDUCTION, "maximum_batch_reductions": 2, "device": DEVICE, "library_pins": PINS}
for split in ("train", "validation"):
    result = encode_partition(local_package, split, encoder, settings, local_root / "cache_work", cache_destination, resume=RESUME[split], environment=runtime)
    print({k: v for k, v in result.items() if k != "length_audit"})
print("Train/validation caches verified. No Test data encoded; no accuracy was measured.")
""")
    md(
        "## Interrupted session / OOM\nCompleted chunks are accepted only with matching identity/order and verified byte checksums. Remount/configure, reinstall or verify dependencies, stage data and download the SAME pin again; set RESUME[split] = True only for the existing split cache. Leave False for a split not yet started. Corrupt completed chunks stop; incomplete copies have no valid completion marker and are retried under explicit resume. An OOM preserves completed chunks and emits recoverable_status.json. Optional bounded batch halving must be explicitly enabled in settings before starting; changing policy/device/dependencies creates a new cache identity. No precision, max-length, encoder-weight or implicit CPU changes occur. Do not treat partial embeddings.npy or chunks without markers as usable. Final complete.json is published last after copy/readback and vector round-trip validation.\n"
    )
    return {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "kernelspec": {
                "name": "python3",
                "display_name": "Python 3",
                "language": "python",
            }
        },
        "cells": cells,
    }


def run(config_path):
    config = yaml.safe_load(config_path.read_text())
    step = config["step4"]
    shared = (REPO / step["training_package"]).resolve()
    if digest(shared / "manifest.json") != step["training_manifest_sha256"]:
        raise ValueError("explicit Step3 training package identity mismatch")
    verify_package(shared)
    output = Path(os.environ[step["output_env"]]).expanduser().resolve()
    if output.is_relative_to(shared):
        raise ValueError("starter must not modify data package")
    if (
        output.is_relative_to(REPO)
        and subprocess.run(
            ["git", "check-ignore", "-q", str(output) + "/"], cwd=REPO, check=False
        ).returncode
    ):
        raise ValueError("private releases must be Git ignored")
    out = output / ("colab_release_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ"))
    out.mkdir(parents=True, exist_ok=False)
    portable = REPO / "experiments/output_01/portable/brandbridge_output01"
    hashes = {n: digest(portable / n) for n in ALLOWLIST}
    bundle_version = "output01_embeddings_v1_" + sha(canonical(hashes))[:12]
    with zipfile.ZipFile(
        out / "code_bundle.zip", "x", compression=zipfile.ZIP_DEFLATED
    ) as z:
        for name in ALLOWLIST:
            z.write(portable / name, "brandbridge_output01/" + name)
    requirements = "\n".join(p + "==" + v for p, v in PINS.items()) + "\n"
    (out / "requirements-colab.lock.txt").write_text(requirements)
    meta = json.loads((shared / "manifest.json").read_text())
    settings = {
        "bundle_version": bundle_version,
        "snapshot_version": meta["metadata"]["snapshot_version"],
        "data_manifest_sha256": digest(shared / "manifest.json"),
        "model_id": "intfloat/multilingual-e5-small",
        "model_revision": REVISION,
        "tokenizer_revision": REVISION,
        "weights_sha256": WEIGHTS_SHA256,
        "max_length": 128,
        "dimension": 384,
        "dtype": "float32",
        "pooling": "attention_mask_mean",
        "normalization": "l2",
        "batch_size": 64,
        "download_allowlist": [
            "config.json",
            "model.safetensors",
            "tokenizer.json",
            "tokenizer_config.json",
            "special_tokens_map.json",
        ],
        "runtime_execution": "user-run only; local preparation did not download or encode",
    }
    (out / "embedding_config.json").write_text(json.dumps(settings, indent=2) + "\n")
    nb = notebook(settings, digest(out / "code_bundle.zip"), requirements)
    (out / "BrandBridge_Output01_Frozen_Embeddings.ipynb").write_text(
        json.dumps(nb, ensure_ascii=False, indent=2) + "\n"
    )
    with tempfile.TemporaryDirectory(prefix="output01_embed_import_") as tmp:
        with zipfile.ZipFile(out / "code_bundle.zip") as z:
            z.extractall(tmp)
        code = (
            "import sys;sys.path.insert(0,"
            + repr(tmp)
            + ");from brandbridge_output01 import embeddings,embedding_runtime,embedding_cache; assert embedding_runtime.REVISION=="
            + repr(REVISION)
        )
        subprocess.run(
            [sys.executable, "-I", "-c", code],
            cwd=tmp,
            check=True,
            capture_output=True,
            text=True,
        )
    (out / "RUN_IN_COLAB.txt").write_text(
        "Manual transfer only. No Colab job, Drive mount/write, model download or embedding computation ran locally.\nUpload this release under your actual configured BrandBridge_Output01_FrozenE5_v1/code/"
        + bundle_version
        + "/ . Open a working copy of the notebook.\nUse the existing Step3 training package under datasets/"
        + settings["snapshot_version"]
        + "/train_validation/ . Keep all internal Test/quarantine directories local.\nConfigure the actual project root, select a GPU (or explicitly choose CPU), and run cells in order. Verify hashes before installing/importing; restart after installation if requested.\nEnable pinned model download explicitly. After inspecting the aggregate token/truncation audit, enable writing to the explicit project caches/ destination.\nInspect per-split complete.json after encoding; chunks without completion markers do not count. Set per-split RESUME explicitly after interruption.\nThis release includes no captions, labels, embeddings, credentials or DB code; the separately verified Train/validation package supplies inputs.\nDependency pins are a target environment, not evidence of successful installation or GPU execution on Colab. If pip check fails, stop and resolve the fresh-runtime dependency conflict; never silently alter pins/precision.\n"
    )
    manifest = {
        "settings": settings,
        "git_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO, text=True
        ).strip(),
        "git_dirty": bool(
            subprocess.check_output(
                ["git", "status", "--porcelain"], cwd=REPO, text=True
            ).strip()
        ),
        "code_sources": hashes,
        "isolated_import_passed": True,
        "notebook_static_compile_passed": True,
        "colab_executed": False,
        "model_downloaded": False,
        "data_encoded": False,
        "files": {
            p.name: {"sha256": digest(p), "bytes": p.stat().st_size}
            for p in sorted(out.iterdir())
        },
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    with zipfile.ZipFile(
        out / "colab_starter.zip", "x", compression=zipfile.ZIP_DEFLATED
    ) as z:
        for path in sorted(out.iterdir()):
            if path.name != "colab_starter.zip":
                z.write(path, path.name)
    return out, True
