"""Request timing: one log line for every API call that takes at least SLOW_REQUEST_MS.

A plain ASGI middleware (no BaseHTTPMiddleware), so it adds no buffering. It only reads the
method, path and status; query strings, headers and bodies are never logged."""

import logging
import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("app.timing")


class RequestTimingMiddleware:
    def __init__(self, app: ASGIApp, slow_ms: int) -> None:
        self.app = app
        self.slow_ms = slow_ms

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or self.slow_ms <= 0:
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status = 0

        async def send_and_note(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_and_note)
        finally:
            elapsed_ms = (time.perf_counter() - started) * 1000
            if elapsed_ms >= self.slow_ms:
                logger.warning(
                    "slow request %s %s -> %s in %.0f ms",
                    scope.get("method"), scope.get("path"), status, elapsed_ms,
                )
