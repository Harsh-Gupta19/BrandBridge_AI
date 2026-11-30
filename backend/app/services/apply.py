"""The creator's apply screen (C01): what the brief asks, priced at the creator's own card,
and the checks to see before sending (floor, dates, monthly slots, exclusivity).

Read-only and deterministic: every number comes from stored rows, and the suggested message is
a template the creator edits. Sending is the ordinary pitch, ``POST /campaigns/{id}/proposals``.
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.campaign import Campaign
from app.models.creator_profile import CreatorProfile
from app.models.enums import CampaignStatus, InitiatedBy
from app.models.user import User
from app.repositories.brand_repo import BrandRepository
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.collaboration_repo import CollaborationRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.match_repo import BRAND_TO_CREATOR, CREATOR_TO_BRAND, MatchRepository
from app.repositories.proposal_repo import ProposalRepository
from app.schemas.proposal import ApplyCheckOut, ApplyContextOut, ApplyLineOut
from app.services.card_price import card_price
from app.services.discovery import _deliverable_lines as deliverable_lines
from app.services.proposal import card_adjustments

ACTIVE_COLLABORATION = {"ACTIVE", "IN_PRODUCTION", "IN_REVIEW"}


class ApplyError(Exception):
    """The campaign can't be applied to (not found, or not open)."""


class ApplyService:
    def __init__(self, db: Session) -> None:
        self._campaigns = CampaignRepository(db)
        self._brands = BrandRepository(db)
        self._creators = CreatorRepository(db)
        self._collaborations = CollaborationRepository(db)
        self._matches = MatchRepository(db)
        self._proposals = ProposalRepository(db)

    def context(self, user: User, campaign_id: UUID) -> ApplyContextOut:
        creator = self._creators.get_by_user(user.id)
        if creator is None:
            raise ApplyError("Set up your creator profile first.")
        campaign = self._campaigns.get(campaign_id)
        if campaign is None or _value(campaign.status) != CampaignStatus.PUBLISHED.value:
            raise ApplyError("This campaign is not open for applications.")
        brand = self._brands.get(campaign.brand_profile_id)
        requirements = self._campaigns.get_requirements(campaign_id)
        wanted = deliverable_lines(requirements)
        asks = [str(d.get("content_type", "")) for d in wanted]
        rates = self._creators.list_active_rates(creator.id)
        prefs = self._creators.get_preferences(creator.id)
        # Her card for the campaign's deliverables, by the same rule as E05 and C02.
        price = card_price(
            [(ask, int(d.get("count") or 1)) for ask, d in zip(asks, wanted, strict=True)],
            rates,
            self._matches.active_bundles_for([creator.id]).get(creator.id, []),
            minimum=prefs.min_rate_inr if prefs else None,
        )
        lines = [
            ApplyLineOut(
                content_type=ask,
                platform=ask.split("_")[0] if "_" in ask else None,
                quantity=int(d.get("count") or 1),
                unit_rate=unit,
            )
            for ask, d, unit in zip(asks, wanted, price.units, strict=True)
        ]
        floor = float(prefs.min_rate_inr) if prefs and prefs.min_rate_inr is not None else None
        slots = prefs.max_campaigns_month if prefs else None
        active = sum(
            1
            for c in self._collaborations.list_for_creator(creator.id)
            if _value(c.status) in ACTIVE_COLLABORATION
        )
        clash = self._clash(creator, campaign)
        found = self._matches.get_pair(campaign_id, creator.id, CREATOR_TO_BRAND) or (
            self._matches.get_pair(campaign_id, creator.id, BRAND_TO_CREATOR)
        )
        score = found[0] if found else None
        open_proposal = self._proposals.open_for_pair(campaign_id, creator.id)
        saved = self._proposals.drafts_for_pairs(
            campaign_id, [creator.id], InitiatedBy.CREATOR
        ).get(creator.id)
        cap = (
            float(requirements.max_rate_inr)
            if requirements and requirements.max_rate_inr is not None
            else None
        )
        total = price.total if lines else None
        # The floor check reads her card before the minimum lifts it (the total shows it lifted).
        package = price.package if lines else None
        checks = [
            ApplyCheckOut(
                key="floor",
                status="UNKNOWN"
                if floor is None or package is None
                else ("OK" if package >= floor else "BLOCK"),
                value=floor,
            ),
            ApplyCheckOut(
                key="dates",
                status="UNKNOWN"
                if not (campaign.starts_on and campaign.ends_on)
                else ("WARN" if clash else "OK"),
                value=None,
            ),
            ApplyCheckOut(
                key="slots",
                status="UNKNOWN" if not slots else ("OK" if active < slots else "WARN"),
                value=float(active),
            ),
            ApplyCheckOut(
                key="exclusivity",
                status="WARN" if requirements and requirements.exclusivity_days else "OK",
                value=float(requirements.exclusivity_days)
                if requirements and requirements.exclusivity_days
                else None,
            ),
        ]
        return ApplyContextOut(
            campaign_id=campaign.id,
            creator_id=creator.id,
            title=campaign.title,
            brand_name=brand.brand_name if brand else "",
            brand_industry=brand.industry if brand else None,
            brand_city=brand.city if brand else None,
            starts_on=campaign.starts_on,
            ends_on=campaign.ends_on,
            cap=cap,
            exclusivity_days=requirements.exclusivity_days if requirements else None,
            exclusivity_scope=requirements.exclusivity_scope if requirements else None,
            constraints=list(requirements.mandatory_constraints or []) if requirements else [],
            lines=lines,
            card_adjustments=card_adjustments(price) if lines else [],
            card_total=total,
            floor=floor,
            slots_total=slots,
            slots_used=active,
            checks=checks,
            match_score_id=score.id if score else None,
            reciprocal=float(score.reciprocal_score)
            if score and score.reciprocal_score is not None
            else None,
            open_proposal_id=open_proposal.id if open_proposal else None,
            # A saved draft (Save draft) is continued; otherwise the suggested template.
            draft=(saved.message if saved is not None and saved.message else None)
            or suggested_message(creator, campaign, brand.brand_name if brand else "", asks),
            saved_draft=saved is not None,
            brief=(campaign.raw_brief or campaign.brief or "").strip() or None,
        )

    def _clash(self, creator: CreatorProfile, campaign: Campaign) -> bool:
        """True when a range the creator marked unavailable overlaps the campaign window."""
        if not (campaign.starts_on and campaign.ends_on):
            return False
        for row in self._creators.list_availability(creator.id):
            if _value(row.status) != "UNAVAILABLE":
                continue
            if _overlaps(row.start_date, row.end_date, campaign.starts_on, campaign.ends_on):
                return True
        return False


def suggested_message(
    creator: CreatorProfile, campaign: Campaign, brand_name: str, asks: list[str]
) -> str:
    """A plain starting point built only from stored facts; the creator rewrites it."""
    what = " and ".join(a.replace("_", " ").lower() for a in asks) or "the deliverables you ask for"
    when = (
        f" between {campaign.starts_on:%d %b} and {campaign.ends_on:%d %b}"
        if campaign.starts_on and campaign.ends_on
        else ""
    )
    about = f" I make {', '.join(creator.categories[:2])} content." if creator.categories else ""
    return (
        f"Hi {brand_name} team, I'm {creator.display_name}.{about} "
        f'"{campaign.title}" fits what my audience already watches. '
        f"I can deliver {what}{when}, at the prices above. Happy to talk through the details."
    )


def _overlaps(a_start: date, a_end: date, b_start: date, b_end: date) -> bool:
    return a_start <= b_end and b_start <= a_end


def _value(status) -> str:
    return str(getattr(status, "value", status))
