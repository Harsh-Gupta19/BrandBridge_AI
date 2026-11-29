"""Chain: "Why this match?" from one typed MatchEvidence object (prompt explain_match_v1)."""

from __future__ import annotations

from typing import Any

from app.ai.chains.base import DEFAULT_MODEL, ChainRun, run_routed
from app.ai.prompts.explain_match_v1 import ExplanationOutput, MatchEvidence, build_messages
from app.ai.routing import Placeholders, Route


def explain_match(evidence: MatchEvidence, *, route: Route | None = None,
                  placeholders: Placeholders | None = None,
                  model: Any = DEFAULT_MODEL) -> ChainRun[ExplanationOutput]:
    names = placeholders or Placeholders()
    run = run_routed(ExplanationOutput, build_messages(names.hide_model(evidence)), route,
                     model=model)
    run.output = names.restore_model(run.output)
    return run
