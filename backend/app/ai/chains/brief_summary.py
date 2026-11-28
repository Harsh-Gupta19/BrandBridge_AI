"""Chain: B12 "The brief in short" from one typed BriefFacts object (prompt brief_summary_v1)."""

from __future__ import annotations

from typing import Any

from app.ai.chains.base import DEFAULT_MODEL, ChainRun, run_routed
from app.ai.prompts.brief_summary_v1 import BriefFacts, BriefSummaryOutput, build_messages
from app.ai.routing import Placeholders, Route


def summarise_brief(facts: BriefFacts, *, route: Route | None = None,
                    placeholders: Placeholders | None = None,
                    model: Any = DEFAULT_MODEL) -> ChainRun[BriefSummaryOutput]:
    names = placeholders or Placeholders()
    run = run_routed(BriefSummaryOutput, build_messages(names.hide_model(facts)), route,
                     model=model)
    run.output = names.restore_model(run.output)
    return run
