"""Reads the marks app/ai/routing.py routes on. Read-only; no commit.

Seeded (team-written) records come from the seed import, which gives them version-5 (name-based)
UUIDs; every row the app creates gets a version-4 UUID (the models' ``default=uuid4``). So:

- seeded brand: its id and its owner's user id are version 5, and it has no document uploaded
  through the app (uploads are document_type GUIDELINE / OTHER; the seed loads PRODUCT_SHEET;
  the AI sample guidelines are GUIDELINE documents too, but BrandBridge wrote them, so they do
  not count as an upload: ``not_uploaded()``);
- seeded campaign: its id is version 5 and its brand is a seeded brand;
- synthetic creator: version-5 id, ``data_provenance`` = SYNTHETIC and no uploaded document (the
  1,501 PUBLIC_OBSERVABLE creators are real people; sign-ups are version 4);
- gold: the test split (creator, brand, or the campaign's brand) or a pair in a human label set.

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.ai.rag.samples import FILENAME_PREFIX as AI_SAMPLE_PREFIX
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.creator_profile import CreatorProfile
from app.models.document import Document
from app.models.enums import DataProvenance
from app.models.pair_label import PairLabel

GOLD_SPLIT = "test"
HUMAN_LABELS = "%human%"  # pairs-v1-human, pairs-v2-human-adj
SEED_DOCUMENT_TYPES = ("PRODUCT_SHEET",)  # loaded by the seed; anything else was uploaded


def not_uploaded():
    """SQL condition: the document was not uploaded through the app. True for the seed's product
    sheets and for the AI sample guidelines (filename ``ai-sample-guideline-<brand id>.md``, loaded
    by scripts.guidelines_ai.load); a brand with only those is still a seeded brand."""
    return and_(Document.document_type.not_in(SEED_DOCUMENT_TYPES),
                ~Document.filename.like(f"{AI_SAMPLE_PREFIX}%"))


def seeded_id(value: UUID | None) -> bool:
    """A version-5 UUID: written by the seed import, never by the app."""
    return value is not None and value.version == 5


@dataclass(frozen=True)
class Mark:
    synthetic: bool
    gold: bool


@dataclass
class Marks:
    creators: dict[UUID, Mark] = field(default_factory=dict)
    brands: dict[UUID, Mark] = field(default_factory=dict)
    campaigns: dict[UUID, Mark] = field(default_factory=dict)


class AIRoutingRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def marks(self, subjects) -> Marks:
        out = Marks()
        creators, brands, campaigns = (list(subjects.creator_ids), list(subjects.brand_ids),
                                       list(subjects.campaign_ids))
        labelled_creators: set[UUID] = set()
        labelled_campaigns: set[UUID] = set()
        if creators or campaigns:
            either = [c for c in (PairLabel.creator_id.in_(creators) if creators else None,
                                  PairLabel.campaign_id.in_(campaigns) if campaigns else None)
                      if c is not None]
            rows = self._db.execute(
                select(PairLabel.creator_id, PairLabel.campaign_id)
                .where(PairLabel.label_source.like(HUMAN_LABELS), or_(*either))
            ).all()
            labelled_creators = {r.creator_id for r in rows}
            labelled_campaigns = {r.campaign_id for r in rows}
        if creators:
            uploaded = self._uploaded(creators)
            for cid, provenance, split in self._db.execute(
                    select(CreatorProfile.id, CreatorProfile.data_provenance,
                           CreatorProfile.ml_split).where(CreatorProfile.id.in_(creators))):
                out.creators[cid] = Mark(
                    synthetic=(seeded_id(cid) and provenance == DataProvenance.SYNTHETIC
                               and cid not in uploaded),
                    gold=split == GOLD_SPLIT or cid in labelled_creators)
        campaign_brands: dict[UUID, UUID] = {}
        if campaigns:
            campaign_brands = dict(self._db.execute(
                select(Campaign.id, Campaign.brand_profile_id).where(Campaign.id.in_(campaigns))
            ).all())
        brand_ids = list({*brands, *campaign_brands.values()})
        brand_marks = self._brand_marks(brand_ids) if brand_ids else {}
        out.brands = {b: m for b, m in brand_marks.items() if b in set(brands)}
        for cid, bid in campaign_brands.items():
            brand = brand_marks.get(bid, Mark(synthetic=False, gold=False))
            out.campaigns[cid] = Mark(synthetic=seeded_id(cid) and brand.synthetic,
                                      gold=brand.gold or cid in labelled_campaigns)
        return out

    def _uploaded(self, owner_ids: list[UUID]) -> set[UUID]:
        """Profiles (brand or creator) with a document that the seed did not load."""
        rows = self._db.execute(
            select(Document.brand_profile_id, Document.owner_id).where(
                or_(Document.brand_profile_id.in_(owner_ids), Document.owner_id.in_(owner_ids)),
                not_uploaded())).all()
        wanted = set(owner_ids)
        return {i for row in rows for i in row if i in wanted}

    def _brand_marks(self, brand_ids: list[UUID]) -> dict[UUID, Mark]:
        uploaded = self._uploaded(brand_ids)
        return {
            bid: Mark(synthetic=seeded_id(bid) and seeded_id(owner) and bid not in uploaded,
                      gold=split == GOLD_SPLIT)
            for bid, owner, split in self._db.execute(
                select(BrandProfile.id, BrandProfile.user_id, BrandProfile.ml_split)
                .where(BrandProfile.id.in_(brand_ids)))
        }
