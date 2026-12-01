"""Chain: "Why this match?" from one typed MatchEvidence object (prompt explain_match_v1)."""

from __future__ import annotations

from typing import Any

from app.ai.chains.base import DEFAULT_MODEL, ChainRun, run_routed
from app.ai.prompts.explain_match_v1 import (
    PROMPT_VERSION,
    ExplanationOutput,
    MatchEvidence,
    build_messages,
)
from app.ai.routing import Placeholders, Route
from app.observability.steps import step


def explain_match(evidence: MatchEvidence, *, route: Route | None = None,
                  placeholders: Placeholders | None = None,
                  model: Any = DEFAULT_MODEL) -> ChainRun[ExplanationOutput]:
    names = placeholders or Placeholders()
    with step("chain.render_prompt"):
        messages = build_messages(names.hide_model(evidence))
    run = run_routed(ExplanationOutput, messages, route, model=model, prompt=PROMPT_VERSION)
    run.output = names.restore_model(run.output)
    return run
