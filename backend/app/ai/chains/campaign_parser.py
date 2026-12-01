"""Chain: a campaign brief into a requirements draft with per-field confidence
(prompt campaign_parser_v1)."""

from __future__ import annotations

from typing import Any

from app.ai.chains.base import DEFAULT_MODEL, ChainRun, run_routed
from app.ai.prompts.campaign_parser_v1 import PROMPT_VERSION, BriefDraftOutput, build_messages
from app.ai.routing import Placeholders, Route
from app.observability.steps import step


def parse_campaign_brief(brief: str, *, platforms: list[str], deliverables: list[str],
                         category_ids: list[str], route: Route | None = None,
                         placeholders: Placeholders | None = None,
                         model: Any = DEFAULT_MODEL) -> ChainRun[BriefDraftOutput]:
    names = placeholders or Placeholders()
    with step("chain.render_prompt"):
        messages = build_messages(names.hide(brief), platforms=platforms,
                                  deliverables=deliverables, category_ids=category_ids)
    run = run_routed(BriefDraftOutput, messages, route, model=model, prompt=PROMPT_VERSION)
    run.output = names.restore_model(run.output)
    return run
