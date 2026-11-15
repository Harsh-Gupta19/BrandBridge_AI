"""Build a small code-only bundle, never models, data or credentials."""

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

from app.ml.training.category_classification.config import file_hash, provenance


def build(output: Path, workflow: str = "readiness") -> Path:
    if workflow not in {"readiness", "batch", "review", "evaluation"}:
        raise ValueError("Unknown workflow")
    output = output.expanduser().resolve()
    allowed = ROOT / "experiments/category_classification/outputs"
    if output.is_relative_to(ROOT) and not output.is_relative_to(allowed):
        raise ValueError(
            "Code bundles belong under ignored outputs/ or outside repository"
        )
    members = {}
    folders = [
        "backend/app/ml/training/category_classification",
        "backend/app/ml/bbdata",
        "backend/app/ml/evaluation",
        "backend/app/ml/inference/colab_readiness",
        "backend/app/ml/inference/category_console",
    ]
    if workflow in {"batch", "evaluation"}:
        folders.append("backend/app/ml/inference/colab_batch")
    if workflow == "evaluation":
        folders += [
            "backend/app/ml/evaluation/protected_category",
            "backend/app/ml/inference/category_review",
        ]
    for folder in folders:
        for p in (ROOT / folder).rglob("*"):
            if p.suffix not in {".py", ".html"}:
                continue
            if p.name in {
                "web.py",
                "service.py",
                "worker.py",
            } and "category_console" in str(p):
                continue
            members[str(p.relative_to(ROOT))] = p
    for raw in [
        "backend/app/__init__.py",
        "backend/app/ml/__init__.py",
        "backend/app/ml/training/__init__.py",
        "backend/app/ml/inference/__init__.py",
        "backend/app/ml/evaluation/__init__.py",
        "backend/app/ml/inference/category_classification.py",
        "backend/app/ml/inference/category_files.py",
        "experiments/category_classification/registries/frozen_candidates_v1.json",
        "notebooks/model_experiments/requirements-category-readiness-colab.txt",
        "docs/ml/category_classification_colab_readiness.md",
    ]:
        p = ROOT / raw
        if p.is_file():
            members[raw] = p
    for p in (ROOT / "experiments/category_classification/taxonomies").glob(
        "*_v1.json"
    ):
        members[str(p.relative_to(ROOT))] = p
    members["colab_checks/test_category_readiness.py"] = (
        ROOT / "backend/tests/unit/test_category_readiness.py"
    )
    if workflow == "batch":
        for raw in [
            "docs/ml/category_classification_colab_batch.md",
            "backend/tests/fixtures/category_batch/exploratory_fixture.csv",
            "backend/tests/unit/test_category_batch.py",
            "notebooks/model_experiments/BrandBridge_Category_Batch_Prediction_Inspection.ipynb",
            "notebooks/model_experiments/BrandBridge_Category_Readiness_Colab.ipynb",
        ]:
            members[raw] = ROOT / raw
    if workflow == "evaluation":
        for raw in [
            "scripts/final_category_evaluation.py",
            "docs/ml/category_classification_final_evaluation.md",
            "notebooks/model_experiments/BrandBridge_Final_Evaluation_and_Selection.ipynb",
            "notebooks/model_experiments/requirements-category-evaluation-cpu.txt",
            "backend/tests/unit/test_protected_category_evaluation.py",
            "backend/app/ml/inference/category_review/annotation_guide.md",
        ]:
            members[raw] = ROOT / raw
        for p in (
            ROOT / "experiments/category_classification/configs/final_evaluation"
        ).glob("*.json"):
            members[str(p.relative_to(ROOT))] = p
    if workflow == "review":
        sources = [
            "backend/app/__init__.py",
            "backend/app/ml/__init__.py",
            "backend/app/ml/inference/__init__.py",
            "backend/app/ml/evaluation/__init__.py",
            "backend/app/ml/inference/category_files.py",
            "backend/app/ml/inference/colab_batch/__init__.py",
            "backend/app/ml/inference/colab_batch/persistence.py",
            "backend/app/ml/evaluation/category_frozen_html.py",
            "scripts/review_category_predictions.py",
            "docs/ml/category_classification_human_review.md",
            "experiments/category_classification/configs/category_human_review.example.json",
            "backend/tests/unit/test_category_review.py",
        ]
        sources += [
            str(p.relative_to(ROOT))
            for p in (ROOT / "backend/app/ml/inference/category_review").iterdir()
            if p.is_file() and p.suffix in {".py", ".html", ".md"}
        ]
        sources += [
            f"experiments/category_classification/taxonomies/{s}_v1.json"
            for s in ["original_23", "reduced_12"]
        ]
        members = {raw: ROOT / raw for raw in sources}
    for name, p in members.items():
        if (
            p.suffix not in {".py", ".json", ".txt", ".md", ".html", ".csv", ".ipynb"}
            or not p.is_file()
        ):
            raise ValueError("Unexpected bundle source " + name)
    record = {
        "format": "brandbridge_category_readiness_code_v1",
        "workflow": workflow,
        "root_directory": "BrandBridge_Readiness_Code",
        "created_utc": datetime.now(UTC).isoformat(),
        "purpose": "Code and register/scenarios only; no datasets, model files or secrets",
        "files": {name: file_hash(p) for name, p in sorted(members.items())},
        **provenance(),
    }
    output.mkdir(parents=True, exist_ok=True)
    path = output / (
        (
            {
                "batch": "BrandBridge_Category_Batch_Code_",
                "review": "BrandBridge_Category_Review_Code_",
                "evaluation": "BrandBridge_Category_Evaluation_Code_",
                "readiness": "BrandBridge_Category_Readiness_Code_",
            }[workflow]
        )
        + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        + "_"
        + uuid.uuid4().hex[:8]
        + ".zip"
    )
    with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED) as z:
        for name, p in sorted(members.items()):
            z.write(p, record["root_directory"] + "/" + name)
        z.writestr(
            record["root_directory"] + "/transfer_manifest.json",
            json.dumps(record, indent=2),
        )
    print(
        json.dumps(
            {
                "zip": str(path),
                "sha256": file_hash(path),
                "bytes": path.stat().st_size,
                "code_revision": record["code_revision"],
                "dirty_working_tree": record["dirty_working_tree"],
            },
            indent=2,
        )
    )
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "experiments/category_classification/outputs/colab_bundles",
    )
    parser.add_argument(
        "--workflow",
        choices=["readiness", "batch", "review", "evaluation"],
        default="readiness",
    )
    args = parser.parse_args()
    build(args.output, args.workflow)
