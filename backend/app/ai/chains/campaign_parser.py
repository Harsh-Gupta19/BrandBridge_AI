"""Chain: a campaign brief into a requirements draft with per-field confidence
(prompt campaign_parser_v1)."""

from __future__ import annotations

from typing import Any

from app.ai.chains.base import DEFAULT_MODEL, ChainRun, run_chain
from app.ai.prompts.campaign_parser_v1 import PROMPT_VERSION, BriefDraftOutput, build_messages
from app.observability.steps import step


def parse_campaign_brief(brief: str, *, platforms: list[str], deliverables: list[str],
                         category_ids: list[str],
                         model: Any = DEFAULT_MODEL) -> ChainRun[BriefDraftOutput]:
    with step("chain.render_prompt"):
        messages = build_messages(brief, platforms=platforms, deliverables=deliverables,
                                  category_ids=category_ids)
    return run_chain(BriefDraftOutput, messages, model=model, prompt=PROMPT_VERSION)
