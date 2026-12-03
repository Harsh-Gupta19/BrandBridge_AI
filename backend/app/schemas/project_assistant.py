"""POST /project-assistant/ask and GET /project-assistant/meta (public, no sign-in)."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=500)]


class ProjectAskIn(BaseModel):
    question: Question


class ProjectCitationOut(BaseModel):
    title: str
    section_title: str | None
    page_from: int | None
    page_to: int | None
    source: Literal["report", "faq"]
    snippet: str = Field(max_length=200)


class ProjectAnswerOut(BaseModel):
    status: Literal["ANSWERED", "NOT_COVERED", "OUT_OF_SCOPE"]
    answer: str
    fallback: Literal["none", "extractive", "canned"]
    language: Literal["en", "hi", "hinglish"]
    citations: list[ProjectCitationOut]
    cache_hit: bool
    latency_ms: int


class ProjectMetaOut(BaseModel):
    enabled: bool
    title: str
    intro: str
    suggestions: list[str]
    report_url: str | None = None
