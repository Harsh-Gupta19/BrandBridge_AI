"""Shadow inference DTOs only; no ML or ORM imports. Labels are taxonomy term ids."""

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr, model_validator

COMMERCIAL = Literal["brand_sponsored", "affiliate_marketplace", "self_promotion", "organic"]
LANGUAGE = Literal[
    "english", "hinglish", "hindi", "other_indian_languages_and_dialects", "unclear"
]
SCRIPT = Literal["Latin", "Devanagari", "Mixed", "Other Indic", "None"]


class AuxiliaryInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    caption: StrictStr | None
    stored_hashtags: list[StrictStr] | None = None
    content_item_id: StrictStr | None = None
    input_index: int = Field(default=0, ge=0)
    embedding: list[float] | None = None
    embedding_model_text_hash: str | None = None
    platform_paid_partnership: bool | None = None


class AuxiliaryOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    content_item_id: str | None = None
    input_index: int = Field(ge=0)
    status: Literal["completed", "gated", "failed"]
    needs_review: bool = False
    error_code: str | None = None
    model_version: str
    taxonomy_version: str = "v1.0"
    preprocessing_version: str
    output_schema_version: str
    score: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def failed_state(self):
        if (self.status == "failed") != (self.error_code is not None):
            raise ValueError("Only failed rows have a required error code")
        return self


class CommercialPrediction(AuxiliaryOutput):
    commercial_intent: COMMERCIAL | None = None
    confidence_band: Literal["high", "medium", "low"] | None = None
    decided_by: Literal["RULE", "MODEL", "GATE_DEFAULT"] | None = None
    rule_name: str | None = None
    organic_or_sponsored_candidate: Literal["SPONSORED", "ORGANIC", "UNKNOWN"] | None = None
    evidence: dict = Field(default_factory=dict)
    probabilities: dict[str, float] = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid_decision(self):
        if set(self.probabilities) - {
            "brand_sponsored", "affiliate_marketplace", "self_promotion", "organic"
        }:
            raise ValueError("Probability keys must be commercial-intent term ids")
        if self.status == "failed":
            if self.commercial_intent is not None or self.score is not None:
                raise ValueError("Failed rows have no inferred label or score")
            return self
        if (
            self.commercial_intent is None
            or self.confidence_band is None
            or self.decided_by is None
        ):
            raise ValueError("Successful commercial decision is required")
        expected = (
            "ORGANIC"
            if self.commercial_intent == "organic"
            else "SPONSORED"
            if self.commercial_intent in ("brand_sponsored", "affiliate_marketplace")
            and self.confidence_band == "high"
            else "UNKNOWN"
        )
        if self.organic_or_sponsored_candidate != expected:
            raise ValueError("Commercial compatibility mapping mismatch")
        if self.decided_by != "MODEL" and (self.score is not None or self.probabilities):
            raise ValueError("Rules have no probability")
        if self.status == "gated" and (
            self.decided_by != "GATE_DEFAULT"
            or self.commercial_intent != "organic"
            or self.confidence_band != "low"
            or not self.needs_review
        ):
            raise ValueError("Invalid gate default")
        return self


class LanguagePrediction(AuxiliaryOutput):
    language_group: LANGUAGE | None = None
    script: SCRIPT | None = None
    iso_languages: list[str] = Field(default_factory=list)
    label_source: Literal["RULE", "MODEL"] | None = None
    rule_name: str | None = None
    evidence: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid_language(self):
        if self.status == "failed":
            if self.language_group is not None or self.score is not None:
                raise ValueError("Failed language has no inferred label")
        elif self.language_group is None or self.script is None or self.label_source is None:
            raise ValueError("Language decision required")
        if self.label_source == "RULE" and self.score is not None:
            raise ValueError("Rule confidence is null")
        return self


def valid_vector(value):
    return (
        value is not None
        and len(value) == 384
        and all(math.isfinite(v) for v in value)
        and abs(sum(v * v for v in value) - 1) < 1e-3
    )
