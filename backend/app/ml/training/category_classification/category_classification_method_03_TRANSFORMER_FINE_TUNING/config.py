"""Strict, bounded configuration for the one authorised transformer family."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field

from app.ml.training.category_classification.config import REPO, StrictConfig, local_path

METHOD = "category_classification_method_03_TRANSFORMER_FINE_TUNING"
REVISION = "e73636d4f797dec63c3081bb6ed5c7b0bb3f2089"


class TransformerConfig(StrictConfig):
    method_id: Literal["category_classification_method_03_TRANSFORMER_FINE_TUNING"] = METHOD
    model_id: Literal["FacebookAI/xlm-roberta-base"] = "FacebookAI/xlm-roberta-base"
    revision: str = Field(default=REVISION, pattern=r"^[0-9a-f]{40}$")
    dataset_dir: str = "experiments/category_classification/datasets/freeze_v1_caption_v1"
    expected_dataset_hash: str = "fcdc35ed4935cf7d85b981d19d0352af9c29b84547974ed5589b58d8d2fabb05"
    expected_split_hash: str = "c84c037f29d634e037c9a69f131137a0032cb3ef3ef821c245da84e10abf93f4"
    output_root: str = "experiments/category_classification/outputs"
    model_cache_dir: str = "experiments/category_classification/outputs/method03_models"
    method01_archive: str = (
        "experiments/category_classification/archives/method_01_v1_20261112T163454Z_7ee1102a"
    )
    method02_archive: str = (
        "experiments/category_classification/archives/method_02_v1_20261112T181414Z_72947b67"
    )
    device: Literal["auto", "cpu", "mps", "cuda"] = "auto"
    dtype: Literal["float32"] = "float32"
    max_length: int = Field(default=512, ge=8, le=512)
    microbatch_size: int = Field(default=1, ge=1, le=16)
    effective_batch_size: int = Field(default=16, ge=1, le=64)
    evaluation_batch_size: int = Field(default=1, ge=1, le=32)
    gradient_checkpointing: bool = True
    torch_threads: int = Field(default=2, ge=1, le=8)
    seed: int = 42
    deterministic_warn_only: bool = False
    learning_rate: float = Field(default=2e-5, gt=0)
    max_epochs: int = Field(default=3, ge=1, le=3)
    weight_decay: float = Field(default=0.01, ge=0)
    warmup_ratio: float = Field(default=0.1, ge=0, lt=1)
    max_grad_norm: float = Field(default=1.0, gt=0)
    adam_beta1: float = 0.9
    adam_beta2: float = 0.999
    adam_epsilon: float = Field(default=1e-8, gt=0)
    class_weight: Literal["balanced"] | None = "balanced"
    patience: int = Field(default=2, ge=1)
    checkpoint_every_steps: int = Field(default=100, ge=1)
    keep_latest_checkpoints: int = Field(default=1, ge=1, le=2)
    primary_metric: Literal["macro_f1"] = "macro_f1"
    tie_breaker: Literal["earlier_checkpoint_then_candidate"] = "earlier_checkpoint_then_candidate"
    search_learning_rates: list[float] = Field(default_factory=lambda: [1e-5, 2e-5])
    search_class_weights: list[Literal["balanced"] | None] = Field(
        default_factory=lambda: ["balanced", None]
    )
    max_candidates: int = Field(default=4, ge=1, le=4)
    benchmark_steps: int = Field(default=1, ge=1, le=2)
    benchmark_examples: int = Field(default=2, ge=1, le=4)


def load_config(path: Path) -> TransformerConfig:
    config = TransformerConfig.model_validate(yaml.safe_load(path.read_text()))
    if config.effective_batch_size % config.microbatch_size:
        raise ValueError("Effective batch size must be divisible by microbatch size")
    allowed = REPO / "experiments/category_classification/outputs"
    for value in [config.output_root, config.model_cache_dir]:
        target = local_path(value)
        if target.is_relative_to(REPO) and not target.is_relative_to(allowed):
            raise ValueError("Generated files must be outside Git or inside ignored outputs/")
    return config
