"""campaign_parser_v1: the requirements draft the model returns for a brief, and the messages.

The model's draft is a suggestion on D08: code checks it against the brief and the known values
(app/services/brief_parse.py), and the brand confirms it. Prompt text: campaign_parser_v1.md.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from app.ai.prompts.loader import system_prompt

PROMPT_VERSION = "campaign_parser_v1"

Objective = Literal["AWARENESS", "SALES", "LAUNCH", "CONTENT"]
PlatformName = Literal["INSTAGRAM", "YOUTUBE", "BLUESKY"]
ContentTypeName = Literal["INSTAGRAM_REEL", "INSTAGRAM_STORY", "INSTAGRAM_POST",
                          "INSTAGRAM_CAROUSEL", "YOUTUBE_VIDEO", "YOUTUBE_SHORT",
                          "YOUTUBE_LIVE", "BLUESKY_POST"]
DraftField = Literal[
    "objective", "budget_min", "budget_max", "starts_on", "ends_on", "platforms", "content_types",
    "geographies", "languages", "target_age_min", "target_age_max", "min_followers",
    "max_rate_inr", "preferred_categories", "mandatory_constraints", "exclusivity_days",
    "target_audience", "key_messages",
]


# No length or range limits in the schema: with them, Gemini's OpenAI-compatible endpoint
# rejects this schema as too complex (400 INVALID_ARGUMENT). The limits are applied in code
# (app/services/brief_parse.py check_draft), which checks every value anyway.
class FieldReading(BaseModel):
    field: DraftField
    confidence: float
    quote: str | None = None


class BriefDraftOutput(BaseModel):
    objective: Objective | None = None
    budget_min: float | None = None
    budget_max: float | None = None
    starts_on: date | None = None
    ends_on: date | None = None
    platforms: list[PlatformName] = Field(default_factory=list)
    content_types: list[ContentTypeName] = Field(default_factory=list)
    geographies: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    target_age_min: int | None = None
    target_age_max: int | None = None
    min_followers: int | None = None
    max_rate_inr: float | None = None
    preferred_categories: list[str] = Field(default_factory=list)
    mandatory_constraints: list[str] = Field(default_factory=list)
    exclusivity_days: int | None = None
    target_audience: str | None = None
    key_messages: list[str] = Field(default_factory=list)
    unmapped_text: list[str] = Field(default_factory=list)
    readings: list[FieldReading] = Field(default_factory=list)


def build_messages(brief: str, *, platforms: list[str], deliverables: list[str],
                   category_ids: list[str]) -> list:
    ticked = (f"platforms: {', '.join(platforms) or 'none'}; "
              f"deliverables: {', '.join(deliverables) or 'none'}")
    return [
        SystemMessage(content=system_prompt(PROMPT_VERSION)),
        HumanMessage(content=f"<brief>\n{brief}\n</brief>\n\n<ticked>{ticked}</ticked>\n\n"
                             f"<category_ids>{', '.join(category_ids)}</category_ids>"),
    ]
