"""campaign_parser_v2: a brief's content requirements in the content taxonomy, and the messages.

The model's draft is checked in code (app/services/campaign_content_requirements.py) and stored on
the campaign's requirements for HY matching. Prompt text: campaign_parser_v2.md.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from app.ai.prompts.loader import system_prompt

PROMPT_VERSION = "campaign_parser_v2"


# No limits in the schema (Gemini's OpenAI-compatible endpoint rejects complex schemas); the
# limits are applied in code.
class ContentValue(BaseModel):
    id: str
    confidence: float
    evidence: str | None = None


class ContentDraftOutput(BaseModel):
    subcategories: list[ContentValue] = Field(default_factory=list)
    subject_tags: list[ContentValue] = Field(default_factory=list)
    editorial_formats: list[ContentValue] = Field(default_factory=list)
    intents: list[ContentValue] = Field(default_factory=list)
    commercial_intents: list[ContentValue] = Field(default_factory=list)
    language_groups: list[ContentValue] = Field(default_factory=list)


def build_messages(brief: str, *, context: Mapping[str, str],
                   vocabulary: Mapping[str, Sequence[tuple[str, str]]]) -> list:
    """``vocabulary``: dimension -> (id, name) of the allowed terms."""
    ctx = "\n".join(f"{k}: {v or 'none'}" for k, v in context.items())
    vocab = "\n".join(f"{dim}: " + "; ".join(f"{i} ({n})" for i, n in terms)
                      for dim, terms in vocabulary.items())
    return [
        SystemMessage(content=system_prompt(PROMPT_VERSION)),
        HumanMessage(content=f"<brief>\n{brief}\n</brief>\n\n<context>\n{ctx}\n</context>\n\n"
                             f"<vocabulary>\n{vocab}\n</vocabulary>"),
    ]
