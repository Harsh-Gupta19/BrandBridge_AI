"""Baseline pre-flight: is the machine idle and is everything frozen? Writes one JSON file.

    backend/.venv/Scripts/python hpc/t5/baseline/preflight.py --out hpc/t5/reports/data/baseline_preflight.json
    (DATABASE_URL = the throwaway; guard.py checks it; never printed)

Checks (any failure -> exit 1, "ok": false, the run must not start):
- no other heavy job: python processes whose command line matches the harness markers
  (generate-all, guideline, RAG eval, pytest, ...); docker: only bb-t5-throwaway running;
- CPU load over 30 s (psutil, 1 s samples): mean must be < 10 %;
- git: no tracked file changed, and no untracked file outside the baseline's own tooling and
  outputs (hpc/t5/baseline/, hpc/t5/reports/, profiles/), which are listed and hashed;
Recorded (not gated): power source, Windows power scheme, HEAD SHA, data manifest SHA (from
the workload pin; recomputing it is P0's manifest.py), schema fingerprint (sha256 over
information_schema.columns, same formula as sync_main_pr63.md), workload_pin sha256, Alembic
version, pg_stat_statements state.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

T5 = Path(__file__).resolve().parents[1]
REPO = T5.parents[1]
sys.path[:0] = [str(T5 / "flows"), str(T5 / "db")]

CPU_LIMIT_PCT = 10.0


def sh(*cmd: str) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=120).stdout.strip()


def cpu_load(seconds: int = 30) -> dict:
    import psutil

    psutil.cpu_percent(interval=None)
    samples = [psutil.cpu_percent(interval=1) for _ in range(seconds)]
    return {"seconds": seconds, "mean_pct": round(sum(samples) / len(samples), 2),
            "max_pct": max(samples), "samples": samples}


def power() -> dict:
    import psutil

    bat = psutil.sensors_battery()
    scheme = sh("powercfg", "/getactivescheme")
    name = scheme.split("(", 1)[1].rstrip(")") if "(" in scheme else scheme
    return {"source": "battery present: " + ("AC (plugged in)" if bat.power_plugged
                                             else "BATTERY") if bat else "AC (no battery)",
            "battery_pct": getattr(bat, "percent", None), "windows_power_scheme": name}


def schema_fingerprint(url: str) -> dict:
    from sqlalchemy import create_engine, text

    e = create_engine(url)
    try:
        with e.connect() as c:
            v = c.execute(text("select version_num from alembic_version")).scalar()
            rows = c.execute(text(
                "select table_name,column_name,data_type,coalesce(character_maximum_length,-1),"
                "is_nullable from information_schema.columns where table_schema='public' "
                "order by 1,2")).all()
            ext = [r[0] for r in c.execute(text("select extname from pg_extension"))]
            spl = c.execute(text("show shared_preload_libraries")).scalar()
    finally:
        e.dispose()
    return {"alembic": v, "columns": len(rows),
            "schema_sha256": hashlib.sha256(json.dumps([list(r) for r in rows]).encode())
            .hexdigest(),
            "extensions": ext, "shared_preload_libraries": spl,
            "pg_stat_statements": "pg_stat_statements" in spl and sh(
                "docker", "exec", "bb-t5-throwaway", "psql", "-U", "postgres", "-At", "-d",
                "postgres", "-c", "SELECT count(*) FROM pg_extension WHERE extname = "
                "'pg_stat_statements'") == "1",
            "pg_stat_statements_db": "postgres (cluster-wide stats; not created in the "
                                     "template, so its schema stays unchanged)"}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--cpu-seconds", type=int, default=30)
    a = p.parse_args()

    from guard import assert_safe_db  # type: ignore[import-not-found]
    from harness import other_jobs

    url = os.environ.get("DATABASE_URL", "")
    assert_safe_db(url)
    pin_path = T5 / "flows" / "workload_pin.json"
    pin = json.loads(pin_path.read_text(encoding="utf-8"))
    jobs = other_jobs()
    containers = [x for x in sh("docker", "ps", "--format", "{{.Names}}").splitlines() if x]
    dirty = sh("git", "-C", str(REPO), "status", "--porcelain", "--untracked-files=all")
    # Tracked files must be unchanged. Untracked files are allowed only for the baseline's own
    # tooling and its outputs (committed with the baseline); they are listed and hashed.
    lines = dirty.splitlines() if dirty else []
    # The one tracked change allowed: the pyinstrument pin the baseline added for item c.
    allowed_tracked = {"hpc/t5/requirements-t5-app.txt"}
    tracked_changes = [x for x in lines if not x.startswith("??")
                       and x.split(maxsplit=1)[-1] not in allowed_tracked]
    untracked = [x[3:] for x in lines if x.startswith("??")]
    stray = [x for x in untracked if not x.startswith(("hpc/t5/baseline/", "hpc/t5/reports/",
                                                       "profiles/"))]
    tooling = sorted(x for x in untracked if x.startswith("hpc/t5/baseline/") and x.endswith(".py"))
    tooling_sha = hashlib.sha256(b"".join((REPO / x).read_bytes() for x in tooling)).hexdigest()
    cpu = cpu_load(a.cpu_seconds)
    out = {
        "ts_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "machine": {"cpu": platform.processor(), "os": platform.platform(),
                    "python": platform.python_version()},
        "other_jobs": jobs, "docker_running": containers,
        "cpu_load": cpu, "power": power(),
        "git": {"head": sh("git", "-C", str(REPO), "rev-parse", "HEAD"),
                "branch": sh("git", "-C", str(REPO), "branch", "--show-current"),
                "clean": not tracked_changes and not stray,
                "tracked_changes": tracked_changes, "stray_untracked": stray,
                "baseline_tooling": tooling, "baseline_tooling_sha256": tooling_sha,
                "untracked_outputs": len(untracked) - len(tooling)},
        "manifest_sha256": pin["manifest_sha256"],
        "workload_pin_sha256": hashlib.sha256(pin_path.read_bytes()).hexdigest(),
        "workload": {"as_of_date": pin["as_of_date"], "campaigns": pin["campaign_count"],
                     "creator_pool": pin["creator_pool_size"], "pairs": pin["pairs"]},
        "db": schema_fingerprint(url),
    }
    checks = {
        "no_other_jobs": not jobs,
        "only_throwaway_container": containers == ["bb-t5-throwaway"],
        "cpu_mean_below_10pct": cpu["mean_pct"] < CPU_LIMIT_PCT,
        "git_clean": out["git"]["clean"],
    }
    out["checks"], out["ok"] = checks, all(checks.values())
    a.out.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "cpu_load"}, indent=1))
    print("cpu mean", cpu["mean_pct"], "% max", cpu["max_pct"], "%")
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
