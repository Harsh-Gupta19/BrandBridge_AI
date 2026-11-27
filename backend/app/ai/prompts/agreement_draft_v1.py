"""agreement_draft_v1: the template clauses in, one plain-language clause per clause out.
Prompt text: agreement_draft_v1.md."""

from __future__ import annotations

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

from app.ai.prompts.loader import system_prompt

PROMPT_VERSION = "agreement_draft_v1"


class AgreementDraftOutput(BaseModel):
    # Limits are checked in code (Gemini rejects complex schemas).
    clauses: list[str]


def build_messages(clauses: list[str], guidelines: list[str]) -> list:
    reference = "\n\n".join(f"[{i}] {g}" for i, g in enumerate(guidelines, start=1)) or "(none)"
    return [
        SystemMessage(content=system_prompt(PROMPT_VERSION)),
        HumanMessage(content="<clauses>\n" + "\n".join(clauses) + "\n</clauses>\n\n"
                             f"<guidelines>\n{reference}\n</guidelines>"),
    ]
