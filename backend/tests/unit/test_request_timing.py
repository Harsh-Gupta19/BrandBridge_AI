import logging
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.timing import RequestTimingMiddleware


def _client(slow_ms: int) -> TestClient:
    app = FastAPI()
    app.add_middleware(RequestTimingMiddleware, slow_ms=slow_ms)

    @app.get("/ping")
    def ping() -> dict[str, str]:
        time.sleep(0.01)
        return {"ok": "yes"}

    return TestClient(app)


def test_logs_a_call_at_or_over_the_threshold_without_the_query(caplog):
    with caplog.at_level(logging.WARNING, logger="app.timing"):
        response = _client(1).get("/ping?secret=abc")
    assert response.status_code == 200
    line = " ".join(r.getMessage() for r in caplog.records)
    assert "GET /ping -> 200" in line
    assert "secret" not in line


def test_off_when_zero(caplog):
    with caplog.at_level(logging.WARNING, logger="app.timing"):
        _client(0).get("/ping")
    assert not caplog.records
