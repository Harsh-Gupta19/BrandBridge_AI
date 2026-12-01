"""Parameter ledger and diffs for Topic 8 runs (reads runs/<run_id>/parameters.json).

    python3 hpc/t8/params.py ledger                 # rebuild hpc/t8/parameters_ledger.csv
    python3 hpc/t8/params.py diff <run_a> <run_b>   # every parameter that differs, a -> b

The ledger keeps one row per run with the parameters an experiment may change (server, pool,
encoder, load, flags, tuning settings) plus the hash of the full parameters.json, so the final
report can show how each parameter moved from the baseline to the final configuration. It holds
no secrets and no account ids. Standard library only.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNS = HERE / "runs"
LEDGER = HERE / "parameters_ledger.csv"

# Settings worth a column: anything that can change speed, memory or the work done per request.
TUNING = [
    "db_pool_size", "db_max_overflow", "db_pool_timeout_seconds", "db_prepared_statements",
    "embed_threads", "search_semantic_floor", "rag_top_k", "rag_candidates", "rag_llm_enabled",
    "rag_llm_timeout_seconds", "rag_llm_max_retries", "rag_llm_concurrency", "rag_cache_ttl_seconds",
    "llm_timeout_seconds", "llm_max_retries", "ai_chain_timeout_seconds", "ai_chain_max_retries",
    "ai_explanation_cache_seconds", "recommendation_top_n", "recommendation_top_k",
    "creator_side_gate", "matching_generate_timeout_seconds", "matching_store_per_campaign",
    "matching_store_per_creator", "matching_live_cache_seconds", "access_token_expire_minutes",
]
# Volatile or identifying fields left out of diffs.
SKIP = {"run_id", "captured_at", "parameters_sha256", "variant", "git.dirty",
        "settings_non_default",  # derived: each real change already shows as its own line
        "encoder.model_path", "settings.search_model_path"}


def flatten(obj, prefix: str = "") -> dict[str, object]:
    out: dict[str, object] = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(flatten(v, f"{prefix}{k}."))
    elif isinstance(obj, list):
        out[prefix[:-1]] = json.dumps(obj)
    else:
        out[prefix[:-1]] = obj
    return out


def load(run: str) -> dict:
    path = Path(run)
    path = path if path.is_dir() else RUNS / run
    return json.loads((path / "parameters.json").read_text())


def row(p: dict) -> dict[str, object]:
    s, srv, db, enc, load_ = p["settings"], p["server"], p["database"], p["encoder"], p["load"]
    r: dict[str, object] = {
        "run_id": p["run_id"], "experiment": p["experiment"], "variant": p["variant"],
        "shape": p["shape"], "git_sha": (p.get("git") or {}).get("sha", "")[:12],
        "git_dirty": (p.get("git") or {}).get("dirty"),
        "hardware": (p.get("hardware") or {}).get("label"),
        "cpu": (p.get("hardware") or {}).get("cpu"), "cores": (p.get("hardware") or {}).get("cores"),
        "uvicorn_workers": srv["uvicorn_workers"], "threadpool_limit": srv["threadpool_limit"],
        "pool_size": db["engine"].get("pool_size"), "max_overflow": db["engine"].get("max_overflow"),
        "pool_timeout_s": db["engine"].get("pool_timeout"),
        "db_delay_ms": db["perf_db_delay_ms"], "pg_version": db["postgres"].get("server_version"),
        "pg_max_connections": db["postgres"].get("max_connections"),
        "pg_server_arch": db["postgres"].get("server_binary_arch", "x86_64 (Rosetta)"),
        "pg_preload": db["postgres"].get("shared_preload_libraries", "(none)"),
        "profile": p.get("profile", "none"), "pg_stats": p.get("pg_stats", False),
        "encoder_backend": enc.get("backend"), "encoder_device": enc.get("device"),
        "encoder_threads": enc.get("torch_threads"),
        "encoder_revision": (enc.get("revision_pinned") or "")[:8],
        "load_steps": json.dumps(load_.get("steps")), "step_s": load_.get("step_s"),
        "warmup_s": load_.get("warmup_s"), "think_time_s": json.dumps(load_.get("think_time_s")),
        "seed": load_.get("seed"), "mock_llm_delay_s": p["mock_llm"].get("delay_s"),
    }
    for k, v in sorted(p["flags"].items()):
        r[f"flag_{k}"] = v
    for k in TUNING:
        r[k] = s.get(k)
    r["perf_flags"] = ";".join(f"{k}={v}" for k, v in sorted(s.items())
                               if k.startswith("perf_") and k not in ("perf_instrumentation",
                                                                      "perf_db_delay_ms"))
    r["parameters_sha256"] = p["parameters_sha256"][:16]
    return r


def ledger() -> int:
    rows = [row(json.loads(f.read_text())) for f in sorted(RUNS.glob("*/parameters.json"))]
    if not rows:
        print("no runs with parameters.json")
        return 1
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with LEDGER.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    print(f"{LEDGER.relative_to(HERE.parents[1])}: {len(rows)} runs, {len(fields)} columns")
    return 0


def diff(a: str, b: str) -> int:
    fa, fb = flatten(load(a)), flatten(load(b))
    changed = [(k, fa.get(k, "<absent>"), fb.get(k, "<absent>")) for k in sorted({*fa, *fb})
               if k not in SKIP and fa.get(k, "<absent>") != fb.get(k, "<absent>")]
    print(f"{len(changed)} parameter(s) differ: {Path(a).name} -> {Path(b).name}")
    for k, va, vb in changed:
        print(f"  {k}: {va} -> {vb}")
    return 0


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["ledger"]:
        raise SystemExit(ledger())
    if args[:1] == ["diff"] and len(args) == 3:
        raise SystemExit(diff(args[1], args[2]))
    sys.exit(__doc__)
