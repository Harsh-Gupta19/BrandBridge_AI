import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks, HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.adapters.instagram import social_data_adapter as adapter
from app.api.v1.endpoints import social_connect
from app.database import session
from app.database.session import get_db
from app.integrations.social_oauth import instagram, social_jobs
from app.integrations.social_oauth.state import consume_state, create_state
from app.main import app
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.enums import ContentType, DataProvenance
from app.models.integration_sync_log import IntegrationSyncLog
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot

CAPTURED = datetime(2026, 10, 10, tzinfo=UTC)


def payload():
    return {
        "metadata": {"provider": "instagram", "instagram_user_id": "123"},
        "authorization": {"permissions": ["instagram_business_basic"], "access_token": "secret"},
        "instagram_api": {
            "provider": "instagram",
            "collection": {"finished_at": CAPTURED.isoformat()},
            "profile": {
                "id": "123",
                "username": "creator",
                "name": "API name",
                "biography": "API bio",
                "followers_count": 100,
                "media_count": 2,
            },
            "media": [
                {
                    "id": str(i),
                    "username": "creator",
                    "caption": "Caption",
                    "hashtags": ["travel"],
                    "timestamp": "2026-10-01T00:00:00Z",
                    "media_type": "VIDEO",
                    "media_product_type": "REELS",
                    "like_count": likes,
                    "comments_count": 0,
                    "insights": {"views": views},
                    "insight_collection": {},
                }
                for i, likes, views in [(1, 0, 0), (2, 10, 100)]
            ],
            "account_insights": {"period": "day", "metrics": {"views": 500}},
        },
    }


def db_fixture(creator_id, account=None, posts=None):
    db = Mock()
    creator = CreatorProfile(
        id=creator_id, display_name="Manual name", audience_summary={"youtube": {"keep": True}}
    )
    db.scalar.side_effect = [creator, account, *(posts or [None, None])]
    added = []

    def add(row):
        if row.id is None:
            row.id = uuid4()
        added.append(row)

    db.add.side_effect = add
    return db, creator, added


def test_persistence_maps_five_tables_and_keeps_known_zero_metrics():
    creator_id = uuid4()
    db, creator, added = db_fixture(creator_id)
    result = adapter.persist_instagram_combined(
        db, creator_id=creator_id, payload=payload(), verified_by_oauth=True
    )
    assert result.content_items_upserted == 2
    account = next(r for r in added if isinstance(r, SocialAccount))
    snapshot = next(r for r in added if isinstance(r, SocialMetricSnapshot))
    assert account.verified_by_oauth and account.token_ciphertext is None
    assert snapshot.average_views == Decimal("50.00")
    assert snapshot.average_likes == Decimal("5.00")
    assert snapshot.engagement_rate == Decimal("0.0500")
    assert snapshot.total_views is None
    assert snapshot.platform_specific["account_insights"]["metrics"]["views"] == 500
    assert snapshot.posts_last_30_days == 2
    assert snapshot.data_provenance == DataProvenance.AUTHORIZED_API
    assert creator.display_name == "Manual name" and creator.bio == "API bio"
    assert creator.audience_summary["youtube"] == {"keep": True}
    assert len([r for r in added if isinstance(r, CreatorContentItem)]) == 2
    assert len([r for r in added if isinstance(r, IntegrationSyncLog)]) == 5
    assert "secret" not in json.dumps(snapshot.platform_specific)
    db.commit.assert_called_once()


@pytest.mark.parametrize("followers", [0, None])
def test_unknown_views_and_undefined_engagement_stay_null(followers):
    data = payload()["instagram_api"]
    data["profile"]["followers_count"] = followers
    for m in data["media"]:
        m["insights"] = {}
    snapshot = adapter._snapshot(SocialAccount(), data["profile"], data["media"], CAPTURED, data)
    assert snapshot.average_views is None and snapshot.median_views is None
    assert snapshot.engagement_rate is None


@pytest.mark.parametrize(
    "kind,product,expected",
    [
        ("VIDEO", "REELS", ContentType.REEL),
        ("VIDEO", "STORY", ContentType.STORY),
        ("VIDEO", "FEED", ContentType.VIDEO),
        ("IMAGE", "FEED", ContentType.POST),
        ("CAROUSEL_ALBUM", "FEED", ContentType.CAROUSEL),
        (None, None, ContentType.OTHER),
    ],
)
def test_media_types(kind, product, expected):
    assert adapter._media_type({"media_type": kind, "media_product_type": product}) == expected


def test_historical_payload_does_not_overwrite_newer_content_or_profile():
    creator_id = uuid4()
    account = SocialAccount(
        id=uuid4(), creator_id=creator_id, last_synced_at=CAPTURED + timedelta(days=1)
    )
    db, creator, _ = db_fixture(creator_id, account)
    result = adapter.persist_instagram_combined(db, creator_id=creator_id, payload=payload())
    assert result.content_items_upserted == 0 and creator.bio is None


def test_ownership_and_conflicting_identity_are_rejected():
    creator_id = uuid4()
    db, _, _ = db_fixture(creator_id, SocialAccount(creator_id=uuid4()))
    with pytest.raises(ValueError, match="another creator"):
        adapter.persist_instagram_combined(db, creator_id=creator_id, payload=payload())
    p = payload()
    p["metadata"]["instagram_user_id"] = "999"
    with pytest.raises(ValueError, match="conflicting"):
        adapter.persist_instagram_combined(Mock(), creator_id=creator_id, payload=p)
    p = payload()
    p["instagram_api"]["media"][0]["username"] = "another"
    with pytest.raises(ValueError, match="different account"):
        adapter.persist_instagram_combined(Mock(), creator_id=creator_id, payload=p)


def test_manual_content_and_profile_values_are_preserved():
    creator_id = uuid4()
    item = CreatorContentItem(
        transcript="Manual transcript",
        brand_entity="Manual brand",
        organic_or_sponsored="SPONSORED",
        metrics_json={"manual": True},
    )
    db, creator, _ = db_fixture(creator_id, posts=[item, None])
    creator.bio = "Edited bio"
    adapter.persist_instagram_combined(db, creator_id=creator_id, payload=payload())
    assert creator.bio == "Edited bio"
    assert item.transcript == "Manual transcript" and item.brand_entity == "Manual brand"
    assert item.organic_or_sponsored == "SPONSORED" and item.metrics_json["manual"]


def test_duplicate_media_missing_likes_and_partial_insights():
    p = payload()
    p["instagram_api"]["media"].append(deepcopy(p["instagram_api"]["media"][0]))
    p["instagram_api"]["account_insights"]["unavailable_metrics"] = [
        {"metric": "demographics", "reason": "secret"}
    ]
    p["instagram_api"]["media"][1].pop("like_count")
    db, _, added = db_fixture(uuid4())
    result = adapter.persist_instagram_combined(db, creator_id=uuid4(), payload=p)
    assert result.content_items_upserted == 2
    assert next(r for r in added if isinstance(r, SocialAccount)).sync_status == "PARTIAL"
    assert next(r for r in added if isinstance(r, SocialMetricSnapshot)).average_likes == 0
    assert all(
        "secret" not in (r.error_detail or "") for r in added if isinstance(r, IntegrationSyncLog)
    )


INSTAGRAM_SAVED_DIR = (
    Path(__file__).resolve().parents[3] / "data/raw/social_connections/instagram/combined"
)


@pytest.mark.parametrize("filename", ["28343405315268585.json", "28627587253541998.json"])
def test_actual_saved_payloads_are_supported(filename):
    # Saved Instagram payloads are personal data and git-ignored (data/raw/README.md).
    path = INSTAGRAM_SAVED_DIR / filename
    if not path.exists():
        pytest.skip(f"local Instagram payload not found: data/raw/.../{filename}")
    p = json.loads(path.read_text(encoding="utf-8"))
    data = p["instagram_api"]
    media = adapter._media(data, data["profile"]["username"])
    snapshot = adapter._snapshot(SocialAccount(), data["profile"], media, CAPTURED, data)
    assert snapshot.sample_size == len(data["media"])
    creator_id = uuid4()
    db, creator, _ = db_fixture(creator_id, posts=[None] * len(media))
    imported = adapter.persist_instagram_combined(db, creator_id=creator_id, payload=p)
    assert imported.content_items_upserted == len(media)
    avatar = data["profile"].get("profile_picture_url")
    if avatar:
        assert creator.profile_image_url == avatar


def test_authorization_carries_creator_id_in_state(monkeypatch):
    monkeypatch.setattr(instagram, "INSTAGRAM_APP_ID", "test-id")
    monkeypatch.setattr(instagram, "INSTAGRAM_OAUTH_REDIRECT_URI", "https://example.com/callback")
    creator_id = uuid4()
    url = instagram.instagram_authorization_url("@creator", creator_id=creator_id)
    state = parse_qs(urlparse(url).query)["state"][0]
    assert consume_state(state, 600).creator_id == creator_id


def test_social_connect_validates_creator_and_callback_queues_id(monkeypatch):
    db = Mock()
    creator_id = uuid4()
    authorize = Mock(return_value="https://example.com/oauth")
    monkeypatch.setattr(social_connect, "instagram_authorization_url", authorize)
    app.dependency_overrides[get_db] = lambda: db
    try:
        client = TestClient(app)
        response = client.get(
            f"/api/v1/integrations/instagram/connect?handle=creator&creator_id={creator_id}"
        )
        assert response.status_code == 200
        authorize.assert_called_once_with("creator", creator_id=creator_id)
        db.get.return_value = None
        assert (
            client.get(
                f"/api/v1/integrations/instagram/connect?handle=creator&creator_id={creator_id}"
            ).status_code
            == 404
        )
    finally:
        app.dependency_overrides.pop(get_db, None)
    monkeypatch.setattr(
        social_connect, "exchange_code_for_token", Mock(return_value={"access_token": "short"})
    )
    monkeypatch.setattr(
        social_connect, "exchange_for_long_lived_token", Mock(return_value={"access_token": "long"})
    )
    monkeypatch.setattr(
        social_connect, "get_profile", Mock(return_value={"id": "123", "username": "creator"})
    )
    monkeypatch.setattr(social_connect, "encrypt_token", Mock(return_value="encrypted"))
    queue = Mock(return_value={"job_id": "job"})
    monkeypatch.setattr(social_connect, "create_job", queue)
    state = create_state("instagram", handle="creator", creator_id=creator_id)
    request = Request(
        {
            "type": "http",
            "scheme": "http",
            "server": ("testserver", 80),
            "path": "/",
            "root_path": "",
            "headers": [],
            "app": app,
        }
    )
    tasks = BackgroundTasks()
    assert (
        social_connect.instagram_callback(request, tasks, code="code", state=state).status_code
        == 200
    )
    assert queue.call_args.args[2]["creator_id"] == str(creator_id)
    assert len(tasks.tasks) == 1
    state = create_state("instagram", handle="wrong", creator_id=creator_id)
    with pytest.raises(HTTPException):
        social_connect.instagram_callback(request, BackgroundTasks(), code="code", state=state)


@pytest.mark.parametrize("with_creator", [True, False])
@pytest.mark.parametrize("import_fails", [False, True])
def test_worker_imports_only_with_creator_and_reports_success(
    monkeypatch, with_creator, import_fails
):
    monkeypatch.setattr(social_jobs, "JOBS", {})
    monkeypatch.setattr(social_jobs, "_sync_job_into_combined", Mock())
    monkeypatch.setattr(social_jobs, "decrypt_token", Mock(return_value="token"))
    p = payload()
    monkeypatch.setattr(instagram, "collect_instagram_data", Mock(return_value=p["instagram_api"]))
    saved = Mock()
    saved.read_text.return_value = json.dumps(p)
    monkeypatch.setattr(instagram, "save_instagram_combined", Mock(return_value=saved))
    db = Mock()
    db.__enter__ = Mock(return_value=db)
    db.__exit__ = Mock(return_value=None)
    monkeypatch.setattr(session, "SessionLocal", Mock(return_value=db))
    importer = Mock(return_value=adapter.InstagramImportResult(uuid4(), uuid4(), 2, uuid4()))
    if import_fails:
        importer.side_effect = RuntimeError("test-only-secret")
    monkeypatch.setattr(adapter, "persist_instagram_combined", importer)
    job = social_jobs.create_job(
        "instagram",
        "creator",
        {
            "instagram_user_id": "123",
            "access_token_encrypted": "test",
            "creator_id": str(uuid4()) if with_creator else None,
        },
    )
    social_jobs.run_job(job["job_id"])
    status = social_jobs.get_job(job["job_id"])
    if with_creator and import_fails:
        assert status["status"] == "failed"
        assert "test-only-secret" not in status["error"]
        assert "database_import" not in status
        db.rollback.assert_called_once()
        return
    assert status["status"] == "completed"
    if with_creator:
        assert status["database_import"]["content_items_upserted"] == 2
        assert importer.call_args.kwargs["verified_by_oauth"] is True
    else:
        importer.assert_not_called()
        assert "no database import" in status["current_step"]


def test_long_signed_profile_picture_url_is_kept():
    # Instagram CDN URLs often pass 500 characters; profile_image_url is TEXT (0021).
    long_url = "https://instagram.example.fbcdn.net/v/pic.jpg?" + "x" * 700
    data = payload()
    data["instagram_api"]["profile"]["profile_picture_url"] = long_url
    creator_id = uuid4()
    db, creator, _ = db_fixture(creator_id)
    adapter.persist_instagram_combined(db, creator_id=creator_id, payload=data)
    assert creator.profile_image_url == long_url
    assert "profile_image_url" not in creator.audience_summary["instagram"]["skipped_profile_fields"]
