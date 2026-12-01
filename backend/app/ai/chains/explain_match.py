"""Chain: "Why this match?" from one typed MatchEvidence object (prompt explain_match_v1)."""

from __future__ import annotations

from typing import Any

from app.ai.chains.base import DEFAULT_MODEL, ChainRun, run_chain
from app.ai.prompts.explain_match_v1 import (
    PROMPT_VERSION,
    ExplanationOutput,
    MatchEvidence,
    build_messages,
)
from app.observability.steps import step


def explain_match(evidence: MatchEvidence, *,
                  model: Any = DEFAULT_MODEL) -> ChainRun[ExplanationOutput]:
    with step("chain.render_prompt"):
        messages = build_messages(evidence)
    return run_chain(ExplanationOutput, messages, model=model, prompt=PROMPT_VERSION)
