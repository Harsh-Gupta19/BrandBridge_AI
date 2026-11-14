"""EligibilityService against an in-memory SQLite database: loads the facts from the tables,
writes eligibility_exclusions, re-runs replace the rows.

    pytest tests/unit/test_eligibility_service.py
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  (registers every mapper)
from app.database.base import Base
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_competitor_policy import CampaignCompetitorPolicy
from app.models.campaign_requirement import CampaignRequirement
from app.models.competitor_registry import CompetitorRegistry
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_preference import CreatorPreference
from app.models.creator_profile import CreatorProfile
from app.models.eligibility_exclusion import EligibilityExclusion
from app.models.enums import CampaignStatus, DataProvenance, InitiatedBy, Platform
from app.models.rate_card_item import RateCardItem
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot
from app.models.user import User
from app.services.eligibility import RULE_VERSION, EligibilityError, EligibilityService

TABLES = {
    "users",
    "creator_profiles",
    "creator_preferences",
    "rate_card_items",
    "creator_availability",
    "social_accounts",
    "social_metric_snapshots",
    "creator_content_items",
    "brand_profiles",
    "campaigns",
    "campaign_requirements",
    "campaign_competitor_policies",
    "competitor_registry",
    "eligibility_exclusions",
}


@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(_type, _compiler, **_kwargs):
    return "JSON"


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

    tables = [t for name, t in Base.metadata.tables.items() if name in TABLES]
    Base.metadata.create_all(engine, tables=tables)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with factory() as session:
        yield session
    engine.dispose()


def user(db: Session, email: str) -> User:
    row = User(email=email, hashed_password="x", is_active=True, status="ACTIVE")
    db.add(row)
    db.flush()
    return row


def creator(
    db: Session,
    name: str,
    *,
    city: str | None = "Pune",
    languages: list[str] | None = None,
    rates: list[tuple[str, str, int]] | None = None,
    followers: int | None = 30000,
    discoverable: bool = True,
) -> CreatorProfile:
    profile = CreatorProfile(
        user_id=user(db, f"{name}@example.com").id,
        display_name=name,
        country_code="IN" if city else None,
        city=city,
        languages=languages if languages is not None else ["en", "hi"],
        categories=["food"],
        is_discoverable=discoverable,
        status="PUBLISHED",
        completeness_score=Decimal("1"),
    )
    db.add(profile)
    db.flush()
    for platform, content_type, amount in rates or [("INSTAGRAM", "REEL", 7000)]:
        db.add(
            RateCardItem(
                creator_id=profile.id,
                platform=Platform(platform),
                content_type=content_type,
                rate_amount=Decimal(amount),
                currency="INR",
                active=True,
            )
        )
    db.add(CreatorPreference(creator_id=profile.id, preferred_models=["PAID"]))
    if followers is not None:
        account = SocialAccount(
            profile_id=profile.id,
            profile_kind=InitiatedBy.CREATOR,
            platform=Platform.INSTAGRAM,
            external_account_id=f"ig-{name}",
            handle=name,
            data_provenance=DataProvenance.AUTHORIZED_API,
        )
        db.add(account)
        db.flush()
        # Follower numbers exist on the profile but no rule reads them (R8 was removed).
        now = datetime.now(UTC)
        db.add(
            SocialMetricSnapshot(
                social_account_id=account.id,
                captured_at=now - timedelta(days=30),
                followers=1,
                data_provenance=DataProvenance.AUTHORIZED_API,
            )
        )
        db.add(
            SocialMetricSnapshot(
                social_account_id=account.id,
                captured_at=now,
                followers=followers,
                data_provenance=DataProvenance.AUTHORIZED_API,
            )
        )
    db.flush()
    return profile


def campaign(db: Session, *, confirmed: bool = True) -> Campaign:
    brand = BrandProfile(
        user_id=user(db, f"brand-{uuid4()}@example.com").id,
        brand_name=f"Aurum {uuid4().hex[:6]}",
        country_code="IN",
    )
    db.add(brand)
    db.flush()
    row = Campaign(
        brand_profile_id=brand.id,
        title="Ragi chips launch",
        status=CampaignStatus.PUBLISHED,
        currency="INR",
    )
    db.add(row)
    db.flush()
    db.add(
        CampaignRequirement(
            campaign_id=row.id,
            category="food",
            geographies=["Mumbai", "Pune", "IN-MH"],
            languages=["hi", "mr"],
            platforms=["INSTAGRAM"],
            content_types=["REEL"],
            min_followers=20000,
            max_rate_inr=Decimal("18000"),
            confirmed_at=datetime.now(UTC) if confirmed else None,
        )
    )
    db.flush()
    return row


def exclusions(db: Session, campaign_id: UUID) -> dict[UUID, list[EligibilityExclusion]]:
    rows: dict[UUID, list[EligibilityExclusion]] = {}
    for row in db.scalars(
        select(EligibilityExclusion).where(EligibilityExclusion.campaign_id == campaign_id)
    ):
        rows.setdefault(row.creator_id, []).append(row)
    return rows


def test_writes_one_row_per_failing_creator_and_none_for_passing(db: Session) -> None:
    passing = creator(db, "priya")
    small_audience = creator(db, "meera", followers=5000)  # under min_followers: not a rule
    too_far = creator(db, "rahul", city="Delhi")
    too_dear = creator(db, "arjun", rates=[("INSTAGRAM", "REEL", 25000)])
    hidden = creator(db, "ghost", city="Delhi", discoverable=False)
    row = campaign(db)
    db.commit()

    result = EligibilityService(db).run_for_campaign(row.id)

    assert result.passing == {passing.id, small_audience.id}
    assert result.excluded == {too_far.id, too_dear.id}
    assert hidden.id not in result.decisions
    stored = exclusions(db, row.id)
    assert set(stored) == {too_far.id, too_dear.id}
    assert stored[too_far.id][0].rule_code == "GEOGRAPHY"
    assert stored[too_far.id][0].detail.startswith("Delhi (IN-DL) is not in")
    assert stored[too_dear.id][0].rule_code == "BUDGET"
    assert stored[too_dear.id][0].detail == (
        "Asks ₹25,000 per post; campaign pays up to ₹18,000 (39% over)"
    )
    assert all(r.rule_version == RULE_VERSION for rows in stored.values() for r in rows)
    assert all(r.confidence == Decimal("1.000") for rows in stored.values() for r in rows)


def test_slightly_over_budget_is_stored_as_review_not_excluded(db: Session) -> None:
    negotiable = creator(db, "kavya", rates=[("INSTAGRAM", "REEL", 19800)])  # 10% over 18,000
    row = campaign(db)
    db.commit()

    result = EligibilityService(db).run_for_campaign(row.id)

    assert result.review_required == {negotiable.id}
    [stored] = exclusions(db, row.id)[negotiable.id]
    assert stored.rule_code == "BUDGET"
    assert stored.confidence == Decimal("0.200")  # 1 - budget_fit(1.10)
    assert stored.detail.endswith("(10% over, negotiable)")


def test_review_flags_are_stored_with_confidence_below_one(db: Session) -> None:
    unknown_city = creator(db, "nisha", city=None)
    unknown_city.country_code = "IN"
    row = campaign(db)
    db.commit()

    result = EligibilityService(db).run_for_campaign(row.id)

    assert result.review_required == {unknown_city.id}
    [stored] = exclusions(db, row.id)[unknown_city.id]
    assert stored.rule_code == "GEOGRAPHY"
    assert stored.confidence < 1


def test_rerun_replaces_the_previous_decisions(db: Session) -> None:
    moved = creator(db, "dev", city="Delhi")
    row = campaign(db)
    db.commit()
    service = EligibilityService(db)

    service.run_for_campaign(row.id)
    assert set(exclusions(db, row.id)) == {moved.id}

    moved.city = "Mumbai"
    db.commit()
    result = service.run_for_campaign(row.id)
    assert result.passing == {moved.id}
    assert exclusions(db, row.id) == {}


def test_dry_run_writes_nothing(db: Session) -> None:
    creator(db, "dev", city="Delhi")
    row = campaign(db)
    db.commit()

    result = EligibilityService(db).run_for_campaign(row.id, persist=False)

    assert len(result.excluded) == 1
    assert exclusions(db, row.id) == {}


def test_unconfirmed_requirements_are_refused(db: Session) -> None:
    creator(db, "priya")
    row = campaign(db, confirmed=False)
    db.commit()

    with pytest.raises(EligibilityError, match="Confirm the requirements"):
        EligibilityService(db).run_for_campaign(row.id)
    with pytest.raises(EligibilityError, match="not found"):
        EligibilityService(db).run_for_campaign(uuid4())


def test_competitor_policy_reads_recent_paid_posts(db: Session) -> None:
    loyal = creator(db, "sana")
    clean = creator(db, "zoya")
    row = campaign(db)
    rival = CompetitorRegistry(
        parent_entity="Haldiram's", brand="Haldiram's", aliases=[], handles=["@haldiram_official"]
    )
    db.add(rival)
    db.flush()
    db.add(
        CampaignCompetitorPolicy(
            campaign_id=row.id,
            competitor_id=rival.id,
            association_type="PAID_ONLY",
            lookback_days=180,
            action="EXCLUDE",
        )
    )
    db.add(
        CreatorContentItem(
            creator_id=loyal.id,
            external_content_id="post-1",
            caption="Diwali with #ad",
            published_at=datetime.now(UTC) - timedelta(days=20),
            organic_or_sponsored="SPONSORED",
            data_provenance=DataProvenance.PUBLIC_OBSERVABLE,
            brand_entity="@Haldiram_Official",
        )
    )
    db.add(
        CreatorContentItem(
            creator_id=clean.id,
            external_content_id="post-2",
            caption="old collab",
            published_at=datetime.now(UTC) - timedelta(days=400),
            organic_or_sponsored="SPONSORED",
            data_provenance=DataProvenance.PUBLIC_OBSERVABLE,
            brand_entity="@haldiram_official",
        )
    )
    db.commit()

    result = EligibilityService(db).run_for_campaign(row.id)

    assert result.excluded == {loyal.id}
    assert result.passing == {clean.id}
    [stored] = exclusions(db, row.id)[loyal.id]
    assert stored.rule_code == "COMPETITOR"
    assert "Haldiram's" in stored.detail
