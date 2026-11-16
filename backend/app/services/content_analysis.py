"""Content analysis v1: what a creator's recent posts are about (B04 suggestions, B05 review).

Deterministic keyword and hashtag counting over creator_content_items; no LLM call (AGENTS.md
rule 14). A later version can swap in embeddings behind the same ``analyse_content`` output.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.schemas.creator import ContentAnalysisStatus, ContentFormat

# Category ids match CATEGORIES in frontend/src/features/creators/setup/catalog.ts.
CATEGORY_KEYWORDS: dict[str, frozenset[str]] = {
    "food": frozenset(
        "food foodie recipe recipes cook cooking kitchen chef dish curry dosa idli biryani "
        "khichdi millet millets meal meals snack snacks breakfast lunch dinner restaurant "
        "street dessert baking tasty".split()
    ),
    "fitness": frozenset(
        "fitness workout workouts gym exercise training yoga running cardio muscle strength "
        "lift lifting bodybuilding hiit pilates athlete crossfit".split()
    ),
    "nutrition": frozenset(
        "health healthy nutrition nutritionist diet wellness mental sleep doctor immunity "
        "calories vitamin protein ayurveda weightloss".split()
    ),
    "beauty": frozenset(
        "beauty skincare makeup skin hair haircare lipstick serum glow cosmetics nails "
        "sunscreen fragrance".split()
    ),
    "fashion": frozenset(
        "fashion outfit outfits style styling ootd saree kurta dress wardrobe streetwear "
        "lookbook ethnic menswear sneakers".split()
    ),
    "travel": frozenset(
        "travel traveller trip journey explore vacation tour tourism beach mountain mountains "
        "trek trekking hotel flight wanderlust roadtrip backpacking".split()
    ),
    "parenting": frozenset(
        "parenting parent parents mom mother dad father baby babies kids child children "
        "toddler pregnancy momlife".split()
    ),
    "tech": frozenset(
        "tech technology smartphone phone gadget gadgets laptop unboxing ai software coding "
        "android iphone app apps programming developer pc".split()
    ),
    "finance": frozenset(
        "finance money invest investing investment stock stocks mutualfund mutualfunds "
        "savings budget tax crypto trading sip wealth".split()
    ),
    "gaming": frozenset(
        "gaming game games gamer gameplay bgmi minecraft pubg valorant esports playstation "
        "xbox nintendo freefire".split()
    ),
    "education": frozenset(
        "education learn learning study exam exams tutorial course lesson upsc jee neet "
        "teacher school science math maths students".split()
    ),
    "lifestyle": frozenset(
        "lifestyle vlog vlogs daily life routine home decor minimal dayinmylife "
        "productivity".split()
    ),
}

# A category is suggested when at least this share of posts is about it.
SUGGEST_SHARE = 0.15
# ...and shown as "barely posted about" below this share.
LOW_SHARE = 0.05

_WORD = re.compile(r"[a-z0-9]+")
_HASHTAG = re.compile(r"#(\w+)", re.UNICODE)


@dataclass(frozen=True)
class ContentSample:
    """One post, reduced to what the analysis reads."""

    platform: str | None
    media_type: str | None
    text: str = ""
    hashtags: tuple[str, ...] = ()
    languages: tuple[str, ...] = ()


@dataclass
class _Tally:
    posts: int = 0
    categories: Counter[str] = field(default_factory=Counter)
    topics: Counter[str] = field(default_factory=Counter)
    languages: Counter[str] = field(default_factory=Counter)
    formats: Counter[ContentFormat] = field(default_factory=Counter)


def content_format(platform: str | None, media_type: str | None) -> ContentFormat | None:
    """The B04 format a post counts as, from its platform and media type."""
    if platform == "INSTAGRAM":
        return {
            "REEL": ContentFormat.INSTAGRAM_REEL,
            "VIDEO": ContentFormat.INSTAGRAM_REEL,
            "STORY": ContentFormat.INSTAGRAM_STORY,
            "CAROUSEL": ContentFormat.INSTAGRAM_CAROUSEL,
            "POST": ContentFormat.INSTAGRAM_STATIC_POST,
        }.get(media_type or "")
    if platform == "YOUTUBE":
        return {
            "SHORT": ContentFormat.YOUTUBE_SHORTS,
            "VIDEO": ContentFormat.YOUTUBE_LONG_FORM,
        }.get(media_type or "", ContentFormat.YOUTUBE_LONG_FORM)
    if platform == "BLUESKY":
        return ContentFormat.BLUESKY_POST
    return None


def language_code(value: str | None) -> str | None:
    """'en-IN' -> 'en'. Ignores values that are not language tags."""
    if not value:
        return None
    base = value.strip().lower().replace("_", "-").split("-")[0]
    return base if re.fullmatch(r"[a-z]{2,3}", base) else None


def sample_from_item(
    platform: str | None,
    media_type: str | None,
    caption: str | None,
    transcript: str | None,
    metrics: dict[str, Any] | None,
) -> ContentSample:
    """Build a sample from a creator_content_items row and its metrics_json."""
    metrics = metrics or {}
    title = metrics.get("title") if isinstance(metrics.get("title"), str) else None
    tags = [
        str(tag)
        for key in ("hashtags", "tags")
        for tag in (metrics.get(key) or [])
        if isinstance(tag, str)
    ]
    for facet in metrics.get("facets") or []:
        for feature in (facet or {}).get("features") or []:
            if isinstance(feature, dict) and feature.get("tag"):
                tags.append(str(feature["tag"]))
    languages = [
        code
        for value in [
            *(metrics.get("langs") or []),
            metrics.get("default_language"),
            metrics.get("default_audio_language"),
        ]
        if isinstance(value, str) and (code := language_code(value))
    ]
    text = " ".join(filter(None, [title, caption, (transcript or "")[:4000]]))
    return ContentSample(
        platform=platform,
        media_type=media_type,
        text=text,
        hashtags=tuple(tags),
        languages=tuple(dict.fromkeys(languages)),
    )


def _tally(samples: Iterable[ContentSample]) -> _Tally:
    tally = _Tally()
    for sample in samples:
        tally.posts += 1
        hashtags = {
            tag.strip("#").lower()
            for tag in [*sample.hashtags, *_HASHTAG.findall(sample.text)]
            if tag.strip("#")
        }
        words = (
            set(_WORD.findall(sample.text.lower()))
            | {word for tag in hashtags for word in _WORD.findall(tag)}
            | hashtags
        )
        for category, keywords in CATEGORY_KEYWORDS.items():
            if words & keywords:
                tally.categories[category] += 1
        tally.topics.update(hashtags)
        tally.languages.update(set(sample.languages))
        if (fmt := content_format(sample.platform, sample.media_type)) is not None:
            tally.formats[fmt] += 1
    return tally


def _share(count: int, total: int) -> float:
    return round(count / total, 3) if total else 0.0


def analyse_content(samples: list[ContentSample], *, analysed_at: datetime) -> dict[str, Any]:
    """The content_analysis JSON stored on creator_profiles (ContentAnalysisOut shape)."""
    if not samples:
        return {
            "status": ContentAnalysisStatus.NOT_AVAILABLE.value,
            "posts_read": 0,
            "posts_total": 0,
            "analysed_at": analysed_at.isoformat(),
        }
    tally = _tally(samples)
    total = tally.posts
    ranked = [
        (category, count)
        for category, count in tally.categories.most_common()
        if _share(count, total) >= SUGGEST_SHARE
    ]
    topics = [
        {"label": label, "share": _share(count, total)}
        for label, count in tally.topics.most_common(6)
        if count > 1 or total <= 3
    ]
    language_total = sum(tally.languages.values())
    return {
        "status": ContentAnalysisStatus.READY.value,
        "posts_read": total,
        "posts_total": total,
        "analysed_at": analysed_at.isoformat(),
        "topics": topics,
        "languages": [
            {"code": code, "share": _share(count, language_total)}
            for code, count in tally.languages.most_common(5)
        ],
        "detected_formats": [
            {"format": fmt.value, "seen": count} for fmt, count in tally.formats.most_common()
        ],
        "suggested_categories": [category for category, _ in ranked[:3]],
        "suggested_topics": [topic["label"] for topic in topics[:3]],
        "low_content_categories": [
            {"category": category, "share": _share(tally.categories[category], total)}
            for category in CATEGORY_KEYWORDS
            if _share(tally.categories[category], total) < LOW_SHARE
        ][:4],
    }
