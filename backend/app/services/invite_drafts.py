"""The invite screen's data (E05): for each chosen creator, their rank and match from the
stored score, the card total for the campaign's deliverables, and a draft message.

The draft comes, in order, from: the workflow's stored draft on the score row (F12), the
configured LLM with the same facts the workflow uses (never prices the brand did not set),
or the deterministic template. The brand edits it before sending; sending is
``POST /campaigns/{id}/invitations`` per creator, the ordinary proposal path.
Read-only: nothing here writes.
"""

from __future__ import annotations

import logging
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.agents.match_graph import template_proposal
from app.ai.llm.provider import LLMError, get_provider
from app.models.user import User
from app.repositories.brand_repo import BrandRepository
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.match_repo import MatchRepository
from app.repositories.proposal_repo import ProposalRepository
from app.schemas.recommendation import InviteDraftItemOut, InviteDraftsOut
from app.services.discovery import DiscoveryError, DiscoveryForbiddenError

logger = logging.getLogger(__name__)

MAX_CREATORS = 20


def card_total(rates, content_types: list[str]) -> float | None:
    """Sum of the creator's cheapest active rate per deliverable; None when a deliverable has
    no rate (the brand then sees "no card rate" rather than a wrong total)."""
    if not content_types:
        return None
    total = 0.0
    for wanted in content_types:
        key = wanted.upper().split("_")[-1]  # INSTAGRAM_REEL -> REEL, YOUTUBE_SHORT -> SHORT
        matching = [
            float(r.rate_amount)
            for r in rates
            if str(getattr(r.content_type, "value", r.content_type)).upper() == key
            and r.rate_amount is not None
        ]
        if not matching:
            return None
        total += min(matching)
    return total


PLATFORM_NAMES = {
    "INSTAGRAM": "Instagram",
    "YOUTUBE": "YouTube",
    "BLUESKY": "Bluesky",
    "FACEBOOK": "Facebook",
}


def deliverable_name(content_type: str) -> str:
    """INSTAGRAM_REEL -> "Instagram reel": a draft message never shows the stored code."""
    platform, _, kind = content_type.upper().partition("_")
    if platform in PLATFORM_NAMES and kind:
        return f"{PLATFORM_NAMES[platform]} {kind.replace('_', ' ').lower()}"
    return content_type.replace("_", " ").lower()


class InviteDraftService:
    def __init__(self, db: Session, *, use_configured_provider: bool = True) -> None:
        self._db = db
        self._campaigns = CampaignRepository(db)
        self._brands = BrandRepository(db)
        self._creators = CreatorRepository(db)
        self._matches = MatchRepository(db)
        self._proposals = ProposalRepository(db)
        self._provider = get_provider() if use_configured_provider else None

    def drafts(self, user: User, campaign_id: UUID, creator_ids: list[UUID]) -> InviteDraftsOut:
        campaign = self._campaigns.get(campaign_id)
        if campaign is None:
            raise DiscoveryError("Campaign not found.")
        brand = self._brands.get_by_user(user.id)
        if brand is None or campaign.brand_profile_id != brand.id:
            raise DiscoveryForbiddenError("This is not your campaign.")
        requirements = self._campaigns.get_requirements(campaign_id)
        content_types = [str(c) for c in (requirements.content_types or [])] if requirements else []
        cap = (
            float(requirements.max_rate_inr) if requirements and requirements.max_rate_inr else None
        )
        campaign_facts = {
            "id": str(campaign.id),
            "title": campaign.title,
            "objective": campaign.objective,
            "content_types": [deliverable_name(c) for c in content_types],
            "max_rate_inr": cap,
            "brand_name": brand.brand_name,
        }
        ids = list(dict.fromkeys(creator_ids))[:MAX_CREATORS]
        profiles = {p.id: p for p in self._creators.list_profiles(ids)}
        rates = self._creators.active_rates_for(ids)
        items: list[InviteDraftItemOut] = []
        for creator_id in ids:
            profile = profiles.get(creator_id)
            if profile is None:
                continue
            score = next(
                (
                    r
                    for r in self._matches.pair_scores(campaign_id, creator_id)
                    if r.direction == "BRAND_TO_CREATOR"
                ),
                None,
            )
            item_facts = {
                "creator_id": str(creator_id),
                "display_name": profile.display_name,
                "rank": score.final_rank if score else None,
                "reciprocal": float(score.reciprocal_score)
                if score and score.reciprocal_score
                else None,  # fmt: skip
            }
            draft, source = self._draft(campaign_facts, item_facts, score)
            items.append(
                InviteDraftItemOut(
                    creator_id=creator_id,
                    display_name=profile.display_name,
                    rank=score.final_rank if score else None,
                    match_score_id=score.id if score else None,
                    reciprocal=item_facts["reciprocal"],
                    quote=card_total(rates.get(creator_id, []), content_types),
                    deliverables=content_types,
                    draft=draft,
                    draft_source=source,
                    open_proposal=self._proposals.open_for_pair(campaign_id, creator_id)
                    is not None,
                )
            )
        return InviteDraftsOut(
            campaign_id=campaign_id,
            title=campaign.title,
            max_rate_inr=cap,
            budget_max=float(campaign.budget_max) if campaign.budget_max else None,
            content_types=content_types,
            starts_on=str(campaign.starts_on) if campaign.starts_on else None,
            ends_on=str(campaign.ends_on) if campaign.ends_on else None,
            items=items,
        )

    def _draft(self, campaign: dict, item: dict, score) -> tuple[str, str]:
        stored = ((score.components or {}) if score else {}).get("proposal_draft") or {}
        if stored.get("text"):
            return str(stored["text"]), "WORKFLOW"
        text = template_proposal(campaign, item, [])
        if self._provider is None:
            return text, "TEMPLATE"
        system = (
            "You draft a short, warm invitation from a brand to a creator for a sponsored "
            "campaign. Use only the facts given; do not invent prices, dates or rules. "
            "Four sentences at most, no subject line."
        )
        facts = (
            f"Brand: {campaign.get('brand_name')}\nCampaign: {campaign.get('title')}\n"
            f"Creator: {item.get('display_name')}\n"
            f"Deliverables: {', '.join(campaign.get('content_types', [])) or 'see brief'}\n"
            f"Budget cap per creator: {campaign.get('max_rate_inr') or 'not stated'}"
        )
        try:
            result = self._provider.complete(system, facts, max_tokens=220)
            return (result.text or text), ("AI" if result.text else "TEMPLATE")
        except LLMError as exc:
            logger.warning("invite draft fell back to the template: %s", exc)
            return text, "TEMPLATE"
