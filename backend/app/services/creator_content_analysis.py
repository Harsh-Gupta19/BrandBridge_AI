"""Read side of the creator's model summary (GET /creators/{id}/content-analysis).

Owner-only, as in Mohit's endpoint: the profile must exist (404) and belong to the signed-in
creator (403). Reads creator_profiles.content_analysis["output01"], the models it was computed
from and whether it is stale; never loads a model and never writes.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.user import User
from app.repositories.content_intelligence_repo import ContentIntelligenceRepository
from app.repositories.creator_repo import CreatorRepository
from app.schemas.content_analysis import (
    ContentModelOut,
    ContentSummaryOut,
    CreatorContentAnalysisOut,
)
from app.services.content_signals import ContentSignalsService, usable_for_matching
from app.services.creator import CreatorForbiddenError, CreatorNotFoundError


class CreatorContentAnalysisService:
    def __init__(self, db: Session, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.creators = CreatorRepository(db)
        self.repo = ContentIntelligenceRepository(db)

    def read(self, user: User, creator_id: UUID) -> CreatorContentAnalysisOut:
        profile = self.creators.get(creator_id)
        if profile is None:
            raise CreatorNotFoundError(str(creator_id))
        if profile.user_id != user.id:
            raise CreatorForbiddenError(str(creator_id))
        if not self.settings.content_analysis_enabled:
            return CreatorContentAnalysisOut(creator_id=creator_id, status="disabled")
        summary = (profile.content_analysis or {}).get("output01")
        recorded = [UUID(v) for v in ((summary or {}).get("model_versions") or {}).values() if v]
        signals = ContentSignalsService(self.db, model_ids=recorded or None)
        # Pending: nothing analysed yet. A summary with no current prediction behind it (one
        # written before any model ran) is also pending, not stale.
        if not summary or not recorded or not signals.has_predictions(creator_id, recorded):
            return CreatorContentAnalysisOut(creator_id=creator_id, status="pending")
        models = self.repo.models(recorded)
        reasons = signals.stale_reasons(creator_id)
        active = {str(m.id) for m in self.repo.active_models().values()}
        return CreatorContentAnalysisOut(
            creator_id=creator_id,
            status="stale" if reasons else "ready",
            is_stale=bool(reasons),
            stale_reasons=reasons,
            usable_for_matching=usable_for_matching(summary, active),
            models=[ContentModelOut(output_type=t, model_version_id=m.id,
                                    model_version=m.model_version, status=m.status)
                    for t, m in sorted(models.items())],
            summary=ContentSummaryOut.model_validate(summary),
        )
