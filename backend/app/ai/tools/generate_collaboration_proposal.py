"""Tool: generate_collaboration_proposal — an editable proposal draft for one matched creator.

Thin typed wrapper over ``ProposalDraftService.draft`` (for the LangGraph flow). The draft is
only text: nothing is saved to ``proposals`` or sent.

Layer rule (Build Manual §3.1): tools do not contain business logic.
"""

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.schemas.ai import ProposalDraftOut
from app.services.proposal_draft import ProposalDraftService


def generate_collaboration_proposal(db: Session, actor: Any, campaign_id: UUID,
                                    creator_id: UUID) -> ProposalDraftOut:
    return ProposalDraftService(db).draft(actor, campaign_id, creator_id)
