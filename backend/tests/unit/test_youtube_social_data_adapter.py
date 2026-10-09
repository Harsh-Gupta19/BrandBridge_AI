import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.adapters.youtube import social_data_adapter as adapter
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.enums import ContentType
from app.models.integration_sync_log import IntegrationSyncLog
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot

SAMPLE_PATH = (
    Path(__file__).resolve().parents[3]
    / "data"
    / "raw"
    / "social_connections"
    / "youtube"
    / "combined"
    / "UC6d8aBuqhJeV721ZhUzvfMw.json"
)


def _sample_payload() -> dict:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


def test_youtube_payload_channel_identity_mapping() -> None:
    payload = _sample_payload()

    assert adapter._channel_id(payload) == "UC6d8aBuqhJeV721ZhUzvfMw"
    assert adapter._handle(payload["metadata"], adapter._channel(payload)) == "manjusha7241"


def test_youtube_duration_maps_short_and_video_content_types() -> None:
    assert adapter._duration_seconds("PT10S") == 10
    assert adapter._duration_seconds("PT1M33S") == 93
    assert adapter._content_type("PT10S") == ContentType.SHORT
    assert adapter._content_type("PT1M33S") == ContentType.SHORT
    assert adapter._content_type("PT3M1S") == ContentType.VIDEO


def test_youtube_analytics_window_maps_to_aware_datetimes() -> None:
    rows = adapter._analytics_report(_sample_payload())["rows"]

    assert adapter._analytics_window_edge(rows, first=True).isoformat() == (
        "2026-09-05T00:00:00+00:00"
    )
    assert adapter._analytics_window_edge(rows, first=False).isoformat() == (
        "2026-10-03T00:00:00+00:00"
    )


def test_youtube_metric_helpers_keep_fractional_engagement_rate() -> None:
    assert adapter._average([9, 20]) == adapter.Decimal("14.50")
    assert adapter._engagement_rate(likes=3, comments=1, views=29) == adapter.Decimal("0.1379")


def test_snapshot_keeps_zeros_and_uses_collection_and_video_dates():
    payload = _sample_payload()
    payload["metadata"]["collected_at"] = "2026-10-06T00:00:00Z"
    videos = payload["youtube_data_api_v3"]["videos"]
    videos[0]["statistics"] = {"viewCount": "0", "likeCount": "0", "commentCount": "0"}
    videos[1]["statistics"] = {"viewCount": "20", "likeCount": "2", "commentCount": "0"}
    videos[0]["snippet"]["publishedAt"] = "2026-10-01T00:00:00Z"
    videos[1]["snippet"]["publishedAt"] = "2026-09-15T00:00:00Z"
    account = SocialAccount(id=uuid4(), external_account_id=payload["metadata"]["channel_id"])
    snapshot = adapter._insert_metric_snapshot(Mock(), account=account, payload=payload)
    assert snapshot.average_views == adapter.Decimal("10.00")
    assert snapshot.median_views == adapter.Decimal("10.00")
    assert snapshot.captured_at == datetime(2026, 10, 6, tzinfo=UTC)
    assert snapshot.sample_window_start == datetime(2026, 9, 15, tzinfo=UTC)
    assert snapshot.sample_window_end == datetime(2026, 10, 1, tzinfo=UTC)
    assert snapshot.posts_last_30_days == 2
    assert snapshot.engagement_rate == adapter.Decimal("0.1000")
    assert "analytics_reports" in snapshot.platform_specific


def test_missing_counts_and_hidden_followers_are_not_zero():
    payload = _sample_payload()
    for video in payload["youtube_data_api_v3"]["videos"]:
        video["statistics"] = {"viewCount": "20"}
    payload["youtube_data_api_v3"]["channel"]["statistics"]["hiddenSubscriberCount"] = True
    snapshot = adapter._insert_metric_snapshot(
        Mock(), account=SocialAccount(id=uuid4()), payload=payload
    )
    assert snapshot.followers is None
    assert snapshot.average_likes is None
    assert snapshot.engagement_rate is None


def test_activity_excludes_future_videos_and_uses_original_capture_time():
    videos = [
        {"snippet": {"publishedAt": date}}
        for date in ("2026-10-10T00:00:00Z", "2026-10-01T00:00:00Z", "2026-08-01T00:00:00Z")
    ]
    assert adapter._posts_last_30_days(videos, captured_at=datetime(2026, 10, 6, tzinfo=UTC)) == 1


def test_profile_enrichment_preserves_edits_and_refreshes_managed_values():
    payload = _sample_payload()
    snippet = payload["youtube_data_api_v3"]["channel"]["snippet"]
    snippet.update(description="API bio", country="IN", defaultLanguage="en")
    payload["youtube_data_api_v3"]["channel"]["topicDetails"] = {
        "topicCategories": ["https://en.wikipedia.org/wiki/Video_game_culture"]
    }
    creator = CreatorProfile(
        display_name="My chosen name", bio=None, audience_summary={"manual": "keep"}
    )
    captured = datetime(2026, 10, 6, tzinfo=UTC)
    adapter._enrich_creator(creator, payload, captured)
    assert creator.display_name == "My chosen name"
    assert creator.bio == "API bio"
    assert creator.country_code == "IN"
    assert creator.languages == ["en"]
    assert creator.categories == ["gaming"]
    assert creator.profile_image_url
    assert creator.audience_summary["manual"] == "keep"
    snippet["description"] = "Updated API bio"
    adapter._enrich_creator(creator, payload, captured)
    assert creator.bio == "Updated API bio"
    creator.bio = "My manual bio"
    adapter._enrich_creator(creator, payload, captured)
    assert creator.bio == "My manual bio"


def test_content_enrichment_preserves_existing_annotations():
    payload = _sample_payload()
    videos = adapter._videos(payload)[:1]
    videos[0]["paidProductPlacementDetails"] = {"hasPaidProductPlacement": True}
    videos[0]["_normalized"]["analytics"] = {"shares": 3}
    item = CreatorContentItem(
        transcript="Existing transcript", brand_entity="Existing brand", metrics_json={"manual": 1}
    )
    db = Mock()
    db.scalar.return_value = item
    adapter._upsert_content_items(db, creator_id=uuid4(), social_account_id=uuid4(), videos=videos)
    assert item.transcript == "Existing transcript"
    assert item.brand_entity == "Existing brand"
    assert item.organic_or_sponsored == "SPONSORED"
    assert item.metrics_json["manual"] == 1
    assert item.metrics_json["analytics"] == {"shares": 3}
    assert videos[0]["snippet"]["title"] in item.caption


def test_normalized_only_payload_and_duplicate_videos():
    payload = _sample_payload()
    payload["youtube_data_api_v3"].pop("videos")
    normalized = payload["normalized"]["videos"]
    normalized.append(deepcopy(normalized[0]))
    assert len(adapter._videos(payload)) == 2
    assert adapter._videos(payload)[0]["snippet"]["title"] == normalized[0]["title"]


def test_verified_handle_wins_over_submitted_channel_id():
    assert (
        adapter._handle(
            {"handle": "UC6d8aBuqhJeV721ZhUzvfMw"}, {"snippet": {"customUrl": "@verified"}}
        )
        == "verified"
    )
    assert adapter._handle({"handle": "UC6d8aBuqhJeV721ZhUzvfMw"}, {}) is None


def test_partial_provider_failures_are_logged_without_secrets():
    payload = _sample_payload()
    payload["youtube_analytics_api"]["reports"]["country"] = {
        "status": "error",
        "error": "https://example.com?key=secret&reason=denied",
    }
    assert adapter._sync_status(payload) == "PARTIAL"
    db = Mock()
    adapter._insert_provider_logs(db, SocialAccount(id=uuid4()), payload)
    errors = [call.args[0] for call in db.add.call_args_list if call.args[0].error_detail]
    assert errors
    assert all("secret" not in log.error_detail for log in errors)


def test_historical_import_does_not_replace_current_account():
    account = SocialAccount(
        creator_id=uuid4(), handle="current", last_synced_at=datetime(2026, 10, 9, tzinfo=UTC)
    )
    db = Mock()
    db.scalar.return_value = account
    adapter._upsert_social_account(
        db,
        creator_id=account.creator_id,
        channel_id="channel",
        handle="old",
        scopes=[],
        captured_at=datetime(2026, 10, 6, tzinfo=UTC),
        sync_status="SUCCESS",
        verified_by_oauth=False,
        token_expires_at=None,
    )
    assert account.handle == "current"
    assert account.last_synced_at == datetime(2026, 10, 9, tzinfo=UTC)


def test_persistence_maps_all_five_tables_and_trusted_oauth_context():
    payload = _sample_payload()
    creator_id = uuid4()
    creator = CreatorProfile(id=creator_id, display_name="Creator", audience_summary={})
    db = Mock()
    db.scalar.side_effect = [creator, None, None, None]
    added = []

    def add(row):
        if row.id is None:
            row.id = uuid4()
        added.append(row)

    db.add.side_effect = add
    expiry = datetime(2026, 10, 10, tzinfo=UTC)
    result = adapter.persist_youtube_combined(
        db, creator_id=creator_id, payload=payload, verified_by_oauth=True, token_expires_at=expiry
    )
    db.commit.assert_called_once()
    assert result.content_items_upserted == 2
    assert any(isinstance(row, SocialMetricSnapshot) for row in added)
    assert any(isinstance(row, CreatorContentItem) for row in added)
    assert any(isinstance(row, IntegrationSyncLog) for row in added)
    account = next(row for row in added if isinstance(row, SocialAccount))
    assert account.verified_by_oauth is True
    assert account.token_expires_at == expiry
    assert creator.audience_summary["youtube"]


def test_conflicting_identity_is_rejected_before_writes():
    payload = _sample_payload()
    payload["metadata"]["channel_id"] = "other-channel"
    db = Mock()
    db.scalar.return_value = CreatorProfile(display_name="Creator")
    with pytest.raises(ValueError, match="conflicting channel ids"):
        adapter.persist_youtube_combined(db, creator_id=uuid4(), payload=payload)
    db.add.assert_not_called()
    db.commit.assert_not_called()


def test_file_import_does_not_establish_oauth_verification():
    account = SocialAccount(creator_id=uuid4(), verified_by_oauth=False)
    db = Mock()
    db.scalar.return_value = account
    adapter._upsert_social_account(
        db,
        creator_id=account.creator_id,
        channel_id="channel",
        handle="handle",
        scopes=[],
        captured_at=datetime(2026, 10, 6, tzinfo=UTC),
        sync_status="SUCCESS",
        verified_by_oauth=False,
        token_expires_at=datetime(2026, 10, 7, tzinfo=UTC),
    )
    assert account.verified_by_oauth is False
    assert account.token_expires_at is None


def test_legacy_payload_profile_topics_use_raw_tags():
    payload = _sample_payload()
    payload.pop("normalized")
    payload["youtube_data_api_v3"]["videos"][0]["snippet"]["tags"] = ["raw-topic"]
    creator = CreatorProfile(display_name="Creator", audience_summary={})
    adapter._enrich_creator(creator, payload, datetime(2026, 10, 6, tzinfo=UTC))
    assert "raw-topic" in creator.content_topics
