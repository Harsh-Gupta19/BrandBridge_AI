"""The creator's model summary (GET /creators/{id}/content-analysis) and run requests
(POST /creators/{id}/content-analysis/run).

Owner-only, as in Mohit's endpoint: the profile must exist (404) and belong to the signed-in
creator (403). The read side reads creator_profiles.content_analysis["output01"], the models it
was computed from, whether it is stale and the latest run request; it never loads a model and
never writes. A run request only records itself (content_analysis_runs); the watching worker
does the analysis.

The creator's own edits (added / removed categories and topics, PUT .../content-analysis/edits)
are kept at content_analysis["human_edits"] and applied on top of the model summary on every
read (app/ml/content/human_edits.py); the stored model summary itself is never changed.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core import content_policy as policy
from app.core import taxonomy
from app.core.config import Settings, get_settings
from app.ml.content.human_edits import (
    EDIT_FIELDS,
    EDITS_KEY,
    MAX_ADDED_CATEGORIES,
    apply_edits,
    edits_of,
)
from app.models.creator_profile import CreatorProfile
from app.models.user import User
from app.repositories.content_intelligence_repo import ContentIntelligenceRepository
from app.repositories.content_worker_repo import ContentWorkerRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.social_repo import SocialRepository
from app.schemas.content_analysis import (
    ContentAnalysisRunOut,
    ContentAnalysisRunRequestOut,
    ContentEditsIn,
    ContentEditsOut,
    ContentModelOut,
    ContentSummaryOut,
    CreatorContentAnalysisOut,
)
from app.services.content_analysis_runs import record_request, run_state
from app.services.content_signals import ContentSignalsService, usable_for_matching
from app.services.creator import CreatorForbiddenError, CreatorNotFoundError, present_content_item

TOP_POSTS = 3


class InvalidContentEdit(ValueError):
    """An edit names a category or topic that is not in the taxonomy (plain message)."""


def _run(profile: CreatorProfile) -> ContentAnalysisRunOut | None:
    state = run_state(profile.content_analysis)
    return ContentAnalysisRunOut.model_validate(state) if state else None


class CreatorContentAnalysisService:
    def __init__(self, db: Session, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.creators = CreatorRepository(db)
        self.repo = ContentIntelligenceRepository(db)
        self.profile_filled = False  # set by save_edits when the profile fields changed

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
        edits = edits_of(profile.content_analysis)
        extras = {"edits": ContentEditsOut(**edits), "top_posts": self._top_posts(creator_id)}
        preview = self._preview(profile, edits, run, extras)
        if preview is not None:
            return preview
        summary = (profile.content_analysis or {}).get("output01")
        recorded = [UUID(v) for v in ((summary or {}).get("model_versions") or {}).values() if v]
        signals = ContentSignalsService(self.db, model_ids=recorded or None)
        # Pending: nothing analysed yet. A summary with no current prediction behind it (one
        # written before any model ran) is also pending, not stale.
        if not summary or not recorded or not signals.has_predictions(creator_id, recorded):
            return CreatorContentAnalysisOut(creator_id=creator_id, status="pending", run=run,
                                             **extras)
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
            summary=ContentSummaryOut.model_validate(apply_edits(summary, edits)),
            run=run,
            **extras,
        )

    def _preview(self, profile: CreatorProfile, edits, run, extras
                 ) -> CreatorContentAnalysisOut | None:
        """The v1.1 candidates' summary, for creators listed in CONTENT_SHADOW_PREVIEW_EMAILS or for
        every creator when CONTENT_SHADOW_PREVIEW_ALL is on (testing v1.1 in the app). Computed in
        memory; never used for matching."""
        wanted = {e.strip().lower() for e in
                  str(getattr(self.settings, "content_shadow_preview_emails", "") or "").split(",")
                  if e.strip()}
        everyone = bool(getattr(self.settings, "content_shadow_preview_all", False))
        if not wanted and not everyone:
            return None
        if not everyone:
            owner = self.db.get(User, profile.user_id)
            if owner is None or (owner.email or "").lower() not in wanted:
                return None
        from app.services.content_shadow import shadow_summary

        summary, models = shadow_summary(self.db, profile.id)
        if summary is None:
            return None
        return CreatorContentAnalysisOut(
            creator_id=profile.id, status="ready", usable_for_matching=False,
            models=[ContentModelOut(output_type=t, model_version_id=m.id,
                                    model_version=m.model_version, status=m.status)
                    for t, m in sorted(models.items())],
            summary=ContentSummaryOut.model_validate(apply_edits(summary, edits)),
            run=run, **extras)

    def _top_posts(self, creator_id: UUID):
        return [present_content_item(item, platform)
                for item, platform in SocialRepository(self.db).top_content(creator_id,
                                                                            limit=TOP_POSTS)]

    def save_edits(self, user: User, creator_id: UUID,
                   body: ContentEditsIn) -> CreatorContentAnalysisOut:
        """Replace the creator's graph edits (owner only) and answer the summary as they now see
        it. Ids must be taxonomy categories; a category cannot be both added and removed, and
        at most MAX_ADDED_CATEGORIES are added. "What you create about" follows (autofill)."""
        profile = self._own(user, creator_id)
        categories = set(taxonomy.ids("category")) - set(policy.EXCLUDED_CATEGORIES)
        clean = {f: list(dict.fromkeys(v.strip() for v in getattr(body, f) if v.strip()))
                 for f in EDIT_FIELDS}
        for field in EDIT_FIELDS:
            unknown = [v for v in clean[field] if v not in categories]
            if unknown:
                raise InvalidContentEdit(f"Unknown category: {', '.join(unknown[:3])}.")
        both = set(clean["added_categories"]) & set(clean["removed_categories"])
        if both:
            raise InvalidContentEdit(f"{', '.join(sorted(both))} can't be both added and "
                                     "removed.")
        if len(clean["added_categories"]) > MAX_ADDED_CATEGORIES:
            raise InvalidContentEdit(f"Add at most {MAX_ADDED_CATEGORIES} categories of your own.")
        analysis = dict(profile.content_analysis or {})
        analysis[EDITS_KEY] = {**clean, "updated_at": datetime.now(UTC).isoformat()}
        profile.content_analysis = analysis
        flag_modified(profile, "content_analysis")
        # A category added on the graph also goes into "What you create about"; one removed
        # there leaves it (when the fill had put it there).
        from app.services.profile_autofill import apply_autofill

        self.profile_filled = apply_autofill(profile)
        try:
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.read_profile(profile)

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
