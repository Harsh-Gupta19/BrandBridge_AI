"""Chain: the agreement's template clauses rewritten in plain language (prompt agreement_draft_v1)."""

from __future__ import annotations

from typing import Any

from app.ai.chains.base import DEFAULT_MODEL, ChainRun, run_chain
from app.ai.prompts.agreement_draft_v1 import PROMPT_VERSION, AgreementDraftOutput, build_messages
from app.observability.steps import step


def draft_agreement(clauses: list[str], guidelines: list[str], *,
                    model: Any = DEFAULT_MODEL) -> ChainRun[AgreementDraftOutput]:
    with step("chain.render_prompt", clauses=len(clauses)):
        messages = build_messages(clauses, guidelines)
    return run_chain(AgreementDraftOutput, messages, model=model, prompt=PROMPT_VERSION)
