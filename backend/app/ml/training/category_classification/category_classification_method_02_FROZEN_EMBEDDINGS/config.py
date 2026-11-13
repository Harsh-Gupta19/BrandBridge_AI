"""Strict Method 02 configuration; source data is local, never a database fallback."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import Field

from app.ml.training.category_classification.config import REPO, StrictConfig, local_path

METHOD = "category_classification_method_02_FROZEN_EMBEDDINGS"


class EncoderConfig(StrictConfig):
    model_id: Literal["intfloat/multilingual-e5-base"] = "intfloat/multilingual-e5-base"
    revision: str = Field(
        default="d128750597153bb5987e10b1c3493a34e5a4502a", pattern=r"^[0-9a-f]{40}$"
    )
    device: Literal["auto", "cpu", "mps", "cuda"] = "auto"
    batch_size: int = Field(default=8, ge=1, le=64)
    max_length: Literal[512] = 512
    dimension: Literal[768] = 768
    dtype: Literal["float32"] = "float32"
    prefix: Literal["query: "] = "query: "
    pooling: Literal["attention_mask_mean"] = "attention_mask_mean"
    normalization: Literal["l2"] = "l2"
    chunk_size: int = Field(default=256, ge=1, le=4096)
    torch_threads: int = Field(default=2, ge=1, le=8)
    model_cache_dir: str = "experiments/category_classification/outputs/method02_models"
    local_files_only: bool = True


class FrozenConfig(StrictConfig):
    method_id: Literal["category_classification_method_02_FROZEN_EMBEDDINGS"] = METHOD
    dataset_dir: str = "experiments/category_classification/datasets/freeze_v1_caption_v1"
    expected_dataset_hash: str = "fcdc35ed4935cf7d85b981d19d0352af9c29b84547974ed5589b58d8d2fabb05"
    expected_split_hash: str = "c84c037f29d634e037c9a69f131137a0032cb3ef3ef821c245da84e10abf93f4"
    output_root: str = "experiments/category_classification/outputs"
    cache_root: str = "experiments/category_classification/outputs/method02_embedding_cache"
    method01_archive: str = (
        "experiments/category_classification/archives/method_01_v1_20261112T163454Z_7ee1102a"
    )
    encoder: EncoderConfig = Field(default_factory=EncoderConfig)
    seed: int = 42
    C: float = Field(default=1.0, gt=0)
    class_weight: Literal["balanced"] | None = "balanced"
    solver: Literal["lbfgs"] = "lbfgs"
    max_iter: int = Field(default=1000, ge=1)
    tolerance: float = Field(default=0.0001, gt=0)
    search: dict[str, list[Any]] = Field(
        default_factory=lambda: {"C": [0.1, 1.0, 10.0], "class_weight": [None, "balanced"]}
    )
    max_candidates: int = Field(default=6, ge=1, le=6)
    primary_metric: Literal["macro_f1"] = "macro_f1"
    tie_breaker: Literal["first_declared_candidate"] = "first_declared_candidate"
    threads: int = Field(default=1, ge=1, le=8)
    classifier_batch_size: int = Field(default=128, ge=1)
    smoke_size: int = Field(default=24, ge=8, le=64)
    inference_benchmark_size: int = Field(default=24, ge=8, le=64)


def load_config(path: Path) -> FrozenConfig:
    config = FrozenConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    allowed = REPO / "experiments/category_classification/outputs"
    for raw in [config.output_root, config.cache_root, config.encoder.model_cache_dir]:
        resolved = local_path(raw)
        if resolved.is_relative_to(REPO) and not resolved.is_relative_to(allowed):
            raise ValueError(
                "Generated model/cache/run outputs must be outside Git or under ignored outputs/"
            )
    if set(config.search) != {"C", "class_weight"}:
        raise ValueError("Initial frozen-embedding search only supports C and class_weight")
    return config
