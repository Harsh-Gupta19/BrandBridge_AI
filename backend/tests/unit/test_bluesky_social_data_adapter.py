from copy import deepcopy
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.adapters.bluesky import social_data_adapter as adapter
from app.api.v1.endpoints import social_connect
from app.database.session import get_db
from app.main import app
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.enums import ContentType, DataProvenance
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot

DID = "did:plc:test-author"
CAPTURED = datetime(2026, 10, 9, tzinfo=UTC)


def _payload():
    return {
        "provider": "bluesky",
        "collection": {"did": DID, "collected_at": CAPTURED.isoformat()},
        "profile": {
            "did": DID,
            "handle": "creator.bsky.social",
            "display_name": "API name",
            "description": "API bio",
            "avatar": "https://example.com/avatar.jpg",
            "followers_count": 100,
            "posts_count": 2,
            "follows_count": 5,
        },
        "posts": [
            {
                "uri": f"at://{DID}/app.bsky.feed.post/{index}",
                "author": {"did": DID},
                "record": {
                    "text": "A post",
                    "created_at": date,
                    "langs": ["en"],
                    "facets": [{"features": [{"tag": "travel"}]}],
                },
                "statistics": {
                    "like_count": likes,
                    "reply_count": 0,
                    "repost_count": 0,
                    "quote_count": 0,
                },
                "embed": {},
            }
            for index, (date, likes) in enumerate(
                [("2026-10-01T00:00:00Z", 0), ("2026-09-20T00:00:00Z", 10)]
            )
        ],
        "collection_diagnostics": {
            "profile": {"status": "success"},
            "posts": {"pages_collected": 1},
        },
    }


def test_snapshot_mapping_preserves_unknown_views_and_zero_counts():
    payload = _payload()
    posts = adapter._own_posts(payload, DID)
    snapshot = adapter._snapshot(
        SocialAccount(id=uuid4(), external_account_id=DID),
        payload["profile"],
        posts,
        CAPTURED,
        payload,
    )
    assert snapshot.followers == 100
    assert snapshot.total_content == 2
    assert snapshot.sample_size == 2
    assert snapshot.average_likes == Decimal("5.00")
    assert snapshot.average_comments == Decimal("0.00")
    assert snapshot.engagement_rate == Decimal("0.0500")
    assert snapshot.total_views is None
    assert snapshot.average_views is None
    assert snapshot.median_views is None
    assert snapshot.sample_window_start == datetime(2026, 9, 20, tzinfo=UTC)
    assert snapshot.posts_last_30_days == 2
    assert snapshot.data_provenance == DataProvenance.PUBLIC_OBSERVABLE


@pytest.mark.parametrize("followers", [0, None])
def test_undefined_engagement_stays_missing(followers):
    payload = _payload()
    payload["profile"]["followers_count"] = followers
    snapshot = adapter._snapshot(
        SocialAccount(), payload["profile"], adapter._own_posts(payload, DID), CAPTURED, payload
    )
    assert snapshot.engagement_rate is None


def test_reposts_foreign_posts_and_duplicates_are_excluded():
    payload = _payload()
    repost = deepcopy(payload["posts"][0])
    repost["raw"] = {"reason": {"$type": "app.bsky.feed.defs#reasonRepost"}}
    foreign = deepcopy(payload["posts"][0])
    foreign["uri"] = "at://did:plc:other/app.bsky.feed.post/key"
    foreign["author"]["did"] = "did:plc:other"
    payload["posts"].extend([repost, foreign, deepcopy(payload["posts"][0])])
    assert len(adapter._own_posts(payload, DID)) == 2


def test_engagement_ignores_unrelated_statistics_and_retains_large_ratio():
    payload = _payload()
    payload["profile"]["followers_count"] = 1
    for post in payload["posts"]:
        post["statistics"]["unrelated"] = "not a counter"
    snapshot = adapter._snapshot(
        SocialAccount(), payload["profile"], adapter._own_posts(payload, DID), CAPTURED, payload
    )
    assert snapshot.engagement_rate is None
    assert snapshot.platform_specific["interaction_rate_by_followers"] == "5"


def test_conflicting_raw_profile_is_rejected_before_writes():
    payload = _payload()
    payload["raw_api_data"] = {"profile": {"did": "did:plc:other"}}
    db = Mock()
    with pytest.raises(ValueError, match="conflicting DIDs"):
        adapter.persist_bluesky_combined(db, creator_id=uuid4(), payload=payload)
    db.add.assert_not_called()


def test_negative_counters_are_rejected():
    with pytest.raises(ValueError, match="negative"):
        adapter._count(-1)


def test_missing_raw_counters_are_not_collector_default_zeros():
    payload = _payload()
    post = payload["posts"][0]
    post["raw"] = {
        "post": {
            "uri": post["uri"],
            "author": {"did": DID},
            "record": {"text": "Raw post", "createdAt": "2026-10-01T00:00:00Z"},
        }
    }
    own = adapter._own_posts(payload, DID)
    assert own[0]["statistics"]["like_count"] is None


def test_profile_enrichment_preserves_manual_and_youtube_values():
    payload = _payload()
    creator = CreatorProfile(
        display_name="Manual name", audience_summary={"youtube": {"keep": True}}
    )
    adapter._enrich_creator(
        creator, payload["profile"], adapter._own_posts(payload, DID), CAPTURED, DID
    )
    assert creator.display_name == "Manual name"
    assert creator.bio == "API bio"
    assert creator.languages == ["en"]
    assert creator.content_topics == ["travel"]
    assert creator.country_code is None
    assert creator.categories is None
    assert creator.audience_summary["youtube"] == {"keep": True}
    creator.bio = "Edited bio"
    payload["profile"]["description"] = "Changed API bio"
    adapter._enrich_creator(creator, payload["profile"], [], CAPTURED, DID)
    assert creator.bio == "Edited bio"


@pytest.mark.parametrize(
    "embed,expected",
    [
        ({}, ContentType.POST),
        ({"$type": "app.bsky.embed.images#view"}, ContentType.POST),
        ({"$type": "app.bsky.embed.video#view"}, ContentType.SHORT),
        ({"$type": "app.bsky.embed.external#view"}, ContentType.OTHER),
        (
            {
                "$type": "app.bsky.embed.recordWithMedia#view",
                "media": {"$type": "app.bsky.embed.video#view"},
            },
            ContentType.SHORT,
        ),
    ],
)
def test_media_mapping_matches_workbook(embed, expected):
    assert adapter._media_type(embed) == expected


def _db(creator_id, account=None, existing_posts=None):
    db = Mock()
    creator = CreatorProfile(id=creator_id, display_name="Creator", audience_summary={})
    db.scalar.side_effect = [creator, account, *(existing_posts or [None, None])]
    added = []

    def add(row):
        if row.id is None:
            row.id = uuid4()
        added.append(row)

    db.add.side_effect = add
    return db, creator, added


def test_full_persistence_and_partial_provider_status():
    creator_id = uuid4()
    db, creator, added = _db(creator_id)
    payload = _payload()
    payload["collection_diagnostics"]["followers"] = {
        "status": "unavailable",
        "error": "Private diagnostic",
    }
    result = adapter.persist_bluesky_combined(db, creator_id=creator_id, payload=payload)
    account = next(row for row in added if isinstance(row, SocialAccount))
    assert account.verified_by_oauth is False
    assert account.granted_scopes == []
    assert account.token_ciphertext is None
    assert account.sync_status == "PARTIAL"
    assert result.content_items_upserted == 2
    assert creator.bio == "API bio"
    assert any(isinstance(row, SocialMetricSnapshot) for row in added)
    assert len([row for row in added if isinstance(row, CreatorContentItem)]) == 2
    db.commit.assert_called_once()


def test_existing_content_annotations_are_preserved():
    post = adapter._own_posts(_payload(), DID)[0]
    item = CreatorContentItem(
        transcript="Transcript",
        organic_or_sponsored="SPONSORED",
        brand_entity="Brand",
        metrics_json={"manual": True},
    )
    db = Mock()
    db.scalar.return_value = item
    adapter._save_posts(db, uuid4(), uuid4(), [post], CAPTURED)
    assert item.transcript == "Transcript"
    assert item.organic_or_sponsored == "SPONSORED"
    assert item.brand_entity == "Brand"
    assert item.metrics_json["manual"] is True


def test_older_payload_does_not_change_current_profile_or_account():
    creator_id = uuid4()
    account = SocialAccount(
        id=uuid4(),
        creator_id=creator_id,
        handle="current",
        last_synced_at=datetime(2026, 10, 10, tzinfo=UTC),
    )
    db, creator, added = _db(creator_id, account=account)
    result = adapter.persist_bluesky_combined(db, creator_id=creator_id, payload=_payload())
    assert account.handle == "current"
    assert creator.bio is None
    assert result.content_items_upserted == 0
    assert not any(isinstance(row, CreatorContentItem) for row in added)


def test_other_creator_cannot_reassign_account():
    creator_id = uuid4()
    db, _, _ = _db(creator_id, account=SocialAccount(creator_id=uuid4()))
    with pytest.raises(ValueError, match="another creator"):
        adapter.persist_bluesky_combined(db, creator_id=creator_id, payload=_payload())
    db.commit.assert_not_called()


def test_conflicting_did_rejected_before_writes():
    payload = _payload()
    payload["collection"]["did"] = "did:plc:other"
    db = Mock()
    with pytest.raises(ValueError, match="conflicting DIDs"):
        adapter.persist_bluesky_combined(db, creator_id=uuid4(), payload=payload)
    db.add.assert_not_called()


def test_post_endpoint_imports_and_get_remains_read_only(monkeypatch):
    db = Mock()
    creator_id = uuid4()
    payload = _payload()
    monkeypatch.setattr(
        social_connect,
        "lookup_bluesky",
        Mock(
            return_value={
                "did": DID,
                "handle": "creator.bsky.social",
                "normalized": payload,
                "profile_url": "https://bsky.app/profile/creator.bsky.social",
            }
        ),
    )
    importer = Mock(return_value=adapter.BlueskyImportResult(uuid4(), uuid4(), 2, uuid4()))
    monkeypatch.setattr(social_connect, "persist_bluesky_combined", importer)
    app.dependency_overrides[get_db] = lambda: db
    try:
        client = TestClient(app)
        response = client.get("/api/v1/integrations/bluesky/connect?handle=creator.bsky.social")
        assert response.status_code == 200
        importer.assert_not_called()
        response = client.get("/api/v1/integrations/bluesky/lookup?handle=creator.bsky.social")
        assert response.status_code == 200
        assert response.json()["did"] == DID
        assert "database_import" not in response.json()
        importer.assert_not_called()
        response = client.post(
            "/api/v1/integrations/bluesky/connect",
            json={"handle": "creator.bsky.social", "creator_id": str(creator_id)},
        )
        assert response.status_code == 200
        assert response.json()["database_import"]["content_items_upserted"] == 2
        assert response.json()["note"] == "Saved to database successfully."
        importer.assert_called_once()
        response = client.post(
            "/api/v1/integrations/bluesky/connect",
            json={"handle": "creator.bsky.social", "creator_id": "invalid"},
        )
        assert response.status_code == 422
        db.get.return_value = None
        response = client.post(
            "/api/v1/integrations/bluesky/connect",
            json={"handle": "creator.bsky.social", "creator_id": str(creator_id)},
        )
        assert response.status_code == 404
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_public_lookup_reports_provider_failure(monkeypatch):
    monkeypatch.setattr(
        social_connect, "lookup_bluesky", Mock(side_effect=ValueError("Invalid handle."))
    )
    response = TestClient(app).get("/api/v1/integrations/bluesky/lookup?handle=invalid")
    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid handle."


def test_public_lookup_requires_handle():
    response = TestClient(app).get("/api/v1/integrations/bluesky/lookup")
    assert response.status_code == 422
