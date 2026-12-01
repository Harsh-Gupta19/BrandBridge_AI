"""HPC Topic 8 instrumentation (app/core/perf.py): Server-Timing, SQL counting, stages, the JSON
log line, the optional per-statement delay, and that nothing happens when it is off."""

import json
import logging
import time

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from app.core import perf


def _engine(delay_ms: float = 0.0):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    perf.install_sql_hooks(engine, delay_ms=delay_ms)
    return engine


def _app(engine, *, instrumented: bool = True) -> FastAPI:
    app = FastAPI()

    def db():
        with engine.connect() as conn:
            yield conn

    conn_dep = Depends(db)

    @app.get("/items/{item_id}")
    def read(item_id: int, conn=conn_dep) -> dict:  # sync: runs in a worker thread
        for _ in range(3):
            conn.execute(text("select 1"))
        with perf.stage("score"):
            time.sleep(0.01)
        return {"id": item_id}

    @app.get("/async")
    async def read_async() -> dict:
        with perf.stage("encode"):
            pass
        return {}

    if instrumented:
        app.add_middleware(perf.PerfMiddleware)
    return app


def _timing(header: str) -> dict[str, str]:
    return {part.split(";")[0].strip(): part for part in header.split(",")}


def test_server_timing_counts_sql_from_sync_handlers_and_their_dependencies() -> None:
    client = TestClient(_app(_engine()))

    response = client.get("/items/7")

    assert response.status_code == 200
    assert response.json() == {"id": 7}
    timing = _timing(response.headers["server-timing"])
    assert set(timing) == {"app", "db", "score"}
    assert 'desc="3 q"' in timing["db"]
    score_ms = float(timing["score"].split("dur=")[1])
    assert score_ms >= 10


def test_one_json_log_line_per_request_with_the_route_template(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = TestClient(_app(_engine()))

    with caplog.at_level(logging.INFO, logger="brandbridge.perf"):
        client.get("/items/1")
        client.get("/items/2")

    lines = [json.loads(r.getMessage()) for r in caplog.records if r.name == "brandbridge.perf"]
    assert len(lines) == 2
    first = lines[0]
    assert first["route"] == "/items/{item_id}"
    assert first["method"] == "GET"
    assert first["status"] == 200
    assert first["sql_count"] == 3
    assert first["total_ms"] >= first["ttfb_ms"] > 0
    assert "score" in first["stages"]
    assert {"ts", "threads_busy", "loop_lag_ms", "sql_ms"} <= set(first)


def test_requests_do_not_share_counts() -> None:
    client = TestClient(_app(_engine()))

    client.get("/items/1")
    second = _timing(client.get("/items/2").headers["server-timing"])

    assert 'desc="3 q"' in second["db"]


def test_stages_in_async_handlers_and_404s_are_recorded() -> None:
    client = TestClient(_app(_engine()))

    ok = client.get("/async")
    missing = client.get("/nowhere")

    assert "encode" in _timing(ok.headers["server-timing"])
    assert missing.status_code == 404
    assert 'desc="0 q"' in _timing(missing.headers["server-timing"])["db"]


def test_an_unhandled_error_is_logged_as_a_500(caplog: pytest.LogCaptureFixture) -> None:
    app = _app(_engine())

    @app.get("/boom")
    def boom() -> dict:
        raise RuntimeError("pool timed out")

    client = TestClient(app, raise_server_exceptions=False)
    with caplog.at_level(logging.INFO, logger="brandbridge.perf"):
        assert client.get("/boom").status_code == 500

    line = json.loads(next(r.getMessage() for r in caplog.records if r.name == "brandbridge.perf"))
    assert line["status"] == 500
    assert line["route"] == "/boom"


def test_delay_is_added_before_each_statement() -> None:
    client = TestClient(_app(_engine(delay_ms=20)))

    started = time.perf_counter()
    client.get("/items/1")

    assert time.perf_counter() - started >= 3 * 0.020


def test_off_means_no_header_and_stage_is_a_no_op() -> None:
    client = TestClient(_app(_engine(), instrumented=False))

    response = client.get("/items/1")

    assert response.status_code == 200
    assert "server-timing" not in response.headers
    with perf.stage("anything"):  # outside a request: nothing to record, no error
        pass
    assert perf.current() is None


def test_installing_hooks_twice_counts_each_statement_once() -> None:
    engine = _engine()
    perf.install_sql_hooks(engine)
    client = TestClient(_app(engine))

    timing = _timing(client.get("/items/1").headers["server-timing"])

    assert 'desc="3 q"' in timing["db"]


def test_settings_default_to_off() -> None:
    from app.core.config import Settings

    fresh = Settings(_env_file=None)
    assert fresh.perf_instrumentation is False
    assert fresh.perf_db_delay_ms == 0.0
