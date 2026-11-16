"""Creator representations (Build Manual F5): the text we embed and the rows we keep.

One vector per creator, built from two kinds of text that are embedded **separately** and then
combined, because the encoder reads only ~512 tokens and a creator has far more than that:

- the *profile passage*: headline, bio, categories, content topics, values statement;
- the *caption chunks*: the newest captions, cleaned (no URLs, mentions or emoji, hashtags
  kept as words) and packed into chunks of about CHUNK_CHARS characters, each embedded on its
  own, then averaged.

``overall_embedding = normalise(PROFILE_WEIGHT x profile + (1 - PROFILE_WEIGHT) x captions)``.
The exact text, chunk by chunk, is stored in ``creator_representations.source_text`` and the
composition in ``topic_metadata`` so any vector can be reproduced later.

``topic_metadata`` also carries the creator's **language profile** (``app.services.language_id``):
the languages they speak (the platform's audio tags) and write (detected from the captions),
read from the newest LANGUAGE_POSTS posts. Scoring compares it with the brief's languages.

``RepresentationService.rebuild`` encodes with a ``TextEncoder`` and swaps the creator's current
row atomically: the new row is inserted as history, then in one transaction the old current row
is retired and the new one promoted. Old rows are never deleted, because
``match_scores.representation_version`` will point at them.

Runs from ``scripts/build_representations.py`` (and later as a background task after a profile
save), never inside a request.
"""

from __future__ import annotations

import logging
import math
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.embeddings.encoder import (
    EMBEDDING_DIMENSIONS,
    TextEncoder,
    encoder_revision,
    source_hash,
)
from app.models.creator_preference import CreatorPreference
from app.models.creator_profile import CreatorProfile
from app.models.creator_representation import CreatorRepresentation
from app.repositories.creator_repo import CreatorRepository
from app.repositories.representation_repo import RepresentationRepository
from app.repositories.social_repo import SocialRepository
from app.services.language_id import (
    LANGUAGE_ID_VERSION,
    LanguageModel,
    language_profile,
    post_facts,
)

logger = logging.getLogger(__name__)

SOURCE_TEXT_VERSION = "src-v2"
MAX_CAPTIONS = 60  # newest first
LANGUAGE_POSTS = 200  # newest posts the language profile reads (captions + platform tags)
CAPTION_CHARS = 280  # a caption is cut here before cleaning
CHUNK_CHARS = 1000  # ~250 Latin tokens, ~450 Devanagari tokens: safely under the 512 limit
PROFILE_WEIGHT = 0.5  # the rest goes to the captions
CHUNK_SEPARATOR = "\n---\n"
PROFILE_SEPARATOR = "\n===\n"

_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_MENTION = re.compile(r"(?<!\w)@\w+")
_HASH = re.compile(r"#(\w)")
# Anything that is not a word character, whitespace or plain punctuation. Combining marks
# (the vowel signs of Devanagari, Tamil, Bengali... which ``\w`` does not match) are rescued
# in ``_keep_marks``; emoji, symbols and control characters become spaces.
_NOISE = re.compile(r"[^\w\s.,;:!?'\"()\-/&%₹$]", re.UNICODE)
_SPACES = re.compile(r"\s+")


def _keep_marks(match: re.Match[str]) -> str:
    ch = match.group()
    if "︀" <= ch <= "️":  # emoji variation selectors are marks too; drop them
        return " "
    category = unicodedata.category(ch)
    if category == "Cf":  # zero-width joiners inside Indic conjuncts: remove, don't split
        return ""
    return ch if category.startswith("M") else " "


def clean_text(value: str | None) -> str:
    """'Dosa day! 🥞 #millets @priya https://x.co' -> 'Dosa day! millets'.

    Keeps letters, digits and combining marks of every script, so Hindi, Tamil, Bengali and
    the rest survive intact; hashtags keep their word; URLs, mentions and emoji go.
    """
    text = value or ""
    text = _URL.sub(" ", text)
    text = _MENTION.sub(" ", text)
    text = _HASH.sub(r"\1", text)
    text = _NOISE.sub(_keep_marks, text)
    return _SPACES.sub(" ", text).strip()


def _words(values: Any) -> list[str]:
    """A JSON list, or the keys of a JSON object (seeded profiles store format shares)."""
    if isinstance(values, dict):
        return [str(k) for k in values]
    if isinstance(values, list | tuple):
        return [str(v) for v in values if v]
    return []


def profile_passage(profile: CreatorProfile, preferences: CreatorPreference | None) -> str:
    """What the creator says about themselves, one passage. Language codes are left out:
    they are structured data (rule R4), and the captions carry the language anyway."""
    parts = [
        profile.headline,
        profile.bio,
        " ".join(_words(profile.categories)),
        " ".join(_words(profile.content_topics)),
        preferences.values_statement if preferences else None,
    ]
    return " \n".join(c for c in (clean_text(p) for p in parts) if c)


def caption_chunks(captions: Sequence[str]) -> list[str]:
    """Clean the newest MAX_CAPTIONS captions and pack them into chunks of ~CHUNK_CHARS."""
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for raw in captions[:MAX_CAPTIONS]:
        caption = clean_text((raw or "")[:CAPTION_CHARS])
        if not caption:
            continue
        if current and size + len(caption) + 1 > CHUNK_CHARS:
            chunks.append(" ".join(current))
            current, size = [], 0
        current.append(caption)
        size += len(caption) + 1
    if current:
        chunks.append(" ".join(current))
    return chunks


@dataclass(frozen=True)
class SourceText:
    profile: str
    chunks: list[str]

    @property
    def is_empty(self) -> bool:
        return not self.profile and not self.chunks

    @property
    def text(self) -> str:
        """Stored in source_text: the profile passage, then the chunks, reproducibly."""
        return PROFILE_SEPARATOR.join([self.profile, CHUNK_SEPARATOR.join(self.chunks)])


def build_source_text(
    profile: CreatorProfile,
    preferences: CreatorPreference | None,
    captions: Sequence[str],
) -> SourceText:
    return SourceText(profile_passage(profile, preferences), caption_chunks(captions))


def combine(profile_vector: Sequence[float] | None, chunk_vectors: Sequence[Sequence[float]]):
    """One unit vector from the profile passage and the caption chunks (either may be absent)."""
    parts: list[tuple[float, list[float]]] = []
    if chunk_vectors:
        mean = [sum(col) / len(chunk_vectors) for col in zip(*chunk_vectors, strict=True)]
        parts.append((1.0 if profile_vector is None else 1 - PROFILE_WEIGHT, mean))
    if profile_vector is not None:
        parts.append((1.0 if not chunk_vectors else PROFILE_WEIGHT, list(profile_vector)))
    if not parts:
        raise ValueError("nothing to combine")
    dims = len(parts[0][1])
    vector = [sum(w * v[i] for w, v in parts) for i in range(dims)]
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return [x / norm for x in vector]


def representation_version(encoder_name: str) -> str:
    """'multilingual-e5-small/src-v2': the encoder and the text recipe, within 32 chars.

    No date: re-running on another day changes nothing unless the model or the text did.
    """
    short = encoder_name.rsplit("/", 1)[-1]
    return f"{short[: 32 - len(SOURCE_TEXT_VERSION) - 1]}/{SOURCE_TEXT_VERSION}"


def topic_metadata(
    profile: CreatorProfile, source: SourceText, languages: dict[str, Any] | None = None
) -> dict[str, Any]:
    """``languages`` (declared on the profile) sits next to the detected language profile."""
    return {
        "categories": _words(profile.categories),
        "content_topics": _words(profile.content_topics),
        "languages": _words(profile.languages),
        "content_formats": _words(profile.content_formats),
        "source_text_version": SOURCE_TEXT_VERSION,
        "profile_weight": PROFILE_WEIGHT if source.profile and source.chunks else None,
        "caption_chunks": len(source.chunks),
        **(languages or {}),
    }


@dataclass
class RebuildReport:
    version: str
    built: list[UUID] = field(default_factory=list)
    skipped_empty: list[UUID] = field(default_factory=list)
    unchanged: list[UUID] = field(default_factory=list)
    refreshed: list[UUID] = field(default_factory=list)  # metadata updated, vector kept
    passages: int = 0

    @property
    def summary(self) -> str:
        return (
            f"{len(self.built)} built ({self.passages} passages encoded), "
            f"{len(self.refreshed)} metadata refreshed, {len(self.unchanged)} already current, "
            f"{len(self.skipped_empty)} skipped (nothing to embed) at {self.version}"
        )


class RepresentationService:
    """Owns the transaction; the encoder and repositories do not."""

    def __init__(
        self, db: Session, encoder: TextEncoder, language_model: LanguageModel | None = None
    ) -> None:
        self._db = db
        self._encoder = encoder
        self._language_model = language_model  # fastText when available; script rules otherwise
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
        """Embed the given creators (all when None). Commits after every batch of creators.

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

    def _languages(self, creator_id: UUID, posts: list[Any]) -> dict[str, Any]:
        """Spoken languages from every post's platform tag; written ones from the newest."""
        return language_profile(
            (post_facts(p) for p in posts),
            self._language_model,
            audio_tag_counts=self._social.audio_language_counts(creator_id),
        )

    def _rebuild_batch(
        self, batch: list[CreatorProfile], report: RebuildReport, *, force: bool, batch_size: int
    ) -> None:
        ids = [p.id for p in batch]
        preferences = self._creators.preferences_for(ids)
        current = self._representations.current_versions(ids) if not force else {}
        to_encode: list[tuple[CreatorProfile, SourceText, dict[str, Any]]] = []
        for profile in batch:
            posts = self._social.recent_posts(profile.id, LANGUAGE_POSTS)
            captions = [p.caption for p in posts if p.caption]
            source = build_source_text(profile, preferences.get(profile.id), captions)
            if source.is_empty:
                report.skipped_empty.append(profile.id)
                continue
            if current.get(profile.id) == report.version:
                existing = self._representations.get_current(profile.id)
                if existing is not None and existing.source_text == source.text:
                    # Same model, same text: the vector stands. Only the cheap metadata may
                    # be stale (a newer language profile), and that is refreshed in place.
                    if existing.topic_metadata.get("language_id_version") != LANGUAGE_ID_VERSION:
                        languages = self._languages(profile.id, posts)
                        existing.topic_metadata = topic_metadata(profile, source, languages)
                        self._db.flush()
                        report.refreshed.append(profile.id)
                    else:
                        report.unchanged.append(profile.id)
                    continue
            languages = self._languages(profile.id, posts)
            to_encode.append((profile, source, languages))
        if not to_encode:
            return

        # Every passage of the batch in one encoder call, then back to its creator.
        passages: list[str] = []
        spans: list[tuple[int | None, range]] = []  # (profile index, chunk indices)
        for _, source, _ in to_encode:
            profile_index = None
            if source.profile:
                profile_index = len(passages)
                passages.append(source.profile)
            first = len(passages)
            passages.extend(source.chunks)
            spans.append((profile_index, range(first, len(passages))))
        vectors = self._encoder.encode(passages, kind="passage", batch_size=batch_size)
        report.passages += len(passages)
        for v in vectors:
            if len(v) != EMBEDDING_DIMENSIONS:
                raise ValueError(
                    f"{self._encoder.name} returned {len(v)} dimensions, "
                    f"expected {EMBEDDING_DIMENSIONS}"
                )

        for (profile, source, languages), (profile_index, chunk_range) in zip(
            to_encode, spans, strict=True
        ):
            vector = combine(
                vectors[profile_index] if profile_index is not None else None,
                [vectors[i] for i in chunk_range],
            )
            row = self._representations.add(
                CreatorRepresentation(
                    creator_id=profile.id,
                    representation_version=report.version,
                    encoder_name=self._encoder.name[:80],
                    encoder_revision=encoder_revision(self._encoder),
                    recipe_version=SOURCE_TEXT_VERSION,
                    embedding_role="passage",
                    source_text=source.text,
                    source_hash=source_hash(source.text),
                    overall_embedding=vector,
                    topic_metadata=topic_metadata(profile, source, languages),
                    is_current=False,
                )
            )
            self._representations.make_current(row)
            report.built.append(profile.id)
