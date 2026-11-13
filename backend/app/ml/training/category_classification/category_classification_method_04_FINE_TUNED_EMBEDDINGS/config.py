"""Strict, independently gated Method 04 settings."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, model_validator

from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.config import (
    EncoderConfig,
    FrozenConfig,
)
from app.ml.training.category_classification.config import REPO, local_path

METHOD = "category_classification_method_04_FINE_TUNED_EMBEDDINGS"
REVISION = "d128750597153bb5987e10b1c3493a34e5a4502a"


class MetricConfig(FrozenConfig):
    method_id: Literal["category_classification_method_04_FINE_TUNED_EMBEDDINGS"] = METHOD
    output_root: str = "experiments/category_classification/outputs/method04"
    cache_root: str = "experiments/category_classification/outputs/method04_embedding_cache"
    encoder: EncoderConfig = Field(default_factory=lambda: EncoderConfig(device="cuda"))
    learning_rate: float = Field(default=1e-5, gt=0)
    epochs: Literal[1] = 1
    weight_decay: float = Field(default=0.01, ge=0)
    warmup_ratio: float = Field(default=0.1, ge=0, lt=1)
    gradient_clip: float = Field(default=1.0, gt=0)
    margin: float = Field(default=0.2, gt=0, lt=2)
    microbatch: int = Field(default=1, ge=1, le=8)
    accumulation: int = Field(default=8, ge=1, le=64)
    gradient_checkpointing: bool = True
    checkpoint_steps: int = Field(default=500, ge=1)
    smoke_updates: int = Field(default=3, ge=2, le=5)
    minimum_valid_fraction: float = Field(default=0.5, gt=0, le=1)
    method02_archive: str = (
        "experiments/category_classification/archives/method_02_v1_20261112T181414Z_72947b67"
    )

    @model_validator(mode="after")
    def validate_experiment(self):
        if self.encoder.revision != REVISION:
            raise ValueError("Method 04 must start from the exact Method 02 revision")
        if self.encoder.device != "cuda":
            raise ValueError("Real Method 04 encoder training/smoke requires explicit Colab CUDA")
        if self.cache_root == FrozenConfig().cache_root:
            raise ValueError("Adapted cache must have its own root")
        for value in [self.output_root, self.cache_root, self.encoder.model_cache_dir]:
            path = local_path(value)
            if path.is_relative_to(REPO) and not path.is_relative_to(
                REPO / "experiments/category_classification/outputs"
            ):
                raise ValueError("Generated outputs must be outside Git or under ignored outputs/")
        if set(self.search) != {"C", "class_weight"}:
            raise ValueError("Only the bounded C/class_weight classifier search is allowed")
        if len(self.search["C"]) * len(self.search["class_weight"]) > 6:
            raise ValueError("At most six classifier candidates")
        return self


def load_config(path: Path) -> MetricConfig:
    return MetricConfig.model_validate(yaml.safe_load(path.read_text()))
