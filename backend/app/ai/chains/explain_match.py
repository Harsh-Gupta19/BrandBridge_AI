"""Chain: "Why this match?" from one typed MatchEvidence object (prompt explain_match_v1)."""

from __future__ import annotations

from typing import Any

from app.ai.chains.base import DEFAULT_MODEL, ChainRun, run_chain
from app.ai.prompts.explain_match_v1 import ExplanationOutput, MatchEvidence, build_messages


def explain_match(evidence: MatchEvidence, *,
                  model: Any = DEFAULT_MODEL) -> ChainRun[ExplanationOutput]:
    return run_chain(ExplanationOutput, build_messages(evidence), model=model)
