import json
from pathlib import Path

from app.adapters.youtube import social_data_adapter as adapter
from app.models.enums import ContentType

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
    assert adapter._content_type("PT1M33S") == ContentType.VIDEO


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
