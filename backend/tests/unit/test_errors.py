"""One error shape for every HTTP error, and a correlation id on every response."""

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core import errors
from app.main import app as main_app


class Body(BaseModel):
    name: str


def _app() -> FastAPI:
    app = FastAPI()
    errors.register_error_handling(app)

    @app.get("/http/{code}")
    def http_error(code: int):
        headers = {"WWW-Authenticate": "Bearer"} if code == 401 else None
        raise HTTPException(code, f"plain message {code}", headers=headers)

    @app.get("/domain/{kind}")
    def domain_error(kind: str):
        raise {
            "notfound": errors.NotFoundError("Campaign not found."),
            "conflict": errors.ConflictError(),
            "forbidden": errors.ForbiddenError(),
            "auth": errors.AuthError(),
            "invalid": errors.ValidationError(),
            "bad": errors.DomainError(),
        }[kind]

    @app.post("/validate")
    def validate(body: Body):
        return body

    @app.get("/boom")
    def boom():
        raise RuntimeError("internal detail: password=hunter2")

    @app.get("/ok")
    def ok():
        return {"ok": True}

    return app


client = TestClient(_app(), raise_server_exceptions=False)


def _assert_shape(response, status, code):
    assert response.status_code == status
    body = response.json()
    assert set(body["error"]) == {"code", "message", "correlation_id"}
    assert body["error"]["code"] == code
    assert body["error"]["message"]
    assert body["error"]["correlation_id"] == response.headers[errors.CORRELATION_HEADER]
    assert "detail" in body  # kept for existing clients (frontend apiError.ts)
    return body


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (400, "BAD_REQUEST"),
        (401, "UNAUTHENTICATED"),
        (403, "FORBIDDEN"),
        (404, "NOT_FOUND"),
        (409, "CONFLICT"),
    ],
)
def test_http_exceptions_use_the_error_shape(status, code):
    body = _assert_shape(client.get(f"/http/{status}"), status, code)
    assert body["error"]["message"] == f"plain message {status}"
    assert body["detail"] == f"plain message {status}"


def test_http_exception_headers_are_kept():
    assert client.get("/http/401").headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize(
    ("kind", "status", "code"),
    [
        ("notfound", 404, "NOT_FOUND"),
        ("conflict", 409, "CONFLICT"),
        ("forbidden", 403, "FORBIDDEN"),
        ("auth", 401, "UNAUTHENTICATED"),
        ("invalid", 422, "VALIDATION_ERROR"),
        ("bad", 400, "BAD_REQUEST"),
    ],
)
def test_domain_errors_map_to_status(kind, status, code):
    body = _assert_shape(client.get(f"/domain/{kind}"), status, code)
    if kind == "notfound":
        assert body["error"]["message"] == "Campaign not found."


def test_request_validation_is_422_and_keeps_the_field_list():
    body = _assert_shape(client.post("/validate", json={}), 422, "VALIDATION_ERROR")
    assert body["detail"][0]["loc"] == ["body", "name"]


def test_unexpected_errors_are_500_without_internal_details(caplog):
    response = client.get("/boom")
    body = _assert_shape(response, 500, "INTERNAL_ERROR")
    assert "hunter2" not in response.text
    assert body["error"]["correlation_id"] in caplog.text


def test_unknown_route_404_uses_the_shape():
    _assert_shape(client.get("/nope"), 404, "NOT_FOUND")


def test_incoming_correlation_id_is_echoed():
    response = client.get("/http/404", headers={"X-Correlation-ID": "abc-123"})
    assert response.headers["X-Correlation-ID"] == "abc-123"
    assert response.json()["error"]["correlation_id"] == "abc-123"


def test_success_responses_get_a_generated_id():
    response = client.get("/ok")
    assert response.status_code == 200
    assert len(response.headers["X-Correlation-ID"]) == 32


def test_unsafe_incoming_ids_are_replaced():
    response = client.get("/ok", headers={"X-Correlation-ID": "bad id with spaces"})
    assert response.headers["X-Correlation-ID"] != "bad id with spaces"


def test_main_app_is_wired():
    main = TestClient(main_app)
    response = main.get("/api/v1/does-not-exist", headers={"X-Correlation-ID": "main-1"})
    assert response.status_code == 404
    assert response.json()["error"]["correlation_id"] == "main-1"
    assert response.headers["X-Correlation-ID"] == "main-1"
