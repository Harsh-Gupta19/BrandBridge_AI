"""Chain: a campaign brief into its content requirements (prompt campaign_parser_v2)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.ai.chains.base import DEFAULT_MODEL, ChainRun, run_routed
from app.ai.prompts.campaign_parser_v2 import ContentDraftOutput, build_messages
from app.ai.routing import Placeholders, Route


def parse_campaign_content(brief: str, *, context: Mapping[str, str],
                           vocabulary: Mapping[str, Sequence[tuple[str, str]]],
                           route: Route | None = None, placeholders: Placeholders | None = None,
                           model: Any = DEFAULT_MODEL) -> ChainRun[ContentDraftOutput]:
    names = placeholders or Placeholders()
    messages = build_messages(names.hide(brief), context=context, vocabulary=vocabulary)
    run = run_routed(ContentDraftOutput, messages, route, model=model)
    run.output = names.restore_model(run.output)
    return run
