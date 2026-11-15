"""One explicit configuration; paths are resolved only inside their declared roots."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.ml.training.category_classification.config import REPO

CAPTIONS = ["My morning gym session 💪", "Aaj gym mein strength training ki 💪 आज की अच्छी शुरुआत!"]


class ReadinessConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    artifact_root: str
    output_root: str
    staging_root: str = "/content/brandbridge_readiness"
    code_bundle: str | None = None
    register_path: str = str(
        REPO / "experiments/category_classification/registries/frozen_candidates_v1.json"
    )
    scenario_paths: dict[str, str] = Field(
        default_factory=lambda: {
            key: str(REPO / f"experiments/category_classification/taxonomies/{key}_v1.json")
            for key in ["original_23", "reduced_12"]
        }
    )
    candidate_ids: list[str] = Field(
        default_factory=lambda: [
            "method01_logistic_regression",
            "method01_linear_svm",
            "method02_selected",
            "method03_designated",
            "method04_exported_selected",
        ]
    )
    device: Literal["cpu", "cuda"] = "cuda"
    batch_size: int = Field(default=1, ge=1, le=2)
    method_locations: dict[str, str] = Field(
        default_factory=lambda: {f"{i:02d}": f"BrandBridge_Method{i:02d}" for i in range(1, 5)}
    )
    search_enabled: bool = True
    max_depth: int = Field(default=18, ge=1, le=24)
    max_entries: int = Field(default=12000, ge=1, le=50000)
    artifact_paths: dict[str, dict[str, str]] = Field(default_factory=dict)
    install_worker_dependencies: bool = True
    worker_timeout_seconds: int = Field(default=900, ge=10, le=3600)

    @model_validator(mode="after")
    def safe_roots(self):
        a, o, s = map(
            lambda p: Path(p).expanduser().resolve(),
            [self.artifact_root, self.output_root, self.staging_root],
        )
        if o == a or a.is_relative_to(o) or s == a or s.is_relative_to(a) or a.is_relative_to(s):
            raise ValueError(
                "Staging must be independent; outputs must not contain/replace the artifact root"
            )
        if o.is_relative_to(a) and o.relative_to(a).parts[0].startswith("BrandBridge_Method"):
            raise ValueError("Do not write readiness outputs inside frozen method folders")
        if set(self.scenario_paths) != {"original_23", "reduced_12"}:
            raise ValueError("Readiness uses original_23 and reduced_12 definitions only")
        if len(set(self.candidate_ids)) != len(self.candidate_ids) or not self.candidate_ids:
            raise ValueError("Select unique explicit registered candidates")
        return self
