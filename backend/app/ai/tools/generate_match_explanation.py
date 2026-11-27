"""Tool: generate_match_explanation — "Why this match?" for one stored pair.

Thin typed wrapper over ``MatchExplanationService.explain`` (for the LangGraph flow). The service
checks who may see the pair, falls back to a template and commits its log row.

Layer rule (Build Manual §3.1): tools do not contain business logic.
"""

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.schemas.ai import MatchExplanationOut
from app.services.match_explanation import MatchExplanationService


def generate_match_explanation(db: Session, actor: Any, campaign_id: UUID,
                               creator_id: UUID) -> MatchExplanationOut:
    return MatchExplanationService(db).explain(campaign_id, creator_id, actor)
