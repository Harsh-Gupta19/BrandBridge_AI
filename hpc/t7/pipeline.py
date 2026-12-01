"""HPC Topic 7: a containerised, reproducible training pipeline for the matching weights.

    python3 hpc/t7/pipeline.py env                      # network, database container, image
    python3 hpc/t7/pipeline.py train --cpus 2 --memory 2g --repeats 3 --tag base
    python3 hpc/t7/pipeline.py sweep                    # cpus 1/2/4 x 3 repeats + memory limit
    python3 hpc/t7/pipeline.py down                     # stop the database container

What each part covers:
- Containers: the database (pgvector/pgvector:pg16, pinned by digest) is restored from a dump
  of the local snapshot; the trainer is hpc/t7/Dockerfile.train (base pinned by digest, every
  package from requirements.train-slim.lock, built reproducibly: same commit, same image ID).
- Version control: every run records the git SHA and dirty flag, the SHA-256 of the dump, the
  split file and the lock file, the image ID and the base image digests.
- Resource scheduling: each run gets a CPU and memory limit (docker --cpus / --memory); the
  sweep varies them and one run is given too little memory on purpose.
- Monitoring: the container is sampled once a second (CPU %, memory); peaks and means are kept.
- Experiment tracking: every run is a row in the project's experiment_runs table (in the
  container database) and a row in hpc/t7/results.csv; per-run files in hpc/t7/runs/.

Only local resources are used: the dump comes from the local snapshot, the database runs in
Docker, nothing is sent anywhere. Credentials are local and throwaway.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import statistics
import subprocess
import sys
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
T7 = ROOT / "hpc" / "t7"
RUNS = T7 / "runs"
RESULTS = T7 / "results.csv"
DUMP = ROOT / ".local" / "t7" / "bb_t7.dump"
SPLITS = ROOT / ".local" / "freeze_v2_data" / "splits" / "splits_v1.json"
LOCK = T7 / "requirements.train-slim.lock"
DOCKERFILE = T7 / "Dockerfile.train"

NETWORK, DB_NAME_C, IMAGE = "t7net", "t7-db", "bb-train:t7"
DB_IMAGE = ("pgvector/pgvector:pg16@sha256:"
            "484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f")
PY_BASE = ("python:3.12.16-slim-bookworm@sha256:"
           "44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64")
DB, DB_USER, DB_PASS = "bb_t7", "bb", "bb-local-only"
DATABASE_URL = f"postgresql+psycopg://{DB_USER}:{DB_PASS}@{DB_NAME_C}:5432/{DB}"
FIELDS = ["run_id", "started_at", "tag", "repeat", "cpus", "memory", "exit_code", "oom_killed",
          "wall_s", "cpu_pct_mean", "cpu_pct_max", "mem_mb_max", "mem_mb_mean", "samples",
          "dataset_version", "weights_sha256", "chosen_l2", "ndcg5_brand_learned",
          "ndcg5_creator_learned", "ndcg5_mutual_learned", "ndcg5_brand_hand", "git_sha",
          "git_dirty", "image_id", "lock_sha256", "dump_sha256", "splits_sha256", "db_image",
          "base_image", "host_cpu", "host_cores", "docker_cpus", "experiment_run_id"]


def sh(*cmd: str, check: bool = True, capture: bool = True, input_: str | None = None) -> str:
    out = subprocess.run(list(cmd), check=check, text=True, input=input_,
                         stdout=subprocess.PIPE if capture else None,
                         stderr=subprocess.PIPE if capture else None)
    return (out.stdout or "").strip()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def pins() -> dict:
    """What a run depends on, so the same row can be produced again."""
    return {
        "git_sha": sh("git", "-C", str(ROOT), "rev-parse", "HEAD"),
        "git_dirty": bool(sh("git", "-C", str(ROOT), "status", "--porcelain", "--", "backend",
                             "hpc/t7")),
        "image_id": sh("docker", "image", "inspect", "--format", "{{.Id}}", IMAGE),
        "lock_sha256": sha256(LOCK),
        "dump_sha256": sha256(DUMP),
        "splits_sha256": sha256(SPLITS),
        "db_image": DB_IMAGE.split("@")[1],
        "base_image": PY_BASE.split("@")[1],
        "host_cpu": platform.processor() or platform.machine(),
        "host_cores": int(sh("sysctl", "-n", "hw.ncpu", check=False) or 0),
        "docker_cpus": int(sh("docker", "info", "--format", "{{.NCPU}}")),
    }


# ---------------------------------------------------------------------------------------- env

def psql(sql: str, db: str = DB) -> str:
    return sh("docker", "exec", "-i", DB_NAME_C, "psql", "-v", "ON_ERROR_STOP=1", "-qAt",
              "-U", DB_USER, "-d", db, input_=sql)


def env(args) -> int:
    if sh("docker", "network", "ls", "-q", "-f", f"name=^{NETWORK}$") == "":
        sh("docker", "network", "create", NETWORK)
    if sh("docker", "ps", "-aq", "-f", f"name=^{DB_NAME_C}$") == "":
        sh("docker", "run", "-d", "--name", DB_NAME_C, "--network", NETWORK,
           "--cpus", "2", "--memory", "2g", "-e", f"POSTGRES_USER={DB_USER}",
           "-e", f"POSTGRES_PASSWORD={DB_PASS}", "-e", "POSTGRES_DB=postgres",
           "-v", "t7-pgdata:/var/lib/postgresql/data",
           "-v", f"{DUMP.parent}:/dump:ro", DB_IMAGE)
    else:
        sh("docker", "start", DB_NAME_C)
    for _ in range(60):
        if subprocess.run(["docker", "exec", DB_NAME_C, "pg_isready", "-U", DB_USER],
                          capture_output=True).returncode == 0:
            break
        time.sleep(1)
    time.sleep(2)
    exists = psql(f"select 1 from pg_database where datname = '{DB}'", db="postgres")
    if exists != "1":
        t = time.perf_counter()
        psql(f"create database {DB}", db="postgres")
        sh("docker", "exec", DB_NAME_C, "pg_restore", "-U", DB_USER, "-d", DB, "-j", "2",
           "--no-owner", "--no-privileges", f"/dump/{DUMP.name}", check=False)
        print(f"restored {DUMP.name} in {time.perf_counter() - t:.0f} s")
    print("experiment_runs rows:", psql("select count(*) from experiment_runs"))
    if not args.no_build:
        t = time.perf_counter()
        # The slim lock and a reproducible build: the same commit gives the same image ID.
        sh("docker", "buildx", "build", "-q", "--provenance=false", "--sbom=false",
           "-f", str(DOCKERFILE), "--build-arg", f"LOCK={args.lock}",
           "--build-arg", "SOURCE_DATE_EPOCH=1764547200",
           "--output", f"type=docker,name={IMAGE},rewrite-timestamp=true", str(ROOT))
        size = int(sh("docker", "image", "inspect", "--format", "{{.Size}}", IMAGE))
        print(f"image {IMAGE} built in {time.perf_counter() - t:.0f} s, {size / 1e6:.0f} MB")
    print(json.dumps(pins(), indent=1))
    return 0


def down(_args) -> int:
    sh("docker", "stop", DB_NAME_C, check=False)
    return 0


# -------------------------------------------------------------------------------------- train

class Monitor(threading.Thread):
    """Samples one container's CPU % and memory once a second (docker stats)."""

    def __init__(self, name: str, path: Path) -> None:
        super().__init__(daemon=True)
        self.name_, self.path, self.rows, self.stop = name, path, [], threading.Event()

    def run(self) -> None:
        start = time.perf_counter()
        while not self.stop.is_set():
            line = subprocess.run(["docker", "stats", "--no-stream", "--format",
                                   "{{.CPUPerc}}|{{.MemUsage}}", self.name_],
                                  capture_output=True, text=True).stdout.strip()
            if "|" in line:
                cpu, mem = line.split("|")
                used = mem.split("/")[0].strip()
                mb = float(used[:-3]) * {"KiB": 1 / 1024, "MiB": 1, "GiB": 1024}.get(
                    used[-3:], 0) if used[-3:] in ("KiB", "MiB", "GiB") else 0.0
                if mb:
                    self.rows.append((round(time.perf_counter() - start, 2),
                                      float(cpu.rstrip("%") or 0), round(mb, 1)))
            self.stop.wait(1.0)

    def save(self) -> None:
        with self.path.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["t_s", "cpu_pct", "mem_mb"])
            w.writerows(self.rows)


def metrics_of(report: dict) -> dict:
    out = {"dataset_version": report.get("dataset_version"),
           "weights_sha256": (report.get("candidate") or {}).get("sha256")}
    run = (report.get("runs") or {}).get("all_train_labels") or {}
    out["chosen_l2"] = run.get("chosen_l2")
    val = run.get("validation") or {}
    learned = next((v for k, v in val.items() if k.startswith("learned")), {}) or {}
    hand = next((v for k, v in val.items() if k.startswith("hand")), {}) or {}
    for side in ("brand", "creator", "mutual"):
        out[f"ndcg5_{side}_learned"] = (learned.get(f"ndcg5_{side}") or {}).get("mean")
    out["ndcg5_brand_hand"] = (hand.get("ndcg5_brand") or {}).get("mean")
    return out


def track(row: dict) -> str:
    """One experiment_runs row in the container database (the project's experiment registry)."""
    run_id = str(uuid.uuid4())
    metrics = {k: row[k] for k in FIELDS if k not in ("run_id", "experiment_run_id")}
    sql = ("insert into experiment_runs (id, run_name, variant, dataset_version, "
           "model_version, split_strategy, metrics, notes, created_at) values ("
           f"'{run_id}', '{row['run_id'][:80]}', '{('t7-' + row['tag'])[:48]}', "
           f"'{(row['dataset_version'] or 'none')[:32]}', "
           f"'scoring-v2@{(row['weights_sha256'] or 'none')[:12]}', 'splits_v1', "
           f"$j${json.dumps(metrics, default=str)}$j$::jsonb, "
           "'HPC Topic 7 containerised training run; candidate weights only, never activated', "
           "now())")
    psql(sql)
    return run_id


def train_once(tag: str, repeat: int, cpus: str, memory: str, base: dict,
               monitor_on: bool = True) -> dict:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"{stamp}_{tag}_c{cpus}_m{memory}_r{repeat}"
    out = RUNS / run_id
    out.mkdir(parents=True)
    out.chmod(0o777)
    name = f"t7-train-{uuid.uuid4().hex[:8]}"
    cmd = ["docker", "run", "--name", name, "--network", NETWORK, "--cpus", cpus,
           "--memory", memory, "--memory-swap", memory, "-e", f"DATABASE_URL={DATABASE_URL}",
           "-v", f"{SPLITS.parent}:/app/.local/freeze_v2_data/splits:ro",
           "-v", f"{out}:/out", IMAGE, "--out", "/out"]
    monitor = Monitor(name, out / "monitor.csv")
    t = time.perf_counter()
    proc = subprocess.Popen(cmd, stdout=(out / "stdout.json").open("w"),
                            stderr=(out / "stderr.log").open("w"))
    if monitor_on:
        time.sleep(0.5)
        monitor.start()
    code = proc.wait()
    wall = time.perf_counter() - t
    if monitor_on:
        monitor.stop.set()
        monitor.join()
        monitor.save()
    oom = sh("docker", "inspect", "--format", "{{.State.OOMKilled}}", name, check=False) == "true"
    sh("docker", "rm", name, check=False)
    report = {}
    try:
        report = json.loads((out / "stdout.json").read_text())
    except ValueError:
        pass
    cpu = [r[1] for r in monitor.rows] or [0.0]
    mem = [r[2] for r in monitor.rows] or [0.0]
    row = {"run_id": run_id, "started_at": stamp, "tag": tag, "repeat": repeat, "cpus": cpus,
           "memory": memory, "exit_code": code, "oom_killed": oom, "wall_s": round(wall, 2),
           "cpu_pct_mean": round(statistics.mean(cpu), 1), "cpu_pct_max": round(max(cpu), 1),
           "mem_mb_max": round(max(mem), 1), "mem_mb_mean": round(statistics.mean(mem), 1),
           "samples": len(monitor.rows), **metrics_of(report), **base}
    row["experiment_run_id"] = track(row) if code == 0 else ""
    (out / "row.json").write_text(json.dumps(row, indent=1, default=str))
    new = not RESULTS.exists()
    with RESULTS.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)
    print(f"{run_id}: exit {code}{' OOM' if oom else ''}, {wall:.1f} s, CPU mean "
          f"{row['cpu_pct_mean']} %, peak {row['mem_mb_max']} MB, weights "
          f"{(row['weights_sha256'] or '-')[:12]}, NDCG@5 brand {row['ndcg5_brand_learned']}")
    return row


def train(args) -> int:
    base = pins()
    for r in range(1, args.repeats + 1):
        train_once(args.tag, r, args.cpus, args.memory, base, monitor_on=not args.no_monitor)
    return 0


def concurrent(args) -> int:
    """Job-level parallelism: K training jobs at once, each with its own CPU limit, sharing
    the database container. Records the makespan and jobs per hour for each K."""
    base = pins()
    log = T7 / "concurrency.csv"
    new = not log.exists()
    with log.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["started_at", "k", "repeat", "cpus_each", "makespan_s",
                        "jobs_per_hour", "wall_s_mean", "all_same_weights"])
        for r in range(1, args.repeats + 1):
            for k in args.k_list:
                rows: list[dict] = []
                t = time.perf_counter()
                threads = [threading.Thread(target=lambda i=i, k=k, r=r, rows=rows: rows.append(
                    train_once(f"{args.tag}-k{k}-j{i}", r, args.cpus, args.memory, base,
                               monitor_on=False))) for i in range(k)]
                for th in threads:
                    th.start()
                for th in threads:
                    th.join()
                span = time.perf_counter() - t
                same = len({x["weights_sha256"] for x in rows}) == 1
                w.writerow([datetime.now(UTC).isoformat(), k, r, args.cpus, round(span, 2),
                            round(k * 3600 / span, 1),
                            round(statistics.mean(x["wall_s"] for x in rows), 2), same])
                f.flush()
                print(f"K={k} r{r}: makespan {span:.1f} s, {k * 3600 / span:.0f} jobs/h")
    return 0


def sweep(args) -> int:
    base = pins()
    for r in range(1, args.repeats + 1):
        for cpus in args.cpu_list:
            train_once(args.tag, r, cpus, args.memory, base)
    if args.oom_memory:
        train_once(f"{args.tag}-lowmem", 1, "2", args.oom_memory, base)
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("env")
    e.add_argument("--no-build", action="store_true")
    e.add_argument("--lock", default="requirements.train-slim.lock")
    sub.add_parser("down")
    t = sub.add_parser("train")
    t.add_argument("--cpus", default="2")
    t.add_argument("--memory", default="2g")
    t.add_argument("--repeats", type=int, default=1)
    t.add_argument("--tag", default="base")
    t.add_argument("--no-monitor", action="store_true")
    c = sub.add_parser("concurrent")
    c.add_argument("--k-list", nargs="+", type=int, default=[1, 2, 4])
    c.add_argument("--cpus", default="1")
    c.add_argument("--memory", default="1g")
    c.add_argument("--repeats", type=int, default=3)
    c.add_argument("--tag", default="conc")
    s = sub.add_parser("sweep")
    s.add_argument("--cpu-list", nargs="+", default=["1", "2", "4"])
    s.add_argument("--memory", default="2g")
    s.add_argument("--repeats", type=int, default=3)
    s.add_argument("--oom-memory", default="256m")
    s.add_argument("--tag", default="sweep")
    a = p.parse_args()
    if not DUMP.exists() or not SPLITS.exists():
        sys.exit(f"missing {DUMP} or {SPLITS} (see hpc/t7/README.md)")
    return {"env": env, "down": down, "train": train, "sweep": sweep,
            "concurrent": concurrent}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
