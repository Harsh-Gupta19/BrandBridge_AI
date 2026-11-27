"""Chain: the agreement's template clauses rewritten in plain language (prompt agreement_draft_v1)."""

from __future__ import annotations

from typing import Any

from app.ai.chains.base import DEFAULT_MODEL, ChainRun, run_chain
from app.ai.prompts.agreement_draft_v1 import AgreementDraftOutput, build_messages


def draft_agreement(clauses: list[str], guidelines: list[str], *,
                    model: Any = DEFAULT_MODEL) -> ChainRun[AgreementDraftOutput]:
    return run_chain(AgreementDraftOutput, build_messages(clauses, guidelines), model=model)
