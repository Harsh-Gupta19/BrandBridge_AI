"""C01 apply context: the brief's ask priced at the creator's card, and the checks before
sending (floor, dates, monthly slots, exclusivity)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.database.base import Base
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_requirement import CampaignRequirement
from app.models.creator_availability import CreatorAvailability
from app.models.creator_preference import CreatorPreference
from app.models.creator_profile import CreatorProfile
from app.models.enums import CampaignStatus, ContentType, Platform
from app.models.rate_card_item import RateCardItem
from app.models.user import User
from app.services.apply import ApplyError, ApplyService

TABLES = {
    "users", "creator_profiles", "brand_profiles", "campaigns", "campaign_requirements",
    "rate_card_items", "rate_card_bundles", "creator_preferences", "creator_availability", "collaborations",
    "proposals", "match_scores", "match_evidence",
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

    Base.metadata.create_all(
        engine, tables=[t for n, t in Base.metadata.tables.items() if n in TABLES]
    )
    with sessionmaker(bind=engine)() as session:
        yield session
    engine.dispose()


def _world(db: Session, *, floor: str, unavailable: bool):
    brand_user = User(email="b@x.in", hashed_password="x", is_active=True, status="ACTIVE")
    creator_user = User(email="c@x.in", hashed_password="x", is_active=True, status="ACTIVE")
    db.add_all([brand_user, creator_user])
    db.flush()
    brand = BrandProfile(user_id=brand_user.id, brand_name="Sattva Foods", country_code="IN")
    creator = CreatorProfile(
        user_id=creator_user.id, display_name="Priya", country_code="IN", categories=["food"]
    )
    db.add_all([brand, creator])
    db.flush()
    campaign = Campaign(
        brand_profile_id=brand.id, title="Festive gifting boxes", status=CampaignStatus.PUBLISHED,
        currency="INR", starts_on=date(2026, 10, 12), ends_on=date(2026, 10, 26),
        raw_brief="  One Reel and two Stories, 12-26 Oct. No miracle claims.  ",
    )  # fmt: skip
    db.add(campaign)
    db.flush()
    db.add(CampaignRequirement(campaign_id=campaign.id, content_types=["INSTAGRAM_REEL", "INSTAGRAM_STORY"],
                               max_rate_inr=Decimal("18000"), exclusivity_days=30))  # fmt: skip
    db.add_all([
        RateCardItem(creator_id=creator.id, platform=Platform.INSTAGRAM, content_type=ContentType.REEL, rate_amount=Decimal("12000")),
        RateCardItem(creator_id=creator.id, platform=Platform.INSTAGRAM, content_type=ContentType.STORY, rate_amount=Decimal("3000")),
    ])  # fmt: skip
    db.add(
        CreatorPreference(creator_id=creator.id, min_rate_inr=Decimal(floor), max_campaigns_month=3)
    )
    if unavailable:
        db.add(CreatorAvailability(creator_id=creator.id, start_date=date(2026, 10, 20),
                                   end_date=date(2026, 10, 30), status="UNAVAILABLE"))  # fmt: skip
    db.commit()
    return creator_user, campaign


def test_prices_the_ask_and_runs_the_checks(db):
    user, campaign = _world(db, floor="9000", unavailable=False)
    ctx = ApplyService(db).context(user, campaign.id)
    assert [(line.content_type, line.unit_rate) for line in ctx.lines] == [
        ("INSTAGRAM_REEL", 12000.0),
        ("INSTAGRAM_STORY", 3000.0),
    ]
    assert ctx.card_total == 15000.0 and ctx.cap == 18000.0 and ctx.floor == 9000.0
    checks = {c.key: c.status for c in ctx.checks}
    assert checks == {"floor": "OK", "dates": "OK", "slots": "OK", "exclusivity": "WARN"}
    assert "Sattva Foods" in ctx.draft and "Festive gifting boxes" in ctx.draft
    assert ctx.brief == "One Reel and two Stories, 12-26 Oct. No miracle claims."


def test_blocks_under_the_floor_and_warns_on_a_date_clash(db):
    user, campaign = _world(db, floor="20000", unavailable=True)
    checks = {c.key: c.status for c in ApplyService(db).context(user, campaign.id).checks}
    assert checks["floor"] == "BLOCK" and checks["dates"] == "WARN"


def test_refuses_a_campaign_that_is_not_published(db):
    user, campaign = _world(db, floor="9000", unavailable=False)
    campaign.status = CampaignStatus.DRAFT
    db.commit()
    with pytest.raises(ApplyError):
        ApplyService(db).context(user, campaign.id)
