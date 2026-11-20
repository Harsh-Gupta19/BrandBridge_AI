"""Sealed portable estimator bundles and allowlisted code transfer packages."""

from __future__ import annotations

import importlib.metadata
import json
import platform
import subprocess
import zipfile
from pathlib import Path

import joblib

from experiments.output_01.portable_v13.brandbridge_output01_v13.val_io import (
    seal,
    verified,
)

from .config import portable_config, validate


def save_bundle(path: Path, bundle: dict, asset: dict, identity: dict) -> None:
    path.mkdir(parents=True, exist_ok=False)
    joblib.dump(bundle["estimator"], path / "estimator.joblib")
    metadata = {k: v for k, v in bundle.items() if k != "estimator"}
    metadata["config"] = portable_config(bundle["config"])
    (path / "bundle.json").write_text(json.dumps(metadata, indent=2) + "\n")
    (path / "preprocessing.json").write_text(json.dumps(asset, indent=2) + "\n")
    seal(path, identity)


def load_bundle(path: str | Path) -> tuple[dict, dict]:
    path = Path(path)
    verified(path)
    bundle = json.loads((path / "bundle.json").read_text())
    validate(bundle["config"])
    bundle["estimator"] = joblib.load(path / "estimator.joblib")
    if list(bundle["estimator"].classes_) != [0, 1, 2, 3]:
        raise ValueError("Artifact class mapping mismatch")
    return bundle, json.loads((path / "preprocessing.json").read_text())


def environment() -> dict:
    versions = {}
    for name in (
        "numpy",
        "scikit-learn",
        "lightgbm",
        "pyarrow",
        "joblib",
        "matplotlib",
        "PyYAML",
    ):
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    try:
        revision = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL
        ).strip()
        dirty = bool(
            subprocess.check_output(["git", "status", "--porcelain"], text=True)
        )
    except (OSError, subprocess.CalledProcessError):
        revision = None
        dirty = None
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "versions": versions,
        "git_revision": revision,
        "git_dirty": dirty,
    }


def code_bundle(repo: Path, destination: Path) -> None:
    """Code-only allowlist, preserving actual import namespaces; never zip the repository."""
    source = repo / "experiments/output_02"
    files = [
        p
        for p in (source / "brandbridge_output02").glob("*.py")
        if p.name != "label_import.py"  # Local labeller import, not portable inference.
    ] + [
        source / "configs/method_01.yaml",
        source / "requirements.txt",
    ]
    base = repo / "experiments/output_01/portable/brandbridge_output01"
    v13 = repo / "experiments/output_01/portable_v13/brandbridge_output01_v13"
    files += [
        base / (n + ".py")
        for n in (
            "__init__",
            "preprocessing",
            "reader",
            "schema",
            "embedding_cache",
            "embedding_runtime",
            "embeddings",
        )
    ]
    files += [
        v13 / (n + ".py")
        for n in (
            "__init__",
            "val_io",
            "val_bootstrap",
            "val_metrics",
            "head_hierarchy",
            "schema",
            "reader",
            "embedding_cache",
        )
    ]
    files += [
        repo / "scripts/run_output02.py",
        repo / "experiments/output_01/configs/preprocessing_v1.json",
    ]
    if destination.exists():
        raise ValueError("Transfer package already exists")
    with zipfile.ZipFile(destination, "x", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            if not p.is_file() or p.is_symlink():
                raise ValueError("Required portable source missing/unsafe: " + p.name)
            z.write(p, p.relative_to(repo))
    assert all(
        not any(
            part in n for part in (".env", "internal_test.parquet", "embeddings.npy")
        )
        for n in zipfile.ZipFile(destination).namelist()
    )
