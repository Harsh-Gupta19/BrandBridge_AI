from unittest.mock import Mock

import pytest

from app.integrations.social_oauth import youtube


def test_caption_download_is_normalized_as_transcript(monkeypatch):
    captions = Mock()
    captions.list.return_value.execute.return_value = {"items": [
        {"id": "track", "snippet": {"language": "en", "trackKind": "standard"}},
    ]}
    service = Mock()
    service.captions.return_value = captions
    monkeypatch.setattr(youtube, "build", Mock(return_value=service))

    def downloader(buffer, request):
        buffer.write(b"WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nActual captions\n")
        return Mock(next_chunk=Mock(return_value=(None, True)))

    monkeypatch.setattr(youtube, "MediaIoBaseDownload", downloader)
    videos = [{"id": "video", "contentDetails": {"caption": "true"}}]
    transcripts = youtube.collect_youtube_transcripts(Mock(), videos)
    captions.list.assert_called_once_with(part="id,snippet", videoId="video")
    captions.download.assert_called_once_with(id="track", tfmt="vtt")
    normalized = youtube._normalize_youtube_payload(
        channel={}, data_api={"videos": videos}, analytics={}, transcripts=transcripts,
    )["videos"][0]
    assert normalized["transcript"] == "Actual captions"
    assert normalized["transcript_status"] == "success"
    assert normalized["transcript_language"] == "en"
    assert normalized["transcript_track_kind"] == "standard"
    assert normalized["caption_available"] == "true"


@pytest.mark.parametrize("forbidden", [False, True])
def test_missing_or_forbidden_caption_does_not_fabricate_transcript(monkeypatch, forbidden):
    captions = Mock()
    if forbidden:
        captions.list.return_value.execute.side_effect = RuntimeError("Forbidden")
    else:
        captions.list.return_value.execute.return_value = {"items": []}
    service = Mock()
    service.captions.return_value = captions
    monkeypatch.setattr(youtube, "build", Mock(return_value=service))
    result = youtube.collect_youtube_transcripts(Mock(), [{"id": "video"}])
    assert result["videos"][0]["transcript"] is None
    assert result["videos"][0]["status"] == ("error" if forbidden else "no_caption_track")
    captions.download.assert_not_called()


@pytest.mark.parametrize("paid", [True, False, None])
def test_collector_normalizes_paid_product_placement(paid):
    parts = youtube.VIDEO_PUBLIC_PARTS.split(",")
    assert parts.count("paidProductPlacementDetails") == 1
    normalized = youtube._normalize_youtube_payload(
        channel={}, analytics={}, data_api={"videos": [
            {"id": "video", "paidProductPlacementDetails": {"hasPaidProductPlacement": paid}},
        ]},
    )["videos"][0]
    assert normalized["has_paid_product_placement"] is paid
