"""Revision-specific human review input, independent of ORM models."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.output02_03 import COMMERCIAL, LANGUAGE, SCRIPT


class AuxiliaryHumanLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content_item_id: UUID
    prediction_id: UUID
    input_hash: str = Field(pattern="^[0-9a-f]{64}$")
    head: Literal["commercial_intent", "language_group", "script"]
    label_value: str
    labelled_by: UUID
    source: Literal["manual", "review_queue"] = "manual"
    supersedes_id: UUID | None = None

    @model_validator(mode="after")
    def valid_value(self):
        from typing import get_args

        vocabulary = {"commercial_intent": COMMERCIAL, "language_group": LANGUAGE, "script": SCRIPT}
        if self.label_value not in get_args(vocabulary[self.head]):
            raise ValueError("Unknown label value")
        return self
