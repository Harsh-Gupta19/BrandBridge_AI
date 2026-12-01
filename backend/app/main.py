import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.errors import CORRELATION_HEADER, register_error_handling
from app.core.logging import configure_logging
from app.schemas.health import HealthResponse
from app.services.health import get_health_status

configure_logging()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    if settings.perf_threadpool_limit is not None:  # Topic 8 E4; default AnyIO's 40
        from anyio.to_thread import current_default_thread_limiter

        current_default_thread_limiter().total_tokens = settings.perf_threadpool_limit
    # Ask-your-documents: load the encoder and build the chat client once in the
    # background, so startup isn't held up and the first question doesn't pay for them
    # (docs/rag/README.md §16).
    if settings.rag_enabled:
        from app.services.knowledge_api import RAG_STATE, warm_up

        RAG_STATE["rag"] = "warming"  # before the thread starts: /health/ready waits for it
        threading.Thread(target=warm_up, name="rag-warm-up", daemon=True).start()
    if settings.ai_client_cache and (settings.ai_chains_enabled or settings.ai_workflow_enabled):
        from app.ai.chains.base import warm_up as warm_up_chains  # HPC P9 O1

        threading.Thread(target=warm_up_chains, name="chain-warm-up", daemon=True).start()
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    lifespan=lifespan,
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
if settings.hpc_step_profiling:
    # HPC Topic 2 step profiler: one trace per request (off by default, zero cost when off).
    from app.observability import db as hpc_db
    from app.observability.asgi import StepTraceMiddleware

    hpc_db.install()  # count DB round trips per request and per step
    app.add_middleware(StepTraceMiddleware)

if settings.perf_instrumentation:
    # HPC Topic 8 test bed only (app/core/perf.py). Added last, so it is the outermost
    # middleware and times everything, including the error handlers.
    from app.core.perf import PerfMiddleware, install_sql_hooks
    from app.database.session import engine

    delay_ms = settings.perf_db_delay_ms if settings.app_env != "production" else 0.0
    install_sql_hooks(engine, delay_ms=delay_ms)
    app.add_middleware(PerfMiddleware)


@app.get("/health", response_model=HealthResponse, tags=["health"])
def health() -> HealthResponse:
    return get_health_status()


@app.get("/health/ready", tags=["health"])
def ready(response: Response) -> dict[str, str]:
    """Readiness (run 3, FIX 3): 503 while the RAG warm-up loads E5 and the chat client,
    200 once it is done (or RAG is off). Point a platform health check here so traffic waits
    for the encoder; /health stays a plain liveness check."""
    from app.services.knowledge_api import RAG_STATE

    if RAG_STATE["rag"] == "warming":
        response.status_code = 503
    return {"rag": RAG_STATE["rag"]}


app.include_router(api_router, prefix=settings.api_v1_prefix)
