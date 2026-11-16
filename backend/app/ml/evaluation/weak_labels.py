"""Weak relevance labels from a campaign's confirmed requirements (rubric ``weak-v1``).

The research freeze has human pair labels only on test campaigns, so train and validation
runs need labels that come from the data itself. ``weak-v1`` grades a (campaign, creator) pair
from the **structured** requirements alone, never from any text or vector, so a retrieval
model that uses text is measured against something it did not see:

    relevant  = category overlap AND a rate card on a required platform
                AND (no language required OR a language in common)
    grade     = 0 when not relevant; else 1 + min(2, overlapping categories - 1)  (1..3)

What it is not: a judgement of creative fit. A food creator with a Reel rate who speaks Hindi
is "relevant" to every Hindi food Reel campaign under this rubric. It is a proxy that ranks
retrievers consistently; the human labels on the test split judge the final pick.

Pure functions over plain dicts (app.ml never touches the database).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from app.domain import vocab

RUBRIC_VERSION = "weak-v1"


@dataclass(frozen=True)
class CampaignNeed:
    campaign_id: Any
    categories: frozenset[str]  # normalised to the 20 (requirement category + preferred)
    platforms: frozenset[str]  # upper-case platform names
    languages: frozenset[str]  # lower-case language codes


@dataclass(frozen=True)
class CreatorFacts:
    creator_id: Any
    categories: frozenset[str]
    platforms: frozenset[str]  # platforms with an active rate card
    languages: frozenset[str]
    extra: dict[str, Any] = field(default_factory=dict)


def _lower(values: Iterable[Any] | None) -> frozenset[str]:
    return frozenset(str(v).strip().lower() for v in (values or []) if v)


def _upper(values: Iterable[Any] | None) -> frozenset[str]:
    return frozenset(str(v).strip().upper() for v in (values or []) if v)


def campaign_need(
    campaign_id: Any,
    *,
    category: str | None,
    preferred_categories: Iterable[str] | None,
    creator_categories: Iterable[str] | None,
    platforms: Iterable[str] | None,
    languages: Iterable[str] | None,
) -> CampaignNeed:
    cats = vocab.normalise_categories(
        [category, *(preferred_categories or []), *(creator_categories or [])]
    )
    return CampaignNeed(
        campaign_id=campaign_id,
        categories=frozenset(cats),
        platforms=_upper(platforms),
        languages=_lower(languages),
    )


def creator_facts(
    creator_id: Any,
    *,
    categories: Iterable[str] | None,
    rate_platforms: Iterable[str] | None,
    languages: Iterable[str] | None,
    **extra: Any,
) -> CreatorFacts:
    return CreatorFacts(
        creator_id=creator_id,
        categories=frozenset(vocab.normalise_categories(categories)),
        platforms=_upper(rate_platforms),
        languages=_lower(languages),
        extra=dict(extra),
    )


def weak_grade(need: CampaignNeed, creator: CreatorFacts) -> int:
    """0 (not relevant) or 1..3 (relevant, by category overlap)."""
    overlap = len(need.categories & creator.categories)
    if need.categories and overlap == 0:
        return 0
    if need.platforms and not (need.platforms & creator.platforms):
        return 0
    if need.languages and not (need.languages & creator.languages):
        return 0
    if not need.categories:
        return 1  # nothing asked about categories: relevant on platform and language alone
    return 1 + min(2, overlap - 1)


def grades_for(need: CampaignNeed, creators: Iterable[CreatorFacts]) -> dict[Any, int]:
    """creator_id -> grade for every relevant creator (grade 0 entries are left out)."""
    out: dict[Any, int] = {}
    for creator in creators:
        g = weak_grade(need, creator)
        if g > 0:
            out[creator.creator_id] = g
    return out


def category_overlap_ranking(
    need: CampaignNeed,
    creators: Iterable[CreatorFacts],
    *,
    tiebreak: Mapping[Any, float] | None = None,
) -> list[Any]:
    """The structured baseline: creators ordered by category overlap, then platform and
    language fit, then ``tiebreak`` (e.g. followers) descending, then id. Deliberately uses
    the same facts as the rubric, so it is the ceiling a structured ranker can reach."""
    tiebreak = tiebreak or {}

    def key(c: CreatorFacts):
        overlap = len(need.categories & c.categories)
        platform = 1 if not need.platforms or (need.platforms & c.platforms) else 0
        language = 1 if not need.languages or (need.languages & c.languages) else 0
        return (
            -overlap,
            -platform,
            -language,
            -float(tiebreak.get(c.creator_id, 0.0)),
            str(c.creator_id),
        )

    return [c.creator_id for c in sorted(creators, key=key)]
