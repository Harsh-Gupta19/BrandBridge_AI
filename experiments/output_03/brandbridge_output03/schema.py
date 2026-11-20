"""Public input types for later BrandBridge integration, without database models."""

from __future__ import annotations

from typing import NotRequired, TypedDict

from pydantic import AliasChoices, BaseModel, ConfigDict, Field


class CaptionInput(BaseModel):
    """Strict offline inference input; raw_caption is an explicit legacy alias."""

    model_config = ConfigDict(strict=True, extra="allow")
    post_id: str = Field(min_length=1)
    creator_id: str = Field(min_length=1)
    caption: str | None = Field(
        default=None, validation_alias=AliasChoices("caption", "raw_caption")
    )
    hashtags: list[str] | None = None
    gate_unclear: bool | None = None


class LanguageOutput(TypedDict):
    post_id: str
    creator_id: str
    language_group: str
    script: str
    lang_text: str
    language_probs: dict[str, float]
    raw_language_probs: dict[str, float]
    language_confidence: float | None
    needs_review: bool
    iso_languages: list[str]
    label_source: str
    rule_name: str
    model_version: str
    true_language_group: NotRequired[str | None]
