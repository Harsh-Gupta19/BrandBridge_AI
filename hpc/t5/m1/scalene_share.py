"""Python vs native CPU share from two Scalene --cpu-only JSON profiles (before/after).

    python hpc/t5/m1/scalene_share.py <before.json> <after.json>

Sums n_cpu_percent_python / n_cpu_percent_c / n_sys_percent over every line, overall and per
area (app/services, sqlalchemy+psycopg, pydantic, other), plus the top app files. Writes
reports/data/scalene_share.json (percentages of each run's profiled CPU time, and seconds).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "reports" / "data"


def area(fname: str) -> str:
    f = fname.replace("\\", "/").lower()
    if "/app/" in f:
        return "app"
    if "sqlalchemy" in f or "psycopg" in f:
        return "sqlalchemy+psycopg"
    if "pydantic" in f:
        return "pydantic"
    return "other"


def summarise(path: str) -> dict:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    elapsed = d["elapsed_time_sec"]
    tot = {"python": 0.0, "native": 0.0, "system": 0.0}
    areas: dict[str, dict[str, float]] = {}
    files: dict[str, float] = {}
    for fname, f in d["files"].items():
        a = areas.setdefault(area(fname), {"python": 0.0, "native": 0.0, "system": 0.0})
        for ln in f["lines"]:
            py, c, s = ln["n_cpu_percent_python"], ln["n_cpu_percent_c"], ln["n_sys_percent"]
            for k, v in (("python", py), ("native", c), ("system", s)):
                tot[k] += v
                a[k] += v
            if area(fname) == "app":
                short = fname.replace("\\", "/").split("/app/", 1)[1]
                files[short] = files.get(short, 0.0) + py + c + s
    cpu = sum(tot.values())
    return {
        "elapsed_s": round(elapsed, 2),
        "profiled_cpu_pct_of_elapsed": round(cpu, 1),
        "share_pct": {k: round(100 * v / cpu, 1) for k, v in tot.items()},
        "seconds": {k: round(elapsed * v / 100, 2) for k, v in tot.items()},
        "areas_pct": {n: {k: round(100 * v / cpu, 1) for k, v in a.items()}
                      for n, a in sorted(areas.items())},
        "top_app_files_pct": {k: round(100 * v / cpu, 1) for k, v in
                              sorted(files.items(), key=lambda x: -x[1])[:8]},
    }


def main() -> int:
    out = {"before_v0": summarise(sys.argv[1]), "after_v4": summarise(sys.argv[2]),
           "workload": "bench_score.py, 3 pinned campaigns (4,146 pairs), 1 repeat, incl. setup",
           "tool": "Scalene 2.4.0 --cpu-only --profile-all (Windows)"}
    (DATA / "scalene_share.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
