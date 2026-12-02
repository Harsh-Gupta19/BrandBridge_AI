import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.database import work_session
from app.main import app
from app.services import health as health_service

client = TestClient(app)


@pytest.fixture
def databases(monkeypatch):
    state = {"work": True, "freeze": True, "encoder": True}
    monkeypatch.setattr(work_session, "ping_work_db", lambda: state["work"])
    monkeypatch.setattr(work_session, "ping_freeze_db", lambda: state["freeze"])
    monkeypatch.setattr(health_service, "search_encoder_available", lambda: state["encoder"])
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
        "search_encoder": "ok",
    }


def test_health_reports_a_missing_search_model_and_stays_200(databases) -> None:
    databases.update(encoder=False)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["search_encoder"] == "down"


def test_search_encoder_check_needs_the_pinned_snapshot(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(health_service.settings, "search_model_path", tmp_path / "missing")
    assert health_service.search_encoder_available() is False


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


# ---- run 3 (FIX 3): readiness waits for the RAG warm-up --------------------------------


@pytest.mark.parametrize(("state", "code"), [("off", 200), ("warming", 503), ("ready", 200),
                                             ("keyword_only", 200)])
def test_ready_is_503_only_while_rag_warms_up(monkeypatch, state, code) -> None:
    from app.services import knowledge_api

    monkeypatch.setitem(knowledge_api.RAG_STATE, "rag", state)
    response = client.get("/health/ready")
    assert (response.status_code, response.json()) == (code, {"rag": state})


def test_warm_up_marks_ready_or_keyword_only(monkeypatch) -> None:
    from app.services import knowledge_api

    class Encoder:
        def query(self, _text):
            return [0.0]

    monkeypatch.setattr(knowledge_api.settings, "rag_llm_enabled", False)
    monkeypatch.setattr(knowledge_api, "default_encoder", lambda: Encoder())
    knowledge_api.warm_up()
    assert knowledge_api.RAG_STATE["rag"] == "ready"
    monkeypatch.setattr(knowledge_api, "default_encoder", lambda: None)
    knowledge_api.warm_up()
    assert knowledge_api.RAG_STATE["rag"] == "keyword_only"
