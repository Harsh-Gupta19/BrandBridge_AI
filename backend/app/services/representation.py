"""Creator representations (Build Manual F5): the text we embed and the rows we keep.

``build_source_text`` assembles the embedded text deterministically from the profile, the
values statement and the newest captions, and the exact text is stored in
``creator_representations.source_text`` so any vector can be reproduced later.

``RepresentationService.rebuild`` encodes the text with a ``TextEncoder`` and swaps the
creator's current row atomically: the new row is inserted as history, then in one transaction
the old current row is retired and the new one promoted. Old rows are never deleted, because
``match_scores.representation_version`` will point at them.

Runs from ``scripts/build_representations.py`` (and later as a background task after a profile
save), never inside a request.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.embeddings.encoder import EMBEDDING_DIMENSIONS, TextEncoder
from app.models.creator_preference import CreatorPreference
from app.models.creator_profile import CreatorProfile
from app.models.creator_representation import CreatorRepresentation
from app.repositories.creator_repo import CreatorRepository
from app.repositories.representation_repo import RepresentationRepository
from app.repositories.social_repo import SocialRepository

logger = logging.getLogger(__name__)

SOURCE_TEXT_VERSION = "source-v1"
MAX_CAPTIONS = 30
CAPTION_CHARS = 280


def _words(values: Any) -> list[str]:
    """A JSON list, or the keys of a JSON object (seeded profiles store format shares)."""
    if isinstance(values, dict):
        return [str(k) for k in values]
    if isinstance(values, list | tuple):
        return [str(v) for v in values if v]
    return []


def build_source_text(
    profile: CreatorProfile,
    preferences: CreatorPreference | None,
    captions: Sequence[str],
) -> str:
    parts = [
        profile.headline or "",
        profile.bio or "",
        " ".join(_words(profile.categories)),
        " ".join(_words(profile.content_topics)),
        " ".join(_words(profile.languages)),
        (preferences.values_statement if preferences else None) or "",
        " ".join(
            " ".join(c[:CAPTION_CHARS].split()) for c in captions[:MAX_CAPTIONS] if c and c.strip()
        ),
    ]
    return " \n".join(p.strip() for p in parts if p and p.strip())


def representation_version(encoder_name: str, on: datetime | None = None) -> str:
    """'bge-small-en-v1.5/2026-11-02': the encoder and the day, within the 32-char column."""
    day = (on or datetime.now(UTC)).date().isoformat()
    short = encoder_name.rsplit("/", 1)[-1]
    return f"{short[: 32 - len(day) - 1]}/{day}"


def topic_metadata(profile: CreatorProfile) -> dict[str, Any]:
    return {
        "categories": _words(profile.categories),
        "content_topics": _words(profile.content_topics),
        "languages": _words(profile.languages),
        "content_formats": _words(profile.content_formats),
        "source_text_version": SOURCE_TEXT_VERSION,
    }


@dataclass
class RebuildReport:
    version: str
    built: list[UUID] = field(default_factory=list)
    skipped_empty: list[UUID] = field(default_factory=list)
    unchanged: list[UUID] = field(default_factory=list)

    @property
    def summary(self) -> str:
        return (
            f"{len(self.built)} built, {len(self.unchanged)} already current, "
            f"{len(self.skipped_empty)} skipped (nothing to embed) at {self.version}"
        )


class RepresentationService:
    """Owns the transaction; the encoder and repositories do not."""

    def __init__(self, db: Session, encoder: TextEncoder) -> None:
        self._db = db
        self._encoder = encoder
        self._creators = CreatorRepository(db)
        self._social = SocialRepository(db)
        self._representations = RepresentationRepository(db)

    def rebuild(
        self,
        creator_ids: Sequence[UUID] | None = None,
        *,
        batch_size: int = 64,
        force: bool = False,
        version: str | None = None,
    ) -> RebuildReport:
        """Embed the given creators (all when None). Commits after every batch.

        Without ``force`` a creator whose current row already carries this version and the same
        source text is left alone, so re-running the script is cheap.
        """
        version = version or representation_version(self._encoder.name)
        report = RebuildReport(version=version)
        profiles = self._creators.list_profiles(creator_ids)
        for start in range(0, len(profiles), batch_size):
            batch = profiles[start : start + batch_size]
            self._rebuild_batch(batch, report, force=force, batch_size=batch_size)
            self._db.commit()
            logger.info(
                "representations: %d/%d creators",
                min(start + batch_size, len(profiles)),
                len(profiles),
            )
        return report

    def _rebuild_batch(
        self, batch: list[CreatorProfile], report: RebuildReport, *, force: bool, batch_size: int
    ) -> None:
        ids = [p.id for p in batch]
        preferences = self._creators.preferences_for(ids)
        current = self._representations.current_versions(ids) if not force else {}
        to_encode: list[tuple[CreatorProfile, str]] = []
        for profile in batch:
            text = build_source_text(
                profile,
                preferences.get(profile.id),
                self._social.recent_captions(profile.id, MAX_CAPTIONS),
            )
            if not text:
                report.skipped_empty.append(profile.id)
                continue
            if current.get(profile.id) == report.version:
                existing = self._representations.get_current(profile.id)
                if existing is not None and existing.source_text == text:
                    report.unchanged.append(profile.id)
                    continue
            to_encode.append((profile, text))
        if not to_encode:
            return
        vectors = self._encoder.encode([text for _, text in to_encode], batch_size=batch_size)
        for (profile, text), vector in zip(to_encode, vectors, strict=True):
            if len(vector) != EMBEDDING_DIMENSIONS:
                raise ValueError(
                    f"{self._encoder.name} returned {len(vector)} dimensions, "
                    f"expected {EMBEDDING_DIMENSIONS}"
                )
            row = self._representations.add(
                CreatorRepresentation(
                    creator_id=profile.id,
                    representation_version=report.version,
                    encoder_name=self._encoder.name[:80],
                    source_text=text,
                    overall_embedding=vector,
                    topic_metadata=topic_metadata(profile),
                    is_current=False,
                )
            )
            self._representations.make_current(row)
            report.built.append(profile.id)
