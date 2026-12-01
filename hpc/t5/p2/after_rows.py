"""Append a p2 idle after-run to hpc/t5/results.csv (C1 columns), one row per rebuild and measure.

    hpc/t5/.venv/Scripts/python hpc/t5/p2/after_rows.py --tag after_p2 --git bb36c22...

Reads reports/data/compare_baseline_vs_<tag>_search.json (make_compare.py --search) and
<tag>_run_env.json. Every row's flags carry the env flags, the idle gate and bg_cpu=<pre-flight
mean %> (the background CPU the pre-flight saw). Rows already present are not added twice.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
from pathlib import Path

T5 = Path(__file__).resolve().parents[1]
DATA, CSV = T5 / "reports" / "data", T5 / "results.csv"
MAN = "49291dadb51f00aba4f0c7016ee0b04e5f67f6599615c24e976127b1a251786c"
CPU = "Intel(R) Core(TM) i5-6300U CPU @ 2.40GHz"
LIM = "host 2c/4t 15.9GiB; docker_vm=4cpu/7.7GiB"
MEASURES = [("rebuild_s", "search rebuild, 1,924 docs: search.rebuild span (s)"),
            ("encode_s", "search rebuild: encode (s)"),
            ("write_s", "search rebuild: write = save + commit (s)"),
            ("other_s", "search rebuild: other (s)"),
            ("commits", "search rebuild: commits"),
            ("texts_per_s", "search rebuild: texts/s"),
            ("core_s", "search rebuild step: core-seconds = step wall x mean CPU % x 4"),
            ("process_cpu_s", "search rebuild: process CPU (s)"),
            ("peak_rss_mb", "search rebuild: peak RSS (MB) as wall_s column")]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tag", required=True)
    p.add_argument("--git", required=True)
    a = p.parse_args()
    cmp = json.loads((DATA / f"compare_baseline_vs_{a.tag}_search.json").read_text(
        encoding="utf-8"))
    env = json.loads((DATA / f"{a.tag}_run_env.json").read_text(encoding="utf-8"))
    bg = cmp["preflight"][a.tag]
    flags = (f"{a.tag};profile=idle;cpu_gate<={env['cpu_gate_pct']}%;bg_cpu={bg['mean_pct']:.1f}"
             f";preflight_cpu_max={bg['max_pct']}%;env={'+'.join(env['env'])};"
             "frozen_date=2026-11-28;wall not comparable to baseline (background load)")
    existing = CSV.read_text(encoding="utf-8")
    rows = []
    for side in cmp["after"]:
        for key, setting in MEASURES:
            value = side.get(key)
            item = f"{side['label']}_{key}"
            if value is None or f"{item}," in existing:
                continue
            rows.append([item, setting, 1, f"{float(value):.6f}", "", side.get("peak_rss_mb") or "",
                         f"{float(value):.6f}", "", a.git, MAN, "", "", CPU, 2, LIM, flags,
                         side["run_id"], side["run_id"].split("-")[-2]])
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    text = existing if existing.endswith("\n") else existing + "\n"
    CSV.write_text(text + buf.getvalue(), encoding="utf-8", newline="\n")
    print(f"added {len(rows)} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
