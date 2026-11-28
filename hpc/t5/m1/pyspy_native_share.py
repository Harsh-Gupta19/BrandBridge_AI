"""Python vs native share from py-spy --native raw stacks (leaf frame of each sample).

    python hpc/t5/m1/pyspy_native_share.py <before_raw.txt> <after_raw.txt>

Each sample is classed by its innermost (C) frame: interpreter, extension or OS (see kind()),
split into the timed region (stacks inside evaluate_all / PairEngine.score / creator_table)
and the rest (setup: imports, loading facts and inputs). Merges the result into reports/data/scalene_share.json under "pyspy".
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "reports" / "data"
PY = re.compile(r"\((?:.*\.py|<frozen [^>]+>):\d+\)$")
TIMED = ("evaluate_all (", "PairEngine.score (", "creator_table.py")


OS = ("ntdll", "kernel", "ucrtbase", "vcruntime", "msvcp")


def kind(leaf: str) -> str:
    """With --native every leaf is a C frame: the interpreter (python313.dll, which on Windows
    also holds built-in modules such as re), an extension (.pyd / third-party .dll: numpy,
    psycopg, OpenSSL), or the OS / C runtime."""
    if PY.search(leaf):
        return "interpreter"
    m = re.search(r"\(([^()]*)\)$", leaf)
    mod = (m.group(1) if m else "").lower()
    if mod.startswith("python3"):
        return "interpreter"
    if mod.startswith(OS):
        return "os"
    return "extension"


def summarise(path: str) -> dict:
    out = {k: {"interpreter": 0, "extension": 0, "os": 0} for k in ("timed", "setup")}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        stack, _, n = line.rpartition(" ")
        if not stack:
            continue
        frames = stack.split(";")
        region = "timed" if any(t in stack for t in TIMED) else "setup"
        out[region][kind(frames[-1])] += int(n)
    res = {}
    for region, c in out.items():
        tot = sum(c.values())
        res[region] = {"samples": tot, **{f"{k}_pct": round(100 * v / tot, 1) if tot else None
                                          for k, v in c.items()}}
    return res


def main() -> int:
    target = DATA / "scalene_share.json"
    data = json.loads(target.read_text(encoding="utf-8"))
    data["pyspy"] = {"before_v0": summarise(sys.argv[1]), "after_v4": summarise(sys.argv[2]),
                     "workload": "bench_score.py, 1 pinned campaign (1,382 pairs), 1 repeat",
                     "tool": "py-spy --native -r 5 (base interpreter, Windows)"}
    target.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(data["pyspy"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
