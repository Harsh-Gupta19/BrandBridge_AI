import json
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
import requests
from fastapi import HTTPException
from google_auth_oauthlib.flow import Flow

from app.api.v1.endpoints import social_connect
from app.integrations.social_oauth import youtube
from app.integrations.social_oauth.state import create_state


@pytest.mark.parametrize("handle", ["@test-handle", "test-handle"])
def test_public_lookup_resolves_exact_handle(monkeypatch, handle):
    monkeypatch.setattr(youtube, "YOUTUBE_API_KEY", "test-key")
    response = Mock()
    response.json.return_value = {
        "items": [{"id": "exact-channel", "snippet": {"title": "Exact channel"}}]
    }
    request = Mock(return_value=response)
    monkeypatch.setattr(youtube.requests, "get", request)

    result = youtube.youtube_public_lookup(handle)

    assert result["selected"]["channel_id"] == "exact-channel"
    assert request.call_args.args[0].endswith("/channels")
    assert request.call_args.kwargs["params"]["forHandle"] == "test-handle"


def test_public_lookup_does_not_replace_missing_handle_with_search_result(monkeypatch):
    monkeypatch.setattr(youtube, "YOUTUBE_API_KEY", "test-key")
    response = Mock()
    response.json.return_value = {"items": []}
    request = Mock(return_value=response)
    monkeypatch.setattr(youtube.requests, "get", request)
    assert youtube.youtube_public_lookup("@missing")["selected"] is None
    assert request.call_count == 1


def test_name_search_does_not_automatically_select_a_channel(monkeypatch):
    monkeypatch.setattr(youtube, "YOUTUBE_API_KEY", "test-key")
    response = Mock()
    response.json.return_value = {
        "items": [{"id": {"channelId": "search-result"}, "snippet": {"title": "Test"}}]
    }
    monkeypatch.setattr(youtube.requests, "get", Mock(return_value=response))
    result = youtube.youtube_public_lookup("Test channel")
    assert result["candidates"][0]["channel_id"] == "search-result"
    assert result["selected"] is None


def test_mismatched_authorized_channel_is_not_collected_or_imported(monkeypatch):
    state = create_state("youtube", channel_id="selected-channel", creator_id=uuid4())
    monkeypatch.setattr(social_connect, "youtube_credentials_from_callback", Mock())
    monkeypatch.setattr(
        social_connect,
        "verify_authorized_channel",
        Mock(return_value={"channel_id": "authorized-channel", "title": "Other channel"}),
    )
    collector = Mock()
    importer = Mock()
    monkeypatch.setattr(social_connect, "collect_youtube_data", collector)
    monkeypatch.setattr(social_connect, "persist_youtube_combined", importer)
    with pytest.raises(HTTPException) as error:
        social_connect.youtube_callback(db=object(), code="code", state=state)
    assert error.value.status_code == 400
    assert "selected-channel" in error.value.detail
    assert "authorized-channel" in error.value.detail
    collector.assert_not_called()
    importer.assert_not_called()


@pytest.mark.parametrize("extra_scope", [None, "yt-analytics-monetary.readonly"])
def test_callback_accepts_required_and_previously_granted_scopes(monkeypatch, extra_scope):
    granted = list(youtube.YOUTUBE_OAUTH_SCOPES)
    if extra_scope:
        granted.append("https://www.googleapis.com/auth/" + extra_scope)
    flow, request = _mock_token_exchange(monkeypatch, granted)

    credentials = youtube.youtube_credentials_from_callback(code="code", state="test-state")

    assert set(credentials.granted_scopes) == set(granted)
    assert credentials.refresh_token == "test-refresh"
    assert set(flow.oauth2session.scope) == set(granted)
    assert request.call_count == 1
    assert "test-state" not in youtube.PKCE_VERIFIERS


def test_callback_rejects_missing_required_scope(monkeypatch):
    _mock_token_exchange(monkeypatch, youtube.YOUTUBE_OAUTH_SCOPES[:1])
    with pytest.raises(RuntimeError, match="did not grant required YouTube permissions"):
        youtube.youtube_credentials_from_callback(code="code", state="test-state")


def test_callback_accepts_sign_in_without_the_optional_captions_scope(monkeypatch):
    # People can untick youtube.force-ssl on Google's consent screen; the channel still connects.
    granted = [s for s in youtube.YOUTUBE_OAUTH_SCOPES if s != youtube.YOUTUBE_CAPTIONS_SCOPE]
    _mock_token_exchange(monkeypatch, granted)
    credentials = youtube.youtube_credentials_from_callback(code="code", state="test-state")
    assert youtube.YOUTUBE_CAPTIONS_SCOPE not in credentials.granted_scopes


def test_callback_still_requires_read_access(monkeypatch):
    granted = [s for s in youtube.YOUTUBE_OAUTH_SCOPES if not s.endswith("/youtube.readonly")]
    _mock_token_exchange(monkeypatch, granted)
    with pytest.raises(RuntimeError, match="youtube.readonly"):
        youtube.youtube_credentials_from_callback(code="code", state="test-state")


def test_transcripts_are_skipped_without_caption_access(monkeypatch):
    built = Mock()
    monkeypatch.setattr(youtube, "build", built)
    credentials = SimpleNamespace(
        granted_scopes=["https://www.googleapis.com/auth/youtube.readonly"]
    )
    result = youtube.collect_youtube_transcripts(credentials, [{"id": "vid1"}], limit=10)
    assert result["status"] == "skipped"
    assert result["videos"] == []
    built.assert_not_called()


def _mock_token_exchange(monkeypatch, granted):
    flow = Flow.from_client_config(
        {
            "web": {
                "client_id": "test-client",
                "client_secret": "test-secret",
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": ["http://localhost:8000/callback"],
            }
        },
        scopes=youtube.YOUTUBE_OAUTH_SCOPES,
        state="test-state",
    )
    flow.redirect_uri = "http://localhost:8000/callback"
    response = requests.Response()
    response.status_code = 200
    response.request = requests.Request("POST", "https://oauth2.googleapis.com/token").prepare()
    response._content = json.dumps(
        {
            "access_token": "test-access",
            "refresh_token": "test-refresh",
            "token_type": "Bearer",
            "expires_in": 3600,
            "scope": " ".join(granted),
        }
    ).encode()
    request = Mock(return_value=response)
    monkeypatch.setattr(flow.oauth2session, "request", request)
    monkeypatch.setattr(youtube, "build_google_flow", lambda state, redirect_uri=None: flow)
    monkeypatch.setattr(youtube, "PKCE_VERIFIERS", {"test-state": "test-verifier"})
    return flow, request


@pytest.mark.parametrize("with_creator", [True, False])
def test_oauth_callback_imports_only_when_creator_is_provided(tmp_path, monkeypatch, with_creator):
    creator_id = uuid4() if with_creator else None
    state = create_state("youtube", channel_id="test-channel", creator_id=creator_id)
    credentials = SimpleNamespace(expiry=None)
    payload = {"metadata": {"channel_id": "test-channel"}}
    saved = tmp_path / "combined.json"
    saved.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(
        social_connect, "youtube_credentials_from_callback", Mock(return_value=credentials)
    )
    monkeypatch.setattr(
        social_connect,
        "verify_authorized_channel",
        Mock(return_value={"channel_id": "test-channel", "title": "Test"}),
    )
    monkeypatch.setattr(social_connect, "collect_youtube_data", Mock(return_value={}))
    analytics = Mock(return_value={})
    monkeypatch.setattr(social_connect, "collect_youtube_analytics_for_videos", analytics)
    monkeypatch.setattr(social_connect, "save_youtube_combined", Mock(return_value=saved))
    importer = Mock(
        return_value=SimpleNamespace(
            social_account_id=uuid4(), snapshot_id=uuid4(), content_items_upserted=2
        )
    )
    monkeypatch.setattr(social_connect, "persist_youtube_combined", importer)
    db = object()

    response = social_connect.youtube_callback(db=db, code="code", state=state)

    assert response.status_code == 200
    if with_creator:
        importer.assert_called_once_with(
            db,
            creator_id=creator_id,
            payload=payload,
            verified_by_oauth=True,
            token_expires_at=None,
        )
        assert b"Saved to database successfully." in response.body
        assert b"2 video records saved." in response.body
        assert b'role="status"' in response.body
    else:
        importer.assert_not_called()
        assert b"Saved to database successfully." not in response.body
    analytics.assert_called_once_with(credentials, [])
