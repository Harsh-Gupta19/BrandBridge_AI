"""One ML step of a flow, run in the worker environment (torch + sentence-transformers).

run_flow.py stays in backend/.venv (the API environment, no torch, as the API image) and starts
this file with C:\\bb_t5_runtimes\\worker_py312 for the steps that production runs in the worker
image or as operator scripts, each a fresh process there too:

    worker_tick            scripts.content_intelligence worker --watch --once (Output01/02/03)
    search_creator <id>    search vector for one creator (documents_for + index)
    clusters <id>          ContentClusterService.rebuild(creator)
    search_rebuild         SearchIndexService.rebuild() (scripts/search_index.py rebuild path)
    embed_pending          KnowledgeService.embed_pending() (guideline chunks without a vector)

The environment comes from the parent: the clone's DATABASE_URL (already guarded), the fake LLM,
local model paths, PIPELINE_RUN_ID and PIPELINE_PARENT_SPAN_ID (spans nest under the parent's
flow.step and go to profiles/spans/<run_id>.<pid>.jsonl). The root .env stays hidden during the
app import, exactly as in the parent. The last stdout line is the step's JSON result.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

STARTED_TS = time.time()  # wall clock: comparable with the parent's spawn time
sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness as H  # noqa: E402


def _run(step: str, arg: str | None, warm: bool = False) -> Any:
    from app.database.session import SessionLocal

    if step == "worker_tick":
        from scripts import content_intelligence as ci

        captured: list[str] = []
        result = ci.main(["worker", "--watch", "--once"], ci.Deps(out=captured.append))
        return {"outcomes": result.get("outcomes"),
                "tick_log": [json.loads(x) for x in captured if x.startswith("{")][:2]}
    if step in ("search_creator", "search_rebuild"):
        from app.ai.embeddings.search_encoder import E5SearchEncoder
        from app.core.config import settings
        from app.schemas.search import SearchKind
        from app.services.search import SearchIndexService

        with SessionLocal() as db:
            if warm:  # the warm worker's encoder: loaded once per process
                from scripts import content_intelligence as ci

                encoder = ci._warm_search_encoder()
            else:
                encoder = E5SearchEncoder(settings.search_model_path)
            service = SearchIndexService(db, encoder)
            if step == "search_rebuild":
                return service.rebuild()
            from uuid import UUID

            docs = SearchIndexService.documents_for(db, {(SearchKind.CREATOR, UUID(arg))})
            return service.index(docs)
    if step == "clusters":
        from uuid import UUID

        from app.ml.inference.content_encoder import PinnedContentEncoder
        from app.services.content_clusters import ContentClusterService

        with SessionLocal() as db:
            if warm:
                from scripts import content_intelligence as ci

                content_encoder = ci._warm_content_encoder()
            else:
                content_encoder = PinnedContentEncoder.from_env()
            return ContentClusterService(db, content_encoder, role="passage").rebuild(UUID(arg))
    if step == "embed_pending":
        from app.services.knowledge import KnowledgeService, default_encoder

        with SessionLocal() as db:
            encoder = default_encoder()
            if encoder is None:
                raise H.HarnessError("no encoder in the worker environment")
            return {"embedded": KnowledgeService(db, encoder).embed_pending()}
    raise H.HarnessError(f"unknown ML step {step}")


def _peak_rss_mb() -> float | None:
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "baseline"))
        from run_search import peak_rss_mb

        return peak_rss_mb()
    except Exception:
        return None


def serve() -> int:
    """T5_WORKER_WARM: one long-lived worker process for a whole flow run. Imports once, keeps
    the content worker's runtimes (Output01 model, Output02/03 child interpreters) and the
    encoders loaded, and answers one JSON request per stdin line ({"step", "arg"}) with one
    {"ok", "result", "seconds"} line; {"step": "shutdown"} ends it. worker_tick runs
    content_intelligence.tick (with T5_WORKER_WARM the creator search vectors and clusters are
    refreshed in the same tick)."""
    env = H.Env(os.environ["DATABASE_URL"], Path(os.environ["T5_RUN_DIR"]),
                os.environ["LLM_BASE_URL"])
    from hpc.profiling import spans

    t0 = time.perf_counter()
    with spans.span("flow.ml_process", step="serve", python=sys.version.split()[0]) as sp:
        with spans.span("flow.ml_import"):
            H.import_app(env)
            import sentence_transformers  # noqa: F401  (before the frozen clock, as main())
            import torch  # noqa: F401

            from hpc.t5 import instrument
            from hpc.t5.checks.common import frozen_date
            from hpc.t5.flows import win_compat

            instrument.apply(force=True)
            win_compat.apply()
            spans.configure(enabled=True)
        from scripts import content_intelligence as ci

        args = ci.parser().parse_args(["worker", "--watch"])
        log: list[str] = []
        deps = ci.Deps(out=log.append)
        runtimes = ci._runtimes()
        import_s = time.perf_counter() - t0
        spawn = os.environ.get("T5_SPAWN_TS")
        sp.set(interpreter_start_s=round(STARTED_TS - float(spawn), 3) if spawn else None)
        print(json.dumps({"ready": True, "import_s": round(import_s, 3),
                          "interpreter_start_s": sp.attrs.get("interpreter_start_s")
                          if hasattr(sp, "attrs") else None}), flush=True)
        requests = 0
        try:
            for line in sys.stdin:
                req = json.loads(line)
                if req.get("step") == "shutdown":
                    break
                requests += 1
                t = time.perf_counter()
                with spans.span("flow.ml_request", step=req["step"]), \
                        frozen_date(date.fromisoformat(os.environ["T5_AS_OF"])):
                    if req["step"] == "worker_tick":
                        rep_ = ci.tick(args, deps, runtimes)
                        out = {"outcomes": rep_.get("outcomes"), "warm": rep_.get("warm")}
                    else:
                        out = _run(req["step"], req.get("arg"), warm=True)
                spans.flush()
                print(json.dumps({"ok": True, "result": out,
                                  "seconds": round(time.perf_counter() - t, 3)}, default=str),
                      flush=True)
        finally:
            getattr(runtimes, "close", lambda: None)()
    spans.flush()
    print(json.dumps({"stopped": True, "requests": requests, "peak_rss_mb": _peak_rss_mb()}),
          flush=True)
    return 0


def main(argv: list[str]) -> int:
    if argv and argv[0] == "--serve":
        return serve()
    step, arg = argv[0], (argv[1] if len(argv) > 1 else None)
    env = H.Env(os.environ["DATABASE_URL"], Path(os.environ["T5_RUN_DIR"]),
                os.environ["LLM_BASE_URL"])
    from hpc.profiling import spans

    with spans.span("flow.ml_process", step=step, python=sys.version.split()[0]) as sp:
        with spans.span("flow.ml_import"):
            H.import_app(env)
            # Import the ML stack before the frozen clock starts: importing torch under
            # freezegun overflows the native stack on Windows (exit 0xC00000FD). The worker
            # imports these at start-up in production too, so the cost stays in this span.
            import sentence_transformers  # noqa: F401
            import torch  # noqa: F401

            from hpc.t5 import instrument
            from hpc.t5.checks.common import frozen_date
            from hpc.t5.flows import win_compat

            instrument.apply(force=True)
            win_compat.apply()
            spans.configure(enabled=True)
        with frozen_date(date.fromisoformat(os.environ["T5_AS_OF"])):
            out = _run(step, arg)
        spawn = os.environ.get("T5_SPAWN_TS")
        sp.set(interpreter_start_s=round(STARTED_TS - float(spawn), 3) if spawn else None)
    spans.flush()
    print(json.dumps({"ok": True, "result": out}, default=str), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
