"""HPC Topic 7: build the training image with the full and the slim lock and measure it.

    python3 hpc/t7/build_bench.py [--repeats 2]

Per lock: cold builds (no layer cache, pip cache cleared) timed and repeated, a warm rebuild,
image size and layer count, container start time (Python + training imports), and whether two
cold builds give the same image ID. Builds use SOURCE_DATE_EPOCH, rewrite-timestamp and no
attestations (the provenance record holds the build time), so identical inputs give an
identical image. Appends to hpc/t7/builds.csv.
"""

from __future__ import annotations

import argparse
import csv
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
T7 = ROOT / "hpc" / "t7"
LOCKS = {"full": "requirements.train.lock", "slim": "requirements.train-slim.lock"}
EPOCH = "1764547200"  # 2025-12-01T00:00:00Z: fixed file times in the image


def run(*cmd: str) -> str:
    return subprocess.run(list(cmd), check=True, text=True, capture_output=True).stdout.strip()


def build(tag: str, lock: str, cache: bool) -> float:
    cmd = ["docker", "buildx", "build", "-q", "--provenance=false", "--sbom=false",
           "-f", str(T7 / "Dockerfile.train"),
           "--build-arg", f"LOCK={lock}", "--build-arg", f"SOURCE_DATE_EPOCH={EPOCH}",
           "--output", f"type=docker,name={tag},rewrite-timestamp=true"]
    if not cache:
        cmd.append("--no-cache")
    t = time.perf_counter()
    run(*cmd, str(ROOT))
    return time.perf_counter() - t


def start_seconds(tag: str) -> float:
    t = time.perf_counter()
    run("docker", "run", "--rm", "--entrypoint", "python", tag, "-c",
        "import app.models, app.services.matching_training")
    return time.perf_counter() - t


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeats", type=int, default=2)
    a = ap.parse_args()
    out = T7 / "builds.csv"
    new = not out.exists()
    with out.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["at", "lock", "kind", "repeat", "seconds", "image_id", "size_mb",
                        "layers", "start_s"])
        for name, lock in LOCKS.items():
            tag = f"bb-train:t7-{name}"
            for r in range(1, a.repeats + 1):
                run("docker", "builder", "prune", "-af", "--filter", "type=exec.cachemount")
                secs = build(tag, lock, cache=False)
                iid = run("docker", "image", "inspect", "--format", "{{.Id}}", tag)
                size = int(run("docker", "image", "inspect", "--format", "{{.Size}}", tag))
                layers = int(run("docker", "image", "inspect", "--format",
                                 "{{len .RootFS.Layers}}", tag))
                starts = [start_seconds(tag) for _ in range(3)]
                w.writerow([datetime.now(UTC).isoformat(), name, "cold", r, round(secs, 1), iid,
                            round(size / 1e6), layers, round(min(starts), 2)])
                f.flush()
                print(f"{name} cold r{r}: {secs:.0f} s, {size / 1e6:.0f} MB, {layers} layers, "
                      f"start {min(starts):.2f} s, id {iid[7:19]}")
            secs = build(tag, lock, cache=True)
            w.writerow([datetime.now(UTC).isoformat(), name, "warm", 1, round(secs, 1),
                        run("docker", "image", "inspect", "--format", "{{.Id}}", tag), "", "", ""])
            print(f"{name} warm: {secs:.1f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
