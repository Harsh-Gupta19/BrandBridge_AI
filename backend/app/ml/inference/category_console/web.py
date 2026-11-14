"""Standalone FastAPI console. Does not import the application's main/settings/DB."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from app.ml.training.category_classification.config import REPO

from .service import ConsoleService
from .storage import MAX_FILE_BYTES, Store


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PredictionRequest(Strict):
    candidates: list[str] = Field(min_length=1, max_length=5)
    device: Literal["auto", "cpu", "mps"] = "cpu"
    scenario: Literal["original_23", "reduced_12", "reduced_11"] = "original_23"
    batch_size: int = Field(default=1, ge=1, le=4)
    caption: str | None = Field(default=None, max_length=20000)
    csv_data: str | None = Field(default=None, max_length=2097152)
    caption_column: str | None = None
    id_column: str | None = None


class PreviewRequest(Strict):
    csv_data: str = Field(max_length=2097152)
    caption_column: str
    id_column: str | None = None


class ReviewRequest(Strict):
    row_id: str
    scenario_id: Literal["original_23", "reduced_12", "reduced_11"]
    preferred_category: str | None = None
    ambiguous: bool = False
    insufficient_information: bool = False
    outside_intended_taxonomy: bool = False
    note: str = Field(default="", max_length=4000)
    reviewer: str = Field(default="", max_length=100)


class Envelope(BaseModel):
    # Heterogeneous per-candidate state and result records have method-specific optional fields.
    data: dict[str, Any]


def create_app(service: ConsoleService | None = None) -> FastAPI:
    service = service or ConsoleService(
        Store(REPO / "experiments/category_classification/outputs/inspection_sessions")
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        service.restart_worker()

    app = FastAPI(
        title="Local Category Inspection",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.console = service

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        host = request.url.hostname
        origin = request.headers.get("origin")
        allowed = {
            f"http://127.0.0.1:{request.url.port or 80}",
            f"http://localhost:{request.url.port or 80}",
        }
        if host not in {"127.0.0.1", "localhost", "testserver"} or (
            origin and origin not in allowed
        ):
            return JSONResponse(
                {"detail": "This console accepts local same-origin requests only"}, status_code=403
            )
        if int(request.headers.get("content-length", "0")) > 3 * 1024 * 1024:
            return JSONResponse({"detail": "Request exceeds the local 3 MB limit"}, status_code=413)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"
        )
        return response

    @app.exception_handler(ValueError)
    async def invalid(request: Request, error: ValueError):
        return JSONResponse({"detail": str(error)}, status_code=400)

    static = Path(__file__).parent / "static"
    app.mount("/static", StaticFiles(directory=static), name="static")

    @app.get("/")
    def home():
        return FileResponse(static / "index.html")

    @app.get("/api/catalog", response_model=Envelope)
    def catalog():
        return {"data": service.inventory()}

    @app.post("/api/columns", response_model=Envelope)
    def columns(payload: PreviewRequest):
        import csv
        import io

        if len(payload.csv_data.encode("utf-8")) > MAX_FILE_BYTES:
            raise ValueError(f"CSV exceeds the configured {MAX_FILE_BYTES} byte limit")
        names = next(csv.reader(io.StringIO(payload.csv_data.lstrip("\ufeff"))), [])
        if not names or len(set(names)) != len(names):
            raise ValueError("CSV needs unique column headers")
        return {"data": {"columns": names}}

    @app.post("/api/preview", response_model=Envelope)
    def preview(payload: PreviewRequest):
        return {
            "data": service.preview_csv(payload.csv_data, payload.caption_column, payload.id_column)
        }

    @app.post("/api/sessions", response_model=Envelope)
    def submit(payload: PredictionRequest):
        return {"data": service.submit(**payload.model_dump())}

    @app.get("/api/sessions/{key}", response_model=Envelope)
    def results(key: str, scenario: str = "original_23"):
        return {"data": service.results(key, scenario)}

    @app.post("/api/sessions/{key}/cancel", response_model=Envelope)
    def cancel(key: str):
        return {"data": service.cancel(key)}

    @app.post("/api/worker/restart", response_model=Envelope)
    def restart():
        return {"data": service.restart_worker()}

    @app.post("/api/sessions/{key}/reviews", response_model=Envelope)
    def review(key: str, payload: ReviewRequest):
        return {"data": service.review(key, payload.model_dump())}

    @app.get("/api/sessions/{key}/export/{kind}")
    def export(key: str, kind: str, scenario: str = "original_23"):
        body, media = service.export(key, scenario, kind)
        return Response(
            body,
            media_type=media,
            headers={"Content-Disposition": f'attachment; filename="{kind}"'},
        )

    return app
