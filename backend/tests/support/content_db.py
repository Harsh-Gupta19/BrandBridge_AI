"""In-memory SQLite database with the content-intelligence tables, for unit tests.

The 0015 "one current row" unique indexes are partial on PostgreSQL only, so they are recreated
with the same WHERE for SQLite. The shared worker advisory lock and the exclusive watch lock are
PostgreSQL-only; tests record their calls in session.info["locks"] instead.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.core import content_policy as policy
from app.database.base import Base
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.enums import Platform, UserRole
from app.models.model_version import ModelVersion
from app.models.social_account import SocialAccount
from app.models.user import User
from app.models.user_role import UserRoleRow
from app.repositories.content_intelligence_repo import ContentIntelligenceRepository
from tests.support.content_worker_stubs import TASKS, VERSIONS

TABLES = ["users", "user_roles", "creator_profiles", "brand_profiles", "social_accounts", "creator_content_items",
          "model_versions", "content_item_predictions", "content_item_embeddings",
          "content_item_human_labels", "creator_representations", "creator_content_clusters",
          "social_metric_snapshots"]  # the cluster rebuild reads followers for engagement
PARTIAL_UNIQUE = [
    ("uq_item_pred_current", "content_item_predictions",
     "content_item_id, output_type, model_version_id"),
    ("uq_item_emb_current", "content_item_embeddings",
     "content_item_id, model_version_id, embedding_role"),
    ("uq_item_label_current", "content_item_human_labels", "content_item_id, field, input_hash"),
]


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(_type, _compiler, **_kw):
    return "JSON"


def open_session(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def add_now(connection, _record):
        connection.create_function("now", 0, lambda: datetime.now(UTC).isoformat())

    Base.metadata.create_all(engine, tables=[Base.metadata.tables[t] for t in TABLES])
    with engine.begin() as connection:
        for name, table, columns in PARTIAL_UNIQUE:
            connection.exec_driver_sql(f"DROP INDEX {name}")
            connection.exec_driver_sql(
                f"CREATE UNIQUE INDEX {name} ON {table} ({columns}) WHERE is_current = 1")
    locks: list[str] = []
    monkeypatch.setattr(ContentIntelligenceRepository, "hold_worker_lock",
                        lambda self: locks.append("hold"))
    monkeypatch.setattr(ContentIntelligenceRepository, "release_worker_lock",
                        lambda self: locks.append("release"))
    # The exclusive watch lock: free unless a test sets session.info["watch_lock_taken"].
    monkeypatch.setattr(ContentIntelligenceRepository, "try_watch_lock",
                        lambda self: not self.db.info.get("watch_lock_taken")
                        and (locks.append("watch") or True))
    monkeypatch.setattr(ContentIntelligenceRepository, "release_watch_lock",
                        lambda self: locks.append("unwatch"))
    session = Session(engine)
    session.info["locks"] = locks
    return engine, session


def register(db, *types, **overrides):
    rows = {}
    for t in types:
        rows[t] = ModelVersion(
            id=uuid4(), model_version=overrides.get(t, VERSIONS[t]), algorithm="stub",
            feature_version="output01_preprocess_v1", trained_at=datetime.now(UTC), task=TASKS[t],
            status="candidate", taxonomy_version="1.1-draft", encoder_name=policy.ENCODER_NAME,
            encoder_revision=policy.ENCODER_REVISION)
        db.add(rows[t])
    db.commit()
    return rows


def user(db, *roles):
    row = User(id=uuid4(), email=f"{uuid4().hex}@example.test", hashed_password="x",
               roles=[UserRoleRow(role=r) for r in roles])
    db.add(row)
    db.flush()
    return row


def creator(db, captions, platform=Platform.INSTAGRAM):
    owner = user(db, UserRole.CREATOR)
    profile = CreatorProfile(id=uuid4(), user_id=owner.id, display_name="Stub Creator")
    db.add(profile)
    db.flush()
    account = SocialAccount(id=uuid4(), profile_id=profile.id, profile_kind="CREATOR",
                            platform=platform, handle="stub", external_account_id=uuid4().hex,
                            data_provenance="CREATOR_PROVIDED")
    db.add(account)
    db.flush()
    items = [CreatorContentItem(id=uuid4(), creator_id=profile.id, social_account_id=account.id,
                                caption=c, data_provenance="CREATOR_PROVIDED",
                                metrics_json={"hashtags": ["#home"]}) for c in captions]
    db.add_all(items)
    db.commit()
    return profile, items
