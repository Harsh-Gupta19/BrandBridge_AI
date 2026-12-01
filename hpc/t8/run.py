"""Run one Topic 8 experiment end to end and keep everything it produced.

    hpc/t8/.venv/bin/python hpc/t8/run.py --experiment E0 --shape mixed --flag MATCHING_V2_ENABLED=false
    hpc/t8/.venv/bin/python hpc/t8/run.py --experiment E0 --shape ramp --tags search --repeat 2
    hpc/t8/.venv/bin/python hpc/t8/run.py --experiment E0 --shape smoke      # a 30 s check

Each run: clone a fresh database from the template (every run starts from the same data),
start the mock LLM and the API (one uvicorn worker, PERF_INSTRUMENTATION on, the flags given),
wait for /health/ready, sample the API process, run Locust headless, stop everything and drop
the clone. Output in hpc/t8/runs/<run_id>/: meta.json (git SHA, dirty flag, config hash, data
manifest hash, flags, hardware, CPU), locust_*.csv, requests.jsonl (one line per request from
the API), process.csv, api.log. Nothing leaves this machine.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BACKEND = ROOT / "backend"
API_PYTHON = BACKEND / ".venv" / "bin" / "python"
BED_PYTHON = HERE / ".venv" / "bin" / "python"
def _sh(cmd: list[str], **kw) -> str:
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw).stdout.strip()


def _git() -> dict:
    return {
        "sha": _sh(["git", "rev-parse", "HEAD"], cwd=ROOT),
        "branch": _sh(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=ROOT),
        "dirty": bool(_sh(["git", "status", "--porcelain"], cwd=ROOT)),
    }


def _hardware(label: str) -> dict:
    info = {"label": label, "machine": platform.machine(), "os": platform.platform()}
    try:
        info["cpu"] = _sh(["sysctl", "-n", "machdep.cpu.brand_string"])
        info["cores"] = int(_sh(["sysctl", "-n", "hw.ncpu"]))
        info["mem_gb"] = round(int(_sh(["sysctl", "-n", "hw.memsize"])) / 2**30, 1)
    except (subprocess.CalledProcessError, FileNotFoundError):
        info["cpu"] = platform.processor()
        info["cores"] = os.cpu_count()
    return info


def _wait(url: str, timeout_s: float) -> float:
    start = time.perf_counter()
    while time.perf_counter() - start < timeout_s:
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                if resp.status == 200:
                    return time.perf_counter() - start
        except OSError:
            pass
        time.sleep(0.5)
    raise TimeoutError(f"{url} not ready after {timeout_s} s")


def _stop(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.send_signal(signal.SIGINT)
    try:
        proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()


PG_LOG = Path("/usr/local/var/log/postgresql@16.log")
PG_STATS_OPTIONS = {
    "pg_stat_statements.track": "top",
    "auto_explain.log_min_duration": "25",   # ms of execution inside Postgres
    "auto_explain.log_analyze": "on",
    "auto_explain.log_buffers": "on",
    "auto_explain.log_format": "json",
}
TOP_SQL = """
copy (select round(total_exec_time::numeric, 1) as total_ms, calls,
             round(mean_exec_time::numeric, 2) as mean_ms, round(max_exec_time::numeric, 1) as max_ms,
             rows, shared_blks_hit, shared_blks_read, temp_blks_written,
             regexp_replace(query, '\\s+', ' ', 'g') as query
      from pg_stat_statements s join pg_database d on d.oid = s.dbid
      where d.datname = '{db}' order by total_exec_time desc limit 20) to stdout with csv header
"""


def _dump_pg_stats(host: str, db: str, out: Path, log_offset: int) -> None:
    """Top 20 statements by total time for this run's database, and the auto_explain plans
    Postgres logged while it ran."""
    res = subprocess.run(["psql", "-h", host, "-d", db, "-qAt", "-c", TOP_SQL.format(db=db)],
                         capture_output=True, text=True, check=False)
    (out / "pg_stat_statements.csv").write_text(res.stdout or res.stderr)
    if PG_LOG.exists():
        with PG_LOG.open("rb") as fh:
            fh.seek(log_offset)
            text = fh.read().decode(errors="ignore")
        (out / "auto_explain.log").write_text(text)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--experiment", default="E0")
    parser.add_argument("--variant", default="baseline")
    parser.add_argument("--shape", choices=["mixed", "ramp", "soak", "smoke"], default="smoke")
    parser.add_argument("--tags", default="", help="comma-separated Locust tags (ramp)")
    parser.add_argument("--exclude-tags", default="")
    parser.add_argument("--flag", action="append", default=[], help="NAME=value for the API")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--workers", type=int, default=None, help="uvicorn workers (E4)")
    parser.add_argument("--keep-db", action="store_true")
    parser.add_argument("--profile", choices=["none", "yappi-cpu", "yappi-wall", "stacks"], default="none",
                        help="run the API under yappi for the load window (1 worker)")
    parser.add_argument("--pg-stats", action="store_true",
                        help="pg_stat_statements top 20 + auto_explain plans for this run")
    args = parser.parse_args()
    if args.profile != "none" and (args.workers or 1) != 1:
        parser.error("--profile needs one worker")

    cfg = yaml.safe_load((HERE / "config.yaml").read_text())
    flags = dict(f.split("=", 1) for f in args.flag)
    flags = {**cfg["api"]["fixed_flags"], **flags}
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"{stamp}_{args.experiment}_{args.variant}_{args.shape}"
    if args.tags:
        run_id += "_" + args.tags.replace(",", "+")
    run_id += f"_r{args.repeat}"
    out = HERE / "runs" / run_id
    out.mkdir(parents=True)

    host = cfg["pg_host"]
    run_db = cfg["run_db"]
    port = cfg["api"]["port"]
    workers = args.workers or cfg["api"]["workers"]
    manifest = json.loads((HERE / "data_manifest.json").read_text())
    meta = {
        "run_id": run_id, "experiment": args.experiment, "variant": args.variant,
        "shape": args.shape, "tags": args.tags, "repeat": args.repeat, "workers": workers,
        "flags": flags, "git": _git(), "hardware": _hardware(cfg["hardware"]),
        "config_sha256": hashlib.sha256((HERE / "config.yaml").read_bytes()).hexdigest(),
        "fixtures_sha256": hashlib.sha256((ROOT / cfg["load"]["fixtures"]).read_bytes()).hexdigest(),
        "data_manifest_sha256": manifest["sha256"], "alembic_head": manifest["alembic_head"],
        "db_delay_ms": float(cfg["api"]["env"]["PERF_DB_DELAY_MS"]),
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
        # Load-shape overrides from the environment (T8_STEP_S, T8_WARMUP_S, T8_STEPS, T8_SOAK_S).
        "load_overrides": {k: v for k, v in os.environ.items() if k.startswith("T8_")},
        "profile": args.profile, "pg_stats": args.pg_stats,
    }

    subprocess.run(["dropdb", "-h", host, "--if-exists", run_db], check=True)
    t0 = time.perf_counter()
    subprocess.run(["createdb", "-h", host, "-T", cfg["template_db"], run_db], check=True)
    meta["db_clone_s"] = round(time.perf_counter() - t0, 1)

    api_env = dict(cfg["api"]["env"])
    if api_env.get("SEARCH_MODEL_PATH") and not Path(api_env["SEARCH_MODEL_PATH"]).is_absolute():
        api_env["SEARCH_MODEL_PATH"] = str(ROOT / api_env["SEARCH_MODEL_PATH"])
    env = {
        **os.environ, **api_env, **flags,
        "DATABASE_URL": f"postgresql+psycopg://{os.environ.get('USER', '')}@/{run_db}?host={host}",
    }
    pg_log_offset = 0
    if args.pg_stats:
        # Per-connection switches (libpq PGOPTIONS): statement statistics and plans of slow
        # statements for this run only; Postgres keeps both off for every other run.
        env["PGOPTIONS"] = " ".join(f"-c {k}={v}" for k, v in PG_STATS_OPTIONS.items())
        meta["pg_stats_options"] = PG_STATS_OPTIONS
        subprocess.run(["psql", "-h", host, "-d", run_db, "-qAtc",
                        "select pg_stat_statements_reset()"], check=True, capture_output=True)
        pg_log_offset = PG_LOG.stat().st_size if PG_LOG.exists() else 0
    mock = api = sampler = None
    api_log = (out / "api.log").open("w")
    try:
        mock = subprocess.Popen(
            [*ARCH, str(BED_PYTHON), "-m", "uvicorn", "mock_llm:app", "--app-dir",
             str(HERE / "mocks"), "--port", str(cfg["mock_llm"]["port"]), "--log-level", "warning"],
            env={**os.environ, "MOCK_LLM_DELAY_S": str(cfg["mock_llm"]["delay_s"])},
        )
        _wait(f"http://127.0.0.1:{cfg['mock_llm']['port']}/stats", 30)

        t0 = time.perf_counter()
        if args.profile == "none":
            api_cmd = [str(API_PYTHON), "-m", "uvicorn", "app.main:app", "--port", str(port),
                       "--workers", str(workers), "--no-access-log"]
        else:
            api_cmd = [str(API_PYTHON), str(HERE / "scripts" / "yappi_serve.py"),
                       "--port", str(port), "--clock", args.profile.split("-")[-1],
                       "--out", str(out / "profiles")]
        api = subprocess.Popen([*ARCH, *api_cmd], cwd=BACKEND, env=env, stdout=api_log,
                               stderr=subprocess.STDOUT)
        (out / "api.pid").write_text(str(api.pid))
        meta["api_ready_s"] = round(_wait(f"http://127.0.0.1:{port}/health/ready", 300), 1)
        meta["api_boot_s"] = round(time.perf_counter() - t0, 1)

        meta["sampler_started_epoch"] = round(time.time(), 3)
        sampler = subprocess.Popen(
            [*ARCH, str(BED_PYTHON), str(HERE / "scripts" / "sampler.py"), "--pid", str(api.pid),
             "--out", str(out / "process.csv")]
        )
        locust_cmd = [
            *ARCH, str(BED_PYTHON), "-m", "locust", "-f", str(HERE / "locustfile.py"),
            "--headless", "--host", f"http://127.0.0.1:{port}", "--csv", str(out / "locust"),
            "--csv-full-history", "--only-summary", "--loglevel", "WARNING",
        ]
        if args.tags:
            locust_cmd += ["--tags", *args.tags.split(",")]
        if args.exclude_tags:
            locust_cmd += ["--exclude-tags", *args.exclude_tags.split(",")]
        meta["locust_cmd"] = " ".join(locust_cmd[len(ARCH):])
        if args.profile != "none":
            api.send_signal(signal.SIGUSR1)
        meta["load_started_epoch"] = round(time.time(), 3)
        with (out / "locust.log").open("w") as locust_log:
            subprocess.run(
                locust_cmd, env={**os.environ, "T8_SHAPE": "mixed" if args.shape == "ramp" else args.shape,
                                 "T8_RUN_DIR": str(out),
                                 "T8_MATCHING_V2": flags.get("MATCHING_V2_ENABLED", "false")},
                stdout=locust_log, stderr=subprocess.STDOUT, check=False,
            )
        meta["load_finished_epoch"] = round(time.time(), 3)
        if args.profile != "none":
            api.send_signal(signal.SIGUSR2)
            deadline = time.time() + 180
            while not (out / "profiles" / "yappi_done").exists() and time.time() < deadline:
                time.sleep(1)
        if args.pg_stats:
            _dump_pg_stats(host, run_db, out, pg_log_offset)
    finally:
        _stop(sampler)
        _stop(api)
        _stop(mock)
        api_log.close()
        meta["finished_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        if not args.keep_db:
            subprocess.run(["dropdb", "-h", host, "--if-exists", run_db], check=False)

    with (out / "requests.jsonl").open("w") as jsonl:
        for line in (out / "api.log").read_text().splitlines():
            if "[brandbridge.perf]" in line:
                jsonl.write(line.split("[brandbridge.perf] ", 1)[1] + "\n")
    (out / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    # Every parameter the API resolved (scripts/capture_params.py); never fails the run.
    cap = subprocess.run([*ARCH, str(API_PYTHON), str(HERE / "scripts" / "capture_params.py"),
                          str(out)], cwd=ROOT, capture_output=True, text=True, check=False)
    if cap.returncode != 0:
        print(f"warning: parameters.json not written: {cap.stderr.strip().splitlines()[-1:]}")
    print(f"run: {out.relative_to(ROOT)}  (api ready in {meta.get('api_ready_s')} s)")
    return 0


def _is_rosetta() -> bool:
    try:
        return _sh(["sysctl", "-in", "sysctl.proc_translated"]) == "1"
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


# The venvs are arm64; a shell running under Rosetta would otherwise start them as x86.
ARCH = ["arch", "-arm64"] if platform.machine() == "arm64" or _is_rosetta() else []


if __name__ == "__main__":
    if shutil.which("createdb") is None:
        sys.exit("createdb not found: install the Postgres client tools")
    sys.exit(main())
