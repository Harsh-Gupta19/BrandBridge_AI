"""Monastery "Try a caption" server on the production content runtime v1.1. LOCAL dev tool, not the app API.

    cd backend
    python -m scripts.monastery_caption.server [--bundles DIR] [--encoder DIR] [--port 8790]

(or `npm run monastery:try` in frontend/, which starts it next to the Monastery viewer).

- Loads the three v1.1 bundles and the pinned base e5 ONCE through `BundleRuntime.load` (production code:
  every file, manifest, preprocess config and the encoder's weights hash are checked; any mismatch and it
  refuses to start). Bundles: --bundles, else CONTENT_SHADOW_BUNDLES_DIR, else
  data/content_understanding/bundles_v1_1. Encoder: --encoder, else CONTENT_SHADOW_ENCODER_DIR, else
  .local/output_01/runtime/AC/encoder_*.
- Binds to 127.0.0.1 only; there is no option to change the host. No database, no network calls.
- POST /predict {caption, platform: instagram | youtube, hashtags?} returns the step-by-step trace
  (scripts.monastery_caption.trace_v11); GET /health reports the bundle ids.
- Typed captions are never logged, saved or cached: no access log, validation errors are rewritten without
  the input, failures return a fixed message. Captions are limited to 5,000 characters.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

HOST = "127.0.0.1"
PORT = 8790
MAX_CAPTION = 5000
REPO = Path(__file__).resolve().parents[3]
DEFAULT_BUNDLES = REPO / "data/content_understanding/bundles_v1_1"
ENCODER_GLOB = REPO / ".local/output_01/runtime/AC"

Trace = Callable[[str, str, list[str] | None], dict[str, Any]]


class PredictIn(BaseModel):
    caption: str = Field(min_length=1, max_length=MAX_CAPTION)
    platform: Literal["instagram", "youtube"]
    hashtags: list[str] | None = Field(default=None, max_length=100)


class TraceOut(BaseModel):
    platform: str
    notes: list[str]
    path: list[str]
    steps: list[dict[str, Any]]
    final: dict[str, dict[str, Any]]
    bundles: dict[str, str]


class HealthOut(BaseModel):
    ok: bool
    runtime: str
    bundles: dict[str, str]
    max_caption: int


def create_app(trace: Trace, bundles: dict[str, str]) -> FastAPI:
    """`trace(caption, platform, hashtags)` -> the trace dict; `bundles`: name -> bundle id."""
    app = FastAPI(title="Monastery: try a caption (local, v1.1)", docs_url=None, redoc_url=None,
                  openapi_url=None)
    lock = threading.Lock()  # one caption at a time: bounded memory, nothing shared between calls

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        # never echo the input back (FastAPI's default puts it in the response)
        fields = sorted({".".join(str(x) for x in e.get("loc", [])[1:]) for e in exc.errors()})
        return JSONResponse(status_code=422, content={"detail": "invalid request", "fields": fields})

    @app.exception_handler(Exception)
    async def _failed(_: Request, __: Exception) -> JSONResponse:
        return JSONResponse(status_code=500, content={"detail": "prediction failed"})

    @app.get("/health", response_model=HealthOut)
    def health() -> HealthOut:
        return HealthOut(ok=True, runtime="content bundles v1.1", bundles=bundles, max_caption=MAX_CAPTION)

    @app.post("/predict", response_model=TraceOut)
    def predict(body: PredictIn) -> TraceOut | JSONResponse:
        try:
            with lock:
                out = trace(body.caption, body.platform, body.hashtags)
            return TraceOut(**out)
        except Exception as exc:  # noqa: BLE001 — a fixed message: a traceback could quote the caption
            print(f"predict failed: {type(exc).__name__}", file=sys.stderr, flush=True)
            return JSONResponse(status_code=500, content={"detail": "prediction failed"})

    return app


def default_encoder() -> Path | None:
    env = os.environ.get("CONTENT_SHADOW_ENCODER_DIR")
    if env:
        return Path(env)
    hits = sorted(ENCODER_GLOB.glob("encoder_*"))
    return hits[0] if hits else None


def main(argv: list[str] | None = None) -> None:
    import uvicorn

    from app.ml.inference.content_bundles.bundle import BundleError
    from app.ml.inference.content_bundles.runtime import BundleRuntime
    from scripts.monastery_caption.trace_v11 import trace

    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--bundles", type=Path, default=None,
                   help="folder holding output01 / commercial_intent / language (default: "
                        "CONTENT_SHADOW_BUNDLES_DIR, else data/content_understanding/bundles_v1_1)")
    p.add_argument("--encoder", type=Path, default=None,
                   help="the pinned base e5 folder (default: CONTENT_SHADOW_ENCODER_DIR)")
    p.add_argument("--port", type=int, default=PORT)
    a = p.parse_args(argv)
    bundles = a.bundles or Path(os.environ.get("CONTENT_SHADOW_BUNDLES_DIR") or DEFAULT_BUNDLES)
    encoder = a.encoder or default_encoder()
    if encoder is None:
        raise SystemExit("Set CONTENT_SHADOW_ENCODER_DIR (or --encoder) to the pinned e5 folder.")
    missing = [n for n in ("output01", "commercial_intent", "language") if not (bundles / n).is_dir()]
    if missing:
        raise SystemExit(f"The v1.1 bundles are not in {bundles} (missing: {', '.join(missing)}).")
    try:
        rt = BundleRuntime.load(bundles, encoder)  # checks every hash; refuses on any mismatch
    except BundleError as exc:
        raise SystemExit(f"Refusing to start: {exc}") from None
    print(f"Try a caption (v1.1): bundles verified, listening on http://{HOST}:{a.port}", flush=True)
    uvicorn.run(create_app(lambda c, p_, h: trace(rt, c, p_, h), dict(rt.bundle_ids)),
                host=HOST, port=a.port, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()
