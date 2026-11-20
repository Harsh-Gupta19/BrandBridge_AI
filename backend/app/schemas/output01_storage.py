"""Storage DTOs; no ORM imports. Phase1 inference schema remains unchanged."""

import math
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.output01_ac import CaptionPrediction

Head = Literal["category", "subcategory", "subject_tags", "editorial_format", "intent"]


class ModelRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model_version: str = Field(min_length=1, max_length=512)
    task: Literal["output01_caption", "output02_commercial_intent", "output03_language"] = (
        "output01_caption"
    )
    taxonomy_version: str
    preprocessing_version: str
    output_schema_version: str
    encoder_id: str
    encoder_revision: str
    manifest_hash: str = Field(pattern="^[0-9a-f]{64}$")
    storage_uri: str = Field(min_length=1)
    unavailable_tag_ids: list[str]
    metrics_json: dict[str, Any] = Field(default_factory=dict)


class PredictionStorageItem(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    prediction: CaptionPrediction
    input_hash: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")
    embedding: list[float] | None = None

    @model_validator(mode="after")
    def valid_storage(self):
        if self.prediction.content_item_id is None:
            raise ValueError("Storage requires an existing content item UUID")
        UUID(self.prediction.content_item_id)
        if self.prediction.status == "completed":
            if self.input_hash is None or self.embedding is None:
                raise ValueError(
                    "Completed storage requires source-input revision hash and embedding"
                )
            if (
                len(self.embedding) != 384
                or not all(math.isfinite(v) for v in self.embedding)
                or abs(sum(v * v for v in self.embedding) - 1) > 1e-3
            ):
                raise ValueError("Expected finite unit384embedding")
        elif self.embedding is not None:
            raise ValueError("Never store an embedding for gated or failed rows")
        return self


class PersistBatchResult(BaseModel):
    inserted: int
    skipped: int
    inserted_embedding_count: int
    prediction_ids: list[UUID]
    skipped_content_item_ids: list[UUID]


class HumanLabelCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content_item_id: UUID
    head: Head
    label_value: str | list[str]
    labelled_by: UUID
    source: Literal["review_queue", "manual"]
    model_version: str | None = None
    supersedes_id: UUID | None = None
    prediction_id: UUID | None = None
    input_hash: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def value_shape(self):
        if self.head in ("subject_tags", "editorial_format"):
            if not isinstance(self.label_value, list) or len(set(self.label_value)) != len(
                self.label_value
            ):
                raise ValueError("Unique label list required")
            if self.head == "editorial_format" and len(self.label_value) > 2:
                raise ValueError("At most2formats")
        elif not isinstance(self.label_value, str) or not self.label_value.strip():
            raise ValueError("Nonempty single label required")
        return self


class EffectiveLabel(BaseModel):
    head: Head
    value: str | list[str] | None
    source: Literal["human", "model", "rule", "unknown"]
    model_version: str | None = None
    human_label_id: UUID | None = None


class ShareValue(BaseModel):
    share: float = Field(ge=0, le=1)
    brand_hidden: bool


class TagShare(BaseModel):
    id: str
    share: float = Field(ge=0, le=1)
    brand_hidden: bool


class CreatorAnalysisInternal(BaseModel):
    creator_profile_id: UUID
    model_version: str
    completed_count: int
    gated_count: int
    failed_count: int
    category_shares: dict[str, ShareValue]
    subcategory_shares: dict[str, ShareValue]
    top_tags: list[TagShare]
    eligible_for_matching: bool
    computed_at: datetime


class CreatorAnalysisBrand(BaseModel):
    """Only permitted labels; filtering here is independent of caller/UI behavior."""

    model_config = ConfigDict(extra="forbid")
    creator_profile_id: UUID
    model_version: str
    completed_count: int
    eligible_for_matching: bool
    category_shares: dict[str, float]
    subcategory_shares: dict[str, float]
    top_tags: dict[str, float]

    @model_validator(mode="after")
    def brand_safe(self):
        from app.core.output01_privacy import brand_hidden

        self.category_shares = {
            k: v for k, v in self.category_shares.items() if not brand_hidden(k)
        }
        self.subcategory_shares = {
            k: v for k, v in self.subcategory_shares.items() if not brand_hidden(k)
        }
        self.top_tags = {k: v for k, v in self.top_tags.items() if not brand_hidden(k)}
        return self
