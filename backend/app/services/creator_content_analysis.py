"""The creator's model summary (GET /creators/{id}/content-analysis) and run requests
(POST /creators/{id}/content-analysis/run).

Owner-only, as in Mohit's endpoint: the profile must exist (404) and belong to the signed-in
creator (403). The read side reads creator_profiles.content_analysis["output01"], the models it
was computed from, whether it is stale and the latest run request; it never loads a model and
never writes. A run request only records itself (content_analysis_runs); the watching worker
does the analysis.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.creator_profile import CreatorProfile
from app.models.user import User
from app.repositories.content_intelligence_repo import ContentIntelligenceRepository
from app.repositories.content_worker_repo import ContentWorkerRepository
from app.repositories.creator_repo import CreatorRepository
from app.schemas.content_analysis import (
    ContentAnalysisRunOut,
    ContentAnalysisRunRequestOut,
    ContentModelOut,
    ContentSummaryOut,
    CreatorContentAnalysisOut,
)
from app.services.content_analysis_runs import record_request, run_state
from app.services.content_signals import ContentSignalsService, usable_for_matching
from app.services.creator import CreatorForbiddenError, CreatorNotFoundError


def _run(profile: CreatorProfile) -> ContentAnalysisRunOut | None:
    state = run_state(profile.content_analysis)
    return ContentAnalysisRunOut.model_validate(state) if state else None


class CreatorContentAnalysisService:
    def __init__(self, db: Session, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.creators = CreatorRepository(db)
        self.repo = ContentIntelligenceRepository(db)

    def _own(self, user: User, creator_id: UUID) -> CreatorProfile:
        profile = self.creators.get(creator_id)
        if profile is None:
            raise CreatorNotFoundError(str(creator_id))
        if profile.user_id != user.id:
            raise CreatorForbiddenError(str(creator_id))
        return profile

    def read(self, user: User, creator_id: UUID) -> CreatorContentAnalysisOut:
        return self.read_profile(self._own(user, creator_id))

    def read_profile(self, profile: CreatorProfile) -> CreatorContentAnalysisOut:
        """``read`` for a profile the caller has already checked is the creator's own."""
        creator_id = profile.id
        if not self.settings.content_analysis_enabled:
            return CreatorContentAnalysisOut(creator_id=creator_id, status="disabled")
        run = _run(profile)
        summary = (profile.content_analysis or {}).get("output01")
        recorded = [UUID(v) for v in ((summary or {}).get("model_versions") or {}).values() if v]
        signals = ContentSignalsService(self.db, model_ids=recorded or None)
        # Pending: nothing analysed yet. A summary with no current prediction behind it (one
        # written before any model ran) is also pending, not stale.
        if not summary or not recorded or not signals.has_predictions(creator_id, recorded):
            return CreatorContentAnalysisOut(creator_id=creator_id, status="pending", run=run)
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
            run=run,
        )

    def request_run(self, user: User, creator_id: UUID, *,
                    now: datetime | None = None) -> ContentAnalysisRunRequestOut:
        """Ask the worker to analyse this creator's posts. Idempotent: an open request is kept,
        and nothing is queued when the summary is up to date or there is no post to read."""
        profile = self._own(user, creator_id)
        status = self.queue(profile, now=now)
        if status == "queued":
            try:
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
        return ContentAnalysisRunRequestOut(
            creator_id=creator_id, status=status,
            run=None if status == "disabled" else _run(profile))

    def queue(self, profile: CreatorProfile, *, now: datetime | None = None) -> str:
        """Record a run request for this (already authorised) profile when its posts need the
        models; the caller commits. Returns ``disabled``, ``no_posts``, ``up_to_date`` or
        ``queued`` (an open request is kept as it is)."""
        if not self.settings.content_analysis_enabled:
            return "disabled"
        if not ContentWorkerRepository(self.db).creators_with_content([profile.id]):
            return "no_posts"
        if self.read_profile(profile).status == "ready":
            return "up_to_date"
        record_request(profile, now or datetime.now(UTC))
        return "queued"
