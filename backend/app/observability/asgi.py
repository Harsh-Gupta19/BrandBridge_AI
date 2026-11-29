"""ASGI middleware that opens one step trace per HTTP request (HPC Topic 2, P1).

Added in ``app.main`` only when ``HPC_STEP_PROFILING=1``. Each request gets a trace named
``"<METHOD> <route template>"`` (``POST /api/v1/knowledge/ask``, ``GET /api/v1/creators/{id}``),
and the response carries its id in ``X-Step-Trace-Id`` so a client (``hpc/t2/bench.py``) can
join its own timings to the server's steps.

A plain ASGI class rather than ``BaseHTTPMiddleware``: it adds almost nothing per request and
keeps the route in the same context, so FastAPI copies the open trace into the worker thread of
sync ``def`` routes.
"""

from __future__ import annotations

from typing import Any

from app.observability import steps

HEADER = steps.TRACE_HEADER.lower().encode("latin-1")


class StepTraceMiddleware:
    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http" or not steps.enabled():
            await self.app(scope, receive, send)
            return
        method = scope.get("method", "")
        with steps.trace(f"{method} {scope.get('path', '')}", kind="http") as found:
            async def send_with_header(message: dict[str, Any]) -> None:
                if message["type"] == "http.response.start" and found is not None:
                    found.attrs["status"] = message.get("status")
                    headers = [*message.get("headers", []),
                               (HEADER, found.trace_id.encode("latin-1"))]
                    message = {**message, "headers": headers}
                await send(message)

            try:
                await self.app(scope, receive, send_with_header)
            finally:
                route = getattr(scope.get("route"), "path", None)
                if found is not None and route:
                    found.path = f"{method} {template_path(scope.get('path', ''), route)}"


def template_path(path: str, route: str) -> str:
    """The full route template of ``path``. A route inside an included router only knows its
    own part (``/knowledge/ask``), so the outer prefix is taken from the real path:
    ``/api/v1/knowledge/ask`` + ``/knowledge/ask`` → ``/api/v1/knowledge/ask``."""
    real = [part for part in path.split("/") if part]
    own = [part for part in route.split("/") if part]
    if ":path}" in route or len(own) > len(real):
        return route  # a parameter spanning several segments: keep what the route knows
    prefix = real[: len(real) - len(own)]  # the segments the outer routers added
    return "/" + "/".join(prefix + own)
