"""Creator summary from the stored model outputs: creator_profiles.content_analysis["output01"].

Reads the current rows of the ACTIVE content models (product) or of named models
(experiments), applies human corrections for the same caption revision, and stores one summary
with an input digest. Nothing is written to creator_content_items (repository rule 5), and the
self-reported profile fields (categories, languages, topics) are never changed: the setup
screen offers the summary as suggestions the creator confirms.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.output01_inputs import source_input_hash
from app.ml.content.signals import ItemSignals, input_digest, resolve_item, summarise_creator
from app.repositories.content_intelligence_repo import ContentIntelligenceRepository
from app.repositories.content_worker_repo import ContentWorkerRepository
from app.repositories.creator_repo import CreatorRepository

# Platforms Output01 reads; posts elsewhere never get an Output01 row, so they are never "new".
OUTPUT01_PLATFORMS = {"INSTAGRAM", "YOUTUBE"}


def usable_for_matching(summary: dict | None, active_model_ids: set[str]) -> bool:
    """A summary may feed matching only if every model it was computed from is active.

    Summaries built from candidate models (experiments, the creator card before activation)
    stay visible to the creator, but matching treats such a creator as having no summary.
    """
    recorded = [v for v in ((summary or {}).get("model_versions") or {}).values() if v]
    return bool(recorded) and all(str(v) in active_model_ids for v in recorded)


class ContentSignalsService:
    def __init__(self, db: Session, *, model_ids: Sequence[UUID] | None = None) -> None:
        self.db = db
        self.repo = ContentIntelligenceRepository(db)
        self.creators = CreatorRepository(db)
        self.model_ids = list(model_ids) if model_ids else None

    def models(self) -> dict[str, Any]:
        return self.repo.models(self.model_ids) if self.model_ids else self.repo.active_models()

    def signals(self, creator_id: UUID) -> tuple[list[tuple[Any, ItemSignals]], str, dict]:
        models = self.models()
        predictions = self.repo.current_predictions(creator_id, [m.id for m in models.values()])
        labels = self.repo.current_labels(creator_id)
        pairs = [
            (item, resolve_item(item.id, predictions.get(item.id, []), labels.get(item.id)))
            for item in self.repo.items(creator_id)
        ]
        digest = input_digest([s for _, s in pairs], [m.id for m in models.values()], labels)
        return pairs, digest, models

    def matching_summary(self, creator_id: UUID) -> dict | None:
        """The stored summary if matching may use it (all its models active), else None.
        Matching must read creator summaries only through this method."""
        profile = self.creators.get(creator_id)
        summary = ((profile.content_analysis or {}).get("output01") if profile else None) or None
        active = {str(m.id) for m in self.repo.active_models().values()}
        return summary if usable_for_matching(summary, active) else None

    def stale_reasons(self, creator_id: UUID) -> list[str]:
        """Why the stored summary no longer describes the creator's posts (empty = up to date).

        * ``new_posts``: an Instagram/YouTube post has no current Output01 row yet;
        * ``waiting_for_reprocessing``: a post's caption revision (source_input_revision_v1 of
          its caption and hashtags) differs from its current Output01 row's input_hash;
        * ``correction_not_applied``: otherwise the stored digest differs from the current
          predictions and human labels (a correction, or new rows, not yet in the summary).

        Hashes only; no model is loaded.
        """
        profile = self.creators.get(creator_id)
        stored = ((profile.content_analysis or {}).get("output01") or {}) if profile else {}
        _, digest, models = self.signals(creator_id)
        reasons: list[str] = []
        output01 = models.get("OUTPUT01")
        if output01 is not None:
            current = self.repo.current_predictions(creator_id, [output01.id])
            new = waiting = False
            for item, platform in ContentWorkerRepository(self.db).items_with_platform(creator_id):
                row = next((p for p in current.get(item.id, []) if p.output_type == "OUTPUT01"),
                           None)
                if row is None:
                    new = new or (platform or "").upper() in OUTPUT01_PLATFORMS
                elif row.input_hash != source_input_hash(item.caption, item.metrics_json):
                    waiting = True
            reasons += ["new_posts"] * new + ["waiting_for_reprocessing"] * waiting
        if not reasons and stored.get("input_digest") != digest:
            reasons.append("correction_not_applied")
        return reasons

    def _fill(self, profile) -> bool:
        """Fill "What you create about" / "Topics you actually cover" from the summary
        (profile_autofill), commit, and re-encode the creator's search vector when they changed.
        """
        from app.services import search_refresh
        from app.services.profile_autofill import apply_autofill

        changed = apply_autofill(profile)
        try:
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        if changed:
            # Its own connection from the engine: a script's session may be bound to a single
            # connection whose transaction must stay open for the next creator.
            bind = self.db.get_bind()
            search_refresh.refresh_creator(getattr(bind, "engine", bind), profile.id)
        return changed

    def is_stale(self, creator_id: UUID) -> bool:
        return bool(self.stale_reasons(creator_id))

    def has_predictions(self, creator_id: UUID, model_ids: Sequence[UUID] | None = None) -> bool:
        """At least one current prediction from these models (default: this service's models)."""
        ids = list(model_ids) if model_ids is not None else [m.id for m in self.models().values()]
        return bool(self.repo.current_predictions(creator_id, ids))

    def refresh_creator(self, creator_id: UUID, *, now: datetime | None = None,
                        dry_run: bool = False) -> dict:
        """Recompute and store the summary. A creator with no current prediction from these
        models is left untouched ("no_predictions"): an empty summary would read as analysed."""
        profile = self.creators.get(creator_id)
        if profile is None:
            raise ValueError("Creator not found.")
        pairs, digest, models = self.signals(creator_id)
        if not self.has_predictions(creator_id, [m.id for m in models.values()]):
            return {"status": "no_predictions", "items": len(pairs)}
        current = (profile.content_analysis or {}).get("output01") or {}
        if current.get("input_digest") == digest:
            # The summary is current; the profile fields may still need it (a creator who had
            # their summary before the fill existed, or whose graph edits changed).
            filled = not dry_run and self._fill(profile)
            return {"status": "unchanged", "items": len(pairs), "profile_filled": filled}
        if dry_run:
            return {"status": "would_refresh", "items": len(pairs)}
        summary = summarise_creator(
            [s for _, s in pairs], computed_at=now or datetime.now(UTC),
            model_versions={t: m.id for t, m in models.items()}, digest=digest,
        )
        analysis = dict(profile.content_analysis or {})
        analysis["output01"] = summary
        profile.content_analysis = analysis
        flag_modified(profile, "content_analysis")
        filled = self._fill(profile)
        return {"status": "refreshed", "items": len(pairs), "profile_filled": filled,
                "completed": summary["posts"]["completed"],
                "sufficient_support": summary["sufficient_support"]}
