"""POST /ml/category-probe on SQLite with a fake encoder: gating, auth, errors, a result.

pytest tests/unit/test_category_probe_api.py
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pgvector.sqlalchemy import VECTOR
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  (registers every mapper)
from app.ai.embeddings.encoder import EMBEDDING_DIMENSIONS, EncoderUnavailableError
from app.api.deps import get_current_user
from app.api.v1.endpoints import ml_probes
from app.core.config import settings
from app.database.base import Base
from app.database.session import get_db
from app.models.creator_profile import CreatorProfile
from app.models.creator_representation import CreatorRepresentation
from app.models.user import User
from app.services import category_probe
from app.services.category_probe import CategoryProbeService

TABLES = {"users", "creator_profiles", "creator_representations"}


@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(_type, _compiler, **_kwargs):
    return "JSON"


@compiles(VECTOR, "sqlite")
def compile_vector_sqlite(_type, _compiler, **_kwargs):
    return "TEXT"


def axis(i: int) -> list[float]:
    v = [0.0] * EMBEDDING_DIMENSIONS
    v[i] = 1.0
    return v


class KeywordEncoder:
    """Food words -> axis 0, phone words -> axis 1, otherwise a mix. Deterministic."""

    name = "fake/keyword"
    dimensions = EMBEDDING_DIMENSIONS

    def encode(
        self, texts: Sequence[str], *, kind: str = "passage", batch_size: int = 64
    ) -> list[list[float]]:
        out = []
        for text in texts:
            lower = text.lower()
            v = [0.0] * EMBEDDING_DIMENSIONS
            v[0] = 1.0 if any(w in lower for w in ("dosa", "recipe", "खाना")) else 0.1
            v[1] = 1.0 if any(w in lower for w in ("phone", "camera")) else 0.1
            norm = math.sqrt(sum(x * x for x in v))
            out.append([x / norm for x in v])
        return out


@pytest.fixture()
def session_factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def add_now(connection, _record) -> None:
        connection.create_function(
            "now", 0, lambda: datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
        )

    tables = [t for name, t in Base.metadata.tables.items() if name in TABLES]
    Base.metadata.create_all(engine, tables=tables)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with factory() as db:
        for name, categories, vector in (
            ("Zayka Ka Tadka", ["food"], axis(0)),
            ("AI cooking", ["food", "lifestyle"], axis(0)),
            ("Mr. Phone Hindi", ["tech"], axis(1)),
        ):
            user = User(email=f"{name}@x.io", hashed_password="x", is_active=True, status="ACTIVE")
            db.add(user)
            db.flush()
            profile = CreatorProfile(
                user_id=user.id,
                display_name=name,
                categories=categories,
                completeness_score=Decimal("1"),
            )
            db.add(profile)
            db.flush()
            db.add(
                CreatorRepresentation(
                    creator_id=profile.id,
                    representation_version="fake/src-v2",
                    encoder_name="fake/keyword",
                    source_text=name,
                    overall_embedding=vector,
                    is_current=True,
                )
            )
        db.commit()
    category_probe._INDEX_CACHE.clear()
    yield factory
    engine.dispose()


def make_client(
    session_factory: sessionmaker[Session], *, encoder_factory=KeywordEncoder, authed: bool = True
) -> TestClient:
    def override_get_db() -> Iterator[Session]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    api = FastAPI()
    api.include_router(ml_probes.router, prefix="/api/v1")
    api.dependency_overrides[get_db] = override_get_db
    api.dependency_overrides[ml_probes.get_category_probe_service] = lambda: CategoryProbeService(
        session_factory(), encoder_factory=encoder_factory
    )
    if authed:
        api.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id="u", roles=[])
    return TestClient(api)


@pytest.fixture()
def probes_on(monkeypatch) -> None:
    monkeypatch.setattr(settings, "enable_ml_probes", True)


def test_probe_is_404_unless_enabled(session_factory, monkeypatch) -> None:
    monkeypatch.setattr(settings, "enable_ml_probes", False)
    client = make_client(session_factory)
    response = client.post("/api/v1/ml/category-probe", json={"text": "masala dosa recipe"})
    assert response.status_code == 404


def test_probe_needs_a_signed_in_user(session_factory, probes_on) -> None:
    client = make_client(session_factory, authed=False)
    response = client.post("/api/v1/ml/category-probe", json={"text": "masala dosa recipe"})
    assert response.status_code == 401


def test_probe_returns_categories_neighbours_and_the_cleaned_text(
    session_factory, probes_on
) -> None:
    client = make_client(session_factory)
    response = client.post(
        "/api/v1/ml/category-probe",
        json={"text": "Aaj ka masala dosa recipe 🔥 #homecooking https://x.co", "neighbours": 2},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["embedded_text"] == "Aaj ka masala dosa recipe homecooking"
    assert body["index_size"] == 3
    assert body["by_vote"][0]["category"] == "food"
    assert body["by_centroid"][0]["category"] == "food"
    assert sum(s["score"] for s in body["by_vote"]) == pytest.approx(1.0)
    assert [n["display_name"] for n in body["neighbours"]] == ["AI cooking", "Zayka Ka Tadka"]
    assert body["neighbours"][0]["categories"] == ["food", "lifestyle"]
    assert 0 < body["neighbours"][0]["similarity"] <= 1

    tech = client.post("/api/v1/ml/category-probe", json={"text": "New phone camera test"})
    assert tech.json()["by_vote"][0]["category"] == "tech"


def test_probe_rejects_text_with_nothing_to_read(session_factory, probes_on) -> None:
    client = make_client(session_factory)
    response = client.post("/api/v1/ml/category-probe", json={"text": "🔥🔥🔥🔥"})
    assert response.status_code == 400
    assert "nothing to analyse" in response.json()["detail"]
    assert client.post("/api/v1/ml/category-probe", json={"text": "ab"}).status_code == 422


def test_probe_is_503_when_the_encoder_cannot_load(session_factory, probes_on) -> None:
    def broken() -> KeywordEncoder:
        raise EncoderUnavailableError("sentence-transformers is not installed")

    client = make_client(session_factory, encoder_factory=broken)
    response = client.post("/api/v1/ml/category-probe", json={"text": "masala dosa recipe"})
    assert response.status_code == 503
    assert "model isn't available" in response.json()["detail"]
