"""Repository for brand_profiles, brand_products, brand documents and brand social accounts.

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.rag.samples import PROVENANCE as SAMPLE_PROVENANCE
from app.models.brand_product import BrandProduct
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.document import Document
from app.models.document_chunk import DocumentChunk
from app.models.enums import BrandProductStatus, InitiatedBy, Platform
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot
from app.repositories.social_repo import DISCONNECTED

# documents.owner_type for a brand's files.
BRAND_OWNER = "BRAND"


class BrandRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    # ---- brand_profiles -----------------------------------------------------

    def get(self, brand_id: UUID) -> BrandProfile | None:
        return self._db.get(BrandProfile, brand_id)

    def get_many(self, brand_ids: list[UUID]) -> dict[UUID, BrandProfile]:
        """The brands with these ids in one query (absent ids are left out)."""
        ids = list(dict.fromkeys(brand_ids))
        if not ids:
            return {}
        return {b.id: b for b in self._db.scalars(
            select(BrandProfile).where(BrandProfile.id.in_(ids)))}

    def get_by_user(self, user_id: UUID) -> BrandProfile | None:
        stmt = select(BrandProfile).where(BrandProfile.user_id == user_id)
        return self._db.execute(stmt).scalar_one_or_none()

    def add(self, profile: BrandProfile) -> BrandProfile:
        self._db.add(profile)
        self._db.flush()
        return profile

    def name_taken(self, brand_name: str, *, except_id: UUID) -> bool:
        """uq_brand_name_ci: one brand per name, ignoring case."""
        stmt = select(BrandProfile.id).where(
            func.lower(BrandProfile.brand_name) == brand_name.strip().lower(),
            BrandProfile.id != except_id,
        )
        return self._db.execute(stmt.limit(1)).first() is not None

    # ---- brand_products -----------------------------------------------------

    def list_products(self, brand_id: UUID) -> list[BrandProduct]:
        stmt = (
            select(BrandProduct)
            .where(BrandProduct.brand_id == brand_id)
            .order_by(BrandProduct.created_at, BrandProduct.name)
        )
        return list(self._db.execute(stmt).scalars())

    def count_active_products(self, brand_id: UUID) -> int:
        stmt = select(func.count()).where(
            BrandProduct.brand_id == brand_id, BrandProduct.status == BrandProductStatus.ACTIVE
        )
        return int(self._db.execute(stmt).scalar_one())

    def add_product(self, product: BrandProduct) -> BrandProduct:
        self._db.add(product)
        self._db.flush()
        return product

    # ---- documents (owner_type = BRAND) -----------------------------------------

    def list_documents(self, brand_id: UUID) -> list[Document]:
        """The brand's own documents. AI sample guidelines (app/ai/rag/samples.py) are left
        out: the brand didn't upload them, so they never show in its list or count towards
        its setup."""
        is_sample = (
            select(DocumentChunk.id)
            .where(DocumentChunk.document_id == Document.id,
                   DocumentChunk.chunk_metadata["provenance"].as_string() == SAMPLE_PROVENANCE)
            .exists()
        )
        stmt = (
            select(Document)
            .where(Document.owner_type == BRAND_OWNER, Document.owner_id == brand_id, ~is_sample)
            .order_by(Document.created_at)
        )
        return list(self._db.execute(stmt).scalars())

    def find_document_by_checksum(self, brand_id: UUID, checksum: str) -> Document | None:
        stmt = select(Document).where(
            Document.owner_type == BRAND_OWNER,
            Document.owner_id == brand_id,
            Document.checksum == checksum,
        )
        return self._db.execute(stmt.limit(1)).scalar_one_or_none()

    def add_document(self, document: Document) -> Document:
        self._db.add(document)
        self._db.flush()
        return document

    def chunk_counts(self, document_ids: list[UUID]) -> dict[UUID, int]:
        if not document_ids:
            return {}
        stmt = (
            select(DocumentChunk.document_id, func.count())
            .where(DocumentChunk.document_id.in_(document_ids))
            .group_by(DocumentChunk.document_id)
        )
        return {document_id: int(count) for document_id, count in self._db.execute(stmt)}

    # ---- social_accounts (profile_kind = BRAND) ---------------------------------

    def list_accounts(self, brand_id: UUID) -> list[SocialAccount]:
        stmt = (
            select(SocialAccount)
            .where(
                SocialAccount.profile_kind == InitiatedBy.BRAND,
                SocialAccount.profile_id == brand_id,
                SocialAccount.sync_status != DISCONNECTED,
                SocialAccount.platform != Platform.MANUAL,
            )
            .order_by(SocialAccount.created_at)
        )
        return list(self._db.execute(stmt).scalars())

    def latest_snapshots(self, account_ids: list[UUID]) -> dict[UUID, SocialMetricSnapshot]:
        """The newest follower snapshot per account."""
        if not account_ids:
            return {}
        stmt = (
            select(SocialMetricSnapshot)
            .where(SocialMetricSnapshot.social_account_id.in_(account_ids))
            .order_by(SocialMetricSnapshot.captured_at.desc())
        )
        latest: dict[UUID, SocialMetricSnapshot] = {}
        for snapshot in self._db.execute(stmt).scalars():
            latest.setdefault(snapshot.social_account_id, snapshot)
        return latest

    # ---- campaigns ----------------------------------------------------------

    def list_campaigns(self, brand_id: UUID) -> list[Campaign]:
        """The brand's campaigns, most recently changed first."""
        stmt = (
            select(Campaign)
            .where(Campaign.brand_profile_id == brand_id)
            .order_by(Campaign.updated_at.desc())
        )
        return list(self._db.execute(stmt).scalars())

    def count_campaigns(self, brand_id: UUID) -> int:
        stmt = select(func.count()).where(Campaign.brand_profile_id == brand_id)
        return int(self._db.execute(stmt).scalar_one())
