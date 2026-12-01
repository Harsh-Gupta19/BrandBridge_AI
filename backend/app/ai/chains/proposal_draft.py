"""Chain: an editable proposal / invitation draft (prompt proposal_draft_v1)."""

from __future__ import annotations

from typing import Any

from app.ai.chains.base import DEFAULT_MODEL, ChainRun, run_chain
from app.ai.prompts.proposal_draft_v1 import (
    PROMPT_VERSION,
    Guideline,
    ProposalDraftOutput,
    ProposalFacts,
    build_messages,
)
from app.observability.steps import step


def draft_proposal(facts: ProposalFacts, guidelines: list[Guideline], *,
                   model: Any = DEFAULT_MODEL) -> ChainRun[ProposalDraftOutput]:
    with step("chain.render_prompt", guidelines=len(guidelines)):
        messages = build_messages(facts, guidelines)
    return run_chain(ProposalDraftOutput, messages, model=model, prompt=PROMPT_VERSION)
