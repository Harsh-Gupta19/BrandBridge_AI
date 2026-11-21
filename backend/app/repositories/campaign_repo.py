"""Repository for campaigns, campaign_requirements, campaign_discovery_policy,
campaign_competitor_policies and competitor_registry, plus the funnel counts D06 shows
(match_scores, proposals, collaborations).

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import String, cast, delete, func, or_, select
from sqlalchemy.orm import Session

from app.models.brand_product import BrandProduct
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_competitor_policy import CampaignCompetitorPolicy
from app.models.campaign_discovery_policy import CampaignDiscoveryPolicy
from app.models.campaign_requirement import CampaignRequirement
from app.models.collaboration import Collaboration
from app.models.competitor_registry import CompetitorRegistry
from app.models.enums import CampaignStatus, EligibilityStatus, InitiatedBy, ProposalStatus
from app.models.match_score import MatchScore
from app.models.proposal import Proposal

# How many registry entries one search returns.
COMPETITOR_SEARCH_LIMIT = 10


@dataclass(frozen=True)
class Funnel:
    """D06 numbers for one campaign."""

    scored: bool = False  # discovery has written at least one score
    matched: int = 0
    invited: int = 0
    signed: int = 0
    committed_spend_inr: Decimal = Decimal(0)


class CampaignRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    # ---- campaigns ----------------------------------------------------------

    def get(self, campaign_id: UUID) -> Campaign | None:
        return self._db.get(Campaign, campaign_id)

    def list_opportunity_candidates(self, as_of: date) -> list[Campaign]:
        """Published, visible, confirmed campaigns that have not ended before as_of."""
        return list(self._db.scalars(
            select(Campaign)
            .join(BrandProfile, BrandProfile.id == Campaign.brand_profile_id)
            .join(CampaignRequirement, CampaignRequirement.campaign_id == Campaign.id)
            .where(
                Campaign.status == CampaignStatus.PUBLISHED,
                Campaign.is_discoverable.is_(True),
                BrandProfile.is_discoverable.is_(True),
                CampaignRequirement.confirmed_at.is_not(None),
                or_(Campaign.ends_on.is_(None), Campaign.ends_on >= as_of),
            ).order_by(Campaign.id)
        ))

    def list_for_brand(self, brand_id: UUID, status: CampaignStatus | None) -> list[Campaign]:
        stmt = select(Campaign).where(Campaign.brand_profile_id == brand_id)
        if status is not None:
            stmt = stmt.where(Campaign.status == status)
        return list(self._db.execute(stmt.order_by(Campaign.updated_at.desc())).scalars())

    def opportunity_categories(self, campaign_ids: list[UUID]) -> dict[UUID, list[str]]:
        """Business/product categories for creator preferences, not creator content niches."""
        if not campaign_ids:
            return {}
        rows = self._db.execute(
            select(Campaign.id, BrandProfile.industry, BrandProfile.vertical, BrandProduct.category)
            .join(BrandProfile, BrandProfile.id == Campaign.brand_profile_id)
            .outerjoin(BrandProduct, BrandProduct.id == Campaign.product_id)
            .where(Campaign.id.in_(campaign_ids))
        )
        return {campaign_id: [value for value in (industry, vertical, product) if value]
                for campaign_id, industry, vertical, product in rows}

    def add(self, campaign: Campaign) -> Campaign:
        self._db.add(campaign)
        self._db.flush()
        return campaign

    # ---- one-to-one parts ---------------------------------------------------------

    def get_requirements(self, campaign_id: UUID) -> CampaignRequirement | None:
        return self._db.get(CampaignRequirement, campaign_id)

    def requirements_for(self, campaign_ids: list[UUID]) -> dict[UUID, CampaignRequirement]:
        if not campaign_ids:
            return {}
        return {row.campaign_id: row for row in self._db.scalars(
            select(CampaignRequirement).where(CampaignRequirement.campaign_id.in_(campaign_ids))
        )}

    def competitor_policies_for(
        self, campaign_ids: list[UUID],
    ) -> dict[UUID, list[tuple[CampaignCompetitorPolicy, CompetitorRegistry]]]:
        if not campaign_ids:
            return {}
        result: dict[UUID, list[tuple[CampaignCompetitorPolicy, CompetitorRegistry]]] = {}
        rows = self._db.execute(
            select(CampaignCompetitorPolicy, CompetitorRegistry)
            .join(CompetitorRegistry,
                  CompetitorRegistry.id == CampaignCompetitorPolicy.competitor_id)
            .where(CampaignCompetitorPolicy.campaign_id.in_(campaign_ids))
            .order_by(CompetitorRegistry.brand)
        )
        for policy, entry in rows:
            result.setdefault(policy.campaign_id, []).append((policy, entry))
        return result

    def get_discovery_policy(self, campaign_id: UUID) -> CampaignDiscoveryPolicy | None:
        return self._db.get(CampaignDiscoveryPolicy, campaign_id)

    def add_part(self, part: CampaignRequirement | CampaignDiscoveryPolicy) -> None:
        self._db.add(part)
        self._db.flush()

    # ---- competitor policies ------------------------------------------------------

    def list_competitor_policies(
        self, campaign_id: UUID
    ) -> list[tuple[CampaignCompetitorPolicy, CompetitorRegistry]]:
        stmt = (
            select(CampaignCompetitorPolicy, CompetitorRegistry)
            .join(
                CompetitorRegistry, CompetitorRegistry.id == CampaignCompetitorPolicy.competitor_id
            )
            .where(CampaignCompetitorPolicy.campaign_id == campaign_id)
            .order_by(CompetitorRegistry.brand)
        )
        return [(policy, entry) for policy, entry in self._db.execute(stmt)]

    def replace_competitor_policies(
        self, campaign_id: UUID, policies: list[CampaignCompetitorPolicy]
    ) -> None:
        self._db.execute(
            delete(CampaignCompetitorPolicy).where(
                CampaignCompetitorPolicy.campaign_id == campaign_id
            )
        )
        self._db.add_all(policies)
        self._db.flush()

    # ---- competitor_registry --------------------------------------------------------

    def list_competitors(self) -> list[CompetitorRegistry]:
        return list(
            self._db.execute(
                select(CompetitorRegistry).order_by(CompetitorRegistry.brand)
            ).scalars()
        )

    def get_competitors(self, ids: list[UUID]) -> dict[UUID, CompetitorRegistry]:
        if not ids:
            return {}
        stmt = select(CompetitorRegistry).where(CompetitorRegistry.id.in_(ids))
        return {entry.id: entry for entry in self._db.execute(stmt).scalars()}

    def search_competitors(self, query: str) -> list[CompetitorRegistry]:
        """By brand, parent company or alias, ignoring case."""
        stmt = select(CompetitorRegistry).order_by(CompetitorRegistry.brand)
        q = query.strip().lower()
        if q:
            pattern = f"%{q}%"
            stmt = stmt.where(
                or_(
                    func.lower(CompetitorRegistry.brand).like(pattern),
                    func.lower(CompetitorRegistry.parent_entity).like(pattern),
                    func.lower(cast(CompetitorRegistry.aliases, String)).like(pattern),
                )
            )
        return list(self._db.execute(stmt.limit(COMPETITOR_SEARCH_LIMIT)).scalars())

    # ---- brand products -----------------------------------------------------------

    def get_product(self, product_id: UUID) -> BrandProduct | None:
        return self._db.get(BrandProduct, product_id)

    def product_names(self, product_ids: list[UUID]) -> dict[UUID, str]:
        if not product_ids:
            return {}
        stmt = select(BrandProduct.id, BrandProduct.name).where(BrandProduct.id.in_(product_ids))
        return {product_id: name for product_id, name in self._db.execute(stmt)}

    # ---- funnel (D06) -------------------------------------------------------------

    def funnels(self, campaign_ids: list[UUID]) -> dict[UUID, Funnel]:
        """Matched creators, invitations sent, collaborations signed and their value."""
        if not campaign_ids:
            return {}
        scored = {
            campaign_id: int(count)
            for campaign_id, count in self._db.execute(
                select(MatchScore.campaign_id, func.count())
                .where(MatchScore.campaign_id.in_(campaign_ids))
                .group_by(MatchScore.campaign_id)
            )
        }
        matched = {
            campaign_id: int(count)
            for campaign_id, count in self._db.execute(
                select(MatchScore.campaign_id, func.count(func.distinct(MatchScore.creator_id)))
                .where(
                    MatchScore.campaign_id.in_(campaign_ids),
                    MatchScore.eligibility_status == EligibilityStatus.PASS,
                )
                .group_by(MatchScore.campaign_id)
            )
        }
        invited = {
            campaign_id: int(count)
            for campaign_id, count in self._db.execute(
                select(Proposal.campaign_id, func.count())
                .where(
                    Proposal.campaign_id.in_(campaign_ids),
                    Proposal.initiated_by == InitiatedBy.BRAND,
                    Proposal.status != ProposalStatus.DRAFT,
                )
                .group_by(Proposal.campaign_id)
            )
        }
        signed = {
            campaign_id: (int(count), Decimal(total or 0))
            for campaign_id, count, total in self._db.execute(
                select(
                    Collaboration.campaign_id,
                    func.count(),
                    func.sum(Collaboration.agreed_amount),
                )
                .where(Collaboration.campaign_id.in_(campaign_ids))
                .group_by(Collaboration.campaign_id)
            )
        }
        return {
            campaign_id: Funnel(
                scored=scored.get(campaign_id, 0) > 0,
                matched=matched.get(campaign_id, 0),
                invited=invited.get(campaign_id, 0),
                signed=signed.get(campaign_id, (0, Decimal(0)))[0],
                committed_spend_inr=signed.get(campaign_id, (0, Decimal(0)))[1],
            )
            for campaign_id in campaign_ids
        }
