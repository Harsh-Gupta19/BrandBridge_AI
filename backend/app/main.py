from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.errors import CORRELATION_HEADER, register_error_handling
from app.core.logging import configure_logging
from app.schemas.health import HealthResponse
from app.services.health import get_health_status

configure_logging()

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[CORRELATION_HEADER],
)
# Added after CORS, so it is the outer middleware and every response carries the id.
register_error_handling(app)


@app.get("/health", response_model=HealthResponse, tags=["health"])
def health() -> HealthResponse:
    return get_health_status()


app.include_router(api_router, prefix=settings.api_v1_prefix)
