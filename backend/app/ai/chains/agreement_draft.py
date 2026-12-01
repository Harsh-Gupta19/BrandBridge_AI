"""Chain: the agreement's template clauses rewritten in plain language (prompt agreement_draft_v1)."""

from __future__ import annotations

from typing import Any

from app.ai.chains.base import DEFAULT_MODEL, ChainRun, run_routed
from app.ai.prompts.agreement_draft_v1 import PROMPT_VERSION, AgreementDraftOutput, build_messages
from app.ai.routing import Placeholders, Route
from app.observability.steps import step


def draft_agreement(clauses: list[str], guidelines: list[str], *, route: Route | None = None,
                    placeholders: Placeholders | None = None,
                    model: Any = DEFAULT_MODEL) -> ChainRun[AgreementDraftOutput]:
    names = placeholders or Placeholders()
    with step("chain.render_prompt", clauses=len(clauses)):
        messages = build_messages(names.hide_value(clauses), names.hide_value(guidelines))
    run = run_routed(AgreementDraftOutput, messages, route, model=model, prompt=PROMPT_VERSION)
    run.output = names.restore_model(run.output)
    return run
