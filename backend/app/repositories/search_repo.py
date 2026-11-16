"""Repository for global search: name matches with ILIKE, meaning matches with pgvector.

Every query here applies the visibility rules in SQL: creators must be discoverable and
published, campaigns PUBLISHED, brands discoverable, products ACTIVE and of a discoverable
brand. The vector queries use the same HNSW indexes as discovery, with ``hnsw.ef_search`` set
for the transaction.

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.models.brand_product import BrandProduct
from app.models.brand_product_representation import BrandProductRepresentation
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_representation import QUERY_ROLE, CampaignRepresentation
from app.models.creator_profile import CreatorProfile
from app.models.creator_representation import CreatorRepresentation
from app.models.enums import CampaignStatus
from app.models.search_representation import BrandRepresentation
from app.models.social_account import SocialAccount

PUBLISHED = "PUBLISHED"
ACTIVE = "ACTIVE"


def _like(term: str) -> str:
    escaped = term.replace("%", r"\%").replace("_", r"\_")
    return f"%{escaped}%"


class SearchRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    # ---- visibility-filtered loaders ---------------------------------------------------

    def creators(self, ids: Sequence[UUID]) -> dict[UUID, CreatorProfile]:
        if not ids:
            return {}
        stmt = select(CreatorProfile).where(
            CreatorProfile.id.in_(list(ids)),
            CreatorProfile.is_discoverable.is_(True),
            CreatorProfile.status == PUBLISHED,
        )
        return {row.id: row for row in self._db.execute(stmt).scalars()}

    def campaigns(self, ids: Sequence[UUID]) -> dict[UUID, Campaign]:
        if not ids:
            return {}
        stmt = select(Campaign).where(
            Campaign.id.in_(list(ids)), Campaign.status == CampaignStatus.PUBLISHED
        )
        return {row.id: row for row in self._db.execute(stmt).scalars()}

    def brands(self, ids: Sequence[UUID]) -> dict[UUID, BrandProfile]:
        if not ids:
            return {}
        stmt = select(BrandProfile).where(
            BrandProfile.id.in_(list(ids)), BrandProfile.is_discoverable.is_(True)
        )
        return {row.id: row for row in self._db.execute(stmt).scalars()}

    def products(self, ids: Sequence[UUID]) -> dict[UUID, BrandProduct]:
        if not ids:
            return {}
        stmt = (
            select(BrandProduct)
            .join(BrandProfile, BrandProfile.id == BrandProduct.brand_id)
            .where(
                BrandProduct.id.in_(list(ids)),
                BrandProduct.status == ACTIVE,
                BrandProfile.is_discoverable.is_(True),
            )
        )
        return {row.id: row for row in self._db.execute(stmt).scalars()}

    def published_campaign_per_brand(self, brand_ids: Sequence[UUID]) -> dict[UUID, UUID]:
        """brand_id -> one published campaign id (the newest), to open a brand view through."""
        if not brand_ids:
            return {}
        stmt = (
            select(Campaign.brand_profile_id, Campaign.id)
            .where(
                Campaign.brand_profile_id.in_(list(brand_ids)),
                Campaign.status == CampaignStatus.PUBLISHED,
            )
            .order_by(Campaign.published_at.desc().nulls_last())
        )
        out: dict[UUID, UUID] = {}
        for brand_id, campaign_id in self._db.execute(stmt):
            out.setdefault(brand_id, campaign_id)
        return out

    # ---- name matches ----------------------------------------------------------------

    def creators_by_name(self, term: str, limit: int) -> list[UUID]:
        like = _like(term)
        by_handle = select(SocialAccount.profile_id).where(SocialAccount.handle.ilike(like))
        stmt = (
            select(CreatorProfile.id)
            .where(
                CreatorProfile.is_discoverable.is_(True),
                CreatorProfile.status == PUBLISHED,
                or_(
                    CreatorProfile.display_name.ilike(like),
                    CreatorProfile.headline.ilike(like),
                    CreatorProfile.id.in_(by_handle),
                ),
            )
            .order_by(CreatorProfile.display_name)
            .limit(limit)
        )
        return [row[0] for row in self._db.execute(stmt)]

    def campaigns_by_name(self, term: str, limit: int) -> list[UUID]:
        stmt = (
            select(Campaign.id)
            .where(Campaign.status == CampaignStatus.PUBLISHED, Campaign.title.ilike(_like(term)))
            .order_by(Campaign.published_at.desc().nulls_last())
            .limit(limit)
        )
        return [row[0] for row in self._db.execute(stmt)]

    def brands_by_name(self, term: str, limit: int) -> list[UUID]:
        like = _like(term)
        stmt = (
            select(BrandProfile.id)
            .where(
                BrandProfile.is_discoverable.is_(True),
                or_(BrandProfile.brand_name.ilike(like), BrandProfile.industry.ilike(like)),
            )
            .order_by(BrandProfile.brand_name)
            .limit(limit)
        )
        return [row[0] for row in self._db.execute(stmt)]

    def products_by_name(self, term: str, limit: int) -> list[UUID]:
        like = _like(term)
        stmt = (
            select(BrandProduct.id)
            .join(BrandProfile, BrandProfile.id == BrandProduct.brand_id)
            .where(
                BrandProduct.status == ACTIVE,
                BrandProfile.is_discoverable.is_(True),
                or_(BrandProduct.name.ilike(like), BrandProduct.category.ilike(like)),
            )
            .order_by(BrandProduct.name)
            .limit(limit)
        )
        return [row[0] for row in self._db.execute(stmt)]

    # ---- meaning matches (pgvector) ---------------------------------------------------

    def nearest(
        self, kind: str, vector: list[float], *, limit: int, ef_search: int = 100
    ) -> list[tuple[UUID, float]]:
        """(owner id, cosine similarity) for the ``limit`` nearest current vectors of ``kind``
        (creators, campaigns, brands, products), visibility applied."""
        self._db.execute(
            text("SELECT set_config('hnsw.ef_search', :value, true)"),
            {"value": str(int(ef_search))},
        )
        if kind == "creators":
            distance = CreatorRepresentation.overall_embedding.cosine_distance(vector)
            stmt = (
                select(CreatorRepresentation.creator_id, distance.label("d"))
                .join(CreatorProfile, CreatorProfile.id == CreatorRepresentation.creator_id)
                .where(
                    CreatorRepresentation.is_current.is_(True),
                    CreatorProfile.is_discoverable.is_(True),
                    CreatorProfile.status == PUBLISHED,
                )
            )
        elif kind == "campaigns":
            distance = CampaignRepresentation.embedding.cosine_distance(vector)
            stmt = (
                select(CampaignRepresentation.campaign_id, distance.label("d"))
                .join(Campaign, Campaign.id == CampaignRepresentation.campaign_id)
                .where(
                    CampaignRepresentation.is_current.is_(True),
                    CampaignRepresentation.embedding_role == QUERY_ROLE,
                    Campaign.status == CampaignStatus.PUBLISHED,
                )
            )
        elif kind == "brands":
            distance = BrandRepresentation.embedding.cosine_distance(vector)
            stmt = (
                select(BrandRepresentation.brand_id, distance.label("d"))
                .join(BrandProfile, BrandProfile.id == BrandRepresentation.brand_id)
                .where(
                    BrandRepresentation.is_current.is_(True),
                    BrandProfile.is_discoverable.is_(True),
                )
            )
        elif kind == "products":
            distance = BrandProductRepresentation.embedding.cosine_distance(vector)
            stmt = (
                select(BrandProductRepresentation.product_id, distance.label("d"))
                .join(BrandProduct, BrandProduct.id == BrandProductRepresentation.product_id)
                .join(BrandProfile, BrandProfile.id == BrandProduct.brand_id)
                .where(
                    BrandProductRepresentation.is_current.is_(True),
                    BrandProduct.status == ACTIVE,
                    BrandProfile.is_discoverable.is_(True),
                )
            )
        else:
            return []
        stmt = stmt.order_by(distance).limit(limit)
        return [(owner_id, 1.0 - float(d)) for owner_id, d in self._db.execute(stmt)]
