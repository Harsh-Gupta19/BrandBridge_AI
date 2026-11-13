"""Validated, credential-free experiment configuration and durable run utilities."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

METHOD = "category_classification_method_01_TF_IDF"
REPO = Path(__file__).resolve().parents[5]


class StrictConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class CleaningConfig(StrictConfig):
    version: Literal["nfc_whitespace_urls_mentions_v1"] = "nfc_whitespace_urls_mentions_v1"
    lowercase: bool = True
    include_emoji: bool = True


class SourceConfig(StrictConfig):
    host: Literal["127.0.0.1"] = "127.0.0.1"
    port: Literal[5433] = 5433
    database: Literal["brandbridge"] = "brandbridge"
    user: Literal["trainer"] = "trainer"
    password_env: str = "BB_CATEGORY_DB_PASSWORD"
    snapshot: Literal["brandbridge-freeze:v1"] = "brandbridge-freeze:v1"


class ExperimentConfig(StrictConfig):
    method_id: Literal["category_classification_method_01_TF_IDF"] = METHOD
    model_type: Literal["logistic_regression", "linear_svm"] = "logistic_regression"
    seed: int = 42
    output_root: str = "experiments/category_classification/outputs"
    dataset_dir: str = "experiments/category_classification/datasets/freeze_v1_caption_v1"
    source: SourceConfig = Field(default_factory=SourceConfig)
    cleaning: CleaningConfig = Field(default_factory=CleaningConfig)
    development_fraction: float = Field(default=0.2, gt=0, lt=0.5)
    split_trials: int = Field(default=256, ge=1, le=10000)
    feature_mode: Literal["word", "character", "word_plus_character"] = "word"
    fixed: dict[str, Any] = Field(
        default_factory=lambda: {
            "word_ngram_range": [1, 2],
            "char_ngram_range": [3, 5],
            "min_df": 2,
            "max_df": 1.0,
            "max_features": 50000,
            "sublinear_tf": True,
            "C": 1.0,
            "class_weight": "balanced",
            "max_iter": 500,
        }
    )
    search: dict[str, list[Any]] = Field(default_factory=lambda: {"C": [0.5, 2.0]})
    candidate_list: list[dict[str, Any]] | None = None
    max_candidates: int = Field(default=8, ge=1, le=1000)
    threads: int = Field(default=1, ge=1, le=8)
    workers: Literal[1] = 1
    batch_size: int = Field(default=128, ge=1)
    error_examples: int = Field(default=30, ge=0, le=1000)


def local_path(value: str) -> Path:
    """Resolve relative configuration paths from the repository, not the caller's cwd."""
    path = Path(value).expanduser()
    return path.resolve() if path.is_absolute() else (REPO / path).resolve()


def load_config(path: Path) -> ExperimentConfig:
    config = ExperimentConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    # Generated files may only enter these narrowly ignored repository directories.
    allowed = REPO / "experiments/category_classification"
    for value, folder in [(config.output_root, "outputs"), (config.dataset_dir, "datasets")]:
        resolved = local_path(value)
        if resolved.is_relative_to(REPO) and not resolved.is_relative_to(allowed / folder):
            raise ValueError(f"Generated {folder} must be outside Git or under {allowed / folder}")
    if config.source.password_env == "DATABASE_URL":
        raise ValueError("Application DATABASE_URL is not an ML credential source")
    return config


def write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
    )


def digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def private_directory(path: Path) -> None:
    """Exclusive creation protects prior runs; restrict caption-bearing output access."""
    path.mkdir(parents=True, exist_ok=False, mode=0o700)
    os.chmod(path, 0o700)


def provenance() -> dict[str, Any]:
    def git(*args: str) -> str:
        result = subprocess.run(
            ["git", *args], cwd=REPO, capture_output=True, text=True, check=False
        )
        return result.stdout.strip() if result.returncode == 0 else "unavailable"

    packages = [
        "numpy",
        "pandas",
        "scikit-learn",
        "scipy",
        "pyarrow",
        "matplotlib",
        "joblib",
        "threadpoolctl",
        "pydantic",
        "PyYAML",
        "psycopg",
    ]
    versions = {}
    for name in packages:
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = "not installed"
    return {
        "code_revision": git("rev-parse", "HEAD"),
        "dirty_working_tree": bool(git("status", "--porcelain")),
        "python": sys.version,
        "dependencies": versions,
        "hardware": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "device": "CPU",
        },
    }
