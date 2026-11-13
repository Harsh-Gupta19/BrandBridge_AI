"""Prepare a private, verified Colab transfer bundle; never upload or train."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build(output: Path) -> Path:
    """Allowlisted source, unchanged pool snapshot and checksum-verified CSV evidence."""
    from app.ml.training.category_classification.data_contract import verified_captions

    base = Path("experiments/category_classification")
    config_path = (
        base / "configs/category_classification_method_03_TRANSFORMER_FINE_TUNING.yaml"
    )
    import yaml

    config = yaml.safe_load((ROOT / config_path).read_text())
    dataset = Path(config["dataset_dir"])
    data, metadata, audit = verified_captions(
        ROOT / dataset, config["expected_dataset_hash"], config["expected_split_hash"]
    )
    assert data.creator_role.eq("pool").all()
    sources: dict[str, Path] = {}

    def add(relative: Path, destination: Path | None = None) -> None:
        source = (ROOT / relative).resolve()
        if not source.is_relative_to(ROOT) or not source.is_file():
            raise ValueError(f"Invalid bundle source: {relative}")
        target = destination or relative
        if target.is_absolute() or ".." in target.parts:
            raise ValueError("Invalid bundle destination")
        sources[str(target)] = source

    for folder in [
        "backend/app/ml/training/category_classification",
        "backend/app/ml/bbdata",
        "backend/app/ml/evaluation",
        "backend/app/ml/inference",
    ]:
        for path in (ROOT / folder).rglob("*.py"):
            add(path.relative_to(ROOT))
    for name in [
        "backend/app/__init__.py",
        "backend/app/ml/__init__.py",
        "backend/app/ml/training/__init__.py",
        "scripts/train_category_classifier.py",
        "notebooks/model_experiments/requirements-method03-colab.txt",
        "docs/ml/category_classification_working_agreement.md",
        "docs/ml/category_classification.md",
        "AGENTS.md",
        "backend/app/ml/AGENTS.md",
    ]:
        add(Path(name))
    add(config_path)
    # Put the isolated ML fixture outside backend/tests: its application conftest
    # imports FastAPI and application configuration, unnecessary for offline Colab.
    add(
        Path("backend/tests/unit/test_transformer_classification.py"),
        Path("colab_checks/test_transformer_classification.py"),
    )
    dataset_manifest = json.loads(
        (ROOT / dataset / "dataset_manifest.json").read_text()
    )
    names = set(dataset_manifest["files"]) | {
        "dataset_manifest.json",
        "data_audit.json",
        "preparation_config.json",
    }
    for name in sorted(names):
        if Path(name).name != name:
            raise ValueError("Unsafe dataset manifest member")
        add(dataset / name)

    for key in ["method01_archive", "method02_archive"]:
        # Defaults are used when the human-authored YAML omits archive paths.
        defaults = {
            "method01_archive": base
            / "archives/method_01_v1_20261112T163454Z_7ee1102a",
            "method02_archive": base
            / "archives/method_02_v1_20261112T181414Z_72947b67",
        }
        archive = Path(config.get(key, defaults[key]))
        manifest = json.loads((ROOT / archive / "archive_manifest.json").read_text())
        checks = {
            name: value
            for value, name in (
                line.split("  ", 1)
                for line in (ROOT / archive / "CHECKSUMS.sha256")
                .read_text()
                .splitlines()
            )
        }
        evidence = ["archive_manifest.json", "comparison.csv"]
        if key == "method01_archive":
            evidence += [
                model["per_category_metrics_path"]
                for model in manifest["models"].values()
            ]
        else:
            evidence += [
                str(
                    Path(manifest["repository_copy"])
                    / manifest["runs"]["tune"]
                    / "per_category_metrics.csv"
                )
            ]
        for relative in evidence:
            path = (ROOT / archive / relative).resolve()
            if not path.is_relative_to((ROOT / archive).resolve()) or sha(
                path
            ) != checks.get(relative):
                raise ValueError(f"Comparison evidence checksum differs: {relative}")
            add(archive / relative)
        add(archive / "CHECKSUMS.sha256")

    forbidden = {
        ".env",
        ".git",
        "pair_labels.json",
        "social_connections",
        "__pycache__",
    }
    for relative in sources:
        path = Path(relative)
        if (
            forbidden.intersection(path.parts)
            or path.name.startswith(".env")
            or path.suffix in {".joblib", ".pt", ".npy", ".safetensors"}
        ):
            raise ValueError(f"Forbidden transfer member: {relative}")
    manifest = {
        "format": "brandbridge_method03_colab_v1",
        "root_directory": "BrandBridge_Method03_Colab",
        "created_utc": datetime.now(UTC).isoformat(),
        "dataset_sha256": metadata["dataset_hash"],
        "split_sha256": metadata["split_hash"],
        "eligible_counts": audit["splits"],
        "labels": audit["category_vocabulary"],
        "scope": "Code, original immutable pool snapshot (including excluded pool rows), and comparison-only archive evidence subsets; no Test, credentials or pretrained/model cache weights.",
        "archive_note": "Comparison evidence subsets are not complete backups of earlier archives.",
        "files": {
            relative: sha(source) for relative, source in sorted(sources.items())
        },
    }
    output.mkdir(parents=True, exist_ok=True)
    destination = output / (
        "BrandBridge_Method03_Colab_"
        + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        + "_"
        + uuid.uuid4().hex[:8]
        + ".zip"
    )
    with zipfile.ZipFile(
        destination, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6
    ) as bundle:
        for relative, source in sorted(sources.items()):
            bundle.write(source, manifest["root_directory"] + "/" + relative)
        bundle.writestr(
            manifest["root_directory"] + "/bundle_manifest.json",
            json.dumps(manifest, indent=2),
        )
    os.chmod(destination, 0o600)
    with zipfile.ZipFile(destination) as bundle:
        assert bundle.testzip() is None
        for relative, expected in manifest["files"].items():
            actual = hashlib.sha256(
                bundle.read(manifest["root_directory"] + "/" + relative)
            ).hexdigest()
            if actual != expected:
                raise ValueError("Transfer changed a source file: " + relative)
    print(
        json.dumps(
            {
                "bundle": str(destination),
                "bytes": destination.stat().st_size,
                "sha256": sha(destination),
                "files_verified": len(sources),
                "uploaded": False,
                "training_started": False,
            },
            indent=2,
        )
    )
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "experiments/category_classification/outputs/colab_bundles",
    )
    build(parser.parse_args().output_dir)
