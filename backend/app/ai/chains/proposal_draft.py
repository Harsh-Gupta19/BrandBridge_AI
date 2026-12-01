"""Chain: an editable proposal / invitation draft (prompt proposal_draft_v1)."""

from __future__ import annotations

from typing import Any

from app.ai.chains.base import DEFAULT_MODEL, ChainRun, run_routed
from app.ai.prompts.proposal_draft_v1 import (
    PROMPT_VERSION,
    Guideline,
    ProposalDraftOutput,
    ProposalFacts,
    build_messages,
)
from app.ai.routing import Placeholders, Route
from app.observability.steps import step


def draft_proposal(facts: ProposalFacts, guidelines: list[Guideline], *,
                   route: Route | None = None, placeholders: Placeholders | None = None,
                   model: Any = DEFAULT_MODEL) -> ChainRun[ProposalDraftOutput]:
    names = placeholders or Placeholders()
    with step("chain.render_prompt", guidelines=len(guidelines)):
        messages = build_messages(names.hide_model(facts),
                                  [names.hide_model(g) for g in guidelines])
    run = run_routed(ProposalDraftOutput, messages, route, model=model, prompt=PROMPT_VERSION)
    run.output = names.restore_model(run.output)
    return run
