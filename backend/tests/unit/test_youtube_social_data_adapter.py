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
    # The saved channel JSON is personal data and git-ignored (data/raw/README.md), so it only
    # exists on the machine that connected the channel. Every test that needs it skips elsewhere.
    if not SAMPLE_PATH.exists():
        pytest.skip(f"local YouTube sample payload not found: data/raw/.../{SAMPLE_PATH.name}")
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


def test_audience_summary_maps_demographics_and_countries_separately():
    payload = _sample_payload()
    request = {"startDate": "2026-09-01", "endDate": "2026-09-30"}
    demographics = [{"ageGroup": "age25-34", "gender": "female", "viewerPercentage": 0}]
    countries = [{"country": "IN", "views": 150}, {"country": "OM", "views": 0}]
    payload["normalized"]["demographics"] = {
        "status": "success",
        "request": request,
        "rows": demographics,
    }
    payload["normalized"]["country_analytics"] = {
        "status": "success",
        "request": request,
        "rows": countries,
    }
    original = deepcopy(payload)
    creator = CreatorProfile(
        audience_summary={"manual": "keep", "instagram": {"followers": 10}},
    )
    adapter._enrich_creator(creator, payload, datetime(2026, 10, 10, tzinfo=UTC))
    summary = creator.audience_summary["youtube"]
    for name, rows in (("demographics", demographics), ("country_analytics", countries)):
        assert summary[name]["rows"] == rows
        assert summary[name]["available"] is True
        assert summary[name]["availability"] == "available"
        assert summary[name]["date_range"] == {
            "start_date": "2026-09-01",
            "end_date": "2026-09-30",
        }
    assert creator.audience_summary["manual"] == "keep"
    assert creator.audience_summary["instagram"] == {"followers": 10}
    assert payload == original


@pytest.mark.parametrize(
    ("report", "expected"),
    [
        (None, "not_requested"),
        ({"status": "success", "rows": []}, "empty_report"),
        ({"status": "error", "rows": []}, "unavailable"),
        ({"status": "skipped"}, "not_requested"),
    ],
)
def test_empty_audience_reports_do_not_invent_percentages(report, expected):
    payload = _sample_payload()
    payload["normalized"]["demographics"] = report
    payload["normalized"]["country_analytics"] = report
    creator = CreatorProfile(audience_summary={})
    adapter._enrich_creator(creator, payload, datetime(2026, 10, 10, tzinfo=UTC))
    for name in ("demographics", "country_analytics"):
        summary = creator.audience_summary["youtube"][name]
        assert summary["rows"] == []
        assert summary["available"] is False
        assert summary["availability"] == expected
        assert "viewerPercentage" not in summary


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


@pytest.mark.parametrize("normalized_only", [False, True])
def test_downloaded_caption_text_maps_to_transcript(normalized_only):
    payload = _sample_payload()
    video = payload["normalized"]["videos"][0]
    video.update(
        transcript="  Downloaded caption text.  ",
        transcript_status="success",
        transcript_language="en",
        transcript_track_kind="ASR",
        caption_available="true",
    )
    if normalized_only:
        payload["youtube_data_api_v3"].pop("videos")
    item = CreatorContentItem(metrics_json={"manual": "keep"})
    db = Mock()
    db.scalar.return_value = item
    adapter._upsert_content_items(
        db, creator_id=uuid4(), social_account_id=uuid4(), videos=adapter._videos(payload)[:1]
    )
    assert item.transcript == "Downloaded caption text."
    assert item.metrics_json["caption_available"] == "true"
    assert item.metrics_json["transcript_status"] == "success"
    assert item.metrics_json["transcript_language"] == "en"
    assert item.metrics_json["transcript_track_kind"] == "ASR"
    assert item.metrics_json["manual"] == "keep"


@pytest.mark.parametrize(
    ("text", "status"),
    [
        (None, "no_caption_track"),
        ("", "success"),
        ("  ", "success"),
        ("Untrusted failed result", "error"),
        (None, "not_requested"),
    ],
)
def test_caption_availability_or_failed_download_does_not_replace_transcript(text, status):
    video = {
        "id": "video",
        "contentDetails": {"caption": "true"},
        "_normalized": {
            "transcript": text,
            "transcript_status": status,
        },
    }
    item = CreatorContentItem(transcript="Existing transcript")
    db = Mock()
    db.scalar.return_value = item
    adapter._upsert_content_items(db, creator_id=uuid4(), social_account_id=uuid4(), videos=[video])
    assert item.transcript == "Existing transcript"
    assert item.metrics_json["caption_available"] == "true"


def test_transcript_json_fallback_matches_video_id_without_mutating_payload():
    payload = _sample_payload()
    video_id = payload["normalized"]["videos"][0]["id"]
    payload["normalized"]["videos"][0]["transcript"] = None
    payload["youtube_transcripts"] = {
        "videos": [
            {"video_id": "unrelated", "transcript": "Wrong video", "status": "success"},
            {
                "video_id": video_id,
                "transcript": "Downloaded text",
                "status": "success",
                "language": "hi",
                "track_kind": "standard",
            },
        ]
    }
    original = deepcopy(payload)
    videos = adapter._videos(payload)
    item = CreatorContentItem()
    db = Mock()
    db.scalar.return_value = item
    adapter._upsert_content_items(
        db, creator_id=uuid4(), social_account_id=uuid4(), videos=videos[:1]
    )
    assert item.transcript == "Downloaded text"
    assert item.metrics_json["transcript_language"] == "hi"
    assert payload == original


@pytest.mark.parametrize("normalized_only", [False, True])
@pytest.mark.parametrize("paid", [True, False, None])
def test_paid_product_placement_maps_to_sponsorship(normalized_only, paid):
    payload = _sample_payload()
    raw = payload["youtube_data_api_v3"]["videos"][0]
    normalized = payload["normalized"]["videos"][0]
    raw["paidProductPlacementDetails"] = {"hasPaidProductPlacement": paid}
    normalized["has_paid_product_placement"] = paid
    if normalized_only:
        payload["youtube_data_api_v3"].pop("videos")
    item = CreatorContentItem()
    db = Mock()
    db.scalar.return_value = item
    adapter._upsert_content_items(
        db, creator_id=uuid4(), social_account_id=uuid4(), videos=adapter._videos(payload)[:1]
    )
    assert item.organic_or_sponsored == ("SPONSORED" if paid is True else "UNKNOWN")
    assert item.metrics_json["has_paid_product_placement"] is paid


@pytest.mark.parametrize("paid", [False, None, "true", 1])
def test_no_positive_paid_placement_evidence_preserves_manual_classification(paid):
    item = CreatorContentItem(organic_or_sponsored="SPONSORED", brand_entity="Manual brand")
    db = Mock()
    db.scalar.return_value = item
    adapter._upsert_content_items(
        db,
        creator_id=uuid4(),
        social_account_id=uuid4(),
        videos=[{"id": "video", "_normalized": {"has_paid_product_placement": paid}}],
    )
    assert item.organic_or_sponsored == "SPONSORED"
    assert item.brand_entity == "Manual brand"
    assert item.metrics_json["has_paid_product_placement"] is (False if paid is False else None)


def test_verified_handle_wins_over_submitted_channel_id():
    assert (
        adapter._handle(
            {"handle": "UC6d8aBuqhJeV721ZhUzvfMw"}, {"snippet": {"customUrl": "@verified"}}
        )
        == "verified"
    )
    assert adapter._handle({"handle": "UC6d8aBuqhJeV721ZhUzvfMw"}, {}) is None


def test_named_provider_latencies_map_to_separate_sync_logs():
    payload = _sample_payload()
    data = payload["youtube_data_api_v3"]
    data.update(
        channel_latency_ms=12.5,
        playlist_items_latency_ms=0,
        videos_latency_ms=101.25,
        comments_latency_ms=3,
        playlists_latency_ms=8.8,
    )
    data["playlist_items"] = {"available": True}
    data["video_collection"] = {"available": True, "latency_ms": 999}
    data["comments"] = {}
    data["playlists"] = {"available": False, "error": "denied"}
    payload["youtube_analytics_api"]["reports"]["country"]["latency_ms"] = 42.5
    db = Mock()
    adapter._insert_provider_logs(db, SocialAccount(id=uuid4()), payload)
    logs = {call.args[0].request_class: call.args[0] for call in db.add.call_args_list}
    assert logs["YT_DATA_CHANNEL"].latency_ms == 13
    assert logs["YT_DATA_PLAYLIST_ITEMS"].latency_ms == 0
    assert logs["YT_DATA_VIDEOS"].latency_ms == 101
    assert logs["YT_DATA_COMMENTS"].status == "SKIPPED"
    assert logs["YT_DATA_COMMENTS"].latency_ms is None
    assert logs["YT_DATA_PLAYLISTS"].status == "ERROR"
    assert logs["YT_DATA_PLAYLISTS"].latency_ms == 9
    assert logs["YT_ANALYTICS_country"].latency_ms == 43
    assert logs["YOUTUBE_DATA"].latency_ms is None


def test_nested_video_latency_fallback_without_timestamp_inference():
    payload = {
        "youtube_data_api_v3": {
            "status": "success",
            "collection_timestamp": "2026-10-10T00:00:00Z",
            "video_collection": {"available": True, "latency_ms": 5.5, "errors": ["denied"]},
        }
    }
    db = Mock()
    adapter._insert_provider_logs(db, SocialAccount(id=uuid4()), payload)
    logs = {call.args[0].request_class: call.args[0] for call in db.add.call_args_list}
    assert logs["YT_DATA_VIDEOS"].latency_ms == 6
    assert logs["YT_DATA_VIDEOS"].status == "PARTIAL"
    assert logs["YOUTUBE_DATA"].latency_ms is None
    assert "YT_DATA_CHANNEL" not in logs


@pytest.mark.parametrize("value", [None, -1, float("nan"), float("inf"), True, "12", 2**31])
def test_invalid_latency_is_not_saved(value):
    assert adapter._latency_ms(value) is None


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


def test_saved_google_oauth_account_fields_are_mapped(monkeypatch):
    from app.integrations.social_oauth.token_crypto import decrypt_token, encrypt_token

    monkeypatch.setenv(
        "SOCIAL_TOKEN_ENCRYPTION_KEY", "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="
    )
    payload = _sample_payload()
    payload["normalized"]["authentication"] = {"login_type": "google_oauth"}
    payload["authorization"] = {
        "scopes": ["youtube.readonly"],
        "access_token": encrypt_token("test-access"),
        "refresh_token": encrypt_token("test-refresh"),
        "token_received_at": "2026-10-10T08:00:00Z",
        "expires_in": 3600,
    }
    creator = CreatorProfile(id=uuid4(), audience_summary={})
    db = Mock()
    db.scalar.side_effect = [creator, None, None, None]
    added = []

    def add(row):
        row.id = row.id or uuid4()
        added.append(row)

    db.add.side_effect = add
    adapter.persist_youtube_combined(db, creator_id=creator.id, payload=payload)
    account = next(row for row in added if isinstance(row, SocialAccount))
    assert account.verified_by_oauth is True
    assert account.granted_scopes == ["youtube.readonly"]
    assert account.token_expires_at == datetime(2026, 10, 10, 9, tzinfo=UTC)
    bundle = json.loads(account.token_ciphertext)
    assert decrypt_token(bundle["access_token"]) == "test-access"
    assert decrypt_token(bundle["refresh_token"]) == "test-refresh"
    assert b"test-access" not in account.token_ciphertext


def test_plaintext_tokens_are_rejected_before_account_writes():
    payload = _sample_payload()
    payload["authorization"] = {"access_token": "plaintext-secret"}
    payload["normalized"]["authentication"] = {"login_type": "google_oauth"}
    db = Mock()
    db.scalar.return_value = CreatorProfile(id=uuid4())
    with pytest.raises(ValueError, match="requires encrypted token values"):
        adapter.persist_youtube_combined(db, creator_id=uuid4(), payload=payload)
    db.add.assert_not_called()


def test_legacy_token_expiry_prefers_absolute_over_remaining_lifetime():
    assert adapter._token_expiry(
        {
            "token_received_at": "2026-10-10T08:00:00Z",
            "expires_in": 120,
            "token_expires_at": "2026-10-10T09:00:00Z",
        }
    ) == datetime(2026, 10, 10, 9, tzinfo=UTC)


@pytest.mark.parametrize("lifetime", [None, -1, "invalid", True])
def test_missing_or_invalid_token_lifetime_is_not_invented(lifetime):
    assert (
        adapter._token_expiry(
            {
                "token_received_at": "2026-10-10T08:00:00Z",
                "expires_in": lifetime,
            }
        )
        is None
    )


@pytest.mark.parametrize(
    ("data", "analytics", "expected"),
    [
        ("success", "success", "OK"),
        ("success", "error", "PARTIAL"),
        ("error", "success", "ERROR"),
        (None, None, "UNKNOWN"),
    ],
)
def test_account_sync_status_uses_provider_outcomes(data, analytics, expected):
    assert (
        adapter._sync_status(
            {
                "youtube_data_api_v3": {"status": data},
                "youtube_analytics_api": {"status": analytics},
            }
        )
        == expected
    )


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
