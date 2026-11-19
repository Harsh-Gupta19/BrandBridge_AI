"""Phase1 A+C inference contracts; scores are uncalibrated, not correctness probabilities."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator, model_validator

HEADS = ("category", "subcategory", "subject_tags", "editorial_format", "intent")
SCHEMA_VERSION = "output01_ac_runtime_v1"


class CaptionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    content_item_id: StrictStr | None = None
    caption: StrictStr | None
    platform: Literal["instagram", "youtube"]
    stored_hashtags: list[StrictStr] | None = None

    @field_validator("platform", mode="before")
    @classmethod
    def normalize_platform(cls, value):
        return value.lower() if isinstance(value, str) else value


class ScoredLabel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    id: str
    name: str
    score: float = Field(ge=0, le=1, description="Uncalibrated model score")


class CategoryResult(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    id: str
    name: str
    score: float | None = Field(default=None, ge=0, le=1)


class CaptionPrediction(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    input_index: int = Field(ge=0)
    content_item_id: str | None = None
    status: Literal["completed", "gated", "failed"]
    error_code: str | None = None
    gate_reason: str | None = None
    head_execution_status: dict[str, Literal["executed", "not_executed", "failed"]]
    truncated: bool | None = None
    original_token_count: int | None = Field(default=None, ge=0)
    max_length: Literal[128] = 128
    model_version: str = Field(
        pattern=r"^output01_aligned_v13_[0-9a-f]{12}/aligned_[0-9a-f]{20}/per_head_[0-9a-f]{24}@sha256:[0-9a-f]{64}$"
    )
    taxonomy_version: Literal["v1.0"] = "v1.0"
    preprocessing_version: str
    output_schema_version: Literal["output01_ac_runtime_v1"] = SCHEMA_VERSION
    score_semantics: Literal["uncalibrated_model_score"] = "uncalibrated_model_score"
    category: CategoryResult | None = None
    category_top3: list[ScoredLabel] = Field(default_factory=list, max_length=3)
    subcategory: ScoredLabel | None = None
    subject_tags: list[ScoredLabel] = Field(default_factory=list)
    unavailable_tags: list[str]
    editorial_format: list[ScoredLabel] = Field(default_factory=list, max_length=2)
    intent: ScoredLabel | None = None
    review_flags: list[str] = Field(default_factory=list)
    timing_ms: float = Field(ge=0)

    @model_validator(mode="after")
    def states(self):
        if set(self.head_execution_status) != set(HEADS):
            raise ValueError("all five head execution statuses are required")
        if len(set(self.unavailable_tags)) != len(self.unavailable_tags):
            raise ValueError("duplicate unavailable tags")
        if any(t.id in self.unavailable_tags for t in self.subject_tags):
            raise ValueError("unavailable tag cannot be predicted")
        if self.status == "completed":
            if not all(self.head_execution_status[h] == "executed" for h in HEADS):
                raise ValueError("completed requires executed heads")
            if self.category is None or self.subcategory is None or self.intent is None:
                raise ValueError("completed requires all single-label outputs")
            if self.category.score is None or len(self.category_top3) != 3:
                raise ValueError("completed requires scored category and top3")
            if self.truncated is None or self.original_token_count is None:
                raise ValueError("completed requires token metadata")
        elif self.status == "gated":
            if (
                self.category is None
                or self.category.name != "Unclear"
                or self.category.score is not None
            ):
                raise ValueError("gated category must be rule Unclear with null score")
            if not self.gate_reason or any(
                v != "not_executed" for v in self.head_execution_status.values()
            ):
                raise ValueError("gated heads must not execute")
        elif not self.error_code or self.category is not None:
            raise ValueError("failed requires error code and no category")
        if self.status != "completed" and (
            self.subcategory
            or self.intent
            or self.subject_tags
            or self.editorial_format
            or self.category_top3
        ):
            raise ValueError("no model labels on gated/failed rows")
        if self.status != "failed" and self.error_code:
            raise ValueError("error code is for failed rows only")
        return self
