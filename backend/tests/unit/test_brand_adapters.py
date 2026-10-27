"""Brand pipelines in the platform adapters: what each read keeps, and what a save writes.

pytest tests/unit/test_brand_adapters.py
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  (registers every mapper)
from app.adapters.bluesky.social_data_adapter import (
    brand_profile_from_bluesky,
    persist_brand_bluesky,
)
from app.adapters.instagram.social_data_adapter import (
    brand_profile_from_instagram,
    brand_profile_from_instagram_handle,
    persist_brand_instagram,
)
from app.adapters.youtube.social_data_adapter import (
    brand_profile_from_youtube,
    persist_brand_youtube,
)
from app.database.base import Base
from app.models.brand_profile import BrandProfile
from app.models.enums import DataProvenance, InitiatedBy
from app.models.integration_sync_log import IntegrationSyncLog
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot
from app.models.user import User

CHANNEL = {
    "channel_id": "UC_aurum",
    "title": "Aurum Foods",
    "description": "Millet snacks.",
    "custom_url": "@aurumfoods",
    "thumbnail_url": "https://example.com/aurum.jpg",
    "country": "IN",
    "published_at": "2019-03-01T00:00:00Z",
    "topic_categories": ["Food"],
    "statistics": {"subscriberCount": "46200", "videoCount": "85", "viewCount": "3100000"},
}
INSTAGRAM = {
    "id": "17841400000000001",
    "username": "aurum.foods",
    "name": "Aurum Foods",
    "account_type": "BUSINESS",
    "biography": "Millet snacks from Mumbai.",
    "profile_picture_url": "https://example.com/ig.jpg",
    "followers_count": 84200,
    "follows_count": 310,
    "media_count": 240,
}
BLUESKY = {
    "did": "did:plc:aurum",
    "handle": "aurumfoods.bsky.social",
    "displayName": "Aurum Foods",
    "description": "Millet snacks.",
    "avatar": "https://example.com/bsky.jpg",
    "followersCount": 940,
    "followsCount": 51,
    "postsCount": 120,
    "createdAt": "2024-02-01T00:00:00Z",
    "labels": [{"val": "brand"}],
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

    names = {
        "users",
        "brand_profiles",
        "social_accounts",
        "social_metric_snapshots",
        "integration_sync_logs",
    }
    Base.metadata.create_all(
        engine, tables=[t for n, t in Base.metadata.tables.items() if n in names]
    )
    with sessionmaker(bind=engine)() as session:
        yield session
    engine.dispose()


def make_brand(db: Session, name: str) -> BrandProfile:
    user = User(email=f"{uuid4().hex}@example.com", hashed_password="x")
    db.add(user)
    db.flush()
    brand = BrandProfile(user_id=user.id, brand_name=name)
    db.add(brand)
    db.flush()
    return brand


# ---- What each platform's read keeps ---------------------------------------------------


def test_youtube_read_keeps_views_and_channel_details():
    read = brand_profile_from_youtube(CHANNEL, "aurum")
    assert (read.external_account_id, read.handle) == ("UC_aurum", "aurumfoods")
    assert (read.followers, read.total_content, read.total_views) == (46200, 85, 3_100_000)
    assert read.profile_url == "https://www.youtube.com/@aurumfoods"
    assert read.platform_specific["channel_published_at"] == "2019-03-01T00:00:00Z"
    assert read.platform_specific["topic_categories"] == ["Food"]

    hidden = {**CHANNEL, "statistics": {**CHANNEL["statistics"], "hiddenSubscriberCount": True}}
    assert brand_profile_from_youtube(hidden, None).followers is None


def test_instagram_read_keeps_follows_and_account_type():
    read = brand_profile_from_instagram(INSTAGRAM)
    assert (read.followers, read.total_content) == (84200, 240)
    assert read.platform_specific["follows_count"] == 310
    assert read.account_type == "BUSINESS"

    by_handle = brand_profile_from_instagram_handle("@aurum.foods")
    assert (by_handle.external_account_id, by_handle.handle) == (None, "aurum.foods")


def test_bluesky_read_keeps_did_follows_and_labels_and_refuses_a_bad_did():
    read = brand_profile_from_bluesky(BLUESKY)
    assert read.external_account_id == "did:plc:aurum"
    assert read.platform_specific["follows_count"] == 51
    assert read.platform_specific["labels"] == ["brand"]
    with pytest.raises(ValueError):
        brand_profile_from_bluesky({**BLUESKY, "did": "not-a-did"})


# ---- What a save writes ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("persist", "read", "request_class"),
    [
        (persist_brand_youtube, brand_profile_from_youtube(CHANNEL, None), "YOUTUBE_BRAND_PROFILE"),
        (
            persist_brand_instagram,
            brand_profile_from_instagram(INSTAGRAM),
            "INSTAGRAM_BRAND_PROFILE",
        ),
        (persist_brand_bluesky, brand_profile_from_bluesky(BLUESKY), "BLUESKY_BRAND_PROFILE"),
    ],
)
def test_save_writes_a_brand_account_snapshot_and_log(db, persist, read, request_class):
    brand = make_brand(db, "Aurum Foods")
    account_id = persist(
        db,
        brand_id=brand.id,
        profile=read,
        verified_by_oauth=True,
        data_provenance=DataProvenance.AUTHORIZED_API,
    )
    account = db.get(SocialAccount, account_id)
    assert (account.profile_kind, account.profile_id) == (InitiatedBy.BRAND, brand.id)
    assert account.token_ciphertext is None  # brand accounts keep no tokens

    snapshot = db.execute(select(SocialMetricSnapshot)).scalar_one()
    assert snapshot.followers == read.followers
    assert snapshot.total_views == read.total_views
    assert snapshot.platform_specific["display_name"] == "Aurum Foods"
    assert snapshot.platform_specific["provider"] == read.platform_specific["provider"]
    # The raw provider profile is kept with the snapshot (AGENTS.md backend rule 5).
    assert snapshot.platform_specific["raw"] == read.platform_specific["raw"]
    log = db.execute(select(IntegrationSyncLog)).scalar_one()
    assert (log.request_class, log.status) == (request_class, "SUCCESS")

    # Saving again refreshes the same account rather than adding another.
    assert (
        persist(
            db,
            brand_id=brand.id,
            profile=read,
            verified_by_oauth=True,
            data_provenance=DataProvenance.AUTHORIZED_API,
        )
        == account_id
    )


def test_instagram_by_handle_saves_no_snapshot_and_logs_skipped(db):
    brand = make_brand(db, "Aurum Foods")
    persist_brand_instagram(
        db,
        brand_id=brand.id,
        profile=brand_profile_from_instagram_handle("aurum.foods"),
        verified_by_oauth=False,
        data_provenance=DataProvenance.CREATOR_PROVIDED,
    )
    assert db.execute(select(SocialMetricSnapshot)).first() is None
    assert db.execute(select(IntegrationSyncLog)).scalar_one().status == "SKIPPED"


def test_an_account_on_another_profile_is_refused(db):
    first = make_brand(db, "Aurum Foods")
    second = make_brand(db, "Other Foods")
    read = brand_profile_from_bluesky(BLUESKY)
    persist_brand_bluesky(
        db,
        brand_id=first.id,
        profile=read,
        verified_by_oauth=False,
        data_provenance=DataProvenance.PUBLIC_OBSERVABLE,
    )
    with pytest.raises(ValueError, match="already connected to another profile"):
        persist_brand_bluesky(
            db,
            brand_id=second.id,
            profile=read,
            verified_by_oauth=False,
            data_provenance=DataProvenance.PUBLIC_OBSERVABLE,
        )


def test_brand_account_permissions_use_the_labels_the_frontend_knows():
    from app.services.brand import _present_account

    signed_in = SocialAccount(
        id=uuid4(),
        profile_id=uuid4(),
        profile_kind=InitiatedBy.BRAND,
        platform="YOUTUBE",
        external_account_id="UC_aurum",
        handle="aurumfoods",
        verified_by_oauth=True,
        data_provenance=DataProvenance.AUTHORIZED_API,
    )
    assert _present_account(signed_in, None).permissions == [
        "read_profile_and_followers",
        "read_only",
    ]
    signed_in.verified_by_oauth = False
    assert _present_account(signed_in, None).permissions == ["public_data"]


def test_a_handle_repeats_across_ids_but_is_unique_for_handle_only_accounts(db):
    from sqlalchemy.exc import IntegrityError

    def account(external_id, profile_kind=InitiatedBy.CREATOR):
        return SocialAccount(
            profile_id=uuid4(),
            profile_kind=profile_kind,
            platform="INSTAGRAM",
            external_account_id=external_id,
            handle="Harshit.Gupta.33",
            verified_by_oauth=external_id is not None,
            granted_scopes=[],
            data_provenance=DataProvenance.AUTHORIZED_API,
        )

    # One Instagram account connected through two apps gets two ids: both rows are allowed.
    db.add_all([account("29143801905237251"), account("28343405315268585")])
    db.flush()

    # Saved by handle alone (no id), the handle is the identity: only one such row.
    db.add(account(None, InitiatedBy.BRAND))
    db.flush()
    db.add(account(None, InitiatedBy.BRAND))
    with pytest.raises(IntegrityError):
        db.flush()
