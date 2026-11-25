"""Content types as stored before the deliverable names (REEL, STORY, ...) read as today's values
(INSTAGRAM_REEL, INSTAGRAM_STORY, ...). On read only: nothing stored is changed.

The older words and what they mean are the rubric engine's table (app/ml/labels/rubric_v2.CT); this
module adds no mapping of its own. Where that table gives two readings (CAROUSEL: a carousel or a
post) the first one that is a current deliverable is used.
"""

from __future__ import annotations

from collections.abc import Iterable

from app.ml.labels.rubric_v2 import CT as LEGACY_CONTENT_TYPES

# The deliverables a campaign can ask for (app.schemas.campaign.Deliverable; a test keeps the two
# lists equal).
DELIVERABLES = (
    "INSTAGRAM_REEL",
    "INSTAGRAM_STORY",
    "INSTAGRAM_POST",
    "YOUTUBE_VIDEO",
    "YOUTUBE_SHORT",
    "BLUESKY_POST",
)


def current_content_type(value: object) -> str:
    """A stored content type as a current deliverable. Raises ValueError naming an unknown value."""
    text = str(getattr(value, "value", value)).strip().upper()
    if text in DELIVERABLES:
        return text
    for candidate in LEGACY_CONTENT_TYPES.get(text, ()):
        if candidate in DELIVERABLES:
            return candidate
    raise ValueError(f"{value!r} is not a content type we know.")


def current_content_types(values: Iterable[object] | None) -> list[str]:
    """The stored list as current deliverables, in order, without repeats."""
    return list(dict.fromkeys(current_content_type(v) for v in values or ()))


# An objective stored by the synthetic data that the product does not offer, and the objective it
# is read as (decision of 25 Nov 2026). Scoring uses the same reading.
LEGACY_OBJECTIVES = {"CONSIDERATION": "AWARENESS"}


def current_objective(value: object) -> object:
    """A stored campaign objective as a current one; anything else is returned as it is."""
    if value is None:
        return None
    text = str(getattr(value, "value", value))
    return LEGACY_OBJECTIVES.get(text.strip().upper(), value)
