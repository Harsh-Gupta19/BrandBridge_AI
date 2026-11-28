""""Try a caption": a LOCAL server over the bundles' loader (D197). Research tool, not the app API.

    python -m app.ml.training.content_understanding.bundles.server \
        [--bundles ../data/content_understanding/bundles_v1] [--encoder <pinned e5>] [--port 8790]

(or `npm run monastery:try`, which starts it next to the Monastery viewer).

- Binds to 127.0.0.1 only; there is no option to change the host.
- Loads the three bundles ONCE at start-up through `bundles.predict.Pipeline`, which checks every
  file, manifest, record, preprocess config and encoder hash; on any mismatch it refuses to start.
- POST /predict {caption, platform: instagram | youtube, hashtags?} returns the same trace format
  as `example_trace` in snapshot v10 (preprocessing steps, raw top-3 per component, rules, T,
  raw vs calibrated confidence, τ and abstain, the 7 final labels). GET /health reports the bundles.
- Typed captions are never logged, saved or cached: no access log, no request bodies in errors
  (validation errors are rewritten without the input), nothing written to disk. Captions are
  limited to 5,000 characters.
"""

import argparse
import os
import sys
import threading
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.ml.training.content_understanding.bundles.assemble import BUNDLES, LOCAL

HOST = "127.0.0.1"
PORT = 8790
MAX_CAPTION = 5000
NOTES = [
    "Your caption, run through the selected pipeline (bundles v1, record v1) on this machine.",
    "Nothing you type is logged, saved or cached.",
]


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
    bundles: dict[str, str]
    max_caption: int


def default_encoder() -> Path | None:
    env = os.environ.get("OUTPUT01_ENCODER_DIR")
    if env:
        return Path(env)
    hits = sorted((LOCAL.parents[1] / ".local/output_01/runtime/AC").glob("encoder_*"))
    return hits[0] if hits else None


def create_app(pipeline) -> FastAPI:
    """`pipeline`: a loaded `bundles.predict.Pipeline` (or a test double with predict / bundles)."""
    from app.ml.training.content_understanding.experiments.phase10 import example_trace as ET

    app = FastAPI(
        title="Monastery: try a caption (local)", docs_url=None, redoc_url=None, openapi_url=None
    )
    lock = threading.Lock()  # one caption at a time: bounded memory, no shared state between calls
    ids = {n: m["bundle_id"] for n, m in pipeline.bundles.items()}

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        # never echo the input back (FastAPI's default puts it in the response)
        fields = sorted({".".join(str(x) for x in e.get("loc", [])[1:]) for e in exc.errors()})
        return JSONResponse(
            status_code=422, content={"detail": "invalid request", "fields": fields}
        )

    @app.exception_handler(Exception)
    async def _failed(_: Request, __: Exception) -> JSONResponse:
        return JSONResponse(status_code=500, content={"detail": "prediction failed"})

    @app.get("/health", response_model=HealthOut)
    def health() -> HealthOut:
        return HealthOut(ok=True, bundles=ids, max_caption=MAX_CAPTION)

    @app.post("/predict", response_model=TraceOut)
    def predict(body: PredictIn) -> TraceOut | JSONResponse:
        try:
            with lock:
                out = pipeline.predict(
                    body.caption, platform=body.platform.upper(), stored_hashtags=body.hashtags
                )
            trace = ET.build_trace(
                out, caption=body.caption, platform=body.platform.upper(), notes=NOTES
            )
            return TraceOut(**trace)
        except Exception as exc:  # noqa: BLE001 — 500 without a traceback (it could quote the caption)
            print(f"predict failed: {type(exc).__name__}", file=sys.stderr, flush=True)
            return JSONResponse(status_code=500, content={"detail": "prediction failed"})

    return app


def main(argv=None) -> None:
    import uvicorn

    from app.ml.training.content_understanding.bundles.check import load
    from app.ml.training.content_understanding.bundles.predict import BundleError

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundles", type=Path, default=LOCAL / "bundles_v1")
    p.add_argument(
        "--encoder",
        type=Path,
        default=None,
        help="pinned e5 folder (default: OUTPUT01_ENCODER_DIR)",
    )
    p.add_argument("--port", type=int, default=PORT)
    a = p.parse_args(argv)
    encoder = a.encoder or default_encoder()
    if encoder is None:
        raise SystemExit("set OUTPUT01_ENCODER_DIR (or --encoder) to the pinned e5 folder")
    missing = [n for n in BUNDLES if not (a.bundles / n).exists()]
    if missing:
        raise SystemExit(f"bundles not found in {a.bundles}: {missing}")
    try:
        pipe = load(encoder, a.bundles)  # checks every hash; refuses on any mismatch
    except BundleError as exc:
        raise SystemExit(f"refusing to start: {exc}") from None
    print(f"Try a caption: bundles verified, listening on http://{HOST}:{a.port}", flush=True)
    uvicorn.run(create_app(pipe), host=HOST, port=a.port, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()
