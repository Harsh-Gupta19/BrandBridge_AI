"""Deterministic Phase4 mixes and identity admission; no model/DB access."""

import hashlib
import json
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest

from app.services.content_aggregate import materialize, summarize
from app.services.content_pipeline import enqueue_after_sync
from app.services.content_scope import account_key, processing_policy
from app.services.output01_shadow import ScopePolicy


def test_independent_denominators_statuses_empty_tags_and_overlapping_iso():
    rows = [
        {
            "01": {"status": "completed", "category": "fashion", "subject_tags": []},
            "02": {"status": "completed", "commercial_intent": "Organic", "confidence_band": "low"},
            "03": {
                "status": "completed",
                "language_group": "Hinglish",
                "script": "Latin",
                "iso_languages": ["hi", "en"],
            },
        },
        {
            "01": {"status": "gated"},
            "02": None,
            "03": {
                "status": "completed",
                "language_group": "Hindi",
                "script": "Devanagari",
                "iso_languages": ["hi"],
            },
        },
        {"01": {"status": "failed"}, "02": {"status": "failed"}, "03": {"status": "gated"}},
    ]
    result = summarize(rows)["outputs"]
    assert result["01"]["category"]["denominator"] == 1
    assert result["01"]["subject_tags"]["known_empty_posts"] == 1
    assert result["02"]["status_counts"] == {"completed": 1, "pending": 1, "failed": 1}
    assert result["03"]["language_group"]["denominator"] == 2
    iso = result["03"]["iso_languages"]["labels"]
    assert {v["id"]: v["percentage"] for v in iso} == {"hi": 100, "en": 50}
    assert result["02"]["high_band_sponsored"]["count"] == 0
    empty = summarize([])["outputs"]["03"]
    assert empty["coverage"] is None and empty["language_group"]["labels"] == []


def test_stale_prediction_and_stale_human_are_not_counted():
    from app.core.output01_inputs import source_input_hash

    item = NS(id=uuid4(), caption="Changed caption", metrics_json={})
    h = source_input_hash(item.caption, {})
    pid = uuid4()
    p = NS(
        id=pid,
        status="completed",
        model_version="m",
        language_group="Hindi",
        script="Devanagari",
        iso_languages=["hi"],
    )
    maps = {"01": {}, "02": {}, "03": {(item.id, h): p}}
    review = NS(
        id=uuid4(),
        prediction_id=None,
        commercial_prediction_id=None,
        language_prediction_id=pid,
        input_hash="old",
        model_version="m",
        head="language_group",
        label_value="English",
    )
    result, _ = materialize(item, maps, {item.id: [review]})
    assert result["03"]["language_group"] == "Hindi"
    review.input_hash = h
    result, _ = materialize(item, maps, {item.id: [review]})
    assert result["03"]["language_group"] == "English" and result["03"]["iso_languages"] == ["en"]
    item.caption = "Edited again"
    result, _ = materialize(item, maps, {item.id: [review]})
    assert result["03"] is None


def test_default_off_enqueuer_does_no_sql(monkeypatch):
    monkeypatch.delenv("CONTENT_PIPELINE_ENABLED", raising=False)
    assert enqueue_after_sync(object(), uuid4()) == {"status": "disabled"}


def test_new_creator_identity_checks_and_oauth_requirement(monkeypatch, tmp_path):
    from app.services import content_scope as module

    known, blocked, new, duplicate, unverified = [str(uuid4()) for _ in range(5)]
    base = ScopePolicy({"allowed_creator_ids": [known], "excluded_creator_ids": [blocked]})
    monkeypatch.setattr(module, "load_policy", lambda: base)
    metadata = {
        "creator_ids": [blocked],
        "user_ids": ["protected-user"],
        "account_hashes": [account_key("YOUTUBE", "protected-account")],
    }
    path = tmp_path / "identity.json"
    raw = json.dumps(metadata).encode()
    path.write_bytes(raw)
    monkeypatch.setenv("CONTENT_ALLOW_NEW_CREATORS", "true")
    monkeypatch.setenv("CONTENT_IDENTITY_EXCLUSIONS", str(path))
    monkeypatch.setenv("CONTENT_IDENTITY_EXCLUSIONS_SHA256", hashlib.sha256(raw).hexdigest())
    rows = [
        NS(
            id=new,
            user_id="new-user",
            is_active=True,
            platform="YOUTUBE",
            external_account_id="new-account",
            verified_by_oauth=True,
        ),
        NS(
            id=duplicate,
            user_id="another-user",
            is_active=True,
            platform="YOUTUBE",
            external_account_id="protected-account",
            verified_by_oauth=True,
        ),
        NS(
            id=unverified,
            user_id="u",
            is_active=True,
            platform="INSTAGRAM",
            external_account_id="x",
            verified_by_oauth=False,
        ),
    ]
    monkeypatch.setattr(
        module, "ContentAnalysisRepository", lambda db: NS(identity_rows=lambda: rows)
    )
    policy = processing_policy(object())
    assert new in policy.creators and duplicate in policy.excluded_creators
    assert unverified not in policy.creators
    path.write_text("{}")
    with pytest.raises(ValueError, match="mismatch"):
        processing_policy(object())
