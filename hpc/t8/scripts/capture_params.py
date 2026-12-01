"""Record every parameter a Topic 8 run's API ran with, in runs/<run_id>/parameters.json.

    backend/.venv/bin/python hpc/t8/scripts/capture_params.py hpc/t8/runs/<run_id>

Runs in the backend's virtualenv with the same environment run.py gives the API (config.yaml
api.env + the run's flags + a local DATABASE_URL), so ``Settings`` resolves exactly as it did in
the API, including values that come from the repo's .env. Nothing connects to the API's database;
the Postgres server settings are read from the local template database with SHOW.

Secrets are never written: a secret field becomes "<set>" or "<empty>", and credentials are
removed from URLs. Re-running for the same run overwrites the file with the same content as long
as the code, .env and config are unchanged, so it can be captured after a run finishes.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import sys
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parents[1]  # hpc/t8
ROOT = HERE.parents[1]
BACKEND = ROOT / "backend"

# Names that hold secrets: *_key, *_secret, *_password, *_token (not *_tokens, token_expire...).
SECRET_NAME = re.compile(r"(^|_)(key|secret|password|token)$|secret|password", re.IGNORECASE)
PACKAGES = ["fastapi", "starlette", "uvicorn", "anyio", "pydantic", "pydantic-settings",
            "SQLAlchemy", "psycopg", "numpy", "torch", "sentence-transformers", "transformers",
            "onnxruntime", "tokenizers", "langchain-core", "langchain-openai", "langgraph",
            "orjson", "uvloop", "httptools"]


def _redact_url(value: str) -> str:
    from sqlalchemy.engine import make_url

    try:
        url = make_url(value)
    except Exception:  # noqa: BLE001 - not a URL
        return value
    if url.password is not None:
        url = url.set(password="***")
    return url.render_as_string(hide_password=True)


def _clean(name: str, value):
    from pydantic import SecretStr

    if isinstance(value, SecretStr):
        return "<set>" if value.get_secret_value().strip() else "<empty>"
    if SECRET_NAME.search(name):
        return "<set>" if value not in (None, "") else "<empty>"
    if isinstance(value, str) and "://" in value:
        return _redact_url(value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (set, tuple)):
        return sorted(value) if isinstance(value, set) else list(value)
    return value


def _version(pkg: str) -> str | None:
    try:
        return metadata.version(pkg)
    except metadata.PackageNotFoundError:
        return None


def _postgres(cfg: dict) -> dict:
    import psycopg

    names = ["server_version", "max_connections", "shared_buffers", "work_mem",
             "effective_cache_size", "random_page_cost", "jit", "max_parallel_workers_per_gather",
             "statement_timeout", "shared_preload_libraries", "pg_stat_statements.track",
             "auto_explain.log_min_duration"]
    out = {}
    with psycopg.connect(dbname=cfg["template_db"], host=cfg["pg_host"], autocommit=True) as conn:
        for n in names:
            out[n] = conn.execute(f"SHOW {n}").fetchone()[0]
        try:
            import subprocess

            bindir = subprocess.run(["pg_config", "--bindir"], capture_output=True, text=True,
                                    check=True).stdout.strip()
            arch = subprocess.run(["file", "-b", f"{bindir}/postgres"], capture_output=True,
                                  text=True, check=True).stdout.strip()
            out["server_binary_arch"] = "x86_64 (Rosetta)" if "x86_64" in arch else arch
        except (OSError, subprocess.CalledProcessError):
            out["server_binary_arch"] = None
        out["extensions"] = dict(conn.execute(
            "select extname, extversion from pg_extension order by 1").fetchall())
    return out


def _load(base: dict, meta: dict) -> dict:
    """Load shape actually used: config.yaml, then the T8_* overrides recorded in meta.json."""
    o = meta.get("load_overrides") or {}
    load = {**base, "shape": meta["shape"], "tags": meta.get("tags", ""),
            "fixtures_sha256": meta.get("fixtures_sha256")}
    if "T8_STEPS" in o:
        load["steps"] = [int(x) for x in o["T8_STEPS"].split(",")]
    for env, key in (("T8_STEP_S", "step_s"), ("T8_WARMUP_S", "warmup_s")):
        if env in o:
            load[key] = int(o[env])
    if "T8_SOAK_S" in o:
        load["soak"] = {**load["soak"], "seconds": int(o["T8_SOAK_S"])}
    load["overrides"] = o
    return load


def main(run_dir: Path) -> int:
    meta = json.loads((run_dir / "meta.json").read_text())
    cfg = yaml.safe_load((HERE / "config.yaml").read_text())

    api_env = {k: str(v) for k, v in cfg["api"]["env"].items()}
    if api_env.get("SEARCH_MODEL_PATH") and not Path(api_env["SEARCH_MODEL_PATH"]).is_absolute():
        api_env["SEARCH_MODEL_PATH"] = str(ROOT / api_env["SEARCH_MODEL_PATH"])
    os.environ.update(api_env)
    os.environ.update({k: str(v) for k, v in meta["flags"].items()})
    os.environ["DATABASE_URL"] = (f"postgresql+psycopg://{os.environ.get('USER', '')}"
                                  f"@/{cfg['run_db']}?host={cfg['pg_host']}")
    os.chdir(BACKEND)
    sys.path.insert(0, str(BACKEND))

    from app.core import content_policy
    from app.core.config import Settings, settings
    from app.database.engine_options import engine_options

    defaults = Settings.model_construct()
    effective = {name: _clean(name, getattr(settings, name)) for name in Settings.model_fields}
    non_default = sorted(n for n in Settings.model_fields
                         if getattr(settings, n) != getattr(defaults, n, object()))
    set_by_run = sorted({*api_env, *meta["flags"], "DATABASE_URL"})

    import anyio
    from anyio.to_thread import current_default_thread_limiter

    async def _limit() -> float:
        return current_default_thread_limiter().total_tokens

    # The API applies PERF_THREADPOOL_LIMIT at startup (E4); otherwise AnyIO's default.
    threadpool = settings.perf_threadpool_limit or anyio.run(_limit)

    encoder: dict = {"backend": os.environ.get("SEARCH_ENCODER_BACKEND", "torch"),
                     "name": content_policy.ENCODER_NAME,
                     "revision_pinned": content_policy.ENCODER_REVISION,
                     "model_path": str(settings.search_model_path or "")}
    try:
        import torch

        from app.ai.embeddings.search_encoder import embed_threads

        encoder["torch_threads"] = embed_threads(settings.embed_threads)
        mps = bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_available())
        encoder["device"] = ("cuda" if torch.cuda.is_available() else "mps" if mps else "cpu")
        encoder["device_note"] = ("sentence-transformers picks this device automatically; "
                                  "Azure B1 is cpu only")
    except Exception as exc:  # noqa: BLE001
        encoder["error"] = type(exc).__name__

    engine = {k: v for k, v in engine_options(settings).items() if k != "connect_args"}
    engine["prepared_statements"] = "connect_args" not in engine_options(settings)

    params = {
        "run_id": meta["run_id"],
        "captured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "experiment": meta["experiment"], "variant": meta["variant"], "shape": meta["shape"],
        "git": meta.get("git"),
        "hardware": meta.get("hardware"),
        "server": {
            "uvicorn_workers": meta.get("workers", 1),
            "threadpool_limit": threadpool,
            "handlers": "sync def run in the threadpool",
            "uvloop": _version("uvloop") is not None,
            "httptools": _version("httptools") is not None,
            "python": platform.python_version(),
            "python_arch": platform.machine(),
        },
        "database": {
            "engine": engine,
            "perf_db_delay_ms": settings.perf_db_delay_ms,
            "template_db": cfg["template_db"],
            "alembic_head": meta.get("alembic_head"),
            "data_manifest_sha256": meta.get("data_manifest_sha256"),
            "postgres": _postgres(cfg),
        },
        "encoder": encoder,
        "load": _load(cfg["load"], meta),
        "profile": meta.get("profile", "none"),
        "pg_stats": meta.get("pg_stats", False),
        "mock_llm": cfg["mock_llm"],
        "flags": meta["flags"],
        "settings_set_by_run": set_by_run,
        "settings_non_default": non_default,
        "settings": effective,
        "versions": {p: _version(p) for p in PACKAGES},
        "config_sha256": meta.get("config_sha256"),
    }
    params["parameters_sha256"] = hashlib.sha256(
        json.dumps({k: v for k, v in params.items() if k not in ("captured_at",)},
                   sort_keys=True, default=str).encode()).hexdigest()
    body = json.dumps(params, indent=1, default=str)
    (run_dir / "parameters.json").write_text(body + "\n")
    print(f"{run_dir.name}: parameters.json ({len(effective)} settings, "
          f"{len(non_default)} non-default)")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    raise SystemExit(main(Path(sys.argv[1]).resolve()))
