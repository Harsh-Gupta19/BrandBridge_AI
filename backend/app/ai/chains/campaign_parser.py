"""Chain: a campaign brief into a requirements draft with per-field confidence
(prompt campaign_parser_v1)."""

from __future__ import annotations

from typing import Any

from app.ai.chains.base import DEFAULT_MODEL, ChainRun, run_chain
from app.ai.prompts.campaign_parser_v1 import BriefDraftOutput, build_messages


def parse_campaign_brief(brief: str, *, platforms: list[str], deliverables: list[str],
                         category_ids: list[str],
                         model: Any = DEFAULT_MODEL) -> ChainRun[BriefDraftOutput]:
    messages = build_messages(brief, platforms=platforms, deliverables=deliverables,
                              category_ids=category_ids)
    return run_chain(BriefDraftOutput, messages, model=model)
