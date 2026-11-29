"""Append the M2 runs to hpc/t5/results.csv (C1 columns), one row per run and measure.

    python hpc/t5/m2/m2_rows.py --prefix smoke_m2_prefetch [--prefix ...] --flags "smoke(...)"

For reports/data/<prefix>_p<p>_r<r>.json (run_generate.py --proc-sample): the run's wall, the
Python CPU (main + workers), the Docker VM CPU and the peak RSS in total. Rows already present
(same item and run id) are not added twice.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import subprocess
from pathlib import Path

T5 = Path(__file__).resolve().parents[1]
DATA, CSV = T5 / "reports" / "data", T5 / "results.csv"
MAN = "49291dadb51f00aba4f0c7016ee0b04e5f67f6599615c24e976127b1a251786c"
CPU = "Intel(R) Core(TM) i5-6300U CPU @ 2.40GHz"
LIM = "host 2c/4t 15.9GiB; docker_vm=4cpu/7.7GiB"
M1C = "T5_BRIEF_ONCE=1+T5_FACTS_ONCE=1+T5_KEYWORD_ONCE=1+T5_EVIDENCE_LAZY=1+T5_INPUTS_ONCE=1" \
      "+T5_RULES_VEC=1"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--prefix", action="append", required=True)
    p.add_argument("--flags", required=True, help="profile note, e.g. smoke(1 run, 46 campaigns)")
    p.add_argument("--git", default=None)
    a = p.parse_args()
    git = a.git or subprocess.run(["git", "rev-parse", "HEAD"], cwd=T5, capture_output=True,
                                  text=True, check=True).stdout.strip() + "+dirty(M2 uncommitted)"
    existing = CSV.read_text(encoding="utf-8")
    rows = []
    for prefix in a.prefix:
        for f in sorted(DATA.glob(f"{prefix}_p*_r*.json")):
            m = re.search(r"_p(\d+)_r(\d+)\.json$", f.name)
            if not m:
                continue
            d = json.loads(f.read_text(encoding="utf-8"))
            proc, par = d.get("proc") or {}, d["run"].get("parallel") or {}
            workers = d.get("workers", int(m.group(1)))
            flags = (f"{a.flags};env={M1C}+T5_WORKERS={workers}"
                     f"+T5_WORKER_FETCH={d.get('worker_fetch', 'prefetch')}"
                     f"{'+T5_ORDER_HINT=' + d['order_hint'] if d.get('order_hint') else ''};"
                     f"frozen_date={d['as_of_date']}")
            ts = d["run_id"].split("-")[-2]
            base = d["label"]
            items = [(f"{base}_wall", "generate-all dry run, 46 campaigns: wall", d["wall_s"]),
                     (f"{base}_python_cpu", "CPU seconds, main + workers (psutil)",
                      proc.get("python_cpu_s")),
                     (f"{base}_vm_cpu", "CPU seconds, Docker VM (Postgres)", proc.get("vm_cpu_s")),
                     (f"{base}_peak_rss_total", "peak RSS, main + workers (MB) as wall_s column",
                      proc.get("peak_rss_total_mb"))]
            if par:
                items.append((f"{base}_ready_after", "worker ready after pool start, median (s)",
                              sorted(w["ready_after_s"] for w in par["worker_starts"])[
                                  len(par["worker_starts"]) // 2]))
            for item, setting, value in items:
                if value is None or f"{item}," in existing:
                    continue
                rows.append([item, setting, 1, f"{value:.6f}", "",
                             proc.get("peak_rss_total_mb", ""), f"{value:.6f}", "", git, MAN,
                             "", "", CPU, 2, LIM, flags, d["run_id"], ts])
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    text = existing if existing.endswith("\n") else existing + "\n"
    CSV.write_text(text + buf.getvalue(), encoding="utf-8", newline="\n")
    print(f"added {len(rows)} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
