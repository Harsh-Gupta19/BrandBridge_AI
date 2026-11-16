"""Repository for creator_representations, brand_product_representations and
campaign_representations (and, later, creator_content_clusters).

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session

from app.models.brand_product import BrandProduct
from app.models.brand_product_representation import BrandProductRepresentation
from app.models.campaign import Campaign
from app.models.campaign_representation import QUERY_ROLE, CampaignRepresentation
from app.models.creator_content_cluster import CreatorContentCluster
from app.models.creator_profile import CreatorProfile
from app.models.creator_representation import CreatorRepresentation
from app.models.enums import BrandProductStatus, CampaignStatus


class RepresentationRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def get_current(self, creator_id: UUID) -> CreatorRepresentation | None:
        stmt = select(CreatorRepresentation).where(
            CreatorRepresentation.creator_id == creator_id,
            CreatorRepresentation.is_current.is_(True),
        )
        return self._db.execute(stmt).scalar_one_or_none()

    def current_versions(self, creator_ids: Sequence[UUID]) -> dict[UUID, str]:
        """representation_version of each creator's current row, for the ones that have one."""
        if not creator_ids:
            return {}
        stmt = select(
            CreatorRepresentation.creator_id, CreatorRepresentation.representation_version
        ).where(
            CreatorRepresentation.creator_id.in_(creator_ids),
            CreatorRepresentation.is_current.is_(True),
        )
        return {creator_id: version for creator_id, version in self._db.execute(stmt)}

    def add(self, row: CreatorRepresentation) -> CreatorRepresentation:
        self._db.add(row)
        self._db.flush()
        return row

    def make_current(self, row: CreatorRepresentation) -> None:
        """Swap: every other row of the creator becomes history, ``row`` the current one.

        Old rows are never deleted; match_scores.representation_version points at them.
        """
        self._db.execute(
            update(CreatorRepresentation)
            .where(
                CreatorRepresentation.creator_id == row.creator_id,
                CreatorRepresentation.id != row.id,
                CreatorRepresentation.is_current.is_(True),
            )
            .values(is_current=False)
        )
        self._db.flush()
        row.is_current = True
        self._db.flush()

    def list_current_with_profiles(self) -> list[tuple[UUID, str, list[str], Any]]:
        """(creator_id, display_name, declared categories, vector) for every current row:
        the rows the category index is built from. The vector comes back as pgvector gives
        it (a list / array on Postgres, text on SQLite)."""
        stmt = (
            select(
                CreatorRepresentation.creator_id,
                CreatorProfile.display_name,
                CreatorProfile.categories,
                CreatorRepresentation.overall_embedding,
            )
            .join(CreatorProfile, CreatorProfile.id == CreatorRepresentation.creator_id)
            .where(CreatorRepresentation.is_current.is_(True))
            .order_by(CreatorProfile.display_name)
        )
        return [
            (creator_id, name, list(categories or []), vector)
            for creator_id, name, categories, vector in self._db.execute(stmt)
        ]

    def current_fingerprint(self) -> str:
        """Changes whenever the set of current rows changes: used to refresh cached indexes."""
        stmt = select(func.count(), func.max(CreatorRepresentation.created_at)).where(
            CreatorRepresentation.is_current.is_(True)
        )
        count, latest = self._db.execute(stmt).one()
        return f"{count}:{latest}"

    def count_current(self) -> int:
        stmt = select(func.count()).where(CreatorRepresentation.is_current.is_(True))
        return int(self._db.execute(stmt).scalar_one())

    # ---- brand_product_representations ---------------------------------------------

    def current_product(self, product_id: UUID) -> BrandProductRepresentation | None:
        stmt = select(BrandProductRepresentation).where(
            BrandProductRepresentation.product_id == product_id,
            BrandProductRepresentation.is_current.is_(True),
        )
        return self._db.execute(stmt).scalar_one_or_none()

    def make_current_product(self, row: BrandProductRepresentation) -> None:
        """Swap, as for creators: old rows stay (campaign rows and scores point at them)."""
        self._db.execute(
            update(BrandProductRepresentation)
            .where(
                BrandProductRepresentation.product_id == row.product_id,
                BrandProductRepresentation.id != row.id,
                BrandProductRepresentation.is_current.is_(True),
            )
            .values(is_current=False)
        )
        self._db.flush()
        row.is_current = True
        self._db.flush()

    def list_products(self, product_ids: Sequence[UUID] | None = None) -> list[BrandProduct]:
        """Active products (or the given ones), oldest first, for the backfill."""
        stmt = select(BrandProduct).order_by(BrandProduct.created_at, BrandProduct.id)
        if product_ids is not None:
            stmt = stmt.where(BrandProduct.id.in_(list(product_ids)))
        else:
            stmt = stmt.where(BrandProduct.status == BrandProductStatus.ACTIVE)
        return list(self._db.execute(stmt).scalars())

    # ---- campaign_representations --------------------------------------------------

    def current_campaign(self, campaign_id: UUID) -> CampaignRepresentation | None:
        stmt = select(CampaignRepresentation).where(
            CampaignRepresentation.campaign_id == campaign_id,
            CampaignRepresentation.embedding_role == QUERY_ROLE,
            CampaignRepresentation.is_current.is_(True),
        )
        return self._db.execute(stmt).scalar_one_or_none()

    def make_current_campaign(self, row: CampaignRepresentation) -> None:
        self._db.execute(
            update(CampaignRepresentation)
            .where(
                CampaignRepresentation.campaign_id == row.campaign_id,
                CampaignRepresentation.embedding_role == row.embedding_role,
                CampaignRepresentation.id != row.id,
                CampaignRepresentation.is_current.is_(True),
            )
            .values(is_current=False)
        )
        self._db.flush()
        row.is_current = True
        self._db.flush()

    def list_campaigns(
        self,
        campaign_ids: Sequence[UUID] | None = None,
        *,
        status: CampaignStatus | None = CampaignStatus.PUBLISHED,
    ) -> list[Campaign]:
        """Campaigns to (re)build, oldest first: the given ids, else every one in ``status``."""
        stmt = select(Campaign).order_by(Campaign.created_at, Campaign.id)
        if campaign_ids is not None:
            stmt = stmt.where(Campaign.id.in_(list(campaign_ids)))
        elif status is not None:
            stmt = stmt.where(Campaign.status == status)
        return list(self._db.execute(stmt).scalars())

    def count_current_campaigns(self) -> int:
        stmt = select(func.count()).where(
            CampaignRepresentation.is_current.is_(True),
            CampaignRepresentation.embedding_role == QUERY_ROLE,
        )
        return int(self._db.execute(stmt).scalar_one())

    # ---- content clusters (step 17) ------------------------------------------------------

    def replace_clusters(
        self, representation_id: UUID, rows: Sequence[CreatorContentCluster]
    ) -> None:
        self._db.execute(
            delete(CreatorContentCluster).where(
                CreatorContentCluster.representation_id == representation_id
            )
        )
        for row in rows:
            self._db.add(row)
        self._db.flush()

    def list_clusters(self, creator_id: UUID) -> list[CreatorContentCluster]:
        """The clusters under the creator's current representation, largest share first."""
        current = self.get_current(creator_id)
        if current is None:
            return []
        stmt = (
            select(CreatorContentCluster)
            .where(CreatorContentCluster.representation_id == current.id)
            .order_by(CreatorContentCluster.share.desc(), CreatorContentCluster.label)
        )
        return list(self._db.execute(stmt).scalars())

    # ---- discovery stage 2: nearest creators to a campaign query vector ---------------

    def nearest_creators(
        self,
        query_vector,
        *,
        limit: int,
        exclude_ids: Iterable[UUID] = (),
        ef_search: int = 200,
    ) -> list[tuple[UUID, float, str]]:
        """(creator_id, cosine similarity, representation_version) for the ``limit`` current,
        discoverable creator vectors nearest to ``query_vector`` (HNSW, cosine), the excluded
        creators left out. ``hnsw.ef_search`` is set for this transaction only, so the index
        looks at enough candidates to make the top ``limit`` exact in practice."""
        excluded = list(exclude_ids)
        self._db.execute(
            text("SELECT set_config('hnsw.ef_search', :value, true)"),
            {"value": str(int(ef_search))},
        )
        distance = CreatorRepresentation.overall_embedding.cosine_distance(query_vector)
        stmt = (
            select(
                CreatorRepresentation.creator_id,
                distance.label("distance"),
                CreatorRepresentation.representation_version,
            )
            .join(CreatorProfile, CreatorProfile.id == CreatorRepresentation.creator_id)
            .where(
                CreatorRepresentation.is_current.is_(True),
                CreatorProfile.is_discoverable.is_(True),
            )
            .order_by(distance)
        )
        if excluded:
            stmt = stmt.where(CreatorRepresentation.creator_id.not_in(excluded))
        stmt = stmt.limit(limit)
        return [
            (creator_id, 1.0 - float(dist), version)
            for creator_id, dist, version in self._db.execute(stmt)
        ]

    def current_vectors(self, creator_ids: Sequence[UUID]) -> dict[UUID, list[float]]:
        """creator_id -> current overall vector (as a list), for the re-rank similarity."""
        if not creator_ids:
            return {}
        stmt = select(
            CreatorRepresentation.creator_id, CreatorRepresentation.overall_embedding
        ).where(
            CreatorRepresentation.creator_id.in_(list(creator_ids)),
            CreatorRepresentation.is_current.is_(True),
        )
        out: dict[UUID, list[float]] = {}
        for creator_id, vector in self._db.execute(stmt):
            if isinstance(vector, str):  # SQLite in the unit tests stores the text form
                import json

                vector = json.loads(vector)
            out[creator_id] = [float(x) for x in vector]
        return out

    def current_campaign_vectors(
        self, *, status: CampaignStatus | None = CampaignStatus.PUBLISHED
    ) -> list[tuple[UUID, list[float], str, str]]:
        """(campaign_id, query vector, representation_version, text_source) for every current
        campaign row (of campaigns in ``status``): Direction B's search space, small enough for
        an in-memory dot product at hundreds of campaigns."""
        stmt = (
            select(
                CampaignRepresentation.campaign_id,
                CampaignRepresentation.embedding,
                CampaignRepresentation.representation_version,
                CampaignRepresentation.text_source,
            )
            .join(Campaign, Campaign.id == CampaignRepresentation.campaign_id)
            .where(
                CampaignRepresentation.is_current.is_(True),
                CampaignRepresentation.embedding_role == QUERY_ROLE,
            )
            .order_by(Campaign.published_at.desc().nulls_last(), Campaign.id)
        )
        if status is not None:
            stmt = stmt.where(Campaign.status == status)
        out = []
        for campaign_id, vector, version, source in self._db.execute(stmt):
            if isinstance(vector, str):
                import json

                vector = json.loads(vector)
            out.append((campaign_id, [float(x) for x in vector], version, str(source)))
        return out
