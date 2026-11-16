"""B16 brand page for a creator: profile without contact details, active products, published
campaigns with my stored match or the rule that left me out, a track record from real deals,
Wall numbers and the documents I could ask about.

    pytest tests/unit/test_brand_view.py
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.database.base import Base
from app.models.brand_product import BrandProduct
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_requirement import CampaignRequirement
from app.models.collaboration import Collaboration
from app.models.collaboration_outcome import CollaborationOutcome
from app.models.creator_profile import CreatorProfile
from app.models.document import Document
from app.models.eligibility_exclusion import EligibilityExclusion
from app.models.enums import (
    BrandProductStatus,
    CampaignStatus,
    CollaborationStatus,
    EligibilityStatus,
    InitiatedBy,
    ProposalStatus,
)
from app.models.match_score import MatchScore
from app.models.proposal import Proposal
from app.models.user import User
from app.models.wall_follow import WallFollow
from app.models.wall_post import WallPost
from app.services.brand_view import BrandViewError, BrandViewService

TABLES = {
    "users", "creator_profiles", "brand_profiles", "brand_products", "campaigns",
    "campaign_requirements", "match_scores", "eligibility_exclusions", "collaborations",
    "collaboration_outcomes", "proposals", "social_accounts", "social_metric_snapshots",
    "documents", "document_chunks", "wall_posts", "wall_follows",
}  # fmt: skip


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def add_now(connection, _record) -> None:
        connection.create_function(
            "now", 0, lambda: datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
        )
        # The wall tables check char_length(body); SQLite calls it length.
        connection.create_function("char_length", 1, lambda s: len(s or ""))

    Base.metadata.create_all(
        engine, tables=[t for n, t in Base.metadata.tables.items() if n in TABLES]
    )
    with sessionmaker(bind=engine)() as session:
        yield session
    engine.dispose()


def _score(campaign: Campaign, creator: CreatorProfile, status: EligibilityStatus, value: str):
    return MatchScore(
        campaign_id=campaign.id, creator_id=creator.id, direction="CREATOR_TO_BRAND",
        eligibility_status=status, reciprocal_score=Decimal(value), feature_version="f3",
        model_version="v0", scoring_profile="default",
    )  # fmt: skip


def _world(db: Session):
    brand_user = User(email="b@x.in", hashed_password="x", is_active=True, status="ACTIVE")
    creator_user = User(email="c@x.in", hashed_password="x", is_active=True, status="ACTIVE")
    other_user = User(email="o@x.in", hashed_password="x", is_active=True, status="ACTIVE")
    db.add_all([brand_user, creator_user, other_user])
    db.flush()
    brand = BrandProfile(
        user_id=brand_user.id, brand_name="Sattva Foods", country_code="IN", city="Mumbai",
        contact_email="secret@sattva.in", gstin="27ABCDE1234F1Z5",
        website_url="https://sattvafoods.in", website_verified_at=datetime(2025, 3, 1, tzinfo=UTC),
        published_at=datetime(2025, 3, 1, tzinfo=UTC), is_discoverable=True,
    )  # fmt: skip
    creator = CreatorProfile(user_id=creator_user.id, display_name="Priya", country_code="IN")
    other = CreatorProfile(user_id=other_user.id, display_name="Ravi", country_code="IN")
    db.add_all([brand, creator, other])
    db.flush()
    box = BrandProduct(brand_id=brand.id, name="Dry-fruit gifting box", price_inr=Decimal("1299"),
                       status=BrandProductStatus.ACTIVE)  # fmt: skip
    old = BrandProduct(brand_id=brand.id, name="Old tin", status=BrandProductStatus.RETIRED)
    db.add_all([box, old])
    db.flush()
    festive = Campaign(brand_profile_id=brand.id, product_id=box.id, title="Festive gifting boxes",
                       status=CampaignStatus.PUBLISHED, currency="INR",
                       starts_on=date(2026, 10, 12), ends_on=date(2026, 10, 26))  # fmt: skip
    laddoo = Campaign(brand_profile_id=brand.id, title="Laddoo of the month",
                      status=CampaignStatus.PUBLISHED, currency="INR")  # fmt: skip
    draft = Campaign(brand_profile_id=brand.id, title="Draft", status=CampaignStatus.DRAFT,
                     currency="INR")  # fmt: skip
    db.add_all([festive, laddoo, draft])
    db.flush()
    db.add(CampaignRequirement(campaign_id=festive.id, content_types=["INSTAGRAM_REEL"],
                               max_rate_inr=Decimal("18000")))  # fmt: skip
    db.add(_score(festive, creator, EligibilityStatus.PASS, "0.81"))
    db.add(EligibilityExclusion(campaign_id=laddoo.id, creator_id=creator.id,
                                rule_code="BUDGET", rule_version="r1"))  # fmt: skip
    # Two completed deals with another creator: paid 10 and 18 days after the work ended.
    for days, rating in ((10, 4), (18, 5)):
        proposal = Proposal(campaign_id=festive.id, creator_profile_id=other.id,
                            status=ProposalStatus.ACCEPTED, initiated_by=InitiatedBy.CREATOR,
                            responded_at=datetime.now(UTC) + timedelta(hours=8))  # fmt: skip
        db.add(proposal)
        db.flush()
        db.add(Collaboration(accepted_proposal_id=proposal.id, campaign_id=festive.id,
                             creator_id=other.id, brand_id=brand.id,
                             status=CollaborationStatus.COMPLETED, ends_on=date(2026, 9, 1),
                             paid_at=datetime(2026, 9, 1, tzinfo=UTC) + timedelta(days=days)))  # fmt: skip
        db.add(CollaborationOutcome(proposal_id=proposal.id, creator_rating=rating))
    db.add(WallPost(author_user_id=brand_user.id, author_role=InitiatedBy.BRAND,
                    author_profile_id=brand.id, post_kind="OPEN_CALL", body="Diwali call"))  # fmt: skip
    db.add(WallFollow(follower_user_id=creator_user.id, followed_profile_id=brand.id,
                      followed_kind=InitiatedBy.BRAND))  # fmt: skip
    db.add(Document(owner_type="BRAND", owner_id=brand.id, document_type="GUIDELINES",
                    filename="sattva_creator_guidelines.pdf", storage_uri="file:///x.pdf",
                    page_count=12, ingest_status="READY", uploaded_by=brand_user.id))  # fmt: skip
    db.commit()
    return creator_user, festive, laddoo, draft


def test_brand_page_for_a_matched_creator(db):
    user, festive, laddoo, _draft = _world(db)
    view = BrandViewService(db).for_creator(user, festive.id)

    assert view.brand_name == "Sattva Foods" and view.website_verified and view.since_year == 2025
    dumped = view.model_dump_json()
    assert "secret@sattva.in" not in dumped and "27ABCDE" not in dumped
    assert [p.name for p in view.products] == ["Dry-fruit gifting box"]

    rows = {c.title: c for c in view.campaigns}
    assert set(rows) == {"Festive gifting boxes", "Laddoo of the month"}
    assert rows["Festive gifting boxes"].reciprocal == pytest.approx(0.81)
    assert rows["Festive gifting boxes"].product_name == "Dry-fruit gifting box"
    assert rows["Festive gifting boxes"].max_rate_inr == 18000.0
    assert rows["Laddoo of the month"].excluded_rule == "BUDGET"
    assert rows["Laddoo of the month"].eligibility_status is None

    record = view.track_record
    assert record.completed == 2 and record.paid == 2
    assert record.pays_within_days == 14.0 and record.rating == 4.5 and record.rated_by == 2

    assert view.wall.followers == 1 and view.wall.following and len(view.wall.recent) == 1
    assert [d.filename for d in view.documents] == ["sattva_creator_guidelines.pdf"]
    assert view.ask_campaign_id == festive.id


def test_unscored_campaign_still_points_ask_at_a_matched_one(db):
    user, festive, laddoo, _draft = _world(db)
    assert BrandViewService(db).for_creator(user, laddoo.id).ask_campaign_id == festive.id


def test_hidden_brand_is_not_shown(db):
    user, festive, laddoo, draft = _world(db)
    brand = db.get(BrandProfile, draft.brand_profile_id)
    brand.is_discoverable = False
    for campaign in (festive, laddoo):
        campaign.status = CampaignStatus.CLOSED
    db.query(MatchScore).delete()
    db.commit()
    with pytest.raises(BrandViewError):
        BrandViewService(db).for_creator(user, draft.id)
