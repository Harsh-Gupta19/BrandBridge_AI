"""Build a private, checksummed Colab transfer ZIP; never upload or execute training."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.ml.training.category_classification.category_classification_method_04_FINE_TUNED_EMBEDDINGS.cli import (
    archive_evidence,
)
from app.ml.training.category_classification.category_classification_method_04_FINE_TUNED_EMBEDDINGS.config import (
    load_config,
)
from app.ml.training.category_classification.config import file_hash, local_path
from app.ml.training.category_classification.data_contract import verified_captions


def build(output: Path) -> Path:
    config_file = Path(
        "experiments/category_classification/configs/category_classification_method_04_FINE_TUNED_EMBEDDINGS.yaml"
    )
    config = load_config(ROOT / config_file)
    _, metadata, audit = verified_captions(
        local_path(config.dataset_dir),
        config.expected_dataset_hash,
        config.expected_split_hash,
    )
    archive_evidence(config)
    sources = {}

    def add(source: Path, target: Path | None = None):
        source = source.resolve()
        relative = target or source.relative_to(ROOT)
        if (
            not source.is_relative_to(ROOT)
            or relative.is_absolute()
            or ".." in relative.parts
        ):
            raise ValueError("Unsafe transfer member")
        sources[str(relative)] = source

    for folder in [
        "backend/app/ml/training/category_classification",
        "backend/app/ml/evaluation",
        "backend/app/ml/bbdata",
        "backend/app/ml/inference",
    ]:
        for path in (ROOT / folder).rglob("*.py"):
            add(path)
    for name in [
        "backend/app/__init__.py",
        "backend/app/ml/__init__.py",
        "backend/app/ml/training/__init__.py",
        "scripts/train_method04.py",
        "notebooks/model_experiments/requirements-method03-colab.txt",
        "notebooks/model_experiments/requirements-method04-colab.txt",
        "docs/ml/category_classification_method_04_FINE_TUNED_EMBEDDINGS.md",
        "docs/ml/category_classification_working_agreement.md",
        "docs/ml/category_classification.md",
        "AGENTS.md",
        "backend/app/ml/AGENTS.md",
    ]:
        add(ROOT / name)
    add(ROOT / config_file)
    for name in [
        "test_fine_tuned_embeddings.py",
        "test_frozen_embeddings.py",
        "test_transformer_classification.py",
    ]:
        add(ROOT / "backend/tests/unit" / name, Path("colab_checks") / name)
    dataset = local_path(config.dataset_dir)
    manifest = json.loads((dataset / "dataset_manifest.json").read_text())
    for name in set(manifest["files"]) | {
        "dataset_manifest.json",
        "data_audit.json",
        "preparation_config.json",
    }:
        if Path(name).name != name:
            raise ValueError("Unsafe dataset member")
        add(dataset / name)
    for root in [
        local_path(config.method01_archive),
        local_path(config.method02_archive),
    ]:
        checks = {
            name: checksum
            for checksum, name in (
                line.split("  ", 1)
                for line in (root / "CHECKSUMS.sha256").read_text().splitlines()
            )
        }
        record = json.loads((root / "archive_manifest.json").read_text())
        names = ["archive_manifest.json", "comparison.csv"]
        if root == local_path(config.method02_archive):
            base = str(Path(record["repository_copy"]) / record["runs"]["baseline"])
            names += [base + "/" + name for name in ["manifest.json", "metrics.json"]]
        for name in names:
            source = (root / name).resolve()
            if not source.is_relative_to(root) or file_hash(source) != checks.get(name):
                raise ValueError("Archive transfer evidence checksum differs")
            add(source)
        add(root / "CHECKSUMS.sha256")
    for name in sources:
        path = Path(name)
        if {".env", ".git", "pair_labels.json", "__pycache__"} & set(
            path.parts
        ) or path.suffix in {".pt", ".safetensors", ".npy", ".joblib"}:
            raise ValueError("Protected or binary-model transfer member")
    record = {
        "format": "brandbridge_method04_colab_v1",
        "root": "BrandBridge_Method04_Colab",
        "dataset_hash": metadata["dataset_hash"],
        "split_hash": metadata["split_hash"],
        "counts": audit["splits"],
        "labels": audit["category_vocabulary"],
        "files": {name: file_hash(path) for name, path in sorted(sources.items())},
        "privacy": "Private unchanged pool snapshot, code and comparison-only evidence. No Test/secrets/models. Never publish ZIP.",
    }
    output.mkdir(parents=True, exist_ok=True)
    name = (
        "BrandBridge_Method04_Colab_"
        + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        + "_"
        + uuid.uuid4().hex[:8]
        + ".zip"
    )
    target = output / name
    temporary = output / (name + ".pending")
    with zipfile.ZipFile(
        temporary, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=1
    ) as archive:
        for name, source in sorted(sources.items()):
            archive.write(source, record["root"] + "/" + name)
        archive.writestr(
            record["root"] + "/transfer_manifest.json", json.dumps(record, indent=2)
        )
    temporary.rename(target)
    print(
        json.dumps(
            {
                "zip": str(target),
                "bytes": target.stat().st_size,
                "sha256": file_hash(target),
            },
            indent=2,
        )
    )
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "experiments/category_classification/outputs/colab_bundles",
    )
    build(parser.parse_args().output)
