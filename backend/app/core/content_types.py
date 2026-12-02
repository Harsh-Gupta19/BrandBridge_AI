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
    "INSTAGRAM_CAROUSEL",
    "YOUTUBE_VIDEO",
    "YOUTUBE_SHORT",
    "YOUTUBE_LIVE",
    "BLUESKY_POST",
)

# How a creator's rate card stores a deliverable, when it isn't simply PLATFORM_TYPE: B06 keeps a
# live stream as content type OTHER (features/creators/setup/catalog.ts, RateFormat.YOUTUBE_LIVE).
_RATE_CARD_KEYS = {"YOUTUBE_LIVE": ("YOUTUBE", "OTHER")}


def rate_card_key(deliverable: str) -> tuple[str, str]:
    """'INSTAGRAM_REEL' -> ('INSTAGRAM', 'REEL'); 'YOUTUBE_LIVE' -> ('YOUTUBE', 'OTHER'): the
    (platform, content_type) of the rate_card_items row that prices a deliverable."""
    text = deliverable.upper()
    if text in _RATE_CARD_KEYS:
        return _RATE_CARD_KEYS[text]
    head, _, tail = text.partition("_")
    return head, tail


# A bundle names its rows by B06's rate format (rateKey() in the frontend: YOUTUBE_LONG_FORM, ...)
# or, in older and seeded rows, by the deliverable (YOUTUBE_VIDEO, ...). The formats whose name is
# not PLATFORM_TYPE, as the (platform, content_type) row they are.
_RATE_FORMAT_KEYS = {
    "YOUTUBE_LONG_FORM": ("YOUTUBE", "VIDEO"),
    "YOUTUBE_SHORTS": ("YOUTUBE", "SHORT"),
    "INSTAGRAM_POST_AND_STORY": ("INSTAGRAM", "POST"),
    "INSTAGRAM_LIVE": ("INSTAGRAM", "OTHER"),
}


def bundle_item_key(rate_key: str) -> tuple[str, str]:
    """A bundle line's rate_key as the (platform, content_type) it covers: 'YOUTUBE_LONG_FORM' and
    'YOUTUBE_VIDEO' -> ('YOUTUBE', 'VIDEO'). A custom line keeps its own key, so it never covers a
    deliverable."""
    text = rate_key.upper()
    if text in _RATE_FORMAT_KEYS:
        return _RATE_FORMAT_KEYS[text]
    head, tail = rate_card_key(text)
    if head in ("INSTAGRAM", "YOUTUBE", "BLUESKY") and tail:
        return head, tail
    return "CUSTOM", rate_key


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
