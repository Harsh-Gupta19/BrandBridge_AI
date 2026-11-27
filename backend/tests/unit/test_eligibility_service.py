"""EligibilityService against an in-memory SQLite database: loads the facts from the tables,
writes eligibility_exclusions, re-runs replace the rows.

    pytest tests/unit/test_eligibility_service.py

Phase 5: ``run_for_campaign`` now runs eligibility-v4 (tests/unit/test_eligibility_v4*.py). These
tests keep checking eligibility-v3, which the label cards and the current Opportunities feed still
use, so they call ``run_v3`` (same engine as before, persisting only when asked).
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
from app.repositories.social_repo import SocialRepository
from app.services.eligibility import RULE_VERSION, EligibilityError, EligibilityService, evaluate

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
        # R8 reads the latest snapshot only: the older one (1 follower) must be ignored.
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
    small_audience = creator(db, "meera", followers=5000)  # under the 9,800 floor for 20,000
    too_far = creator(db, "rahul", city="Delhi")
    too_dear = creator(db, "arjun", rates=[("INSTAGRAM", "REEL", 40000)])
    hidden = creator(db, "ghost", city="Delhi", discoverable=False)
    row = campaign(db)
    db.commit()

    result = EligibilityService(db).run_v3(row.id, persist=True)

    assert result.passing == {passing.id}
    assert result.excluded == {too_far.id, too_dear.id, small_audience.id}
    assert hidden.id not in result.decisions
    stored = exclusions(db, row.id)
    assert set(stored) == {too_far.id, too_dear.id, small_audience.id}
    assert stored[small_audience.id][0].rule_code == "FOLLOWERS"
    assert stored[small_audience.id][0].detail == (
        "5,000 followers on INSTAGRAM; campaign wants at least 20,000 (75% under; floor 9,800)"
    )
    assert stored[too_far.id][0].rule_code == "GEOGRAPHY"
    assert stored[too_far.id][0].detail.startswith("Delhi (IN-DL) is not in")
    assert stored[too_dear.id][0].rule_code == "BUDGET"
    assert stored[too_dear.id][0].detail == (
        "Asks ₹40,000 per post; campaign pays up to ₹18,000 (122% over; stretch limit ₹38,000)"
    )
    assert all(r.rule_version == RULE_VERSION for rows in stored.values() for r in rows)
    assert all(r.confidence == Decimal("1.000") for rows in stored.values() for r in rows)


def test_slightly_over_budget_is_stored_as_review_not_excluded(db: Session) -> None:
    negotiable = creator(db, "kavya", rates=[("INSTAGRAM", "REEL", 19800)])  # 10% over 18,000
    row = campaign(db)
    db.commit()

    result = EligibilityService(db).run_v3(row.id, persist=True)

    assert result.review_required == {negotiable.id}
    [stored] = exclusions(db, row.id)[negotiable.id]
    assert stored.rule_code == "BUDGET"
    # 1 - budget_fit(19,800, 18,000) = 0.045, floored at MIN_REVIEW_CONFIDENCE (0.05).
    assert stored.confidence == Decimal("0.050")
    assert stored.detail.endswith("(10% over, negotiable)")


def test_review_flags_are_stored_with_confidence_below_one(db: Session) -> None:
    unknown_city = creator(db, "nisha", city=None)
    unknown_city.country_code = "IN"
    row = campaign(db)
    db.commit()

    result = EligibilityService(db).run_v3(row.id, persist=True)

    assert result.review_required == {unknown_city.id}
    [stored] = exclusions(db, row.id)[unknown_city.id]
    assert stored.rule_code == "GEOGRAPHY"
    assert stored.confidence < 1


def test_rerun_replaces_the_previous_decisions(db: Session) -> None:
    moved = creator(db, "dev", city="Delhi")
    row = campaign(db)
    db.commit()
    service = EligibilityService(db)

    service.run_v3(row.id, persist=True)
    assert set(exclusions(db, row.id)) == {moved.id}

    moved.city = "Mumbai"
    db.commit()
    result = service.run_v3(row.id, persist=True)
    assert result.passing == {moved.id}
    assert exclusions(db, row.id) == {}


def test_dry_run_writes_nothing(db: Session) -> None:
    creator(db, "dev", city="Delhi")
    row = campaign(db)
    db.commit()

    result = EligibilityService(db).run_v3(row.id)

    assert len(result.excluded) == 1
    assert exclusions(db, row.id) == {}


def test_unconfirmed_requirements_are_refused(db: Session) -> None:
    creator(db, "priya")
    row = campaign(db, confirmed=False)
    db.commit()

    with pytest.raises(EligibilityError, match="Confirm the requirements"):
        EligibilityService(db).run_v3(row.id, persist=True)
    with pytest.raises(EligibilityError, match="not found"):
        EligibilityService(db).run_v3(uuid4(), persist=True)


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

    result = EligibilityService(db).run_v3(row.id, persist=True)

    assert result.excluded == {loyal.id}
    assert result.passing == {clean.id}
    [stored] = exclusions(db, row.id)[loyal.id]
    assert stored.rule_code == "COMPETITOR"
    assert "Haldiram's" in stored.detail


# ---- R8 followers through the database -------------------------------------------------------
# PROVISIONAL: written to the spec because service_test_edits.md was not provided.


def add_account(
    db: Session, profile_id: UUID, platform: Platform, followers: int | None, *, kind=None
) -> None:
    account = SocialAccount(
        profile_id=profile_id,
        profile_kind=kind or InitiatedBy.CREATOR,
        platform=platform,
        external_account_id=f"{platform.value.lower()}-{uuid4().hex[:8]}",
        handle=uuid4().hex[:8],
        data_provenance=DataProvenance.AUTHORIZED_API,
    )
    db.add(account)
    db.flush()
    db.add(
        SocialMetricSnapshot(
            social_account_id=account.id,
            captured_at=datetime.now(UTC),
            followers=followers,
            data_provenance=DataProvenance.AUTHORIZED_API,
        )
    )
    db.flush()


def test_followers_between_floor_and_minimum_are_review(db: Session) -> None:
    near = creator(db, "ira", followers=15000)
    row = campaign(db)
    db.commit()

    result = EligibilityService(db).run_v3(row.id, persist=True)

    assert result.review_required == {near.id}
    [stored] = exclusions(db, row.id)[near.id]
    assert stored.rule_code == "FOLLOWERS"
    assert stored.detail == (
        "15,000 followers on INSTAGRAM; campaign wants at least 20,000 (25% under, review)"
    )
    assert stored.confidence == Decimal("0.245")  # 1 - follower_fit(15,000, 20,000)


def test_no_follower_count_is_review_never_fail(db: Session) -> None:
    unknown = creator(db, "tara", followers=None)
    row = campaign(db)
    db.commit()

    result = EligibilityService(db).run_v3(row.id, persist=True)

    assert result.review_required == {unknown.id}
    [stored] = exclusions(db, row.id)[unknown.id]
    assert stored.rule_code == "FOLLOWERS"
    assert stored.detail == "No follower count on INSTAGRAM; campaign wants at least 20,000"
    assert stored.confidence == Decimal("0.500")


def test_only_campaign_platforms_count_and_the_largest_account_wins(db: Session) -> None:
    other_platform = creator(db, "maya", followers=None)
    add_account(db, other_platform.id, Platform.YOUTUBE, 900000)  # not a campaign platform
    two_accounts = creator(db, "rhea", followers=5000)
    add_account(db, two_accounts.id, Platform.INSTAGRAM, 25000)  # the larger one counts
    row = campaign(db)
    db.commit()

    result = EligibilityService(db).run_v3(row.id, persist=True)

    assert result.passing == {two_accounts.id}
    assert result.review_required == {other_platform.id}
    [stored] = exclusions(db, row.id)[other_platform.id]
    assert stored.detail.startswith("No follower count on INSTAGRAM")


def test_brand_accounts_are_not_creator_followers(db: Session) -> None:
    profile = creator(db, "lina", followers=None)
    add_account(db, profile.id, Platform.INSTAGRAM, 500000, kind=InitiatedBy.BRAND)
    db.commit()

    followers = SocialRepository(db).creator_followers([profile.id])

    assert followers == {}


def test_shared_creator_evidence_preserves_each_campaign_rules(db: Session) -> None:
    profile = creator(db, "shared", followers=30000)
    rows = [campaign(db) for _ in range(3)]
    rival = CompetitorRegistry(parent_entity="Rival", brand="Rival", aliases=[], handles=[])
    db.add(rival)
    db.flush()
    # The same 20-day-old paid post blocks a 180-day rule, but not a 7-day rule.
    for row, lookback in zip(rows[:2], [180, 7], strict=True):
        db.add(CampaignCompetitorPolicy(campaign_id=row.id, competitor_id=rival.id,
                                       association_type="PAID_ONLY", lookback_days=lookback,
                                       action="EXCLUDE"))
    db.add(CreatorContentItem(creator_id=profile.id, external_content_id="shared-post",
                             published_at=datetime.now(UTC) - timedelta(days=20),
                             organic_or_sponsored="SPONSORED", brand_entity="Rival",
                             data_provenance=DataProvenance.PUBLIC_OBSERVABLE))
    db.get(CampaignRequirement, rows[2].id).min_followers = 100000
    db.commit()
    service = EligibilityService(db)
    batch = service.campaign_facts_many(rows)
    assert batch == {row.id: service.campaign_facts(row.id) for row in rows}
    shared = service.creator_facts_for_campaigns(list(batch.values()), creator_id=profile.id)[0]
    decisions = []
    for facts in batch.values():
        individual = service.creator_facts(facts, creator_id=profile.id)[0]
        assert evaluate(shared, facts) == evaluate(individual, facts)
        decisions.append(evaluate(shared, facts))
    assert decisions[0][0].rule.value == "COMPETITOR"
    assert decisions[1] == []
    assert decisions[2][0].rule.value == "FOLLOWERS"
