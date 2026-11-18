import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.database import work_session
from app.main import app

client = TestClient(app)


@pytest.fixture
def databases(monkeypatch):
    state = {"work": True, "freeze": True}
    monkeypatch.setattr(work_session, "ping_work_db", lambda: state["work"])
    monkeypatch.setattr(work_session, "ping_freeze_db", lambda: state["freeze"])
    return state


@pytest.mark.parametrize("path", ["/health", "/api/v1/health"])
def test_health_reports_both_databases(databases, path) -> None:
    response = client.get(path)

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "brandbridge-api",
        "work_db": "ok",
        "freeze_db": "ok",
    }


@pytest.mark.parametrize(("work", "freeze"), [(False, True), (True, False), (False, False)])
def test_health_is_still_200_when_a_database_is_down(databases, work, freeze) -> None:
    databases.update(work=work, freeze=freeze)

    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["work_db"] == ("ok" if work else "down")
    assert body["freeze_db"] == ("ok" if freeze else "down")


def test_ping_without_a_url_is_down() -> None:
    assert work_session.ping(None) is False


def test_ping_an_unreachable_database_is_down_and_does_not_raise() -> None:
    # Port 9 (discard) on localhost: nothing listens there, so the connection is refused.
    url = SecretStr("postgresql+psycopg://nobody:not-a-secret@127.0.0.1:9/none")
    assert work_session.ping(url) is False


def test_work_session_needs_a_configured_url(monkeypatch) -> None:
    monkeypatch.setattr(work_session.settings, "work_database_url", None)
    work_session.get_work_engine.cache_clear()
    try:
        with pytest.raises(work_session.WorkDatabaseNotConfiguredError):
            work_session.get_work_engine()
    finally:
        work_session.get_work_engine.cache_clear()
