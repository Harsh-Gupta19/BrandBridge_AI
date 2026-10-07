"""Importer contracts: source identity, provenance, rollback and replay."""

import copy
import json
import zipfile
from uuid import UUID

import pytest
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

from app.ingestion.export_reader import read_export
from app.ingestion.reporting import write_report
from app.models import (
    CreatorContentItem,
    CreatorProfile,
    IngestionBatch,
    SocialAccount,
    SocialMetricSnapshot,
    User,
)
from app.services.ingestion_service import import_report


@compiles(JSONB, "sqlite")
def compile_jsonb(type_, compiler, **kw):
    return "JSON"


def export(tmp_path, handles=("alice", "bob"), provenance="PUBLIC_OBSERVABLE", bad=False):
    path = tmp_path / "sample.zip"
    with zipfile.ZipFile(path, "w") as z:
        for handle in handles:
            data = {
                "profile": {"value": {"username": handle, "name": handle, "followers_count": 0}},
                "media": [
                    {
                        "media": {
                            "shortcode": "" if bad else "shared123",
                            "caption": "A caption",
                            "media_type": "IMAGE",
                            "like_count": 0,
                        }
                    }
                ],
            }
            extra = {
                "data_provenance": provenance,
                "verified_by_oauth": False,
                "profile": {
                    "field_evidence": {"username": {"observed_at": "2026-10-03T12:00:00+00:00"}}
                },
            }
            z.writestr(f"dataset/{handle}/creator_data.json", json.dumps(data))
            z.writestr(f"dataset/{handle}/scraper_additional_data.json", json.dumps(extra))
    report = read_export(path, provenance)
    report["uploaded_by"] = "Test uploader"
    return report


@pytest.fixture
def db():
    engine = sa.create_engine("sqlite://")

    @sa.event.listens_for(engine, "connect")
    def functions(connection, record):
        connection.create_function("pg_advisory_xact_lock", 1, lambda key: 0)
        connection.create_function("now", 0, lambda: "2026-10-07 00:00:00")
        connection.execute("PRAGMA foreign_keys=ON")

    tables = [
        User.__table__,
        CreatorProfile.__table__,
        SocialAccount.__table__,
        CreatorContentItem.__table__,
        SocialMetricSnapshot.__table__,
        IngestionBatch.__table__,
    ]
    User.metadata.create_all(engine, tables=tables)
    with Session(engine) as session:
        yield session


def count(db, model):
    return db.scalar(sa.select(sa.func.count()).select_from(model))


def test_dry_run_and_stable_ids_shared_posts(tmp_path):
    report = export(tmp_path)
    assert report["errors"] == []
    assert report["summary"]["unique_posts"] == 1
    assert report["summary"]["post_associations"] == 2
    a, b = report["creators"]
    assert a["id"] != b["id"]
    assert a["posts"][0]["id"] != b["posts"][0]["id"]
    assert "social_metric_snapshots.followers" not in a["missing_fields"]
    assert a["external_account_id"] is None
    assert export(tmp_path)["creators"][0]["id"] == a["id"]
    write_report(report, tmp_path / "report")
    assert (tmp_path / "report" / "creator_missing_fields.csv").exists()
    assert report["database_written"] is False


def test_commit_replay_and_unknowns(db, tmp_path):
    report = export(tmp_path)
    result = import_report(db, report)
    assert result["database_written"] is True
    assert result["actions_this_run"]["creators_created"] == 2
    assert count(db, User) == 0
    assert count(db, CreatorContentItem) == 2
    c = db.scalar(sa.select(CreatorProfile))
    assert c.user_id is None and c.travel_willingness is None
    assert c.is_discoverable is False
    post = db.scalar(sa.select(CreatorContentItem))
    assert post.data_provenance.value == "PUBLIC_OBSERVABLE"
    assert post.metrics_json["like_count"] == 0
    db.rollback()
    repeat = import_report(db, report)
    assert repeat["already_imported"] is True
    assert repeat["database_written"] is False
    assert count(db, CreatorContentItem) == 2
    assert count(db, IngestionBatch) == 1


def test_new_batch_updates_without_duplicates_or_erasing_caption(db, tmp_path):
    report = export(tmp_path)
    import_report(db, report)
    later = copy.deepcopy(report)
    later["source_sha256"] = "a" * 64
    later["creators"][0]["posts"][0]["caption"] = None
    later["creators"][0]["posts"][0]["metrics"]["like_count"] = 10
    result = import_report(db, later)
    assert result["actions_this_run"]["posts_updated"] == 2
    assert count(db, CreatorContentItem) == 2
    p = db.scalar(
        sa.select(CreatorContentItem).where(
            CreatorContentItem.id == UUID(report["creators"][0]["posts"][0]["id"])
        )
    )
    assert p.caption == "A caption" and p.metrics_json["like_count"] == 10


def test_atomic_rollback_on_claimed_creator(db, tmp_path):
    report = export(tmp_path)
    import_report(db, report)
    user = User(email="real@example.com", hashed_password="existing")
    db.add(user)
    db.flush()
    c = db.scalar(
        sa.select(CreatorProfile).where(CreatorProfile.id == UUID(report["creators"][1]["id"]))
    )
    c.user_id = user.id
    db.commit()
    later = copy.deepcopy(report)
    later["source_sha256"] = "b" * 64
    later["creators"][0]["bio"] = "Should roll back"
    with pytest.raises(ValueError, match="claimed profile"):
        import_report(db, later)
    a = db.scalar(
        sa.select(CreatorProfile).where(CreatorProfile.id == UUID(report["creators"][0]["id"]))
    )
    assert a.bio is None
    assert count(db, IngestionBatch) == 1


def test_source_provenance_cannot_be_relabelled(tmp_path):
    export(tmp_path)
    report = read_export(tmp_path / "sample.zip", "SYNTHETIC")
    assert len(report["errors"]) == 2
    report = read_export(tmp_path / "sample.zip", "AUTHORIZED_API")
    assert report["errors"]


def test_invalid_post_blocks_import(db, tmp_path):
    report = export(tmp_path, bad=True)
    assert report["errors"]
    with pytest.raises(ValueError, match="Validation errors"):
        import_report(db, report)
    assert count(db, CreatorProfile) == 0


def test_synthetic_has_separate_identity(tmp_path):
    real = export(tmp_path)
    synthetic = export(tmp_path, provenance="SYNTHETIC")
    assert real["creators"][0]["id"] != synthetic["creators"][0]["id"]


def test_uploader_is_required_and_original_is_preserved(db, tmp_path):
    report = export(tmp_path)
    missing = copy.deepcopy(report)
    missing["uploaded_by"] = " "
    with pytest.raises(ValueError, match="uploader name"):
        import_report(db, missing)
    first = import_report(db, report)
    assert first["uploaded_by"] == "Test uploader"
    report["uploaded_by"] = "Second teammate"
    replay = import_report(db, report)
    assert replay["uploaded_by"] == "Test uploader"
    assert replay["requested_by"] == "Second teammate"
    assert replay["database_written"] is False
