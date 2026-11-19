"""Build a minimal user-run head-training release; immutable sources stay read-only."""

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
from experiments.output_01.portable.brandbridge_output01.head_training import DEFAULT
from experiments.output_01.portable.brandbridge_output01.reader import verify_package
from experiments.output_01.step2.preprocessing import sha

REPO = Path(__file__).resolve().parents[3]
FILES = (
    "__init__.py",
    "schema.py",
    "reader.py",
    "embedding_cache.py",
    "head_data.py",
    "head_baselines.py",
    "head_hierarchy.py",
    "head_metrics.py",
    "head_mlp.py",
    "head_training.py",
    "head_predict.py",
    "head_cli.py",
)
PINS = {
    "torch": "2.6.0",
    "numpy": "2.2.6",
    "pyarrow": "26.0.1",
    "PyYAML": "6.0.3",
    "scikit-learn": "1.6.1",
    "scipy": "1.15.3",
    "joblib": "1.4.2",
    "threadpoolctl": "3.6.0",
}


def notebook(version, code_hash, package_manifest, pins_hash):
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
        compile(text, "<head-notebook>", "exec")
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
        "# BrandBridge Output 01 — cached-vector LR and multi-task MLP\nUser-run only. No encoder, model download, Test scoring, production database or automatic search. Restart the notebook kernel once when switching from the embedding bundle; keep the same GPU server and Drive cache files. Existing completed caches are read-only.\n"
    )
    code('from google.colab import drive\ndrive.mount("/content/drive")\n')
    code(
        """from pathlib import Path
import copy, hashlib, importlib.metadata, json, os, shutil, subprocess, sys, zipfile
PROJECT_ROOT = "/content/drive/MyDrive/BrandBridge_Output01_FrozenE5_v1"
project = Path(PROJECT_ROOT).resolve()
# These match the folders you verified during embedding. Edit ONLY if your actual paths differ.
PACKAGE = project / "datasets/snapshot_20261118T131611050618Z/train_validation/training_upload"
VERSION = """
        + repr(version)
        + """
RELEASE = project / "code" / VERSION
# Copy the EXACT two completed cache directories from the discovery cell below.
CACHE_DIRS = {"train": "", "validation": ""}
DEVICE = "cuda"  # explicit CPU is permitted; no fallback
RUN_LR = False
RUN_MLP = False
RESUME_RUN_IDS = {"lr": None, "mlp": None}
if not project.is_dir() or not project.is_relative_to(Path("/content/drive").resolve()): raise ValueError("Set an existing mounted Drive project root")
"""
    )
    code(
        """def sha256(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1048576), b""): result.update(block)
    return result.hexdigest()
if sha256(PACKAGE / "manifest.json") != """
        + repr(package_manifest)
        + """: raise ValueError("Wrong frozen training package")
if sha256(RELEASE / "code_bundle.zip") != """
        + repr(code_hash)
        + """: raise ValueError("Wrong head code bundle")
if sha256(RELEASE / "requirements-heads.lock.txt") != """
        + repr(pins_hash)
        + """: raise ValueError("Head dependency lock changed")
print({"data_and_code_hashes_verified": True})
# Metadata discovery ONLY. No newest/date selection and no Test traversal.
for split in ("train", "validation"):
    for complete in sorted((project / "caches").glob("*/" + split + "/complete.json")):
        metadata = json.loads(complete.read_text())
        print({"split": split, "cache_directory": str(complete.parent), "rows": metadata["rows"], "complete_manifest_sha256": sha256(complete)})
"""
    )
    code("""# Install only the head stack. No Transformers, Hub, tokenizer or encoder is installed/loaded.
if sys.version_info[:2] not in ((3, 11), (3, 12)): raise RuntimeError("Select the compatible Python 3.12 runtime, e.g. runtime2026.07")
# Dedicated text-only runtime: remove unused vision packages with incompatible Torch pins.
subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "torchvision", "fastai", "timm"], check=True)
subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", "-r", str(RELEASE / "requirements-heads.lock.txt"), "jedi==0.19.2", "numba==0.61.2"], check=True)
print("Restart the kernel after installation, rerun mount/config/hash cells, then skip this install cell.")
""")
    code(
        """PINS = """
        + repr(PINS)
        + """
for name, expected in PINS.items():
    if importlib.metadata.version(name) != expected: raise RuntimeError("Installed dependency mismatch: " + name)
for module, distribution in {"numpy":"numpy", "torch":"torch", "scipy":"scipy", "sklearn":"scikit-learn", "joblib":"joblib", "pyarrow":"pyarrow"}.items():
    loaded = sys.modules.get(module)
    if loaded is not None and getattr(loaded, "__version__", PINS[distribution]) != PINS[distribution]: raise RuntimeError("Restart kernel to clear stale imports: " + module)
subprocess.run([sys.executable, "-m", "pip", "check"], check=True)
local = Path("/content/brandbridge_output01_heads")
code_root = local / VERSION
code_root.mkdir(parents=True, exist_ok=True)
ALLOWED = """
        + repr(["brandbridge_output01/" + n for n in FILES])
        + """
with zipfile.ZipFile(RELEASE / "code_bundle.zip") as z:
    if set(z.namelist()) != set(ALLOWED): raise ValueError("Unexpected code payload")
    z.extractall(code_root)
loaded = sys.modules.get("brandbridge_output01")
if loaded is not None and not Path(loaded.__file__).resolve().is_relative_to(code_root.resolve()): raise RuntimeError("Restart kernel before changing code bundles")
sys.path.insert(0, str(code_root))
from brandbridge_output01.reader import verify_package, digest
from brandbridge_output01.embedding_cache import publish
from brandbridge_output01.head_data import load_training_data
from brandbridge_output01.head_training import DEFAULT, run_heads
import torch
if DEVICE == "cuda" and not torch.cuda.is_available(): raise RuntimeError("GPU missing; explicitly choose CPU or reconnect a GPU")
print({"device": DEVICE, "gpu": torch.cuda.get_device_name(0) if DEVICE == "cuda" else None, "encoder_loaded": "brandbridge_output01.embedding_runtime" in sys.modules})
"""
    )
    code("""# Stage only manifest-verified Train/validation files and the two explicitly selected caches.
data_manifest = verify_package(PACKAGE)
local_package = local / "data"
for name in [*data_manifest["files"], "manifest.json"]:
    source = PACKAGE / name
    destination = local_package / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    publish(source, destination)
verify_package(local_package)
local_caches = {}
for split in ("train", "validation"):
    if not CACHE_DIRS[split]: raise ValueError("Set CACHE_DIRS explicitly from the verified discovery list")
    source = Path(CACHE_DIRS[split]).resolve()
    if source.name != split or not source.is_relative_to((project / "caches").resolve()): raise ValueError("Cache must be an explicit matching split directory")
    completion = json.loads((source / "complete.json").read_text())
    if completion["identity"]["split"] != split: raise ValueError("Cache split mismatch")
    destination = local / "cache" / source.parent.name / split
    for name, info in completion["files"].items():
        item = (source / name).resolve()
        if not item.is_relative_to(source) or digest(item) != info["sha256"]: raise ValueError("Incomplete/corrupt cache artifact")
        publish(item, destination / name)
    publish(source / "complete.json", destination / "complete.json")
    local_caches[split] = destination
train_data, validation_data, taxonomy, references = load_training_data(local_package, local_caches["train"], local_caches["validation"])
print({"rows": {"train": len(train_data["x"]), "validation": len(validation_data["x"])}, "per_head_train": {h: int(v.sum()) for h,v in train_data["eligible"].items()}, "per_head_validation": {h: int(v.sum()) for h,v in validation_data["eligible"].items()}, "test_accessed": False})
import yaml
CONFIG = yaml.safe_load((RELEASE / "head_training.yaml").read_text())
CONFIG["device"] = DEVICE
""")
    code("""# Explicit user-run LR. Completed estimator checkpoints are incrementally verified on Drive.
if RUN_LR:
    lr_result = run_heads("lr", local_package, local_caches["train"], local_caches["validation"], local / "runs", project / "runs", CONFIG, execute=True, resume_run_id=RESUME_RUN_IDS["lr"])
    print(lr_result)
else:
    print("LR execution disabled. Set RUN_LR=True deliberately after input audit.")
""")
    code("""# Explicit user-run MLP. No encoder objects or fine tuning.
if RUN_MLP:
    mlp_result = run_heads("mlp", local_package, local_caches["train"], local_caches["validation"], local / "runs", project / "runs", CONFIG, execute=True, resume_run_id=RESUME_RUN_IDS["mlp"])
    print(mlp_result)
else:
    print("MLP execution disabled. Set RUN_MLP=True deliberately after input audit.")
""")
    md(
        "## Resume and selection\nSet RESUME_RUN_IDS[kind] to the exact saved run ID and reuse the same config/data/code/library versions. Generation manifests/checksums are verified before any checkpoint is deserialized. A completed run is returned without refitting or retuning. Epoch checkpoints include optimizer, RNG, best state, early stopping and observed counts. Interrupted uncommitted generations never count. LR resumes completed estimators; an interrupted single estimator is refitted. Validation selection is fixed-threshold/predicted-parent and per-head eligible only; after the best checkpoint, thresholds are tuned once on Validation. Human-reviewed, weak-reference and proxy metrics remain explicit strata. No Test command or automatic search exists.\n"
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
    step = config["step5"]
    package = (REPO / step["training_package"]).resolve()
    if digest(package / "manifest.json") != step["training_manifest_sha256"]:
        raise ValueError("explicit training package identity mismatch")
    verify_package(package)
    output = Path(os.environ[step["output_env"]]).expanduser().resolve()
    if output.is_relative_to(package):
        raise ValueError("release must not mutate data package")
    if (
        output.is_relative_to(REPO)
        and subprocess.run(
            ["git", "check-ignore", "-q", str(output) + "/"], cwd=REPO, check=False
        ).returncode
    ):
        raise ValueError("release output must be Git ignored")
    out = output / ("heads_release_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ"))
    out.mkdir(parents=True, exist_ok=False)
    portable = REPO / "experiments/output_01/portable/brandbridge_output01"
    sources = {n: digest(portable / n) for n in FILES}
    version = "output01_heads_v1_" + sha(canonical(sources))[:12]
    with zipfile.ZipFile(
        out / "code_bundle.zip", "x", compression=zipfile.ZIP_DEFLATED
    ) as z:
        for name in FILES:
            z.write(portable / name, "brandbridge_output01/" + name)
    requirements = "\n".join(k + "==" + v for k, v in PINS.items()) + "\n"
    (out / "requirements-heads.lock.txt").write_text(requirements)
    run_config = json.loads(json.dumps(DEFAULT))
    run_config["release_provenance"] = {
        "version": version,
        "git_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO, text=True
        ).strip(),
        "git_dirty": bool(
            subprocess.check_output(
                ["git", "status", "--porcelain"], cwd=REPO, text=True
            ).strip()
        ),
        "code_hashes": sources,
    }
    (out / "head_training.yaml").write_text(yaml.safe_dump(run_config, sort_keys=False))
    nb = notebook(
        version,
        digest(out / "code_bundle.zip"),
        digest(package / "manifest.json"),
        sha(requirements),
    )
    (out / "BrandBridge_Output01_Heads_Training.ipynb").write_text(
        json.dumps(nb, ensure_ascii=False, indent=2) + "\n"
    )
    with tempfile.TemporaryDirectory(prefix="output01_heads_import_") as tmp:
        with zipfile.ZipFile(out / "code_bundle.zip") as z:
            z.extractall(tmp)
        # Canonical custom-class serialization and reload across separate fresh processes.
        make = (
            "import sys;sys.path.insert(0,"
            + repr(tmp)
            + ');import joblib;from brandbridge_output01.head_baselines import ConstantBinary,ConstantMulticlass;joblib.dump([ConstantBinary(0),ConstantMulticlass(2)],"fixture.joblib")'
        )
        load = (
            "import sys;sys.path.insert(0,"
            + repr(tmp)
            + ');import joblib;from brandbridge_output01 import head_cli,head_predict;items=joblib.load("fixture.joblib");assert items[0].__class__.__module__=="brandbridge_output01.head_baselines";assert "transformers" not in sys.modules;assert "brandbridge_output01.embedding_runtime" not in sys.modules'
        )
        for code in (make, load):
            subprocess.run(
                [sys.executable, "-I", "-c", code],
                cwd=tmp,
                check=True,
                capture_output=True,
                text=True,
            )
    (out / "RUN_IN_COLAB.txt").write_text(
        "Manual transfer only; no full model fitting ran locally.\nUpload these release contents under your existing project/code/"
        + version
        + "/ . Open a working copy of the head notebook in VS Code with a Colab GPU kernel. Restart the kernel once to clear the embedding bundle; keep the GPU server/Drive caches.\nExisting dataset path in this notebook matches your actual extra training_upload folder. Select the two exact completed cache directories from metadata discovery; never select by date. No data/cache re-embedding or Test access is required.\nInstall the head-only pins and restart the kernel afterward, skipping installation on rerun. Verify source/code/data/cache hashes; audit head row counts before enabling RUN_LR/RUN_MLP. Both switches default False.\nFor resumption choose exact run ID. Config/source/order/labels/code/libraries must match. Own verified joblib/torch checkpoints are trusted executable serialization: do not load unrelated/untrusted pickles.\nNo automatic search, encoder loading, model downloads, Test scoring or production writes are implemented in this workflow. Cloud execution/dependency installation are user-run and not proven by local fixture tests.\n"
    )
    manifest = {
        "version": version,
        "source_training_manifest_sha256": digest(package / "manifest.json"),
        "config": DEFAULT,
        "dependency_pins": PINS,
        "code_hashes": sources,
        "custom_class_paths": [
            "brandbridge_output01.head_baselines.ConstantBinary",
            "brandbridge_output01.head_baselines.ConstantMulticlass",
            "brandbridge_output01.head_mlp.MultiTaskMLP",
        ],
        "isolated_import_and_custom_serialization_passed": True,
        "encoder_imported_in_smoke": False,
        "git_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO, text=True
        ).strip(),
        "git_dirty": bool(
            subprocess.check_output(
                ["git", "status", "--porcelain"], cwd=REPO, text=True
            ).strip()
        ),
        "full_training_executed": False,
        "test_scored": False,
        "files": {
            p.name: {"sha256": digest(p), "bytes": p.stat().st_size}
            for p in sorted(out.iterdir())
        },
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    with zipfile.ZipFile(
        out / "heads_starter.zip", "x", compression=zipfile.ZIP_DEFLATED
    ) as z:
        for p in sorted(out.iterdir()):
            if p.name != "heads_starter.zip":
                z.write(p, p.name)
    return out, True
