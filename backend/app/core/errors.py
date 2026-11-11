"""DomainError hierarchy, the correlation id, and one error body for every HTTP error.

Every error response looks like::

    {"error": {"code": "NOT_FOUND", "message": "Campaign not found.", "correlation_id": "..."},
     "detail": "Campaign not found."}

``error`` is the contract. ``detail`` is FastAPI's original field, kept so existing clients
(frontend/src/services/apiError.ts reads it, including the 422 field list) keep working.

Layer rule: services raise ``DomainError`` subclasses; only this module maps them to HTTP status
codes. Routes that already translate errors to ``HTTPException`` get the same body.
Messages are plain language; details of unexpected errors go to the log only.
"""

from __future__ import annotations

import logging
import re
import uuid
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("app.errors")

CORRELATION_HEADER = "X-Correlation-ID"
_VALID_CORRELATION_ID = re.compile(r"^[A-Za-z0-9._:\-]{1,128}$")

ERROR_CODES: dict[int, str] = {
    status.HTTP_400_BAD_REQUEST: "BAD_REQUEST",
    status.HTTP_401_UNAUTHORIZED: "UNAUTHENTICATED",
    status.HTTP_403_FORBIDDEN: "FORBIDDEN",
    status.HTTP_404_NOT_FOUND: "NOT_FOUND",
    status.HTTP_409_CONFLICT: "CONFLICT",
    422: "VALIDATION_ERROR",
    status.HTTP_500_INTERNAL_SERVER_ERROR: "INTERNAL_ERROR",
}
_DEFAULT_MESSAGES: dict[int, str] = {
    status.HTTP_400_BAD_REQUEST: "The request could not be processed.",
    status.HTTP_401_UNAUTHORIZED: "Please sign in.",
    status.HTTP_403_FORBIDDEN: "You are not allowed to do this.",
    status.HTTP_404_NOT_FOUND: "Not found.",
    status.HTTP_409_CONFLICT: "This conflicts with the current state.",
    422: "Some fields are missing or invalid.",
    status.HTTP_500_INTERNAL_SERVER_ERROR: "Something went wrong on our side. Please try again.",
}


class DomainError(Exception):
    """Base for business-rule errors raised by services."""

    status_code = status.HTTP_400_BAD_REQUEST

    def __init__(self, message: str | None = None) -> None:
        self.message = message or _DEFAULT_MESSAGES[self.status_code]
        super().__init__(self.message)


class ValidationError(DomainError):
    status_code = 422


class AuthError(DomainError):
    status_code = status.HTTP_401_UNAUTHORIZED


class ForbiddenError(DomainError):
    status_code = status.HTTP_403_FORBIDDEN


class NotFoundError(DomainError):
    status_code = status.HTTP_404_NOT_FOUND


class ConflictError(DomainError):
    status_code = status.HTTP_409_CONFLICT


# --- correlation id ---------------------------------------------------------------------------


def correlation_id_of(request: Request) -> str:
    """The request's correlation id (set by CorrelationIdMiddleware)."""
    value = getattr(request.state, "correlation_id", None)
    return value or _new_correlation_id()


def _new_correlation_id() -> str:
    return uuid.uuid4().hex


class CorrelationIdMiddleware:
    """Read X-Correlation-ID (or make one), keep it on request.state, echo it on every response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = None
        for name, value in scope.get("headers", []):
            if name.decode("latin-1").lower() == CORRELATION_HEADER.lower():
                incoming = value.decode("latin-1").strip()
                break
        correlation_id = (
            incoming if incoming and _VALID_CORRELATION_ID.match(incoming) else _new_correlation_id()
        )
        # scope["state"] is shared with request.state, including in the 500 handler.
        scope.setdefault("state", {})["correlation_id"] = correlation_id

        async def send_with_header(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (k, v)
                    for k, v in message.get("headers", [])
                    if k.decode("latin-1").lower() != CORRELATION_HEADER.lower()
                ]
                headers.append((CORRELATION_HEADER.encode("latin-1"), correlation_id.encode()))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_header)


# --- error body -------------------------------------------------------------------------------


def error_response(
    request: Request,
    status_code: int,
    message: str,
    *,
    detail: Any = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    correlation_id = correlation_id_of(request)
    body = {
        "error": {
            "code": ERROR_CODES.get(status_code, f"HTTP_{status_code}"),
            "message": message,
            "correlation_id": correlation_id,
        },
        "detail": message if detail is None else detail,
    }
    response_headers = dict(headers or {})
    response_headers[CORRELATION_HEADER] = correlation_id
    return JSONResponse(jsonable_encoder(body), status_code=status_code, headers=response_headers)


async def _http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    detail = exc.detail
    message = detail if isinstance(detail, str) and detail else _DEFAULT_MESSAGES.get(
        exc.status_code, "The request could not be processed."
    )
    return error_response(
        request, exc.status_code, message, detail=detail, headers=getattr(exc, "headers", None)
    )


async def _validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    return error_response(request, 422, _DEFAULT_MESSAGES[422], detail=exc.errors())


async def _domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
    return error_response(request, exc.status_code, exc.message)


async def _unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception(
        "Unhandled error on %s %s (correlation_id=%s)",
        request.method,
        request.url.path,
        correlation_id_of(request),
    )
    return error_response(
        request, status.HTTP_500_INTERNAL_SERVER_ERROR, _DEFAULT_MESSAGES[500]
    )


def register_error_handling(app: FastAPI) -> None:
    """Install the correlation-id middleware and the error handlers on ``app``."""
    app.add_middleware(CorrelationIdMiddleware)
    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)
    app.add_exception_handler(RequestValidationError, _validation_handler)
    app.add_exception_handler(DomainError, _domain_error_handler)
    app.add_exception_handler(Exception, _unexpected_error_handler)
